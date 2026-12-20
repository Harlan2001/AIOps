"""平台和来源映射。旧记录没有来源时不推测其归属。"""
from typing import Literal

Platform = Literal["dimple", "iquant"]
METAL_HISTORY_SOURCES = (
    "ftr_err", "quote_err", "alarm", "quote_alarm",
    "rule_alarm", "data_check", "flow_control",
)


def source_platform(source):
    if not source:
        return None
    if source.startswith("iquant_"):
        return "iquant"
    if source.startswith("dimple_") or source in METAL_HISTORY_SOURCES or source == "manual_dimple":
        return "dimple"
    return None
