"""固定的 BIS 业务库取证查询。查询结果表示当前库状态。"""
from datetime import date

from yaml import YAMLError

from ai_ops.config import load_config
from ai_ops.engine.db import query_readonly_snapshot, readonly_sql_preview

_RDI_SQL = """
SELECT id, op_date, category_code, task_id, step_id, task_status, step_status,
       error_msg, last_updated_time
FROM t_init_task
WHERE op_date = :day AND category_code = :category AND task_id = :task
  AND step_id IN ('0', :step)
ORDER BY last_updated_time DESC NULLS LAST, id
LIMIT 21
"""
_TRADER_SQL = """
SELECT id, operator_id, cfets_trader, status
FROM t_cfets_trader_relation
"""
_CHECKS = {
    "iquant_log_bis_trader_relation_multiple_rows": "交易员映射当前记录",
    "iquant_log_bis_rdi_file_missing": "导入任务当前记录",
}


def check(rule_id, related):
    title = _CHECKS.get(rule_id)
    if not title:
        return []
    ev = {"id": "bis_snapshot", "title": title, "kind": "bis_snapshot", "primary": False}
    binds = (related[0].get("query_keys") or {}) if related else {}
    if rule_id == "iquant_log_bis_rdi_file_missing":
        sql, params = _RDI_SQL, binds
    elif binds:
        sql, params = _trader_query(binds)
    else:
        sql, params = "", {}
    display = {"query": readonly_sql_preview(sql, params)} if sql else {}
    try:
        cfg = load_config("iquant_bis_db")
    except (OSError, ValueError, YAMLError) as e:
        ev["r"] = {**display, "status": "error", "error": f"无法读取 BIS 只读连接配置（{type(e).__name__}）。"}
        return [ev]
    if cfg.get("enabled") is not True:
        ev["r"] = {**display, "status": "not_configured", "message": "BIS 业务库只读取证尚未启用。"}
        return [ev]
    if not binds:
        ev["r"] = {**display, "status": "not_run", "message": "缺少同一请求或任务的日志，无法确定查询范围。"}
        return [ev]
    try:
        cols, rows = query_readonly_snapshot(sql, params, cfg)
    except Exception:
        ev["r"] = {**display, "status": "error", "error": "BIS 只读查询失败，请核对连接、表权限和数据库日志。"}
        return [ev]
    message = ("当前条件至少匹配 21 条，显示前 20 条。" if len(rows) > 20
               else f"当前条件匹配 {len(rows)} 条。")
    if rule_id == "iquant_log_bis_rdi_file_missing" and len(rows) <= 20:
        message += _rdi_status(cols, rows, binds["step"])
    values = [[v.isoformat() if isinstance(v, date) else v for v in row] for row in rows[:20]]
    ev["r"] = {**display, "status": "ok", "cols": cols, "rows": values, "message": message}
    return [ev]


def _trader_query(binds):
    # 沿用 BIS 源码的条件顺序：优先 operatorId，其次 traderId。双空参时只做限行核查。
    if operator := binds["operator"]:
        return _TRADER_SQL + "WHERE operator_id = :value ORDER BY id LIMIT 21", {"value": operator}
    if trader := binds["trader"]:
        return _TRADER_SQL + "WHERE cfets_trader = :value ORDER BY id LIMIT 21", {"value": trader}
    return _TRADER_SQL + "ORDER BY id LIMIT 21", {}


def _rdi_status(cols, rows, step):
    records = [dict(zip(cols, row)) for row in rows]
    tasks = [row for row in records if str(row.get("step_id")) == "0"]
    steps = [row for row in records if str(row.get("step_id")) == step]
    labels = {"-1": "失败", "0": "未执行", "1": "执行中", "2": "成功"}
    status = ""
    if len(tasks) == 1 and tasks[0].get("task_status") is not None:
        code = str(tasks[0]["task_status"])
        status += f"当前任务状态为 {labels.get(code, code)}。"
    if len(steps) == 1 and steps[0].get("step_status") is not None:
        status += f"当前步骤状态为 {steps[0]['step_status']}。"
    return status
