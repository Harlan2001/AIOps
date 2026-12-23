# -*- coding: utf-8 -*-
"""Dimple 实时监控采集器（接口级拉模式，准实时闭环）。

职责：
  - 依照 endpoints.ENDPOINTS 的注册信息读取各页面，保留旧导入入口；
  - 字段映射 normalize_record：把接口记录转成诊断内核标准输入 dict；
  - 增量 + 幂等：游标状态文件记录最近处理指纹，已处理的直接跳过；落库层
    （trigger_type=scheduled 的 upsert）再兜底去重，保证不重不漏；
  - 采集主流程：分页拉取 → 映射 → 复用 DiagnosticService 诊断 → best-effort 落库。

诊断内核零改动；Dimple 接口异常按端点隔离，不影响其他端点与主服务。
"""
import json
import logging
import os
import re
import uuid
from datetime import datetime

from .. import paths
from ..config import load_config
from ..engine import db as eng_db
from ..platforms import DIMPLE_BUSINESS_SOURCES as BUSINESS_ENDPOINTS
from ..platforms import QUOTA_OVER_TOKENS as _TRUE_TOKENS
from ..service import DiagnosticService
from ..store import diag_repo
from .client import DimpleClient, DimpleError
from .endpoints import ENDPOINTS
from .endpoints import Endpoint as Endpoint

_logger = logging.getLogger("ai_ops.dimple")

# ---------------------------------------------------------------------------
# 异常过滤：实时监控只保留"确实是异常/告警"的记录，正常业务数据不诊断、不落库。
#
# 分两类：
#   1) BUSINESS_ENDPOINTS —— 纯业务数据查询页（行情/持仓/资金/库存/委托/成交/
#      申报/流水等），整页都是正常数据，直接跳过；
#   2) ANOMALY_PREDICATES —— 监控页里需要按字段判断是否异常的端点，
#      判定函数返回 True 才是异常（如额度限额只有 ifOver 表示超限才告警）。
# 其余端点（合规预警、自成交、违规委托、错单、敞口等）默认即告警，记录保留。
# ---------------------------------------------------------------------------


def _quota_is_over(raw):
    """额度与限额：仅当 ifOver 表示超限时才是异常，兼容 JSON 布尔和数值。"""
    value = raw.get("ifOver")
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    return str(value or "").strip().lower() in _TRUE_TOKENS


ANOMALY_PREDICATES = {
    "dimple_quota_and_limit": _quota_is_over,
}


def is_anomaly(ep_id, raw):
    """判断一条实时记录是否为真实异常。业务数据页返回 False；
    有记录级判定规则的按规则判定；其余告警类端点默认 True。"""
    if ep_id in BUSINESS_ENDPOINTS:
        return False
    pred = ANOMALY_PREDICATES.get(ep_id)
    if pred is not None:
        return bool(pred(raw))
    return True

_DEFAULTS = {
    "enabled": False,
    "base_url": "",
    "username": "",
    "password": "",
    "client_id": "testjwtclientid",
    "client_secret": "",
    "timeout": 10,
    "interval_minutes": 5,
    "page_size": 50,
    "max_pages": 5,          # 每次采集每个端点的硬上限页数，防止无限拉取
    "endpoints": [],         # 留空 = 全部已注册端点
    "recent_keep": 1000,      # 游标内存留的最近指纹条数
}


def load_dimple_config():
    """读取 dimple 配置并补默认值。"""
    out = dict(_DEFAULTS)
    out.update(load_config("dimple"))
    return out


def is_enabled():
    """实时监控总开关，缺省关闭。"""
    return bool(load_dimple_config().get("enabled", False))


