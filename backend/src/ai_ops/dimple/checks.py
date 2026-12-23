"""Dimple 交易日、异常类计数和结算前检查旁证。"""

from ai_ops.config import load_config
from ai_ops.dimple.observations import CLOCKS
from ai_ops.engine.error_records import SOURCES, date_col_of
from ai_ops.store.readonly import query_readonly_snapshot


def read(day):
    cfg = load_config("db", required=True)

    def rows(sql):
        return query_readonly_snapshot(sql, {"day": day} if ":day" in sql else {}, cfg)[1]

    active = rows("SELECT MAX(trade_date) FROM dimple.tt_trade_date")[0][0]
    result = [
        dict(
            key="init",
            phase="pre",
            name="交易日期初始化",
            source="tt_trade_date",
            value=active,
            state="normal" if active == day else "unknown",
            note="最新业务日应等于查询日，非交易日不推断故障",
        )
    ]
    if active == day:
        fields = []
        for name in CLOCKS:
            src = SOURCES[name]
            column = date_col_of(src, False) or "(SELECT MAX(trade_date) FROM dimple.tt_trade_date)"
            fields.append(f"(SELECT COUNT(*) FROM dimple.{src.today} WHERE {column}=:day)")
        values = rows("SELECT " + ",".join(fields))[0]
        result.extend(
            dict(
                key=name,
                phase="live",
                name=SOURCES[name].label,
                source=SOURCES[name].today,
                value=n,
                state="alert" if n else "normal",
                note="当日异常表记录数，大于 0 提醒，空表仅代表未发现记录",
            )
            for name, n in zip(CLOCKS, values)
        )
    for table, date_col, text_col, label in [
        ("tp_data_check_log", "check_date", "err_desc", "数据检查"),
        ("tc_his_flow_control", "clear_date", "err_msg", "结算流程"),
    ]:
        total, errors = rows(
            f"SELECT COUNT(*),COUNT(NULLIF(TRIM({text_col}),'')) FROM dimple.{table} WHERE {date_col}=:day"
        )[0]
        result.append(
            dict(
                key=table,
                phase="post",
                name=label,
                source=table,
                value=errors if total else None,
                state="review" if errors else "unknown",
                note=f"共 {total} 条，显示非空提示数，无批次完成标志，不能判断清算成功或耗时",
            )
        )
    return result


def trades(day):
    return query_readonly_snapshot(
        """SELECT trade_date,COUNT(*) FROM dimple.tc_his_ftr_match
       WHERE trade_date<:day GROUP BY trade_date ORDER BY trade_date DESC LIMIT 8""",
        {"day": day},
        load_config("db", required=True),
    )[1]
