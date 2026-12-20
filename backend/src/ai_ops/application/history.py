"""历史记录、反馈和监控查询。平台范围校验先于预览和标注。"""

import json
import re
from datetime import datetime

from ai_ops.application import InvalidInput, NotFound, Unavailable
from ai_ops.application.diagnosis import require_escalation
from ai_ops.dimple import collector as dimple_collector
from ai_ops.iquant.preopen import store as preopen_store
from ai_ops.iquant.probe import store as probe_store
from ai_ops.platforms import source_platform
from ai_ops.store import diag_repo


def snapshot(service=None, refresh=False, *, preopen=False):
    if preopen:
        data = preopen_store.run_preopen_job() if refresh else preopen_store.load_snapshot()
    else:
        data = probe_store.run_probe_job() if refresh else probe_store.load_snapshot()
    if not data:
        action = "检查" if preopen else "探测"
        return {
            "status": "no_data",
            "message": f"尚未完成首次{action}，可传 refresh=true 立即{action}",
        }
    if not service:
        return data
    found = next((item for item in data.get("services", []) if item.get("name") == service), None)
    if found is None:
        raise NotFound("服务不存在：%s" % service)
    return found


def _read_or_write(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except Exception as exc:
        raise Unavailable(
            "诊断结果存储未就绪（请先执行 scripts/init_diag_log.sql 并开启 store）：%s"
            % type(exc).__name__
        ) from exc


def monitor_summary(business_date, line):
    if not re.fullmatch(r"\d{8}", business_date):
        raise InvalidInput("业务日期格式应为 YYYYMMDD")
    try:
        datetime.strptime(business_date, "%Y%m%d")
    except ValueError as exc:
        raise InvalidInput("无效的业务日期") from exc
    result = _read_or_write(diag_repo.monitor_summary, business_date, line)
    if line == "metal":
        result["collection"] = dimple_collector.collection_status()
    return result


def stats(start_date, end_date, top_n, line, breakdown):
    return _read_or_write(
        diag_repo.stats,
        start_date=start_date,
        end_date=end_date,
        top_n=max(1, min(top_n, 50)),
        line=line,
        breakdown=breakdown,
    )


def list_logs(*, offset, limit, anomaly_only, **filters):
    return _read_or_write(
        diag_repo.list_logs,
        offset=max(0, offset),
        limit=max(1, min(limit, 200)),
        exclude_business=anomaly_only,
        **filters,
    )


def scoped_log(log_id, platform):
    row = _read_or_write(diag_repo.get_log, log_id)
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
    _read_or_write(
        diag_repo.update_annotation, log_id, annot_status, correct_answer, annotator.strip()
    )
    return {
        "id": log_id,
        "annot_status": annot_status,
        "annotator": annotator.strip(),
        "status": "updated",
    }