def _render_text(ep, raw):
    """生成诊断文本：有 text_template 用 {字段名} 渲染；否则取单一文本列；
    两者都没有（无数据时无法预知字段的端点）时，自动拼接全部非空字段。"""
    if ep.text_template:
        def _sub(m):
            v = raw.get(m.group(1))
            return "" if v is None else str(v)
        return re.sub(r"\{([A-Za-z0-9_]+)\}", _sub,
                      ep.text_template).strip()
    if ep.text_col:
        return (raw.get(ep.text_col) or "").strip()
    # 通用兜底：把整条记录的非空字段拼成可读文本。
    parts = ["%s：%s" % (k, v) for k, v in raw.items()
             if v not in (None, "")]
    return ("%s：" % ep.label + "，".join(parts)).strip()


def _normalize_business_date(value):
    """归一化为 8 位业务日期 YYYYMMDD（日志表 business_date 为 varchar(8)）。

    兼容 "20261118"、"2026-11-18 10:20:31"、"2026/11/18"；实时接口的时间列
    可能只有 "HH:MM:SS"（数据均为当天），这类归到采集当天；空值同样归当天。
    """
    today = datetime.now().strftime("%Y%m%d")
    s = str(value or "").strip()
    if not s:
        return today
    m = re.match(r"(\d{4})[-/]?(\d{1,2})[-/]?(\d{1,2})", s)
    if m:
        y, mo, d = m.groups()
        return "%s%02d%02d" % (y, int(mo), int(d))
    digits = re.sub(r"\D", "", s)
    if len(digits) == 8:
        return digits
    # 只有时间（HH:MM:SS）等无法取到日期的情况，实时数据归到采集当天。
    return today


def _lookup_member(exch_code, trader_no):
    """用交易所+交易员反查 (member_id, client_id)；失败/无记录返回 (None, None)。

    实时接口本身不含会员/客户，经 vw_member_trader_operator 关系视图补齐，
    供 runbook 的单表取证 SQL 使用。反查失败不阻断主诊断。
    """
    if not exch_code or not trader_no:
        return None, None
    sql = ("SELECT member_id, client_id FROM dimple.vw_member_trader_operator "
           "WHERE trader_no = :t AND exch_code = :e LIMIT 1")
    try:
        cols, rows = eng_db.query(sql, {"t": trader_no, "e": exch_code})
    except Exception as e:  # noqa: BLE001 - 反查仅为增强，不阻断
        _logger.warning("会员反查失败（不阻断诊断）：%s", e)
        return None, None
    if not rows:
        return None, None
    d = dict(zip(cols, rows[0]))
    return d.get("member_id"), d.get("client_id")


# Dimple 接口原始英文字段（驼峰） -> 诊断 runbook 标准绑定参数名。
# 错单等通用端点的原始字段是英文名，而 runbook 里多为简写参数（如 :contract），
# 在适配层统一归一，避免主证据因缺参而无法查库、置信度被误降。
FIELD_ALIASES = {
    "contractId": ("contract",),
    "memberId": ("member",),
    "clientId": ("client",),
    "traderNo": ("trader",),
    "varietyId": ("variety",),
    "exchCode": ("exch",),
    "marketType": ("market",),
    "purposeCode": ("purpose",),
    "price": ("order_price",),
}


def _apply_field_aliases(params, raw):
    """把原始英文字段的值补写到 runbook 期望的标准参数名。

    仅在目标键缺失或为空时补写，不覆盖已有的会员反查结果；原始字段保留在
    params 中（如 :contractId 仍可被对应 runbook 使用）。"""
    for src, targets in FIELD_ALIASES.items():
        val = raw.get(src)
        if val in (None, ""):
            continue
        for tgt in targets:
            if params.get(tgt) in (None, ""):
                params[tgt] = val
    return params


