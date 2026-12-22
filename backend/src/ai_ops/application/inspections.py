"""读取平台独立的业务巡检汇总，不执行现场查询或返回原始业务记录。"""
import json
import math
import re
from datetime import datetime, timedelta, timezone
from threading import Lock
from uuid import uuid4

from ai_ops import paths
from ai_ops.application import Conflict, Unavailable
from ai_ops.application import inspection_events as events
from ai_ops.application import inspection_feedback as feedback
from ai_ops.application import inspection_tasks as tasks
from ai_ops.application.inspection_evidence import inspect_log
from ai_ops.application.inspection_graph import InspectionRun

METRICS = {
    "pre": ("initialization", "board_missing", "channel_missing"),
    "live": ("volume", "frequency", "novel", "failures"),
    "post": ("daily_volume", "clearing", "unmatched"),
}


def _number(value):
    return (type(value) in (int, float) and math.isfinite(value) and value >= 0)


def _baseline(item):
    """同期区间只作独立提示，不能替代业务上限或证明恢复。"""
    samples = item.get("baseline")
    pct = item.get("band_pct")
    if samples is None and pct is None:
        return None
    if (not isinstance(samples, list) or len(samples) > 60
            or any(not _number(n) or n > 10**12 for n in samples)
            or not _number(pct) or not 0 < pct <= 100):
        return {"direction": "invalid", "text": "同期样本或波动范围无效"}
    if len(samples) < 5:
        return {"direction": "insufficient", "text": "同期样本不足 5 个"}
    mean = sum(samples) / len(samples)
    if mean == 0:
        return {"direction": "insufficient", "text": "同期均值为零，无法计算变化比例"}
    width = mean * pct / 100
    low, high = mean - width, mean + width
    value = item["value"]
    direction = "up" if value > high else "down" if value < low else "inside"
    label = {"up": "高于同期范围", "down": "低于同期范围", "inside": "处于同期范围"}[direction]
    return {"direction": direction, "mean": mean, "low": low, "high": high, "size": len(samples),
            "text": f"{label} · {len(samples)} 个样本均值 {mean:g}，参考区间 {low:g} 至 {high:g}"}


def _read(platform, *, replay_at=None):
    """各时段单独记录采集时间，避免拿昨天的清算结果当今天的告警。"""
    if platform not in ("iquant", "dimple"):
        raise ValueError("无效平台")
    path = paths.state_file(platform + "_business_checks")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or data.get("platform") != platform:
            raise ValueError
        source = data.get("source", "snapshot")
        if source not in ("snapshot", "mock"):
            raise ValueError
        phases = {}
        for name, keys in METRICS.items():
            if name not in data:
                continue
            raw = data[name]
            if not isinstance(raw, dict):
                raise ValueError
            stamp = datetime.fromisoformat(raw["checked_at"])
            if len(raw["checked_at"]) < 16:
                raise ValueError
            stamp = stamp.replace(tzinfo=stamp.tzinfo or SHANGHAI).astimezone(SHANGHAI)
            items = {}
            bands = {}
            for key in keys:
                item = raw.get(key)
                if item is None:
                    continue
                if not isinstance(item, dict) or not _number(item.get("value")):
                    raise ValueError
                if any(item.get(k) is not None and not _number(item[k]) for k in ("limit", "average")):
                    raise ValueError
                if band := _baseline(item):
                    bands[key] = band
                items[key] = {k: item[k] for k in ("value", "average", "limit")
                              if _number(item.get(k))}
            phases[name] = {"checked_at": stamp.isoformat(), "metrics": items}
            if bands:
                phases[name]["bands"] = bands
        result = {"platform": platform, "phases": phases, "source": source}
        if source == "mock" and "mock_events" in data and replay_at is not None:
            try:
                result["log_replay"] = events.replay(data["mock_events"], replay_at, platform)
            except (ValueError, TypeError, KeyError, OverflowError):
                result["log_replay"] = {"invalid": True}
        return result
    except FileNotFoundError:
        return {"platform": platform, "phases": {}, "source": "missing"}
    except (ValueError, OSError, TypeError, KeyError, OverflowError) as exc:
        raise Unavailable("业务巡检快照不可用，请核对平台、时间和指标格式") from exc

