"""现券成交回报汇总。只读本机构的现券表，行情、风控和委托均不计入。"""

from datetime import datetime

from ai_ops.config import load_config
from ai_ops.store.readonly import cached_counts, query_readonly_snapshot

# F 为正常成交，修改和撤销可能影响原记录。在未能串起订正链时不推算净笔数。
_SQL = """
SELECT trade_date, COUNT(*),
    COUNT(DISTINCT CASE WHEN exec_type = 'F' THEN NULLIF(TRIM(exec_id), '') END),
    SUM(CASE WHEN exec_type = 'F' THEN 1 ELSE 0 END)
FROM bond.t_bond_deals WHERE trade_date = :today GROUP BY trade_date
UNION ALL
SELECT trade_date, COUNT(*),
    COUNT(DISTINCT CASE WHEN exec_type = 'F' THEN NULLIF(TRIM(exec_id), '') END),
    SUM(CASE WHEN exec_type = 'F' THEN 1 ELSE 0 END)
FROM bond.t_his_bond_deals
WHERE trade_date = (SELECT MAX(trade_date) FROM bond.t_his_bond_deals
    WHERE trade_date < :today AND trade_date ~ '^[0-9]{8}$')
GROUP BY trade_date
"""


def _read(now):
    cfg = load_config("iquant_bond_db", required=True)
    if cfg.get("enabled") is not True:
        raise PermissionError("现券只读查询未启用")
    today = now.strftime("%Y%m%d")
    _, rows = query_readonly_snapshot(_SQL, {"today": today}, cfg)
    result = {"checked_at": now.isoformat(), "day": now.date().isoformat(), "status": "missing"}
    for day, total, unique_ids, normal in rows:
        date = datetime.strptime(day, "%Y%m%d").date()
        if date > now.date():
            raise ValueError("成交日期超出查询范围")
        complete = total == unique_ids == normal and total > 0
        if day == today:
            if complete:
                result.update(status="available", count=total)
            else:
                result["status"] = "review"
        else:
            result["previous_day"] = date.isoformat()
            if complete:
                result["previous_count"] = total
            else:
                result["previous_review"] = True
    return result


summary = cached_counts(_read)
