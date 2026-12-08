"""核心服务按已证实业务键读取授权业务库的当前快照。"""
from datetime import date, datetime
from decimal import Decimal
from textwrap import dedent

from yaml import YAMLError

from ai_ops.config import load_config
from ai_ops.engine.db import query_readonly_snapshot, readonly_sql_preview

_QUERIES = {
    "clear": """
        SELECT id, bond_code, calc_date
        FROM bond_daily_indicator
        WHERE bond_code = :bond AND calc_date = :day
        ORDER BY id LIMIT 21
    """,
    "front": """
        SELECT id, bond_code, update_time, total_order_qty, total_order_count
        FROM auto_sample_bond_summary_quotes
        WHERE bond_code = :bond AND update_time = :day
        ORDER BY id LIMIT 21
    """,
}
_TABLES = {"clear": "BOND_DAILY_INDICATOR", "front": "AUTO_SAMPLE_BOND_SUMMARY_QUOTES"}


def snapshot(entry, bond, day):
    service = entry["service"]
    table = _TABLES[service]
    sql = dedent(_QUERIES[service]).strip()
    params = {"bond": bond or None, "day": (int(day) if service == "clear" else day) if day else None}
    display = {"query": readonly_sql_preview(sql, params)}
    if not (bond and day):
        return {**display, "status": "not_run", "message": f"缺少同次债券代码或处理日期，暂不能限定 {table} 的查询条件。"}
    try:
        config = load_config("iquant_core_db").get(service)
    except (OSError, ValueError, YAMLError):
        return {**display, "status": "error", "error": "无法读取核心服务只读配置。"}
    if not isinstance(config, dict) or config.get("enabled") is not True:
        return {**display, "status": "not_configured", "message": f"{table} 的只读连接尚未启用。"}
    if config.get("environment") != entry["env"] or config.get("log_file") != entry.file.name:
        return {**display, "status": "not_run", "message": "当前只有其他环境或实例的只读授权，请核对日志与数据源的对应关系。"}
    try:
        cols, rows = query_readonly_snapshot(sql, params, config)
    except Exception:
        return {**display, "status": "error", "error": f"只读查询 {table} 失败，请核对连接、schema 和表权限。"}
    count = "至少 21 条，显示前 20 条" if len(rows) > 20 else f"{len(rows)} 条"
    return {**display, "status": "ok", "message": f"当前 {table} 按债券 {bond}、日期 {day} 匹配 {count}。",
            "cols": cols, "rows": [[str(value) if isinstance(value, (date, datetime, Decimal)) else value
                                   for value in row] for row in rows[:20]]}
