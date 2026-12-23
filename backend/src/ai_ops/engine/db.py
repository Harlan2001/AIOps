# -*- coding: utf-8 -*-
"""只读 GaussDB 连接封装（基于 py-opengauss，扩展协议 prepare，无需客户端）。

- 连接配置来自 config/db.yaml（经 ai_ops.config 加载，支持环境变量覆盖）
- 提供 query()：仅允许 SELECT；任何写操作直接拒绝
- 命名参数适配：上层/runbook 统一用 :name（Oracle 风格），本层转换为
  py-opengauss 的 $1/$2 位置参数；正确跳过 PG 的 :: 类型转换。
"""

import re

import py_opengauss
from py_opengauss import driver as driver

from ..config import load_config
from ..store import readonly as _readonly

# 兼容既有导入，所有调用共用同一份范围校验与参数绑定实现。
_NAME_RE = _readonly._NAME_RE
SnapshotConfigurationError = _readonly.SnapshotConfigurationError
SnapshotScopeChanged = _readonly.SnapshotScopeChanged
_bind = _readonly._bind
bind_snapshot_scope = _readonly.bind_snapshot_scope
query_readonly_snapshot = _readonly.query_readonly_snapshot
readonly_sql_preview = _readonly.readonly_sql_preview
snapshot_failure = _readonly.snapshot_failure
snapshot_query_plan = _readonly.snapshot_query_plan
snapshot_result = _readonly.snapshot_result
snapshot_table = _readonly.snapshot_table
snapshot_target = _readonly.snapshot_target

_WRITE_RE = re.compile(
    r"^\s*(insert|update|delete|merge|create|drop|alter|truncate|grant|revoke|lock|comment)\b",
    re.IGNORECASE,
)
# 经 URL 连接时会破坏 userinfo / 权威段结构的字符（py-opengauss 不解析百分号编码，
# 这些字符无法用 %xx 绕过，遇到需直接报错，提示更换不含这些字符的账号口令）
_UNSAFE_RE = re.compile(r"[@:/?#]")


class DatabaseUnavailable(Exception):
    """GaussDB 连接建立失败（主机/端口不可达、认证失败等），区别于 SQL 执行期错误。

    服务/API 据此返回 503 或降级，而不是笼统的 500。
    """


def _dsn(cfg):
    user, pwd = str(cfg["user"]), str(cfg["password"])
    for label, val in (("user", user), ("password", pwd)):
        if _UNSAFE_RE.search(val):
            raise ValueError(
                "config/db.yaml 的 %s 含 @ : / ? # 字符；py-opengauss 经 URL 连接且"
                "不解析百分号编码，无法使用，请改用不含这些字符的 %s" % (label, label)
            )
    return "opengauss://%s:%s@%s:%s/%s" % (user, pwd, cfg["host"], cfg["port"], cfg["database"])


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
        raise DatabaseUnavailable("无法连接 GaussDB（%s: %s）" % (type(e).__name__, e)) from e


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
