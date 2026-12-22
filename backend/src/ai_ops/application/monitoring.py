"""健康状态、平台快照和监控汇总。读快照默认不触发现场探测。"""

import re
from datetime import datetime

from ai_ops.application import InvalidInput, NotFound, call_store
from ai_ops.dimple import collector as dimple_collector
from ai_ops.iquant.preopen import store as preopen_store
from ai_ops.iquant.probe import store as probe_store
from ai_ops.store import diag_repo


def health(svc, platform=None):
    """汇总服务自检结果，内部探测时间不属于 HTTP 响应字段。"""
    gauss = svc.check_gauss(platform=platform) if platform else svc.check_gauss()
    return {
        "status": "ok" if gauss["ok"] else "degraded",
        "service": "ai-ops-api",
        "gauss": {"ok": gauss["ok"], "msg": gauss["msg"]},
        "rules_count": len(svc.eng.types),
        "noise_keywords": len(svc.eng.noise_kw),
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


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


def monitor_summary(business_date, line):
    if not re.fullmatch(r"\d{8}", business_date):
        raise InvalidInput("业务日期格式应为 YYYYMMDD")
    try:
        datetime.strptime(business_date, "%Y%m%d")
    except ValueError as exc:
        raise InvalidInput("无效的业务日期") from exc
    result = call_store(diag_repo.monitor_summary, business_date, line)
    if line == "metal":
        result["collection"] = dimple_collector.collection_status()
    return result
