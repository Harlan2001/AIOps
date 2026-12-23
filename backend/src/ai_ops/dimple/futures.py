"""期货成交明细旁证。两张表各自按完整主键唯一，不合并，不按成交号去重。"""

from datetime import datetime

from ai_ops.config import load_config
from ai_ops.store.readonly import cached_counts, query_readonly_snapshot

# 当日表盘后会清空。历史只取上一交易日，不能用它填补当日空结果。
_SQL = """
SELECT days.active_day, days.previous_day,
    (SELECT COUNT(*) FROM dimple.tt_ftr_match WHERE trade_date = days.active_day),
    (SELECT COUNT(*) FROM dimple.tc_his_ftr_match WHERE trade_date = days.previous_day)
FROM (
    SELECT MAX(trade_date) AS active_day, MIN(trade_date) AS previous_day
    FROM (SELECT trade_date FROM dimple.tt_trade_date ORDER BY trade_date DESC LIMIT 2) dates
    HAVING COUNT(*) = 2
) days
"""


def _read(now):
    stamp = now.isoformat()
    _, rows = query_readonly_snapshot(_SQL, {}, load_config("db", required=True))
    if not rows:
        return {"status": "missing", "checked_at": stamp}
    active, previous, live, archived = rows[0]
    day = datetime.strptime(active, "%Y%m%d").date()
    prior = datetime.strptime(previous, "%Y%m%d").date()
    if prior >= day or min(live, archived) < 0:
        raise ValueError("交易日或明细计数无效")
    result = {
        "checked_at": stamp,
        "status": "missing",
        "day": day.isoformat(),
        "previous_day": prior.isoformat(),
    }
    if day != now.date():
        result["status"] = "day_mismatch"
    elif live:
        result.update(status="available", count=live)
    if archived:
        result["previous_count"] = archived
    return result


summary = cached_counts(_read)