SHANGHAI = timezone(timedelta(hours=8))
# 只按固定平台、来源和指标索引，最多 40 条。读取与状态更新串行，避免并发轮询重复开单。
_lock = Lock()
_events = {}
_thresholds = {}  # 仅两个平台的十个固定指标，按上海自然日失效。
GUIDES = {
    "board_missing": ("看板缺项", "项", "逐项对照预期清单与发布记录，区分未生成和未发布。"),
    "volume": ("交易量超限", "笔", "核对同一时点的成交汇总，按成交编号排查重复上报。"),
    "clearing": ("清算超时", "分钟", "核对清算启动时间与批次完成记录，定位未完成批次。"),
}


def _judge(point, stamp, now):
    if not point:
        return {"status": "missing"}
    if stamp > now + timedelta(minutes=1):
        return {"status": "invalid"}
    if stamp.date() != now.date():
        return {"status": "stale"}
    if "limit" not in point:
        return {"status": "unconfigured"}
    delta = point["value"] - point["limit"]
    return {"status": "alert" if delta > 0 else "normal", "delta": delta}


def _start_run(platform, key, evidence):
    """回调只绑定本次指标的时间、值和上限。图恢复后重新读取，不信任客户端回传值。"""
    stamp, value, limit = evidence

    def verify():
        data = _read(platform)
        phase = next(name for name, keys in METRICS.items() if key in keys)
        raw = data["phases"].get(phase)
        point = raw and raw["metrics"].get(key)
        if data["source"] != "mock" or not point:
            raise Conflict("模拟快照已不可用，请刷新巡检")
        if ((datetime.fromisoformat(raw["checked_at"]), point["value"], point.get("limit")) != evidence
                or _judge(point, stamp, datetime.now(SHANGHAI))["status"] != "alert"):
            raise Conflict("证据变化，请刷新巡检")

    def collect():
        return inspect_log(platform, key, stamp, {"value": value, "limit": limit})

    return InspectionRun(key, value, limit, verify, collect)


def _draft(platform, metric, now):
    saved = _thresholds.get((platform, metric))
    return saved if saved and saved["day"] == now.date() else {"revision": 0, "limit": None}


def _preview(draft, point, stamp, now):
    result = {"revision": draft["revision"], "limit": draft["limit"]}
    if draft["limit"] is not None:
        result.update(_judge({**point, "limit": draft["limit"]}, stamp, now))
    return result


def save_threshold(platform, metric, checked_at, limit, revision):
    """草稿只用于比较，不进入事件、诊断、处置或巡检任务的正式判定。"""
    with _lock:
        now = datetime.now(SHANGHAI)
        data = _read(platform)
        phase = next((k for k, keys in METRICS.items() if metric in keys), None)
        raw = data["phases"].get(phase, {})
        point = raw.get("metrics", {}).get(metric)
        if data["source"] != "mock" or not point or raw["checked_at"] != checked_at:
            raise Conflict("仅支持当前模拟采样，请刷新")
        stamp = datetime.fromisoformat(checked_at)
        prior = _events.get((platform, "mock", metric))
        if ((prior and stamp < prior["stamp"]) or
                _judge(point, stamp, now)["status"] in ("stale", "invalid")):
            raise Conflict("采样时间无效")
        if _draft(platform, metric, now)["revision"] != revision:
            raise Conflict("草稿已变化，请刷新")
        draft = {"day": now.date(), "revision": revision + 1, "limit": limit}
        _thresholds[platform, metric] = draft
        return _preview(draft, point, stamp, now)


