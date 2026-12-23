"""品种分别核对回报条数、正常标志和非空唯一成交号。"""

from ai_ops.config import load_config
from ai_ops.store.readonly import query_readonly_snapshot

PRODUCTS = {"bond": "现券", "repo": "回购", "swap": "利率互换"}


def trades(day, product):
    cfg = load_config("iquant_bond_db", required=True)
    if not cfg.get("enabled") or product not in PRODUCTS:
        raise ValueError
    fields = """trade_date,COUNT(*),COUNT(DISTINCT CASE WHEN exec_type='F'
        THEN NULLIF(TRIM(exec_id),'') END),SUM(CASE WHEN exec_type='F' THEN 1 ELSE 0 END)"""
    sql = f"""SELECT {fields} FROM bond.t_{product}_deals WHERE trade_date=:day GROUP BY trade_date
     UNION ALL SELECT * FROM (SELECT {fields} FROM bond.t_his_{product}_deals
       WHERE trade_date<:day AND trade_date ~ '^[0-9]{{8}}$' GROUP BY trade_date ORDER BY trade_date DESC LIMIT 8) old
       ORDER BY trade_date DESC"""
    rows = query_readonly_snapshot(sql, {"day": day}, cfg)[1]
    return [
        (date, total if total == unique == normal and total > 0 else None)
        for date, total, unique, normal in rows
    ]
