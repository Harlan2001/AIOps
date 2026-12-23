"""从已有盘前检查中提取两项汇总，不发起网络请求，不输出任务名称或通道地址。"""

import json

from ai_ops.config import load_config
from ai_ops.paths import state_file

from .base_info import TASK_FAILED, TASK_PENDING, TASK_RUNNING, TASK_SUCCESS
from .channel import CH_FAIL, CH_PASS, SESS_DEGRADED, SESS_DISCONNECTED, SESS_ESTABLISHED


def _initialization(dimension, cfg):
    tasks = dimension.get("tasks") or {}
    required = {
        str(item["task_id"])
        for item in (cfg.get("bis_init") or {}).get("required_tasks", [])
        if item.get("required", True)
    }
    if not required or not required.issubset(tasks):
        return None
    statuses = [tasks[key].get("status") for key in required]
    if any(s not in (TASK_SUCCESS, TASK_FAILED, TASK_PENDING, TASK_RUNNING) for s in statuses):
        return None
    pending = sum(s != TASK_SUCCESS for s in statuses)
    # 任务成功却有步骤失败时，不能给出“全部完成”的结论。
    if pending == 0 and (dimension.get("state") != "pass" or dimension.get("blockers")):
        return None
    return pending


def _channels(dimension, cfg):
    rows = dimension.get("channels") or []
    expected = {item["id"] for item in cfg.get("channels", [])}
    if not expected or len(rows) != len(expected) or {r["id"] for r in rows} != expected:
        return None
    count = 0
    for row in rows:
        status = row.get("session_status")
        if row.get("state") == CH_FAIL and status == SESS_DISCONNECTED:
            count += 1
        elif row.get("state") != CH_PASS or status not in (SESS_ESTABLISHED, SESS_DEGRADED):
            # 心跳无法采集时没有证据判定通断。
            return None
    if not count and (dimension.get("state") != "pass" or dimension.get("blockers")):
        return None
    return count


def preopen_metrics():
    """读取落盘时间和当时的结论。仅必需任务和必需会话参与零容忍门禁。"""
    path = state_file("iquant_preopen_status")
    if not path.is_file():
        return None
    cfg = load_config("iquant_preopen")
    if cfg.get("enabled") is not True:
        return None
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if raw.get("source") != "iquant_preopen" or raw.get("status") != "ok":
        return None
    if raw.get("calendar", {}).get("session") not in ("pre_open", "trading"):
        return None
    dims = raw["dimensions"]
    values = {
        "initialization": _initialization(dims.get("bis_init", {}), cfg),
        "channel_missing": _channels(dims.get("trade_channels", {}), cfg),
    }
    points = {k: {"value": n, "limit": 0} for k, n in values.items() if n is not None}
    return {"checked_at": raw["checked_at"], **points} if points else None
