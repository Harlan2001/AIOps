"""诊断历史的查询、预览与反馈。平台范围校验先于预览和标注。"""

import json

from ai_ops.application import InvalidInput, NotFound, call_store
from ai_ops.application.diagnosis import require_escalation
from ai_ops.platforms import source_platform
from ai_ops.store import diag_repo


def stats(start_date, end_date, top_n, line, breakdown):
    return call_store(
        diag_repo.stats,
        start_date=start_date,
        end_date=end_date,
        top_n=max(1, min(top_n, 50)),
        line=line,
        breakdown=breakdown,
    )


def list_logs(*, offset, limit, anomaly_only, **filters):
    return call_store(
        diag_repo.list_logs,
        offset=max(0, offset),
        limit=max(1, min(limit, 200)),
        exclude_business=anomaly_only,
        **filters,
    )


def scoped_log(log_id, platform):
    row = call_store(diag_repo.get_log, log_id, platform=platform)
    if row is None or (platform and source_platform(row.get("source")) != platform):
        raise NotFound("诊断记录不存在：%s" % log_id)
    return row


def _json_dict(raw):
    """读取日志中的 JSON 对象；历史脏数据/空值统一降级为空 dict。"""
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _record_from_log(row):
    """从已有日志重建诊断输入，并恢复原快照中的采集/反查参数。"""
    snapshot = _json_dict(row.get("result_json"))
    rule_res = snapshot.get("rule_res")
    params = rule_res.get("params") if isinstance(rule_res, dict) else None
    rec = {
        "text": row.get("error_text") or "",
        "ldate": row.get("business_date") or "",
        "errcode": row.get("error_code") or 0,
        "lsection": "",
        "source": row.get("source") or "",
        "key": _json_dict(row.get("key_json")),
    }
    if isinstance(params, dict):
        rec["params"] = params
    return rec


def preview(svc, log_id, platform):
    require_escalation(svc)
    row = scoped_log(log_id, platform)
    rec = _record_from_log(row)
    if not rec["text"].strip():
        raise InvalidInput("日志 %s 的报错文本为空，无法升级诊断" % log_id)
    return svc.diagnose_escalated_ephemeral(rec)


def annotate(log_id, platform, *, annot_status, correct_answer, annotator):
    if annot_status not in ("correct", "wrong"):
        raise InvalidInput("annot_status 仅支持 correct / wrong")
    if not annotator.strip():
        raise InvalidInput("annotator 不能为空（需标注人留痕）")
    scoped_log(log_id, platform)
    call_store(
        diag_repo.update_annotation, log_id, annot_status, correct_answer, annotator.strip(),
        platform=platform,
    )
    return {
        "id": log_id,
        "annot_status": annot_status,
        "annotator": annotator.strip(),
        "status": "updated",
    }
