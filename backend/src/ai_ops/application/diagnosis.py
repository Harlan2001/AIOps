"""单条和批量诊断、来源选择、规则查询。调用者负责校验传输格式。"""

import re

from ai_ops import reporting
from ai_ops.application import Conflict, InvalidInput, NotFound, Unavailable
from ai_ops.engine.db import DatabaseUnavailable
from ai_ops.engine.error_records import RecordKeyError
from ai_ops.iquant import iquant_log
from ai_ops.platforms import source_platform
from ai_ops.service import MAX_BATCH, DiagnosticService


def _require_source(svc, source):
    """统一 source 校验（B5）：未知来源一律 404，杜绝 KeyError→500。"""
    sources = svc.sources()
    if source not in sources:
        raise NotFound("未知错误来源：%s（可选：%s）" % (source, "、".join(sources)))
    return sources[source]


_IQUANT_ERROR_HEADER = re.compile(
    r"(?m)^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}[^\]\r\n]*\][^\r\n]*\[ERROR\]"
)


def text_record(data, *, detect_iquant=False, engine=None) -> dict:
    rec = {
        "text": data.get("text") or "",
        "ldate": data.get("ldate", ""),
        "errcode": data.get("errcode", 0),
        "lsection": data.get("lsection", ""),
    }
    source = data.get("text_source")
    if data.get("platform") == "dimple":
        if (
            source
            or iquant_log.is_structured_event(rec["text"])
            or iquant_log.is_bis_missing_parameter_event(rec["text"])
        ):
            raise InvalidInput("检测到 iQuant 技术日志，请先切换到 iQuant 平台")
        return dict(rec, source="manual_dimple", input_mode="text")
    if data.get("platform") == "iquant" and not source:
        # 有日志头时优先走技术日志；普通风控报错不应被当作未分类技术日志。
        if engine and not iquant_log.HEADER.search(rec["text"]):
            risk, _ = engine.match_type(
                rec["text"], str(rec["errcode"]), types=engine.business_types["iquant"]
            )
            if risk:
                return dict(rec, source="iquant_manual", input_mode="text")
        source = "iquant_log"
    if not source and (
        (detect_iquant and iquant_log.is_structured_event(rec["text"]))
        or iquant_log.is_bis_missing_parameter_event(rec["text"])
    ):
        source = "iquant_log"
    if source:
        if len(_IQUANT_ERROR_HEADER.findall(rec["text"])) > 1:
            raise InvalidInput("请每次粘贴一条 iQuant ERROR 首行及其堆栈")
        rec.update(source=source, input_mode="text")
    return rec


def require_escalation(svc):
    if not svc.escalation_allowed():
        raise Conflict(
            "当前部署未启用 LLM 升级能力（config/llm.yaml allow_escalation=false），"
            "拒绝升级；如需升级请由部署方开启允许位"
        )


def diagnose(
    svc: DiagnosticService,
    *,
    record=None,
    escalate=False,
    auto_fallback=False,
    include_report=False,
    **data,
):
    if escalate:
        require_escalation(svc)
    source = (record or {}).get("source")
    if source:
        if data.get("platform") and source_platform(source) != data.get("platform"):
            raise InvalidInput("错误来源与当前监控平台不符")
        if data.get("text_source"):
            raise InvalidInput("请在粘贴技术日志和从来源取数中选择一种方式")
        # record 模式：从 GaussDB 错误表取数
        src = _require_source(svc, source)
        key = dict(record.get("key") or {})
        if record.get("date") and src.date_col not in key:
            key[src.date_col] = record.get("date")
        try:
            rec = svc.get_record(source, key)
        except RecordKeyError as e:
            raise InvalidInput(str(e))
        except DatabaseUnavailable as e:
            raise Unavailable(str(e))
        if rec is None:
            raise NotFound("记录不存在：%s %s" % (source, key))
    else:
        rec = text_record(data, detect_iquant=True, engine=svc.eng)
        if rec.get("source") == "iquant_log":
            rec["defer_business_snapshot"] = True

    if not (rec.get("text") or "").strip():
        raise InvalidInput("text 为空：请提供报错文本或有效的取数主键")

    if escalate:
        out = svc.diagnose_escalated(rec)  # LLM 不可用时内部已优雅降级，200 返回
    elif auto_fallback:
        out = svc.diagnose_auto(rec)
    else:
        out = svc.diagnose_rule_only(rec)

    if include_report:
        # 纯规则/升级路径的 rule_res 都可渲染为文本报告
        out["report"] = reporting.render_rule(out["rule_res"])
    return out


def batch_diagnose(svc: DiagnosticService, *, items=None, source=None, date=""):
    if items:
        recs, flags = [], []
        # 截断前检查所有升级请求，禁止部分执行后才发现无权升级。
        for item in items:
            escalate = item.get("escalate", False)
            if escalate and not svc.escalation_allowed():
                raise Conflict(
                    "当前部署未启用 LLM 升级能力，条目 %s 的 escalate=true 被拒绝"
                    % (item.get("text") or "")[:40]
                )
            rec = text_record(item, engine=svc.eng)
            if rec["text"].strip():
                recs.append(rec)
                flags.append(escalate)
        flags = flags[:MAX_BATCH]
    elif source and date:
        _require_source(svc, source)
        try:
            recs = svc.list_records(source, date, limit=MAX_BATCH + 1)
        except DatabaseUnavailable as exc:
            raise Unavailable(str(exc)) from exc
        flags = None
    else:
        raise InvalidInput("需提供 items（文本列表）或 source+date（取数回放）")
    pairs = svc.diagnose_many_isolated(recs[:MAX_BATCH], escalate_flags=flags)
    return pairs, len(recs) > MAX_BATCH


def records(svc, source, date, limit=None):
    _require_source(svc, source)
    eff_limit = MAX_BATCH if limit is None else max(1, min(limit, MAX_BATCH))
    try:
        recs = svc.list_records(source, date, limit=eff_limit)
    except DatabaseUnavailable as e:
        raise Unavailable(str(e))
    return recs, eff_limit


def rules(svc, platform=None):
    types = svc.eng.types if not platform else svc.eng.business_types[platform]
    if platform == "iquant":
        types = [*types, *svc.eng.iquant_log_types]
    items = [
        {
            "id": t.get("id"),
            "title": t.get("title"),
            "runbook": t.get("runbook"),
            "guidance": svc.eng.runbook_guidance(t["runbook"]) if t.get("runbook") else [],
            "keywords": t.get("keywords", []),
            "err_codes": t.get("err_codes", []),
        }
        for t in types
    ]
    return {
        "total": len(items),
        "noise_keywords": svc.eng.noise_kw,
        "rules": items,
        "coverage": (
            "包含事中风控与技术日志规则，规则数不代表故障覆盖率。"
            if platform == "iquant"
            else "覆盖率由 scripts/coverage_scan.py 离线扫描（口径：7 张历史表全量条数为分母、TOP200 骨架命中为分子）"
        ),
    }
