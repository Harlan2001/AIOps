"""Read an approved curve configuration and build audit export for one failed calculation."""

import json
import re
from datetime import datetime

from ai_ops.iquant.iquant_log_archive import log_location, read_live_log

_CURVE_ID = re.compile(r"[A-Za-z0-9_.:-]{1,96}")
_BUILD_STATES = {
    "available": "归档显示当时已发布可用",
    "pending": "归档显示当时尚未发布",
    "failed": "归档显示当时构建失败",
}


def _at_event(value, event_time):
    if not isinstance(value, str):
        return False
    try:
        return datetime.fromisoformat(value) == event_time
    except ValueError:
        return False


def inspect(path, anchor, bond, day):
    if not bond or not day or not anchor["env"]:
        return {"summary": "待取得同次计算的环境、债券代码和计算日。", "points": []}
    if not path:
        return {"summary": "未接入当次曲线选择和构建审计，曲线标识与构建状态待查。", "points": []}
    try:
        name, content, offset = read_live_log(path)
    except (OSError, TypeError, ValueError):
        return {"summary": "曲线审计归档无法读取，曲线标识与构建状态待查。", "points": []}

    selections = {}
    builds = {}
    position = 0
    for line in content.splitlines(keepends=True):
        start, position = position, position + len(line)
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("env") != anchor["env"] or row.get("calc_date") != day:
            continue
        curve_id = row.get("curve_id")
        if not isinstance(curve_id, str) or not _CURVE_ID.fullmatch(curve_id):
            continue
        if row.get("stage") == "curve_selected" and all((
            row.get("bond_code") == bond,
            row.get("pid") == anchor["pid"],
            row.get("thread") == anchor["thread"],
            _at_event(row.get("error_time"), anchor.time),
        )):
            selections[curve_id] = start
        if row.get("stage") == "curve_build_at_error" and _at_event(row.get("as_of"), anchor.time):
            state = row.get("state")
            if isinstance(state, str) and state in _BUILD_STATES:
                builds.setdefault(curve_id, {})[state] = start

    if len(selections) != 1:
        summary = "曲线选择记录存在冲突。" if selections else "未找到与本次失败计算完全匹配的曲线选择记录。"
        return {"summary": summary, "points": []}

    curve_id, start = next(iter(selections.items()))
    points = [{"label": "当次选用曲线", "time": anchor["time"],
               "detail": curve_id, "source": log_location(name, content, start, offset)}]
    states = builds.get(curve_id, {})
    if len(states) != 1:
        summary = "同曲线的构建状态证据存在冲突。" if states else "缺少覆盖故障时点的曲线构建状态。"
        return {"summary": f"已定位曲线 {curve_id}。{summary}", "points": points, "curve_id": curve_id}

    state, start = next(iter(states.items()))
    points.append({"label": "故障时曲线构建状态", "time": anchor["time"],
                   "detail": _BUILD_STATES[state], "source": log_location(name, content, start, offset)})
    return {"summary": f"已定位曲线 {curve_id}，{_BUILD_STATES[state]}。",
            "points": points, "curve_id": curve_id, "build_state": state}
