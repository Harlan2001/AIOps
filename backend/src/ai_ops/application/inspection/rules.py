"""固定指标口径与纯判断规则，无文件访问或事件状态写入。"""

import math
from datetime import datetime, timedelta, timezone

SHANGHAI = timezone(timedelta(hours=8))
METRICS = {
    "pre": ("initialization", "board_missing", "channel_missing"),
    "live": ("volume", "frequency", "novel", "failures"),
    "post": ("daily_volume", "clearing", "unmatched"),
}


def valid_number(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def baseline(item) -> dict | None:
    """同期区间只作独立提示，不能替代业务上限或证明恢复。"""
    samples = item.get("baseline")
    pct = item.get("band_pct")
    if samples is None and pct is None:
        return None
    if (
        not isinstance(samples, list)
        or len(samples) > 60
        or any(not valid_number(n) or n > 10**12 for n in samples)
        or not valid_number(pct)
        or not 0 < pct <= 100
    ):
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
    return {
        "direction": direction,
        "mean": mean,
        "low": low,
        "high": high,
        "size": len(samples),
        "text": f"{label} · {len(samples)} 个样本均值 {mean:g}，参考区间 {low:g} 至 {high:g}",
    }


GUIDES = {
    "board_missing": ("看板缺项", "项", "逐项对照预期清单与发布记录，区分未生成和未发布。"),
    "volume": ("交易量超限", "笔", "核对同一时点的成交汇总，按成交编号排查重复上报。"),
    "clearing": ("清算超时", "分钟", "核对清算启动时间与批次完成记录，定位未完成批次。"),
}


def judge(point: dict | None, stamp: datetime | None, now: datetime, *, key=None) -> dict:
    if not point or stamp is None:
        return {"status": "missing"}
    if stamp > now + timedelta(minutes=1):
        return {"status": "invalid"}
    if stamp.date() != now.date():
        return {"status": "stale"}
    # 近五分钟窗口已经完全滑出时，旧频次不能代表当前窗口。
    if key == "frequency" and now - stamp >= timedelta(minutes=5):
        return {"status": "stale"}
    if "limit" not in point:
        return {"status": "unconfigured"}
    delta = point["value"] - point["limit"]
    return {"status": "alert" if delta > 0 else "normal", "delta": delta}
