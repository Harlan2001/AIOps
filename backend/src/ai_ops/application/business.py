"""分平台组装业务证据。只拿完整历史日互比，不把盘中累计与历史全天直接判为超限。"""

from datetime import datetime

from ai_ops.dimple import checks as dimple
from ai_ops.dimple import futures
from ai_ops.iquant import checks as iquant
from ai_ops.iquant.preopen.store import load_snapshot
from ai_ops.store.readonly import cached_counts


def series(name, source, day, rows):
    points = []
    live = None
    state = "missing"
    for date, count in rows:
        date_label = datetime.strptime(date, "%Y%m%d").date().isoformat()
        if date > day or (count is not None and count <= 0):
            raise ValueError
        if date == day:
            live = count
            state = "available" if count else "review"
        else:
            points.append(dict(day=date_label, count=count))
    result = dict(name=name, source=source, state=state, today=live, history=points)
    if len(points) == 8 and all(p["count"] for p in points):
        average = sum(p["count"] for p in points[1:]) / 7
        latest = points[0]["count"]
        result.update(
            average=round(average, 2),
            difference=round(latest - average, 2),
            percent=round((latest / average - 1) * 100, 1),
        )
    return result


def tech(day, snapshot):
    stamp = (snapshot or {}).get("checked_at", "")
    fresh = stamp[:10].replace("-", "") == day and snapshot.get("status") == "ok"
    checks = []
    for key, name in [
        ("core_services", "核心服务"),
        ("bis_init", "初始化任务"),
        ("trade_channels", "交易通道"),
    ]:
        dim = snapshot.get("dimensions", {}).get(key, {}) if fresh else {}
        status = {"pass": "normal", "fail": "alert"}.get(dim.get("state"), "unknown")
        if (
            key == "trade_channels"
            and status == "normal"
            and any(
                row.get("session_status") == "evidence_unavailable"
                for row in dim.get("channels", [])
            )
        ):
            status = "unknown"
        checks.append(
            dict(
                key=key,
                name=name,
                phase="pre",
                source="盘前快照",
                value=stamp or None,
                state=status,
                note="仅代表上次检查时点，详见下方服务与会话明细",
            )
        )
    return checks


def read(platform, stamp):
    day = stamp.strftime("%Y%m%d")
    result = dict(checked_at=stamp.isoformat(), checks=[], series=[], failed=[])
    try:
        result["checks"] = dimple.read(day) if platform == "dimple" else tech(day, load_snapshot())
    except Exception:
        result["failed"].append("业务检查")
    for key, name in ({"futures": "期货"} if platform == "dimple" else iquant.PRODUCTS).items():
        try:
            if platform == "dimple":
                current = futures.summary()
                rows = dimple.trades(day)
                if current["status"] == "available":
                    rows.insert(0, (day, current["count"]))
                item = series(name, "tt_ftr_match / tc_his_ftr_match", day, rows)
                if current["status"] != "available":
                    item["state"] = current["status"]
            else:
                item = series(
                    name, f"t_{key}_deals / t_his_{key}_deals", day, iquant.trades(day, key)
                )
            result["series"].append(item)
        except Exception:
            result["failed"].append(name)
    return result


_cached = {p: cached_counts(lambda stamp, p=p: read(p, stamp)) for p in ("dimple", "iquant")}


def summary(platform):
    result = _cached[platform]()
    if platform == "iquant" and not result.get("failed"):
        try:
            result["checks"] = tech(result["checked_at"][:10].replace("-", ""), load_snapshot())
        except (OSError, ValueError):
            result["checks"] = []
            result["failed"] = ["技术快照"]
    return result
