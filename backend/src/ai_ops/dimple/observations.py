"""按交易初始化日读取五类委托、风控与合规记录，只使用注册表中的表列。"""

from ai_ops.config import load_config
from ai_ops.engine.error_records import SOURCES, date_col_of, key_cols_of
from ai_ops.store.readonly import query_readonly_snapshot

CLOCKS = {
    "ftr_err": "order_time",
    "quote_err": "order_time",
    "alarm": "alarm_time",
    "quote_alarm": "risk_time",
    "rule_alarm": "alarm_time",
}


def collect(day, emit):
    cfg = load_config("db", required=True)
    _, rows = query_readonly_snapshot("SELECT MAX(trade_date) FROM dimple.tt_trade_date", {}, cfg)
    if not rows or rows[0][0] != day:
        return [dict(name="交易日初始化", state="日期不符或未初始化")]
    status = []
    for name, clock in CLOCKS.items():
        src = SOURCES[name]
        keys = key_cols_of(src, False)
        col = date_col_of(src, False) or "(SELECT MAX(trade_date) FROM dimple.tt_trade_date)"
        sql = f"""SELECT {clock},{src.text_col},{",".join(keys)} FROM dimple.{src.today}
                WHERE {col}=:day ORDER BY {clock} DESC,{",".join(keys)} LIMIT 501"""
        try:
            _, rows = query_readonly_snapshot(sql, {"day": day}, cfg)
            for stamp, message, *key in rows[:500]:
                emit(name, src.label, stamp, message or "无错误说明", key)
            status.append(
                dict(
                    name=src.label,
                    state="仅最近500条" if len(rows) > 500 else "已读取",
                    count=min(500, len(rows)),
                )
            )
        except Exception:
            status.append(dict(name=src.label, state="读取失败"))
    return status
