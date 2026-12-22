# -*- coding: utf-8 -*-
"""只读 GaussDB 连接封装（基于 py-opengauss，扩展协议 prepare，无需客户端）。

- 连接配置来自 config/db.yaml（经 ai_ops.config 加载，支持环境变量覆盖）
- 提供 query()：仅允许 SELECT；任何写操作直接拒绝
- 命名参数适配：上层/runbook 统一用 :name（Oracle 风格），本层转换为
  py-opengauss 的 $1/$2 位置参数；正确跳过 PG 的 :: 类型转换。
"""
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

import py_opengauss
from py_opengauss import driver
from py_opengauss.driver.pq3 import Settings

from ..config import load_config

_WRITE_RE = re.compile(
    r"^\s*(insert|update|delete|merge|create|drop|alter|truncate|grant|revoke|lock|comment)\b",
    re.IGNORECASE,
)
# :name 命名参数；(?<!:) 排除 :: 类型转换；参数名以字母/下划线开头
_NAME_RE = re.compile(r"(?<!:):([A-Za-z_]\w*)")
# 经 URL 连接时会破坏 userinfo / 权威段结构的字符（py-opengauss 不解析百分号编码，
# 这些字符无法用 %xx 绕过，遇到需直接报错，提示更换不含这些字符的账号口令）
_UNSAFE_RE = re.compile(r"[@:/?#]")
_SNAPSHOT_UNSUPPORTED = re.compile(r";|--|/\*|\b(?:INTO|FOR\s+(?:UPDATE|SHARE|NO\s+KEY|KEY\s+SHARE))\b",
                                   re.IGNORECASE)
_SNAPSHOT_SCOPE = ContextVar("workflow_snapshot_scope", default=None)


class DatabaseUnavailable(Exception):
    """GaussDB 连接建立失败（主机/端口不可达、认证失败等），区别于 SQL 执行期错误。

    服务/API 据此返回 503 或降级，而不是笼统的 500。
    """


class SnapshotConfigurationError(ValueError):
    """只读连接配置缺少数据库、端点或凭据。"""


class SnapshotScopeChanged(ValueError):
    """The executed query no longer matches the scope shown in the workflow."""


@contextmanager
def bind_snapshot_scope(snapshot):
    token = _SNAPSHOT_SCOPE.set(snapshot)
    try:
        yield
    finally:
        _SNAPSHOT_SCOPE.reset(token)


def _dsn(cfg):
    user, pwd = str(cfg["user"]), str(cfg["password"])
    for label, val in (("user", user), ("password", pwd)):
        if _UNSAFE_RE.search(val):
            raise ValueError(
                "config/db.yaml 的 %s 含 @ : / ? # 字符；py-opengauss 经 URL 连接且"
                "不解析百分号编码，无法使用，请改用不含这些字符的 %s" % (label, label))
    return "opengauss://%s:%s@%s:%s/%s" % (
        user, pwd, cfg["host"], cfg["port"], cfg["database"])


def get_conn():
    return open_gauss(load_config("db", required=True))


def open_gauss(cfg):
    """只建立指定连接。业务查询与诊断仓储各自决定配置来源。"""
    try:
        # 限制单次建连等待，避免内网不通时监控请求持续占用线程。不会限制查询执行时间。
        return py_opengauss.open(_dsn(cfg), connect_timeout=3)
    except DatabaseUnavailable:
        raise
    except Exception as e:
        # 连接期异常统一归类（不可达/超时/认证失败），便于上层返回 503 而非 500
        raise DatabaseUnavailable(
            "无法连接 GaussDB（%s: %s）" % (type(e).__name__, e)) from e


def _bind(sql, params):
    """把 :name 命名参数 SQL 转为 ($1..$n, 位置值)。"""
    names = []
    for m in _NAME_RE.finditer(sql):
        name = m.group(1)
        if name not in names:
            names.append(name)
    idx = {name: i + 1 for i, name in enumerate(names)}
    pg_sql = _NAME_RE.sub(lambda m: "$%d" % idx[m.group(1)], sql)
    values = [(params or {}).get(name) for name in names]
    null_names = [name for name, val in zip(names, values) if val is None]
    if null_names:
        # 显式拦截：缺参不能静默变成 "col = NULL"（永假条件），调用方必须先补齐
        raise ValueError(
            "绑定参数缺失/为 None：%s；请先补齐参数再执行（SQL: %s）"
            % (null_names, sql[:120]))
    return pg_sql, values


