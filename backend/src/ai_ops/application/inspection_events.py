"""巡检事件按采集时点累计，不把轮询次数或成交笔数当成告警次数。"""
import hashlib
import json
from collections import deque
from datetime import datetime, timedelta

from ai_ops.application import Conflict
from ai_ops.application.inspection_evidence import possible_impact


def observe(prior, new, stamp, point):
    if new:
        return {"first": stamp, "last": stamp, "samples": 1, "priority": "normal",
                "acknowledged": False, "muted_until": None, "peak": point["value"]}
    stats = prior["stats"]
    if stamp > stats["last"]:
        stats.update(last=stamp, samples=stats["samples"] + 1)
    stats["peak"] = max(stats["peak"], point["value"])
    return stats


def describe(event, now):
    stats = event["stats"]
    until = stats["muted_until"]
    muted = bool(until and until > now)
    return {"event_id": event["id"], "handling": stats.get("handling"),
            "last_limit": event["evidence"][2], "stage": event["stage"],
            "advice": event.get("log", {}).get("next_step"),
            "first_at": stats["first"].isoformat(), "last_at": stats["last"].isoformat(),
            "duration_seconds": int((stats["last"] - stats["first"]).total_seconds()),
            "samples": stats["samples"], "peak": stats["peak"], "priority": stats["priority"],
            "acknowledged": stats["acknowledged"], "muted_until": until.isoformat() if muted else None}


def record_handling(target, revision, operation, operator, detail, normal, now):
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


def manage(event, action, now):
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


def history(prior, stamp):
    # 每个指标只保留当日最近 50 次恢复记录。跨日不把昨天的缺测算成恢复。
    if not prior or prior["stamp"].date() != stamp.date():
        return deque(maxlen=50)
    return prior["history"]


def _risks(incidents, recovered):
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
            risks.append({"metric": row["metric"], "event_id": row["event_id"],
                          "first_at": row["first_at"], "reasons": reasons})
    return risks


def summarize(data, states, now):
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
        "day": now.date().isoformat(), "usable": usable, "total": len(incidents),
        "open": len(pending), "unknown": sum(row["state"] == "unknown" for row in pending),
        "high": sum(row["priority"] == "high" for row in pending),
        "recovered": len(recovered), "samples": sum(row["samples"] for row in incidents),
        "recurrent": len(incidents) - len({row["metric"] for row in incidents}),
        "mean_recovery_seconds": round(sum(row["seconds"] for row in recovered) / len(recovered))
        if recovered else None,
        "risks": _risks(incidents, recovered),
        "hours": dict(sorted(hours.items())), "incidents": incidents,
    }


_NAMES = {
    "initialization": "未完成初始化", "board_missing": "看板缺项", "channel_missing": "通道未就绪",
    "volume": "累计交易量", "frequency": "交易频次", "novel": "首次出现的交易特征",
    "failures": "交易失败", "daily_volume": "全天交易量", "clearing": "清算耗时", "unmatched": "对账差异",
}
_QUALITY = {"missing": "缺测", "unconfigured": "上限未定", "stale": "历史或倒序", "invalid": "时间无效"}


def self_check(data, guides):
    """本地结构自检，不探测数据库、采集器、模型或现场工具。"""
    issues = []
    for key, check in data["checks"].items():
        status = check["status"]
        if status in _QUALITY:
            issues.append(f"{_NAMES[key]} · {_QUALITY[status]}")
        if check.get("baseline", {}).get("direction") in {"invalid", "insufficient"}:
            issues.append(f"{_NAMES[key]} · {check['baseline']['text']}")
    if data.get("log_replay", {}).get("invalid"):
        issues.append("模拟日志批次格式、来源编号或发生时间异常")
    expected = {"volume", "board_missing", "clearing"}
    rules_ok = expected <= guides.keys() and expected <= data["checks"].keys()
    if not rules_ok:
        issues.append("专项规则或对应指标不完整")
    return {"state": "missing" if data["source"] == "missing" else "partial" if issues else "ready",
            "rules_ok": rules_ok, "issues": issues,
            "scope": "仅检查快照、时间、上限、同期样本与专项规则，不代表现场服务健康。"}


def daily_report(data, stages):
    """只使用当前汇总白名单字段，报告不含令牌、请求编号和原始日志。"""
    summary = data["summary"]
    source = "模拟快照" if data["source"] == "mock" else "业务快照"
    lines = [
        f"{summary['day']} 业务巡检日报 · {data['platform']} · {source}",
        "仅本进程当日观察记录，每指标最多保留最近 50 次恢复。无法据此判断现场根因。",
        f"可判断 {summary['usable']} / {len(data['checks'])} 项。事件 {summary['total']} 起，"
        f"未恢复 {summary['open']} 起（含待核实 {summary['unknown']} 起），"
        f"已恢复 {summary['recovered']} 起，复发 {summary['recurrent']} 起。",
        "", "指标与缺口",
    ]
    for key, check in data["checks"].items():
        status = check["status"]
        detail = _QUALITY.get(status)
        if detail is None:
            phase = data["phases"][check["phase"]]
            point = phase["metrics"][key]
            label = "超限" if status == "alert" else "未超限"
            detail = f"{label} · 实际 {point['value']}，上限 {point['limit']} · {phase['checked_at']}"
        band = check.get("baseline")
        lines.append(f"{_NAMES[key]} · {detail}" + (" · " + band["text"] if band else ""))
    lines.extend(["", "离线自检", data["self_check"]["scope"]])
    lines.extend(data["self_check"]["issues"] or ["当前输入完整。"])
    lines.extend(["", f"风险跟进 · {len(summary['risks'])} 起（同一事件只计一次）"])
    for risk in summary["risks"]:
        lines.append(f"{_NAMES[risk['metric']]} · 首次 {risk['first_at']} · " + "、".join(risk["reasons"]))
    lines.extend(["", "事件复盘"])
    if not summary["total"]:
        lines.append("本进程尚未观察到告警，缺测项仍需核实。")
    for row in summary["incidents"]:
        state = {"active": "异常", "unknown": "待核实", "recovered": "已恢复"}[row["state"]]
        lines.append(f"{_NAMES[row['metric']]} · {state} · 首次 {row['first_at']} · 最近 {row['last_at']} · "
                     f"异常采样 {row['samples']} 次，峰值 {row['peak']}，末次上限 {row['last_limit']}。")
        if row.get("recovered_at"):
            lines.append(f"恢复于 {row['recovered_at']}，首次异常到恢复 {row['seconds']} 秒。")
        lines.append(("已确认告警。" if row["acknowledged"] else "告警未确认。") +
                     stages.get(row.get("stage"), "无专项取证记录。"))
        if row.get("advice"):
            lines.append("当时的核对建议 · " + row["advice"])
    return "\n".join(lines)