def _evaluate(platform, now, *, mock_only=False):
    data = _read(platform, replay_at=now)
    if mock_only and data["source"] != "mock":
        raise Conflict("仅支持模拟快照")
    checks = data["checks"] = {}
    for phase, keys in METRICS.items():
        raw = data["phases"].get(phase)
        stamp = datetime.fromisoformat(raw["checked_at"]) if raw else None
        for key in keys:
            point = raw["metrics"].get(key) if raw else None
            result = checks[key] = {"phase": phase, **_judge(point, stamp, now)}
            identity = platform, data["source"], key
            prior = _events.get(identity)
            if raw and key in raw.get("bands", {}) and result["status"] in ("alert", "normal", "unconfigured"):
                result["baseline"] = raw["bands"][key]
            if (data["source"] == "mock" and result["status"] in ("normal", "alert", "unconfigured")
                    and (not prior or stamp >= prior["stamp"])):
                result["draft"] = _preview(_draft(platform, key, now), point, stamp, now)
            # 缺测和历史值都不能证明恢复。拒绝倒序快照覆盖较新的判断。
            if result["status"] not in ("alert", "normal"):
                continue
            if prior and stamp < prior["stamp"]:
                result.pop("baseline", None)
                result.update(status="stale")
                continue
            history = events.history(prior, stamp)
            if result["status"] == "normal":
                if prior and prior.get("id") and prior["stamp"].date() == stamp.date():
                    result["recovered_id"] = prior["id"]
                    history.append({**events.describe(prior, now), "recovered_at": stamp.isoformat(),
                                    "seconds": int((stamp - prior["stats"]["first"]).total_seconds())})
                _events[identity] = {"stamp": stamp, "history": history}
                continue
            new = not prior or not prior.get("id") or prior["stamp"].date() != stamp.date()
            event = {"id": uuid4().hex} if new else prior
            evidence = (stamp, point["value"], point["limit"])
            if event.get("evidence") != evidence:
                # 证据变化后保留事件编号，更新会话上下文，防止上一轮的取证结论串入。
                event = {"id": event["id"], "stamp": stamp, "evidence": evidence,
                         "context_id": uuid4().hex, "token": uuid4().hex,
                         "expires": now + timedelta(minutes=5),
                         "stage": ("pending" if data["source"] == "mock" else "snapshot") if key in GUIDES else "general"}
                if event["stage"] == "pending":
                    event["run"] = _start_run(platform, key, evidence)
                    event["nodes"] = event["run"].nodes
            event.update(history=history, stats=events.observe(prior, new, stamp, point))
            result["incident"] = events.describe(event, now)
            _events[identity] = event
            result.update(event_id=event["id"], opened=new)
            if key in GUIDES:
                result["context_id"] = event["context_id"]
                result["workflow"] = workflow(event, now)
                title, unit, guide = GUIDES[key]
                result["report"] = (
                    f"{title} · {key} / v1\n实际 {point['value']} {unit} > 上限 {point['limit']} {unit}，"
                    f"超出 {result['delta']:g} {unit}。当前证据仅说明超限，原因待核实。\n排查建议：{guide}"
                )
                if data["source"] == "mock" and event["token"] and now < event["expires"]:
                    result["token"] = event["token"]
    if data["source"] == "mock":
        data["feedback"] = feedback.summary(platform, now)
    data["self_check"] = events.self_check(data, GUIDES)
    if data["source"] != "missing":
        data["summary"] = events.summarize(data, _events, now)
    return data


def business_checks(platform):
    with _lock:
        return _evaluate(platform, datetime.now(SHANGHAI))


def rate_report(**fields):
    with _lock:
        return feedback.submit(**fields, now=datetime.now(SHANGHAI))


def review_unknown(platform, group_id, revision, operation):
    with _lock:
        now = datetime.now(SHANGHAI)
        data = _read(platform, replay_at=now)
        return events.review(platform, data.get("log_replay", {}), group_id, revision, operation, now)


def plans(platform, operation=None, phase=None, day=None, at=None):
    with _lock:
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


def report(platform, source):
    data = business_checks(platform)
    if data["source"] != source or not data.get("summary"):
        raise Conflict("快照来源变化，请刷新总览")
    return {"platform": platform, "source": source, "text": events.daily_report(data, _STAGES),
            "handover": events.shift_handover(data)}


def record_handling(platform, event_id, revision, operation, operator, detail):
    """在锁内重读快照。恢复后按原事件编号写入历史，复发会有独立的新编号。"""
    with _lock:
        now = datetime.now(SHANGHAI)
        data = _evaluate(platform, now)
        if data["source"] == "mock":
            for row in data["summary"]["incidents"]:
                if row["event_id"] != event_id:
                    continue
                key = row["metric"]
                current = _events[platform, "mock", key]
                if row["state"] == "recovered":
                    target = next(h for h in current["history"] if h["event_id"] == event_id)
                else:
                    target = current["stats"]
                normal = data["checks"][key]["status"] == "normal"
                return events.record_handling(target, revision, operation, operator, detail, normal, now)
        raise Conflict("仅可登记本平台当日模拟事件，请刷新")