def readonly_sql_preview(sql, params=None):
    """为固定查询生成可复制文本。缺失参数保留原占位符。"""
    values = params or {}
    missing = []

    def display(match):
        name = match[1]
        value = values.get(name)
        if type(value) is int:
            return str(value)
        if isinstance(value, str) and "\0" not in value:
            value = value.replace("'", "''")
            if "\\" in value or any(char in value for char in ("\r", "\n", "\t")):
                value = value.replace("\\", "\\\\").replace("\r", r"\r").replace("\n", r"\n").replace("\t", r"\t")
                return f"E'{value}'"
            return f"'{value}'"
        if name not in missing:
            missing.append(name)
        return match[0]

    return {"sql": _NAME_RE.sub(display, sql.strip()).rstrip(";") + ";", "missing": missing}


def snapshot_query_plan(sql, params=None):
    """Expose the template and its bound business parameters, without connection credentials."""
    values = params or {}
    preview = readonly_sql_preview(sql, values)
    return {
        **preview,
        "template": sql.strip(),
        "parameters": [
            {"name": name, "value": values[name]}
            for name in dict.fromkeys(_NAME_RE.findall(sql))
            if name in values and name not in preview["missing"]
        ],
    }


def query(sql, params=None, limit=None):
    """执行只读 SELECT，返回 (列名list, 行list)。"""
    if _WRITE_RE.match(sql.strip()):
        raise PermissionError("拒绝执行写操作，诊断引擎仅允许只读查询: " + sql[:120])
    pg_sql, values = _bind(sql, params)
    conn = get_conn()
    try:
        stmt = conn.prepare(pg_sql)
        rows = list(stmt(*values))
        cols = list(stmt.column_names or [])
    finally:
        conn.close()
    if limit:
        rows = rows[:limit]
    return cols, rows


def query_readonly_snapshot(sql, params, cfg):
    """仅执行服务端固定的业务库 SELECT，不开启显式事务。"""
    if not re.match(r"^SELECT\b", sql.strip(), re.IGNORECASE) or _SNAPSHOT_UNSUPPORTED.search(sql):
        raise PermissionError("只读快照仅允许 SELECT")
    if not all(cfg.get(key) for key in ("host", "port", "database", "user", "password")):
        raise SnapshotConfigurationError("业务库只读配置不完整")
    if expected := _SNAPSHOT_SCOPE.get():
        target = expected["target"]
        if (expected.get("query") != snapshot_query_plan(sql, params)
                or any(target.get(key) != cfg.get(key) for key in ("database", "environment"))):
            raise SnapshotScopeChanged("业务库查询范围与已确认的计划不一致")
    pg_sql, values = _bind(sql, params)
    connector = driver.default.fit(
        host=cfg["host"], port=int(cfg["port"]), database=cfg["database"],
        user=cfg["user"], password=cfg["password"], connect_timeout=3, sslmode="prefer",
        # 作为连接启动参数发送，避免为此执行会话 SQL。
        settings={"statement_timeout": "3000", "standard_conforming_strings": "on"},
    )
    conn = connector()
    conn.settings = _SnapshotSettings(conn)
    try:
        conn.connect()
        stmt = conn.prepare(pg_sql)
        return list(stmt.column_names or []), list(stmt(*values))
    finally:
        if not conn.closed:
            conn.close()


class _SnapshotSettings(Settings):
    def __setitem__(self, key, value):
        # 某些服务端会覆盖启动参数。禁止驱动通过 set_config 修改会话。
        raise PermissionError("只读快照不执行会话设置 SQL")


def snapshot_target(cfg, table, environment):
    return {"database": cfg.get("database") or None, "table": table, "environment": environment}


def snapshot_table(cfg, table):
    schema = cfg.get("schema")
    if isinstance(schema, str) and re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", schema):
        return f"{schema}.{table}"
    return None


def snapshot_result(rows, limit):
    return {"checked_at": datetime.now(timezone.utc).isoformat(),
            "matched": len(rows), "truncated": len(rows) > limit}


def snapshot_failure(error):
    if isinstance(error, SnapshotScopeChanged):
        return {"status": "not_run", "error": "查询条件或数据源已变化，请重新关联证据确认范围。"}
    if isinstance(error, SnapshotConfigurationError):
        return {"status": "not_configured", "error": "目标业务库的只读连接或凭据未配置完整。"}
    code = getattr(error, "code", None)
    if code in {"28P01", "28000"}:
        return {"status": "error", "error": "目标库拒绝只读账号登录，请核对后端运行环境中的凭据。"}
    if code == "42501":
        return {"status": "denied", "error": "数据库账号无权读取目标表或字段。"}
    if code in {"42P01", "42703", "3F000"}:
        return {"status": "error", "error": "当前数据库找不到查询所需的 schema、表或字段。"}
    if code == "57014":
        return {"status": "error", "error": "只读查询超时，未取得结果。"}
    if isinstance(error, (ConnectionError, TimeoutError)) or (isinstance(code, str) and code.startswith("08")):
        return {"status": "error", "error": "后端进程无法连接目标数据库，请核对数据库服务和网络。"}
    return {"status": "error", "error": "只读查询失败，请核对目标连接、表和字段配置。"}
