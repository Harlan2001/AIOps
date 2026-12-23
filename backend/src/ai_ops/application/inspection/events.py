"""巡检事件按采集时点累计，不把轮询次数或成交笔数当成告警次数。"""

from collections import deque
from datetime import datetime, timedelta

from ai_ops.application import Conflict


def observe(prior, new, stamp, point) -> dict:
    if new:
        return {
            "first": stamp,
            "last": stamp,
            "samples": 1,
            "priority": "normal",
            "acknowledged": False,
            "muted_until": None,
            "peak": point["value"],
        }
    stats = prior["stats"]
    if stamp > stats["last"]:
        stats.update(last=stamp, samples=stats["samples"] + 1)
    stats["peak"] = max(stats["peak"], point["value"])
    return stats


def describe(event, now: datetime) -> dict:
    stats = event["stats"]
    until = stats["muted_until"]
    muted = bool(until and until > now)
    return {
        "event_id": event["id"],
        "handling": stats.get("handling"),
        "last_limit": event["evidence"][2],
        "stage": event["stage"],
        "advice": event.get("log", {}).get("next_step"),
        "first_at": stats["first"].isoformat(),
        "last_at": stats["last"].isoformat(),
        "duration_seconds": int((stats["last"] - stats["first"]).total_seconds()),
        "samples": stats["samples"],
        "peak": stats["peak"],
        "priority": stats["priority"],
        "acknowledged": stats["acknowledged"],
        "muted_until": until.isoformat() if muted else None,
    }


def record_handling(
    target, revision: int, operation: str, operator, detail, normal, now: datetime
) -> dict:
    """只追加人工记录。失败后须重新处置，旧页面不能覆盖其他人刚提交的结果。"""
    prior = target.get("handling") or {"state": "new", "revision": 0, "entries": []}
    if revision != prior["revision"] or prior["state"] == "resolved":
        raise Conflict("处置记录已变化，请刷新")
    if operation == "handle":
        if prior["state"] == "pending":
            raise Conflict("请先复核上次处置")
        state = "pending"
    else:
        if prior["state"] != "pending":
            raise Conflict("请先登记实际处置")
        if operation == "pass" and not normal:
            raise Conflict("当前指标未确认正常，不能通过复核")
        state = "resolved" if operation == "pass" else "investigating"
    entry = {"operation": operation, "operator": operator, "detail": detail, "at": now.isoformat()}
    result = {"state": state, "revision": revision + 1, "entries": [*prior["entries"][-9:], entry]}
    target["handling"] = result
    return result


def manage(event, action, now: datetime) -> dict:
    """仅操作模拟事件的提醒状态，确认告警不能授权取证或解除告警。"""
    stats = event["stats"]
    if action == "ack":
        stats["acknowledged"] = True
    elif action == "mute":
        stats["muted_until"] = now + timedelta(minutes=15)
    elif action == "resume":
        stats["muted_until"] = None
    elif action == "escalate":
        stats.update(priority="high", muted_until=None)
    else:
        raise Conflict("操作无效")
    return describe(event, now)


def history(prior, stamp) -> deque:
    # 每个指标只保留当日最近 50 次恢复记录。跨日不把昨天的缺测算成恢复。
    if not prior or prior["stamp"].date() != stamp.date():
        return deque(maxlen=50)
    return prior["history"]


def _risks(incidents, recovered) -> list[dict]:
    """按事件列明已经观察到的风险，多条依据不重复计数，不做趋势预测。"""
    prior = {row["metric"] for row in recovered}
    risks = []
    for row in incidents:
        reasons = []
        handling = (row.get("handling") or {}).get("state")
        if handling == "investigating":
            reasons.append("处置复核失败")
        if row["state"] != "recovered":
            if row["priority"] == "high" and not row["acknowledged"]:
                reasons.append("高优先级未确认")
            if row["state"] == "unknown":
                reasons.append("异常后缺少有效采样或上限")
            if row["metric"] in prior:
                reasons.append("当日复发")
        elif handling == "pending":
            reasons.append("指标恢复后仍待复核")
        if reasons:
            risks.append(
                {
                    "metric": row["metric"],
                    "event_id": row["event_id"],
                    "first_at": row["first_at"],
                    "reasons": reasons,
                }
            )
    return risks


def summarize(data, states, now: datetime) -> dict:
    """按当前来源及上海自然日统计。缺测时仍保留未恢复事件，单列待核实项。"""
    incidents = []
    for metric, check in data["checks"].items():
        state = states.get((data["platform"], data["source"], metric))
        if not state or state["stamp"].date() != now.date():
            continue
        base = {"metric": metric, "phase": check["phase"]}
        for row in state["history"]:
            incidents.append({**base, **row, "state": "recovered"})
        if state.get("id"):
            status = "active" if check["status"] == "alert" else "unknown"
            incidents.append({**base, **describe(state, now), "state": status})
    incidents.sort(key=lambda row: row["first_at"], reverse=True)
    recovered = [row for row in incidents if row["state"] == "recovered"]
    pending = [row for row in incidents if row["state"] != "recovered"]
    usable = sum(check["status"] in ("normal", "alert") for check in data["checks"].values())
    hours = {}
    for row in incidents:
        hour = row["first_at"][11:13] + ":00"
        hours[hour] = hours.get(hour, 0) + 1
    return {
        "day": now.date().isoformat(),
        "usable": usable,
        "total": len(incidents),
        "open": len(pending),
        "unknown": sum(row["state"] == "unknown" for row in pending),
        "high": sum(row["priority"] == "high" for row in pending),
        "recovered": len(recovered),
        "samples": sum(row["samples"] for row in incidents),
        "recurrent": len(incidents) - len({row["metric"] for row in incidents}),
        "mean_recovery_seconds": round(sum(row["seconds"] for row in recovered) / len(recovered))
        if recovered
        else None,
        "risks": _risks(incidents, recovered),
        "hours": dict(sorted(hours.items())),
        "incidents": incidents,
    }
