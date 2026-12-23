"""模拟回放按样本分组，已读与暂缓不会授权任何分析。"""

import hashlib
import json
from datetime import datetime, timedelta

from ai_ops.application import Conflict

from . import state
from .evidence import possible_impact


def review(
    platform: str, replay_data, group_id: str, revision: int, operation: str, now: datetime
) -> dict:
    """只修改当前模拟样本组的跟进状态。已读和暂缓均不授权分析。"""
    task = next(
        (item for item in replay_data.get("tasks", []) if item.get("group_id") == group_id), None
    )
    if not task or task["revision"] != revision:
        raise Conflict("样本或跟进记录已变化，请刷新")
    next_state = {"read": "read", "defer": "deferred", "resume": "pending"}[operation]
    allowed = {"pending": ("read", "defer"), "read": ("defer",), "deferred": ("resume",)}
    if operation not in allowed[task["state"]]:
        raise Conflict("跟进状态已变化")
    result = {"state": next_state, "revision": revision + 1, "updated_at": now.isoformat()}
    state.current.reviews[platform][group_id] = result
    return result


def replay(rows, now: datetime, platform: str) -> dict:
    """只回放当前模拟批次。来源编号去重，服务、模式、业务范围划分待核查任务。"""
    if not isinstance(rows, list) or len(rows) > 5000:
        raise ValueError
    seen, groups = {}, {}
    for row in rows:
        identity, group, stamp = _parse_sample(row, now)
        _, source_id = identity
        pattern = group[1]
        if identity in seen:
            if seen[identity] != (group, stamp):
                raise ValueError
            continue
        seen[identity] = (group, stamp)
        task = groups.setdefault(group, {"count": 0, "minutes": {}, "first": stamp, "last": stamp})
        if pattern == "unknown":
            task.setdefault("samples", []).append((source_id, stamp.isoformat()))
        minute = stamp.strftime("%H:%M")
        task["minutes"][minute] = task["minutes"].get(minute, 0) + 1
        task["count"] += 1
        task["first"] = min(task["first"], stamp)
        task["last"] = max(task["last"], stamp)
    # 不传回原始标识，任务仅供查看，不提交到真实执行队列。
    tasks = []
    retained = {}
    for group, g in groups.items():
        task = {
            "state": "pending",
            "count": g["count"],
            "minutes": dict(sorted(g["minutes"].items())),
            "first_at": g["first"].isoformat(),
            "last_at": g["last"].isoformat(),
        }
        if "samples" in g:
            # 绑定整组去重后的样本，换序不变，新增或替换样本均不能沿用暂缓决定。
            payload = json.dumps([platform, group, sorted(g["samples"])])
            key = hashlib.sha256(payload.encode()).hexdigest()
            task.update(group_id=key, revision=0, reason="模拟样本标记为未知，尚无已核实结论")
            if saved := state.current.reviews.get(platform, {}).get(key):
                retained[key] = saved
                task.update(saved)
        task["impacts"] = possible_impact(group[0])
        tasks.append(task)
    # 只保留本平台最新有效批次中的记录，最多 5000 组。
    state.current.reviews[platform] = retained
    return {"unique": len(seen), "replays": len(rows) - len(seen), "tasks": tasks}


def _parse_sample(row, now: datetime) -> tuple:
    """同服务的来源编号用于去重，业务范围参与分组。"""
    if not isinstance(row, dict):
        raise ValueError
    fields = [row[k] for k in ("source_id", "service", "pattern", "scope")]
    if not all(isinstance(v, str) and v.strip() and len(v) <= 100 for v in fields):
        raise ValueError
    source_id, service, pattern, scope = fields
    stamp = datetime.fromisoformat(row["occurred_at"])
    if stamp.tzinfo is None:
        raise ValueError
    stamp = stamp.astimezone(now.tzinfo)
    if stamp.date() != now.date() or stamp > now + timedelta(minutes=1):
        raise ValueError
    identity, group = (service, source_id), (service, pattern, scope)
    return identity, group, stamp