_reviews = {}


def review(platform, replay_data, group_id, revision, operation, now):
    """只修改当前模拟样本组的跟进状态。已读和暂缓均不授权分析。"""
    task = next((item for item in replay_data.get("tasks", []) if item.get("group_id") == group_id), None)
    if not task or task["revision"] != revision:
        raise Conflict("样本或跟进记录已变化，请刷新")
    state = {"read": "read", "defer": "deferred", "resume": "pending"}[operation]
    allowed = {"pending": ("read", "defer"), "read": ("defer",), "deferred": ("resume",)}
    if operation not in allowed[task["state"]]:
        raise Conflict("跟进状态已变化")
    result = {"state": state, "revision": revision + 1, "updated_at": now.isoformat()}
    _reviews[platform][group_id] = result
    return result


def replay(rows, now, platform):
    """只回放当前模拟批次。来源编号去重，服务、模式、业务范围划分待核查任务。"""
    if not isinstance(rows, list) or len(rows) > 5000:
        raise ValueError
    seen, groups = {}, {}
    for row in rows:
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
        task = {"state": "pending", "count": g["count"], "minutes": dict(sorted(g["minutes"].items())),
                "first_at": g["first"].isoformat(), "last_at": g["last"].isoformat()}
        if "samples" in g:
            # 绑定整组去重后的样本，换序不变，新增或替换样本均不能沿用暂缓决定。
            payload = json.dumps([platform, group, sorted(g["samples"])])
            key = hashlib.sha256(payload.encode()).hexdigest()
            task.update(group_id=key, revision=0, reason="模拟样本标记为未知，尚无已核实结论")
            if saved := _reviews.get(platform, {}).get(key):
                retained[key] = saved
                task.update(saved)
        task["impacts"] = possible_impact(group[0])
        tasks.append(task)
    # 只保留本平台最新有效批次中的记录，最多 5000 组。
    _reviews[platform] = retained
    return {"unique": len(seen), "replays": len(rows) - len(seen), "tasks": tasks}


def shift_handover(data):
    """按现有事件生成本班待办，不把确认、静默或缺测当成恢复。"""
    summary = data["summary"]
    source = "模拟快照" if data["source"] == "mock" else "业务快照"
    pending = []
    recovered = {}
    for row in summary["incidents"]:
        if row["state"] == "recovered":
            key = row["metric"]
            recovered[key] = recovered.get(key, 0) + 1
        else:
            pending.append(row)
    pending.sort(key=lambda row: (row["priority"] != "high", row["acknowledged"], row["first_at"]))
    lines = [
        f"{summary['day']} 交接班清单 · {data['platform']} · {source}",
        "仅本进程当日记录，每指标最多保留最近 50 次恢复。跨日和重启前的遗留事项需另行核对。",
        f"未恢复 {len(pending)} 项，含高优先级 {summary['high']} 项、待核实 {summary['unknown']} 项。"
        f"当日已恢复 {summary['recovered']} 起。",
        "", "下班次跟进",
    ]
    if not pending:
        lines.append("本进程暂无未恢复事件，请继续核对采集覆盖范围。")
    for index, row in enumerate(pending, 1):
        key = row["metric"]
        tags = ["高优先级" if row["priority"] == "high" else "普通优先级",
                "已确认" if row["acknowledged"] else "待确认"]
        if key in recovered:
            tags.append(f"复发（当日已恢复 {recovered[key]} 次）")
        if row["muted_until"]:
            tags.append("静默至 " + row["muted_until"])
        if row["state"] == "unknown":
            tags.append("待核实")
            action = "先核对采集和上限配置，取得新快照后再判断是否恢复。"
        else:
            point = data["phases"][row["phase"]]["metrics"][key]
            tags.append(f"实际 {point['value']}，上限 {point['limit']}")
            action = row["advice"] or "核对异常原因，复查下一次有效采样。"
        lines.extend([f"{index}. {_NAMES[key]} · " + " · ".join(tags),
                      f"首次 {row['first_at']} · 最近异常 {row['last_at']} · 采样 {row['samples']} 次",
                      "下一步 · " + action])
    # 不把人工填写的内容复制到交接清单。
    follow = []
    for row in summary["incidents"]:
        handling = row.get("handling")
        if handling and handling["state"] != "resolved":
            status = "待复核" if handling["state"] == "pending" else "复核失败，继续排查"
            follow.append(f"{_NAMES[row['metric']]} · 首次 {row['first_at']} · {status}")
    if follow:
        lines.extend(["", "处置跟进", *follow])
    lines.extend(["", "数据缺口", *(data["self_check"]["issues"] or ["当前输入完整。"])])
    return "\n".join(lines)