def normalize_record(ep, raw):
    """把一条接口原始记录映射为诊断标准输入，返回 (record, fingerprint)。

    指纹与落库 build_fingerprint（scheduled）口径完全一致，便于跨轮次去重。
    """
    text = _render_text(ep, raw)
    ldate = _normalize_business_date(raw.get(ep.date_col))
    key = {c: raw.get(c) for c in ep.key_cols}
    key_json = json.dumps(key, ensure_ascii=False, sort_keys=True)
    # biz_cols 留空（字段未知的端点）时，自动带上全部原始字段。
    if ep.biz_cols:
        params = {c: raw.get(c) for c in ep.biz_cols}
    else:
        params = dict(raw)
    # 需要会员反查的端点：补齐 member/client 供 runbook 取证。
    if ep.member_trader_col:
        member, client = _lookup_member(
            raw.get("exchCode"), raw.get(ep.member_trader_col))
        if member:
            params["member"] = member
        if client:
            params["client"] = client
    # 英文字段归一到 runbook 标准参数（contractId -> contract 等），不覆盖已有值。
    _apply_field_aliases(params, raw)
    record = {
        "text": text,
        "ldate": ldate,
        "errcode": 0,
        "lsection": "",
        "source": ep.id,
        "source_label": ep.label,
        "key": key,
        "params": params,
    }
    fingerprint = diag_repo.build_fingerprint(
        "scheduled", ep.id, ldate, text, key_json)
    return record, fingerprint


