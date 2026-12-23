"""现场统计按自然日对齐。没有成功读取的日期保持空白。"""

from datetime import timedelta

from ai_ops.application import business, patrol
from ai_ops.iquant.preopen.store import load_snapshot
from ai_ops.store import dashboard, observations


def summary(platform, env, days):
    stamp = patrol.clock()
    day = stamp.date()
    start = day - timedelta(days=days - 1)
    result = dashboard.totals(env, stamp, start)
    points = {p["day"]: p for p in result["trend"]}
    result["trend"] = [
        points.get(start + timedelta(days=i), dict(day=start + timedelta(days=i), total=None))
        for i in range(days)
    ]
    live = observations.overview(env, day)
    result.update(
        latest=live["sample"],
        top=live["groups"][:5],
        services=live["services"][:5],
        business=business.summary(platform),
    )
    if platform == "iquant":
        try:
            snap = load_snapshot() or {}
            if snap.get("status") == "ok" and snap["checked_at"][:10] == day.isoformat():
                result["health"] = dict(at=snap["checked_at"], counts=snap["summary"]["health"])
        except (OSError, ValueError, KeyError):
            pass
    return result
