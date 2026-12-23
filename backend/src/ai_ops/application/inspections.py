"""业务巡检用例入口。统一控制并发和范围，快照解析、指标判断与报告各自维护。"""

import re
from datetime import datetime, timedelta
from uuid import uuid4

from ai_ops.application import Conflict
from ai_ops.application.inspection import events, feedback, replay, reports, state, tasks
from ai_ops.application.inspection.evidence import inspect_log
from ai_ops.application.inspection.rules import GUIDES, METRICS, SHANGHAI, judge
from ai_ops.application.inspection.snapshots import read_snapshot as _read
from ai_ops.application.inspection_graph import InspectionRun
from ai_ops.config import bond_inspection_enabled, futures_inspection_enabled
from ai_ops.dimple import futures
from ai_ops.iquant import bond_deals


def _start_run(platform: str, key, evidence) -> InspectionRun:
    """回调只绑定本次指标的时间、值和上限。图恢复后重新读取，不信任客户端回传值。"""
    stamp, value, limit = evidence

    def verify():
        data = _read(platform)
        phase = next(name for name, keys in METRICS.items() if key in keys)
        raw = data["phases"].get(phase)
        point = raw and raw["metrics"].get(key)
        if data["source"] != "mock" or not point:
            raise Conflict("模拟快照已不可用，请刷新巡检")
        if (
            datetime.fromisoformat(raw["checked_at"]),
            point["value"],
            point.get("limit"),
        ) != evidence or judge(point, stamp, datetime.now(SHANGHAI))["status"] != "alert":
            raise Conflict("证据变化，请刷新巡检")

    def collect():
        return inspect_log(platform, key, stamp, {"value": value, "limit": limit})

    return InspectionRun(key, value, limit, verify, collect)


def _draft(platform: str, metric: str, now: datetime) -> dict:
    saved = state.current.thresholds.get((platform, metric))
    return saved if saved and saved["day"] == now.date() else {"revision": 0, "limit": None}


def _preview(draft, point, stamp, now: datetime) -> dict:
    result = {"revision": draft["revision"], "limit": draft["limit"]}
    if draft["limit"] is not None:
        result.update(judge({**point, "limit": draft["limit"]}, stamp, now))
    return result


def save_threshold(platform: str, metric: str, checked_at, limit, revision: int) -> dict:
    """草稿只用于比较，不进入事件、诊断、处置或巡检任务的正式判定。"""
    with state.lock:
        now = datetime.now(SHANGHAI)
        data = _read(platform)
        phase = next((k for k, keys in METRICS.items() if metric in keys), None)
        raw = data["phases"].get(phase, {})
        point = raw.get("metrics", {}).get(metric)
        if data["source"] != "mock" or not point or raw["checked_at"] != checked_at:
            raise Conflict("仅支持当前模拟采样，请刷新")
        stamp = datetime.fromisoformat(checked_at)
        prior = state.current.events.get((platform, "mock", metric))
        if (prior and stamp < prior["stamp"]) or judge(point, stamp, now, key=metric)["status"] in (
            "stale",
            "invalid",
        ):
            raise Conflict("采样时间无效")
        if _draft(platform, metric, now)["revision"] != revision:
            raise Conflict("草稿已变化，请刷新")
        draft = {"day": now.date(), "revision": revision + 1, "limit": limit}
        state.current.thresholds[platform, metric] = draft
        return _preview(draft, point, stamp, now)


def _check_metric(platform, source, phase, key, raw, stamp, now) -> dict:
    point = raw["metrics"].get(key) if raw else None
    result = {"phase": phase, **judge(point, stamp, now, key=key)}
    identity = platform, source, key
    prior = state.current.events.get(identity)
    if (
        raw
        and key in raw.get("bands", {})
        and result["status"] in ("alert", "normal", "unconfigured")
    ):
        result["baseline"] = raw["bands"][key]
    if (
        source == "mock"
        and result["status"] in ("normal", "alert", "unconfigured")
        and (not prior or stamp >= prior["stamp"])
    ):
        result["draft"] = _preview(_draft(platform, key, now), point, stamp, now)
    # 缺测和历史值都不能证明恢复。拒绝倒序快照覆盖较新的判断。
    if result["status"] not in ("alert", "normal"):
        return result
    if prior and stamp < prior["stamp"]:
        result.pop("baseline", None)
        result.update(status="stale")
        return result
    # 真实快照同一时刻出现不同数值或上限，无法判断哪份是订正值。
    # 不凭冲突数据打开或关闭事件。模拟快照仍允许原地编辑演示。
    if source == "snapshot" and prior and stamp == prior["stamp"]:
        if prior["evidence"] != (stamp, point["value"], point["limit"]):
            return {"phase": phase, "status": "invalid"}
    history = events.history(prior, stamp)
    if result["status"] == "normal":
        if prior and prior.get("id") and prior["stamp"].date() == stamp.date():
            result["recovered_id"] = prior["id"]
            history.append(
                {
                    **events.describe(prior, now),
                    "recovered_at": stamp.isoformat(),
                    "seconds": int((stamp - prior["stats"]["first"]).total_seconds()),
                }
            )
        state.current.events[identity] = {
            "stamp": stamp,
            "history": history,
            "evidence": (stamp, point["value"], point["limit"]),
        }
        return result
    _record_alert(result, identity, prior, history, point, stamp, now)
    return result