class CursorStore:
    """游标状态持久化（var/state/dimple_cursor.json），原子写、重启不丢。"""

    def __init__(self, path=None):
        self.path = path or paths.state_file("dimple_cursor")
        self.data = self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = str(self.path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def _ep_state(self, ep_id):
        return self.data.setdefault("endpoints", {}).setdefault(ep_id, {})

    def seen(self, ep_id, fingerprint):
        recent = self._ep_state(ep_id).get("recent") or []
        return fingerprint in recent

    def mark(self, ep_id, fingerprint, last_key):
        state = self._ep_state(ep_id)
        recent = state.setdefault("recent", [])
        recent.append(fingerprint)
        keep = int(load_dimple_config().get("recent_keep", 1000))
        if len(recent) > keep:
            del recent[:len(recent) - keep]
        state["last_key"] = last_key
        state["last_run"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _missing_login_fields(cfg):
    """只返回字段名。缺少必要凭据时，不能让每个采集端点反复尝试登录。"""
    return [key for key in ("base_url", "username", "password")
            if not str(cfg.get(key) or "").strip()]


def build_client(cfg):
    return DimpleClient(
        base_url=cfg["base_url"],
        username=cfg["username"],
        password=cfg["password"],
        client_id=cfg.get("client_id") or "testjwtclientid",
        client_secret=cfg.get("client_secret") or "",
        timeout=cfg.get("timeout", 10))


def collection_status():
    """供监控页区分零条异常与采集失败。只公开计数和时间，不返回游标或上游响应。"""
    try:
        cfg = load_dimple_config()
        if not cfg.get("enabled"):
            return {"state": "disabled"}
        if _missing_login_fields(cfg):
            return {"state": "unavailable"}
        last = CursorStore().data.get("last_collection")
        if not last:
            return {"state": "pending"}
        stamp = datetime.fromisoformat(last["time"])
        stale = (datetime.now() - stamp).total_seconds() > 120 * int(cfg.get("interval_minutes") or 5)
        return {"state": "stale" if stale else "finished", "time": last["time"],
                "total": int(last["total"]), "failed": int(last["failed"])}
    except (OSError, ValueError, KeyError, TypeError):
        return {"state": "unavailable"}


def _is_summary_row(raw):
    """识别接口返回的"合计/小计"汇总行（非真实告警，不应落库）。

    汇总行特征：某个字段值含"合计/小计"（界面文案可能带空格，如"合 计"），
    且主键业务字段多为空。这里去空格后通用判断，不依赖具体字段名。
    """
    return any(
        isinstance(v, str) and (
            "合计" in re.sub(r"\s", "", v) or "小计" in re.sub(r"\s", "", v))
        for v in raw.values())


def _fetch_endpoint(client, ep, cfg, cursor):
    """分页拉取单个端点，返回待诊断的 [(record, fingerprint, last_key), ...]。"""
    page_size = int(cfg.get("page_size", 50))
    max_pages = int(cfg.get("max_pages", 5))
    pending, last_key, fetch_errors = [], None, 0
    page_no = 1

    while page_no <= max_pages:
        try:
            data = client.query_page(
                ep.path, page_no=page_no, page_size=page_size,
                filters=ep.extra_body)
        except DimpleError:
            # 上游错误可能含令牌或原始业务回包，日志只保留定位所需的端点和页码。
            _logger.warning("端点 %s 第 %d 页拉取失败（已中止该端点）", ep.id, page_no)
            fetch_errors += 1
            break

        rows = data.get("records") or []
        if not rows:
            break
        for raw in rows:
            # 跳过合计/小计汇总行，只处理真实告警。
            if _is_summary_row(raw):
                continue
            # 异常过滤：正常业务数据（行情/持仓/资金/库存等）不诊断、不落库。
            if not is_anomaly(ep.id, raw):
                continue
            last_key = {c: raw.get(c) for c in ep.key_cols}
            record, fingerprint = normalize_record(ep, raw)
            # 文本为空无法诊断；游标已记录的直接跳过，避免重复诊断。
            if not record["text"] or cursor.seen(ep.id, fingerprint):
                continue
            pending.append((record, fingerprint, last_key))

        total_pages = int(data.get("pages", 0) or 0)
        if total_pages and page_no >= total_pages:
            break
        if len(rows) < page_size:
            break
        page_no += 1

    return pending, last_key, fetch_errors


def run_realtime_collection(svc=None):
    """执行一次实时采集，返回摘要；未启用时返回 disabled。

    复用 DiagnosticService 诊断，trigger_type=scheduled，落库自动 upsert 去重。
    """
    cfg = load_dimple_config()
    if not cfg.get("enabled", False):
        return {"status": "disabled"}
    if missing := _missing_login_fields(cfg):
        _logger.warning("Dimple 采集未执行，缺少配置字段：%s", "、".join(missing))
        return {"status": "unavailable", "missing": missing}

    ep_ids = cfg.get("endpoints") or list(ENDPOINTS)
    client = build_client(cfg)
    cursor = CursorStore()
    batch_id = uuid.uuid4().hex
    service = svc or DiagnosticService()

    summary = {"status": "ok", "batch_id": batch_id,
               "fetched": 0, "new": 0, "errors": 0, "endpoints": {}}

    for ep_id in ep_ids:
        ep = ENDPOINTS.get(ep_id)
        if ep is None:
            summary["endpoints"][ep_id] = {"error": "未知端点"}
            continue

        pending, last_key, fetch_errors = _fetch_endpoint(
            client, ep, cfg, cursor)

        recs = [item[0] for item in pending]
        diag_errors = 0
        if recs:
            pairs = service.diagnose_many_isolated(
                recs, _ctx={"trigger_type": "scheduled",
                            "batch_id": batch_id})
            for (record, result), (_rec, fp, lk) in zip(pairs, pending):
                diagnose_error = isinstance(result, dict) and result.get("_diagnose_error")
                persist_error = isinstance(result, dict) and result.get("_persist_error")
                if diagnose_error or persist_error:
                    # 与 iQuant 一致：临时诊断/落库故障不推进游标，恢复后重试。
                    diag_errors += 1
                    continue
                cursor.mark(ep_id, fp, lk)

        summary["endpoints"][ep_id] = {
            "fetched": len(recs), "new": len(recs),
            "fetch_errors": fetch_errors, "errors": diag_errors,
            "last_key": last_key}
        summary["fetched"] += len(recs)
        summary["new"] += len(recs)
        summary["errors"] += diag_errors

    cursor.data["last_collection"] = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "total": len(summary["endpoints"]),
        "failed": sum(1 for row in summary["endpoints"].values()
                      if row.get("error") or row.get("fetch_errors") or row.get("errors")),
    }
    cursor.save()
    _logger.info("实时采集完成 batch=%s 新增=%d 诊断异常=%d",
                 batch_id, summary["new"], summary["errors"])
    return summary