def manage_alert(platform, event_id, action, context_id=None):
    with _lock:
        now = datetime.now(SHANGHAI)
        data = _evaluate(platform, now)
        if data["source"] == "mock":
            for key, check in data["checks"].items():
                if check.get("event_id") == event_id:
                    event = _events[platform, "mock", key]
                    if action == "retry":
                        if (context_id != event["context_id"] or not workflow(event, now)["can_retry"]):
                            raise Conflict("无法重新申请，请刷新巡检")
                        run = _start_run(platform, key, event["evidence"])
                        event.update(run=run, nodes=run.nodes, stage="pending", token=uuid4().hex, retried=True,
                                     expires=now + timedelta(minutes=5))
                        event.pop("log", None)
                        return {"token": event["token"], "workflow": workflow(event, now)}
                    return events.manage(event, action, now)
        raise Conflict("模拟告警已变化，请刷新巡检")


def review(platform, token, decision, *, include_log=False):
    """每份模拟证据只允许决定一次。拒绝不读文件，确认只复核绑定指标。"""
    if not token or decision not in ("confirm", "reject"):
        raise Conflict("无效确认")
    with _lock:
        now = datetime.now(SHANGHAI)
        match = next(((key, event) for (owner, source, key), event in _events.items()
                      if owner == platform and source == "mock" and key in GUIDES and event.get("token") == token), None)
        if not match or now >= match[1]["expires"]:
            raise Conflict("确认已失效，请刷新巡检")
        key, event = match
        # 先领取再撤锁，避免图执行期间阻塞其他平台。失败也不能复用令牌。
        event.update(token=None, stage="reviewing")
        run = event.pop("run")
    try:
        output = run.resume(decision, include_log)
    except Exception:
        with _lock:
            event["stage"] = "failed"
        raise
    with _lock:
        if _events.get((platform, "mock", key)) is not event:
            raise Conflict("证据已更新，本次结果不再适用")
        event.update(stage=output["stage"], nodes=output["nodes"])
        if "evidence" in output:
            event["log"] = output["evidence"]
        plan = workflow(event, now)
        report_id = (feedback.register(platform, event, key, now)
                     if output["stage"] in ("matched", "conflict") else None)
    if output["stage"] == "rejected":
        return {"status": "rejected"}
    stamp, value, limit = event["evidence"]
    result = {"status": "verified", "source": "mock", "metric": key, "checked_at": stamp.isoformat(),
              "value": value, "limit": limit, "workflow": plan}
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
    "pending": "尚未授权取证。", "snapshot": "仅有业务快照，未开放现场取证。",
    "rejected": "已拒绝取证，未读取日志。", "failed": "复核失败，需刷新巡检。",
    "reviewing": "正在执行复核。", "verified": "仅复核了快照，未读取日志。",
    "matched": "模拟日志与快照吻合。", "conflict": "模拟日志与快照冲突。",
    "missing": "缺少模拟日志。", "invalid": "模拟日志无效。", "expired": "复核已过期。",
}


_NODE_LABELS = {
    "match": "匹配巡检规则", "plan": "制定复核计划", "approval": "收到审批决定",
    "snapshot": "复核快照一致", "evidence": "读取模拟日志结果", "validate": "核验证据状态",
}


def workflow(event, now):
    """只反映已执行的步骤。证据缺失时允许重新申请一次，仍需用户另行确认。"""
    stage = event["stage"]
    if stage == "pending" and now >= event["expires"]:
        stage = "expired"
    nodes = event.get("nodes", [])
    steps = [_NODE_LABELS[node] for node in nodes if node != "finish"] if nodes else ["指标超限", "匹配巡检规则"]
    steps.append(_STAGES[stage])
    if stage == "matched":
        steps.append("可保存核对方法")
    if stage in {"invalid", "missing", "conflict"}:
        steps.append("暂停归因")
    if "finish" in nodes:
        steps.append("本次流程结束")
    return {"stage": stage, "steps": steps, "nodes": nodes,
            "can_retry": stage in {"failed", "missing", "invalid", "expired"} and not event.get("retried")}


def answer_question(platform, context_id, question):
    """问答仅使用绑定时点的内存证据。自然语言不具有执行或授权能力。"""
    with _lock:
        match = next(((key, source, dict(event)) for (owner, source, key), event in _events.items()
                      if owner == platform and key in GUIDES and event.get("context_id") == context_id), None)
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
        intent, reply = "boundary", "追问不会执行操作。模拟取证需要在报告内单独确认，现场操作未开放。"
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
    return {"intent": intent, "workflow": plan, "stage": stage, "metric": key, "source": source, "checked_at": stamp.isoformat(),
            "reply": f"{origin} · {stamp.isoformat()} · {_STAGES[stage]}{reply}"}