def _record_alert(result, identity, prior, history, point, stamp, now) -> None:
    platform, source, key = identity
    new = not prior or not prior.get("id") or prior["stamp"].date() != stamp.date()
    event = {"id": uuid4().hex} if new else prior
    evidence = (stamp, point["value"], point["limit"])
    if event.get("evidence") != evidence:
        # 证据变化后保留事件编号，更新会话上下文，防止上一轮的取证结论串入。
        event = {
            "id": event["id"],
            "stamp": stamp,
            "evidence": evidence,
            "context_id": uuid4().hex,
            "token": uuid4().hex,
            "expires": now + timedelta(minutes=5),
            "stage": ("pending" if source == "mock" else "snapshot")
            if key in GUIDES
            else "general",
        }
        if event["stage"] == "pending":
            event["run"] = _start_run(platform, key, evidence)
            event["nodes"] = event["run"].nodes
    event.update(history=history, stats=events.observe(prior, new, stamp, point))
    result["incident"] = events.describe(event, now)
    state.current.events[identity] = event
    result.update(event_id=event["id"], opened=new)
    if key in GUIDES:
        result["context_id"] = event["context_id"]
        result["workflow"] = workflow(event, now)
        title, unit, guide = GUIDES[key]
        result["report"] = (
            f"{title} · {key} / v1\n实际 {point['value']} {unit} > 上限 {point['limit']} {unit}，"
            f"超出 {result['delta']:g} {unit}。当前证据仅说明超限，原因待核实。\n排查建议：{guide}"
        )
        if source == "mock" and event["token"] and now < event["expires"]:
            result["token"] = event["token"]


def _evaluate(platform: str, now: datetime, *, mock_only=False, plan=None) -> dict:
    data = _read(platform, replay_at=now)
    if mock_only and data["source"] != "mock":
        raise Conflict("仅支持模拟快照")
    checks = data["checks"] = {}
    for phase, keys in METRICS.items():
        if plan and phase != plan["phase"]:
            continue
        raw = data["phases"].get(phase)
        stamp = datetime.fromisoformat(raw["checked_at"]) if raw else None
        for key in keys:
            if (
                plan
                and stamp
                and stamp < datetime.fromisoformat(plan["due"])
                and key in raw["metrics"]
            ):
                checks[key] = {"phase": phase, "status": "stale"}
                continue
            checks[key] = _check_metric(platform, data["source"], phase, key, raw, stamp, now)
    if plan:
        return data
    if data["source"] == "mock":
        data["feedback"] = feedback.summary(platform, now)
    data["self_check"] = reports.self_check(data, GUIDES)
    if data["source"] != "missing":
        data["summary"] = events.summarize(data, state.current.events, now)
    return data


def business_checks(platform: str) -> dict:
    with state.lock:
        data = _evaluate(platform, datetime.now(SHANGHAI))
    # 分品种单列，避免汇入全平台总量。模拟演示不连接业务库。
    if data["source"] == "mock":
        return data
    if platform == "dimple" and futures_inspection_enabled():
        data["futures"] = futures.summary()
    if platform == "iquant" and bond_inspection_enabled():
        data["bond"] = bond_deals.summary()
    return data


def rate_report(**fields) -> dict:
    with state.lock:
        return feedback.submit(**fields, now=datetime.now(SHANGHAI))


def review_unknown(platform: str, group_id: str, revision: int, operation: str) -> dict:
    with state.lock:
        now = datetime.now(SHANGHAI)
        data = _read(platform, replay_at=now)
        return replay.review(
            platform, data.get("log_replay", {}), group_id, revision, operation, now
        )


def plans(platform: str, operation=None, phase=None, day=None, at=None) -> dict:
    with state.lock:
        now = datetime.now(SHANGHAI)
        if operation:
            if day != now.date().isoformat():
                raise Conflict("计划已跨日，请刷新")
            if operation == "schedule":
                if _read(platform)["source"] != "mock":
                    raise Conflict("仅支持模拟快照")
                tasks.schedule(platform, phase, at, METRICS[phase], now)
            else:
                tasks.run(platform, phase, f"{day}T{at}:00+08:00", now, _evaluate)
        return tasks.overview(platform, now)


