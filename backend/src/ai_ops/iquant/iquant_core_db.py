"""核心服务按已证实业务键读取授权业务库的当前快照。"""
from datetime import date, datetime
from decimal import Decimal
from textwrap import dedent

from yaml import YAMLError

from ai_ops.config import load_config
from ai_ops.store.readonly import (
    query_readonly_snapshot,
    snapshot_failure,
    snapshot_query_plan,
    snapshot_result,
    snapshot_table,
    snapshot_target,
)

_QUERIES = {
    "clear": """
        SELECT id, bond_code, calc_date
        FROM {table}
        WHERE bond_code = :bond AND calc_date = :day
        ORDER BY id LIMIT 21
    """,
    "front": """
        SELECT id, bond_code, update_time, total_order_qty, total_order_count
        FROM {table}
        WHERE bond_code = :bond AND update_time = :day
        ORDER BY id LIMIT 21
    """,
}
_TABLES = {"clear": "bond_daily_indicator", "front": "auto_sample_bond_summary_quotes"}
_TITLES = {"clear": "查询债券日度指标", "front": "查询行情汇总记录"}


def snapshot(entry, bond, day, *, query_database=True):
    service = entry["service"]
    table = _TABLES[service]
    params = {"bond": bond or None, "day": (int(day) if service == "clear" else day) if day else None}
    display = {"title": _TITLES[service]}
    try:
        config = load_config("iquant_core_db").get(service)
    except (OSError, ValueError, YAMLError):
        return {**display, "status": "error", "error": "无法读取核心服务只读配置。"}
    config = config if isinstance(config, dict) else {}
    qualified = snapshot_table(config, table)
    sql = dedent(_QUERIES[service]).format(table=qualified or table).strip()
    if service == "clear" and config.get("id_column") == "indi_id":
        sql = sql.replace("SELECT id,", "SELECT indi_id AS id,").replace("ORDER BY id", "ORDER BY indi_id")
    display.update(query=snapshot_query_plan(sql, params),
                   target=snapshot_target(config, qualified or table, entry["env"]))
    if not (bond and day):
        return {**display, "status": "not_run", "message": f"缺少同次债券代码或处理日期，暂不能限定 {table} 的查询条件。"}
    if config.get("enabled") is not True:
        return {**display, "status": "not_configured", "message": f"{table} 的只读连接尚未启用。"}
    if config.get("environment") != entry["env"] or config.get("log_file") != entry.file.name:
        return {**display, "status": "not_run", "message": "当前只有其他环境或实例的只读授权，请核对日志与数据源的对应关系。"}
    if not qualified:
        return {**display, "status": "not_configured", "message": "服务库缺少有效的已授权 schema。"}
    if not query_database:
        return {**display, "status": "ready", "message": "可按已定位的债券和日期查询当前记录。"}
    try:
        cols, rows = query_readonly_snapshot(sql, params, config)
    except Exception as error:
        return {**display, **snapshot_failure(error)}
    count = "至少 21 条，显示前 20 条" if len(rows) > 20 else f"{len(rows)} 条"
    return {**display, **snapshot_result(rows, 20), "status": "ok",
            "message": f"当前 {table} 按债券 {bond}、日期 {day} 匹配 {count}。",
            "cols": cols, "rows": [[str(value) if isinstance(value, (date, datetime, Decimal)) else value
                                   for value in row] for row in rows[:20]]}
