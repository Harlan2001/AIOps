"""本进程当日模拟报告的人工评价。调用方持有巡检锁，评价不变更事件和处置状态。"""

from datetime import datetime
from uuid import uuid4

from ai_ops.application import Conflict

from . import state


def register(platform: str, event, metric: str, now: datetime) -> str:
    reports = state.for_day(state.current.reports, platform, now.date())
    key = uuid4().hex
    if len(reports) >= 100:
        del reports[next(iter(reports))]
    reports[key] = {
        "context": event["context_id"],
        "metric": metric,
        "stage": event["stage"],
        "evidence": event["evidence"],
        "entries": [],
    }
    return key


def submit(
    platform: str, report_id: str, revision: int, verdict, adopted, effect, now: datetime
) -> dict:
    report = state.for_day(state.current.reports, platform, now.date()).get(report_id)
    if not report:
        raise Conflict("模拟报告已失效或不属于当前平台")
    entries = report["entries"]
    if revision != (entries[-1]["revision"] if entries else 0):
        raise Conflict("反馈版本已变化")
    if adopted != "yes" and effect != "unknown":
        raise Conflict("未确认采用时不能评价效果")
    entry = {
        "revision": revision + 1,
        "corrects": revision or None,
        "verdict": verdict,
        "adopted": adopted,
        "effect": effect,
        "at": now.isoformat(),
    }
    report["entries"] = [*entries[-9:], entry]
    return entry


def summary(platform: str, now: datetime) -> dict:
    reports = state.for_day(state.current.reports, platform, now.date())
    latest = [row["entries"][-1] for row in reports.values() if row["entries"]]
    verified = [e for e in latest if e["verdict"] != "unknown"]
    effective = [e for e in latest if e["effect"] != "unknown"]
    return {
        "total": len(reports),
        "rated": len(latest),
        "verified": len(verified),
        "correct": sum(e["verdict"] == "correct" for e in verified),
        "partial": sum(e["verdict"] == "partial" for e in verified),
        "adopted": sum(e["adopted"] == "yes" for e in latest),
        "assessed": len(effective),
        "effective": sum(e["effect"] == "yes" for e in effective),
    }