def report(platform: str, source: str) -> dict:
    data = business_checks(platform)
    if data["source"] != source or not data.get("summary"):
        raise Conflict("快照来源变化，请刷新总览")
    return {
        "platform": platform,
        "source": source,
        "text": reports.daily_report(data, _STAGES),
        "handover": reports.shift_handover(data),
    }


def record_handling(
    platform: str, event_id: str, revision: int, operation: str, operator, detail
) -> dict:
    """在锁内重读快照。恢复后按原事件编号写入历史，复发会有独立的新编号。"""
    with state.lock:
        now = datetime.now(SHANGHAI)
        data = _evaluate(platform, now)
        if data["source"] == "mock":
            for row in data["summary"]["incidents"]:
                if row["event_id"] != event_id:
                    continue
                key = row["metric"]
                current = state.current.events[platform, "mock", key]
                if row["state"] == "recovered":
                    target = next(h for h in current["history"] if h["event_id"] == event_id)
                else:
                    target = current["stats"]
                normal = data["checks"][key]["status"] == "normal"
                return events.record_handling(
                    target, revision, operation, operator, detail, normal, now
                )
        raise Conflict("仅可登记本平台当日模拟事件，请刷新")


def manage_alert(platform: str, event_id: str, action, context_id=None) -> dict:
    with state.lock:
        now = datetime.now(SHANGHAI)
        data = _evaluate(platform, now)
        if data["source"] == "mock":
            for key, check in data["checks"].items():
                if check.get("event_id") == event_id:
                    event = state.current.events[platform, "mock", key]
                    if action == "retry":
                        if (
                            context_id != event["context_id"]
                            or not workflow(event, now)["can_retry"]
                        ):
                            raise Conflict("无法重新申请，请刷新巡检")
                        run = _start_run(platform, key, event["evidence"])
                        event.update(
                            run=run,
                            nodes=run.nodes,
                            stage="pending",
                            token=uuid4().hex,
                            retried=True,
                            expires=now + timedelta(minutes=5),
                        )
                        event.pop("log", None)
                        return {"token": event["token"], "workflow": workflow(event, now)}
                    return events.manage(event, action, now)
        raise Conflict("模拟告警已变化，请刷新巡检")


def review(platform: str, token, decision, *, include_log=False) -> dict:
    """每份模拟证据只允许决定一次。拒绝不读文件，确认只复核绑定指标。"""
    if not token or decision not in ("confirm", "reject"):
        raise Conflict("无效确认")
    with state.lock:
        now = datetime.now(SHANGHAI)
        match = next(
            (
                (key, event)
                for (owner, source, key), event in state.current.events.items()
                if owner == platform
                and source == "mock"
                and key in GUIDES
                and event.get("token") == token
            ),
            None,
        )
        if not match or now >= match[1]["expires"]:
            raise Conflict("确认已失效，请刷新巡检")
        key, event = match
        # 先领取再撤锁，避免图执行期间阻塞其他平台。失败也不能复用令牌。
        event.update(token=None, stage="reviewing")
        run = event.pop("run")
    try:
        output = run.resume(decision, include_log)
    except Exception:
        with state.lock:
            event["stage"] = "failed"
        raise
    with state.lock:
        if state.current.events.get((platform, "mock", key)) is not event:
            raise Conflict("证据已更新，本次结果不再适用")
        event.update(stage=output["stage"], nodes=output["nodes"])
        if "evidence" in output:
            event["log"] = output["evidence"]
        plan = workflow(event, now)
        report_id = (
            feedback.register(platform, event, key, now)
            if output["stage"] in ("matched", "conflict")
            else None
        )
    if output["stage"] == "rejected":
        return {"status": "rejected"}
    stamp, value, limit = event["evidence"]
    result = {
        "status": "verified",
        "source": "mock",
        "metric": key,
        "checked_at": stamp.isoformat(),
        "value": value,
        "limit": limit,
        "workflow": plan,
    }
    if report_id:
        result["report_id"] = report_id
    if "evidence" in output:
        result["evidence"] = output["evidence"]
        if result["evidence"]["status"] == "matched":
            title, _, guide = GUIDES[key]
            result["experience"] = {
                "caseKey": result["evidence"]["case_key"],
                "expiresAt": (stamp + timedelta(days=7)).isoformat(),
                "title": f"模拟排障 · {title}",
                "scope": f"{platform} · {title} · 仅限模拟数据",
                "method": guide + result["evidence"]["next_step"],
                "limit": "仅供复核步骤参考。统计吻合不能证明根因或恢复。",
                "source": f"巡检规则 {key} / v1 · 模拟日志 · {stamp.isoformat()}",
            }
    return result


