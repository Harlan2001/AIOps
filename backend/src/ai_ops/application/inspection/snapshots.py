"""读取固定平台的业务快照，不透传未登记字段。"""

import json
from datetime import datetime

from yaml import YAMLError

from ai_ops import paths
from ai_ops.application import Unavailable
from ai_ops.iquant.preopen.metrics import preopen_metrics

from . import replay
from .rules import METRICS, SHANGHAI, baseline, valid_number


def _phase(raw: dict, keys: tuple[str, ...]) -> dict:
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
        if not isinstance(item, dict) or not valid_number(item.get("value")):
            raise ValueError
        if any(item.get(k) is not None and not valid_number(item[k]) for k in ("limit", "average")):
            raise ValueError
        if band := baseline(item):
            bands[key] = band
        items[key] = {
            k: item[k] for k in ("value", "average", "limit") if valid_number(item.get(k))
        }
    phase = {"checked_at": stamp.isoformat(), "metrics": items}
    if bands:
        phase["bands"] = bands
    return phase


def _without_business_file(platform):
    pre = preopen_metrics() if platform == "iquant" else None
    if not pre:
        return {"platform": platform, "phases": {}, "source": "missing"}
    phase = _phase(pre, METRICS["pre"])
    phase["origin"] = "iquant_preopen"
    return {"platform": platform, "phases": {"pre": phase}, "source": "snapshot"}


def read_snapshot(platform: str, *, replay_at: datetime | None = None) -> dict:
    """各时段单独记录采集时间，避免拿昨天的清算结果当今天的告警。"""
    if platform not in ("iquant", "dimple"):
        raise ValueError("无效平台")
    path = paths.state_file(platform + "_business_checks")
    try:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return _without_business_file(platform)
        if not isinstance(data, dict) or data.get("platform") != platform:
            raise ValueError
        source = data.get("source", "snapshot")
        if source not in ("snapshot", "mock"):
            raise ValueError
        phases = {}
        for name, keys in METRICS.items():
            if name not in data:
                continue
            phases[name] = _phase(data[name], keys)
        result = {"platform": platform, "phases": phases, "source": source}
        if source == "mock" and "mock_events" in data and replay_at is not None:
            try:
                result["log_replay"] = replay.replay(data["mock_events"], replay_at, platform)
            except (ValueError, TypeError, KeyError, OverflowError):
                result["log_replay"] = {"invalid": True}
        return result
    except (
        ValueError,
        OSError,
        TypeError,
        KeyError,
        OverflowError,
        RecursionError,
        AttributeError,
        YAMLError,
    ) as exc:
        raise Unavailable("业务巡检快照不可用，请核对平台、时间和指标格式") from exc
