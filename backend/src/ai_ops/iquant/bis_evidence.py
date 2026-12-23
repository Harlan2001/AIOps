"""固定的 BIS 业务库取证查询。诊断时自动执行，结果表示当前库状态。

覆盖范围：
  - 交易员映射多行 → T_CFETS_TRADER_RELATION 当前记录
  - RDI 文件缺失/导入失败 → T_INIT_TASK 当前导入状态
"""
from datetime import date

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

_RDI_SQL = """
SELECT id, op_date, category_code, task_id, step_id, task_status, step_status,
       error_msg, last_updated_time
FROM {table}
WHERE op_date = :day AND category_code = :category AND task_id = :task
  AND step_id IN ('0', :step)
ORDER BY last_updated_time DESC NULLS LAST, id
LIMIT 21
"""
_TRADER_SQL = """
SELECT id, operator_id, cfets_trader, status
FROM {table}
"""
_CHECKS = {
    "iquant_log_bis_trader_relation_multiple_rows": "交易员映射当前记录",
    "iquant_log_bis_rdi_file_missing": "导入任务当前记录",
    "iquant_log_bis_rdi_table_import_failed": "导入任务当前记录",
}


def check(rule_id, related, *, environment=None, query_database=True):
    """自动执行 BIS 业务库只读查询，返回 evidence 列表。

    未配置连接时降级为 SQL 预览；缺参数时标注待补充。
    """
    title = _CHECKS.get(rule_id)
    if not title:
        return []

    # ---- 交易员映射 / RDI 导入 ----
    ev = {"id": "bis_snapshot", "title": title, "kind": "bis_snapshot", "primary": False}
    binds = (related[0].get("query_keys") or {}) if related else {}
    is_rdi = rule_id in ("iquant_log_bis_rdi_file_missing",
                         "iquant_log_bis_rdi_table_import_failed")
    table = "t_init_task" if is_rdi else "t_cfets_trader_relation"
    try:
        cfg = load_config("iquant_bis_db")
    except (OSError, ValueError, YAMLError) as e:
        ev["r"] = {"status": "error", "error": f"无法读取 BIS 只读连接配置（{type(e).__name__}）。"}
        return [ev]
    qualified = snapshot_table(cfg, table)

    # 先生成 SQL（即使缺少 binds 也生成预览，方便运维人员看到完整 SQL 结构）
    if is_rdi:
        sql, params = _RDI_SQL.format(table=qualified or table), binds
    elif binds:
        sql, params = _trader_query(qualified or table, binds)
    else:
        # 无 binds 时也生成 SQL 预览，保留占位符
        sql = _TRADER_SQL.format(table=qualified or table) + "WHERE operator_id = :operator ORDER BY id LIMIT 21"
        params = {}
    display = {"title": title, "target": snapshot_target(cfg, qualified or table, environment)}
    if sql:
        display["query"] = snapshot_query_plan(sql, params)
    if cfg.get("enabled") is not True:
        ev["r"] = {**display, "status": "not_configured",
                   "message": "BIS 业务库只读取证尚未启用。配置 config/iquant_bis_db.yaml 后可自动查询。"}
        return [ev]
    if not environment or cfg.get("environment") != environment or not qualified:
        ev["r"] = {**display, "status": "not_configured",
                   "message": "BIS 只读配置需匹配报错环境和目标 schema。"}
        return [ev]
    if not binds or not params or display["query"]["missing"]:
        required = "业务日期、任务类别、任务号和步骤号" if is_rdi else "operatorId 或 traderId"
        ev["r"] = {**display, "status": "not_run",
                   "message": f"缺少同次请求或任务的查询条件，请先从授权日志核实{required}。"}
        return [ev]
    if not query_database:
        ev["r"] = {**display, "status": "ready", "message": "可查询当前 BIS 记录。"}
        return [ev]
    try:
        cols, rows = query_readonly_snapshot(sql, params, cfg)
    except Exception as error:
        ev["r"] = {**display, **snapshot_failure(error)}
        return [ev]
    message = ("当前条件至少匹配 21 条，显示前 20 条。" if len(rows) > 20
               else f"当前条件匹配 {len(rows)} 条。")
    if is_rdi and len(rows) <= 20:
        message += _rdi_status(cols, rows, binds["step"])
    values = [[v.isoformat() if isinstance(v, date) else v for v in row] for row in rows[:20]]
    ev["r"] = {**display, **snapshot_result(rows, 20), "status": "ok",
               "cols": cols, "rows": values, "message": message}
    return [ev]


def _trader_query(table, binds):
    """还原源码 operatorId 优先条件（CfetsTraderRelationFacadeImpl 266-277）。

    operatorId 非空时仅按 operator_id 查询（源码第 268-271 行）；
    operatorId 为空且 traderId 非空时才按 cfets_trader 查询（源码第 272-274 行）；
    两者均空时不查（禁止全表复现）。
    不能用 AND 或 OR 扩大/缩小集合——必须按实际生效键复现原查询。
    """
    sql = _TRADER_SQL.format(table=table)
    operator = binds.get("operator")
    trader = binds.get("trader")
    # 未采集到 operatorId 时，不能推断原查询使用了 traderId。
    if operator is None or str(operator).lower() == "null":
        return "", {}
    if str(trader).lower() == "null":
        trader = None
    # operatorId 优先：非空时仅按 operator_id
    if operator:
        return sql + "WHERE operator_id = :value ORDER BY id LIMIT 21", {"value": operator}
    # operatorId 为空且 traderId 非空时才按 cfets_trader
    if trader:
        return sql + "WHERE cfets_trader = :value ORDER BY id LIMIT 21", {"value": trader}
    # 两者均空：不查，禁止全表复现
    return "", {}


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