_STAGES = {
    "pending": "尚未授权取证。",
    "snapshot": "仅有业务快照，未开放现场取证。",
    "rejected": "已拒绝取证，未读取日志。",
    "failed": "复核失败，需刷新巡检。",
    "reviewing": "正在执行复核。",
    "verified": "仅复核了快照，未读取日志。",
    "matched": "模拟日志与快照吻合。",
    "conflict": "模拟日志与快照冲突。",
    "missing": "缺少模拟日志。",
    "invalid": "模拟日志无效。",
    "expired": "复核已过期。",
}


_NODE_LABELS = {
    "match": "匹配巡检规则",
    "plan": "制定复核计划",
    "approval": "收到审批决定",
    "snapshot": "复核快照一致",
    "evidence": "读取模拟日志结果",
    "validate": "核验证据状态",
}


def workflow(event, now: datetime) -> dict:
    """只反映已执行的步骤。证据缺失时允许重新申请一次，仍需用户另行确认。"""
    stage = event["stage"]
    if stage == "pending" and now >= event["expires"]:
        stage = "expired"
    nodes = event.get("nodes", [])
    steps = (
        [_NODE_LABELS[node] for node in nodes if node != "finish"]
        if nodes
        else ["指标超限", "匹配巡检规则"]
    )
    steps.append(_STAGES[stage])
    if stage == "matched":
        steps.append("可保存核对方法")
    if stage in {"invalid", "missing", "conflict"}:
        steps.append("暂停归因")
    if "finish" in nodes:
        steps.append("本次流程结束")
    return {
        "stage": stage,
        "steps": steps,
        "nodes": nodes,
        "can_retry": stage in {"failed", "missing", "invalid", "expired"}
        and not event.get("retried"),
    }


def answer_question(platform: str, context_id, question) -> dict:
    """问答仅使用绑定时点的内存证据。自然语言不具有执行或授权能力。"""
    with state.lock:
        match = next(
            (
                (key, source, dict(event))
                for (owner, source, key), event in state.current.events.items()
                if owner == platform and key in GUIDES and event.get("context_id") == context_id
            ),
            None,
        )
    if not match:
        raise Conflict("巡检上下文已变化或失效，请返回巡检查看最新指标")
    key, source, event = match
    stamp, value, limit = event["evidence"]
    title, unit, guide = GUIDES[key]
    plan = workflow(event, datetime.now(SHANGHAI))
    stage = plan["stage"]
    log = event.get("log", {})
    fact = f"{title}，实际 {value} {unit}，上限 {limit} {unit}，超出 {value - limit:g} {unit}。"
    if re.search(r"执行|重启|删除|修复|确认复核|授权|查库|查询日志|SQL", question, re.I):
        intent, reply = (
            "boundary",
            "追问不会执行操作。模拟取证需要在报告内单独确认，现场操作未开放。",
        )
    elif re.search(r"恢复|复测|解除|正常了", question):
        intent = "recovery"
        reply = f"需同平台同来源的新有效快照，且实际值不超过当期上限（本次为 {limit} {unit}）。缺测不能证明恢复。"
    elif re.search(r"影响|账户|订单|损失", question):
        intent = "impact"
        reply = fact + "现有统计不能确认受影响的订单、账户或损失。"
    elif re.search(r"知识|经验|规则|口径|阈值|去重|发布|批次|重传|等待时间", question):
        intent = "rule"
        reply = f"巡检规则 {key} / v1：实际值严格大于上限 {limit} {unit} 时告警。{guide}"
        if stage == "matched":
            reply += f"本次匹配 {log['case_key']}，{log['next_step']}"
        elif stage in ("conflict", "invalid", "missing"):
            reply += "当前证据不足，暂停推荐相似经验。"
    elif re.search(r"下一步|建议|怎么查|如何排查|怎么办|接下来", question):
        intent, reply = "next", log.get("next_step", guide)
    elif re.search(r"原因|为什么|依据|证据|进度|日志|多少|情况|告警|异常", question):
        intent = "evidence"
        reply = fact + log.get("summary", "") + "仍不能据此确认根因。"
    else:
        intent, reply = "clarify", "可以追问告警依据、影响范围、下一步或恢复条件。"
    origin = "模拟快照" if source == "mock" else "业务快照"
    return {
        "intent": intent,
        "workflow": plan,
        "stage": stage,
        "metric": key,
        "source": source,
        "checked_at": stamp.isoformat(),
        "reply": f"{origin} · {stamp.isoformat()} · {_STAGES[stage]}{reply}",
    }
