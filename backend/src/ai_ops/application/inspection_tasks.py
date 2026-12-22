"""当日模拟巡检计划。调用方在巡检锁内读写，普通快照轮询不推进计划。"""
from datetime import time

from ai_ops.application import Conflict, Unavailable

_plans = {}


def _today(platform, now):
    day = now.date()
    if platform not in _plans or _plans[platform][0] != day:
        _plans[platform] = (day, {})
    return _plans[platform][1]


def schedule(platform, phase, at, keys, now):
    slots = _today(platform, now)
    clock = time.fromisoformat(at)
    due = now.replace(hour=clock.hour, minute=clock.minute,
                      second=0, microsecond=0)
    identity = phase, due.isoformat()
    if identity in slots:
        raise Conflict("同阶段同一时点已有计划")
    if len(slots) >= 24:
        raise Conflict("模拟计划每天最多 24 轮")
    slots[identity] = {"phase": phase, "due": due.isoformat(), "metrics": keys, "runs": []}


def run(platform, phase, due, now, evaluate):
    slot = _today(platform, now).get((phase, due))
    if not slot or due > now.isoformat():
        raise Conflict("计划不存在或尚未到期")
    try:
        data = evaluate(platform, now, mock_only=True)
    except Unavailable:
        # 输入解析失败单列，不将旧结果当成本次执行成功。
        items = {key: {"status": "failed"} for key in slot["metrics"]}
        stamp = None
    else:
        raw = data["phases"].get(phase, {})
        stamp = raw.get("checked_at")
        items = {key: {"status": data["checks"][key]["status"], **raw.get("metrics", {}).get(key, {})}
                 for key in slot["metrics"]}
    slot["runs"] = [{"at": now.isoformat(), "checked_at": stamp, "items": items}, *slot["runs"][:9]]


def overview(platform, now):
    totals = dict(normal=0, alert=0, unknown=0, failed=0, overdue=0)
    plans = []
    for slot in sorted(_today(platform, now).values(), key=lambda s: s["due"]):
        ready = slot["due"] <= now.isoformat()
        plans.append({**slot, "ready": ready})
        if ready:
            for key in slot["metrics"]:
                status = slot["runs"][0]["items"][key]["status"] if slot["runs"] else "overdue"
                totals[status if status in totals else "unknown"] += 1
    return {"platform": platform, "source": "mock", "day": now.date().isoformat(),
            "plans": plans, "totals": {"due": sum(totals.values()), **totals} if plans else None}
