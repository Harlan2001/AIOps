"""按北京时间执行单次计划。定时触发和人工补跑使用同一个领取条件。"""

from datetime import timedelta

from ai_ops import config
from ai_ops.application import Conflict, InvalidInput, business
from ai_ops.application.observations import now, safe_summary
from ai_ops.iquant.preopen.store import run_preopen_job
from ai_ops.store import patrol as repo


def clock():
    return now().replace(tzinfo=None)


def automatic():
    return (config._setting("AIOPS_SCHEDULER_ENABLED") or "false").lower() in ("true", "1", "on")


def inspect(platform, phase):
    stamp = now()
    if platform == "dimple" and phase == "pre":
        from ai_ops.dimple.checks import read

        items = [row for row in read(stamp.strftime("%Y%m%d")) if row["phase"] == "pre"]
    elif platform == "iquant" and phase == "pre":
        snapshot = run_preopen_job()
        if snapshot.get("status") != "ok":
            return "failed", []
        items = business.tech(stamp.strftime("%Y%m%d"), snapshot)
        for item in items:
            item["recoverable"] = True
    else:
        report = business.read(platform, stamp)
        items = [item for item in report["checks"] if item["phase"] == phase]
        if phase != "pre":
            for product in report["series"]:
                items.append(
                    dict(
                        key=product["name"],
                        name=product["name"] + "明细",
                        state="review" if product["today"] else "unknown",
                        value=product["today"],
                        source=product["source"],
                        note="无正式阈值，仅展示当日明细",
                    )
                )
        if report["failed"] or any(s["state"] == "unavailable" for s in report["series"]):
            return "failed", items
    states = {i["state"] for i in items}
    if "alert" in states:
        return "alert", items
    if states == {"normal"}:
        return "normal", items
    return "review", items


def execute(platform, scope, uid, key):
    started = clock()
    phase = repo.claim(scope[1], key, started)
    if not phase:
        raise Conflict("计划尚未到期、已执行或不属于当日")
    try:
        state, items = inspect(platform, phase)
    except Exception:
        state, items = "failed", []
    repo.finish(scope, uid, key, clock(), state, items)
    return state


def tick():
    for task in repo.pending(clock()):
        try:
            execute(task["code"], (task["pid"], task["env"]), task["owner"], task["id"])
        except Conflict:
            continue


def schedule(platform, scope, uid, phase, due=None):
    # MySQL 的到期列精度为秒，避免微秒进位使刚创建的手动任务尚未到期。
    stamp = clock().replace(microsecond=0)
    if due:
        if due.tzinfo or not stamp < due <= stamp + timedelta(days=1):
            raise InvalidInput("请设置未来24小时内的北京时间")
    key = repo.enqueue(scope, uid, phase, due or stamp, "plan" if due else "manual")
    if not due:
        execute(platform, scope, uid, key)
    return key


def action(scope, uid, key, revision, operation, note):
    if operation in ("note", "done") and not note.strip():
        raise InvalidInput("请填写处理结果或交接说明")
    if not repo.handle(
        scope, uid, key, revision, operation, safe_summary(note) if note.strip() else "", clock()
    ):
        raise Conflict("告警已变更，请刷新")


def notice_summary(runs, alerts, observed, stamp):
    """按实际执行时间选择结果。未来计划、逾期任务和未结告警分别保留，避免相互覆盖。"""
    phases = {}
    for phase in ("pre", "live", "post"):
        rows = [r for r in runs if r["phase"] == phase and r["due"].date() == stamp.date()]
        waiting = [r["due"] for r in rows if r["state"] == "waiting"]
        latest = max(
            (r for r in rows if r["state"] != "waiting"),
            key=lambda r: (r["finished"] or r["started"] or r["due"], r["id"]),
            default=None,
        )
        state = latest["state"] if latest else "idle"
        at = (latest["finished"] or latest["started"]) if latest else None
        if latest and state != "running" and not latest["finished"]:
            state = "unknown"
        phases[phase] = dict(
            state=state,
            checked_at=at,
            missed=sum(due <= stamp for due in waiting),
            upcoming=min((due for due in waiting if due > stamp), default=None),
        )
    return dict(
        day=stamp.date(),
        phases=phases,
        alerts=list(alerts),
        observed=observed,
        automatic=automatic(),
    )


def notices(env):
    stamp = clock()
    return notice_summary(*repo.notice_rows(env, stamp), stamp)
