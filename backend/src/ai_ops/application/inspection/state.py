"""由应用层持锁操作的进程内状态。重启清空，每个平台独立保留当天数据。"""

from dataclasses import dataclass, field
from datetime import date
from threading import Lock

EventKey = tuple[str, str, str]


@dataclass
class InspectionState:
    # 仅固定平台、来源、指标可作为索引。单指标当日恢复历史上限见 events.history。
    events: dict[EventKey, dict] = field(default_factory=dict)
    thresholds: dict[tuple[str, str], dict] = field(default_factory=dict)
    plans: dict[str, tuple[date, dict]] = field(default_factory=dict)
    reports: dict[str, tuple[date, dict]] = field(default_factory=dict)
    reviews: dict[str, dict[str, dict]] = field(default_factory=dict)


current = InspectionState()
lock = Lock()


def for_day(buckets: dict[str, tuple[date, dict]], platform: str, day: date) -> dict:
    """在巡检锁内按平台替换前一日的计划或报告，避免跨日累计。"""
    if platform not in buckets or buckets[platform][0] != day:
        buckets[platform] = day, {}
    return buckets[platform][1]
