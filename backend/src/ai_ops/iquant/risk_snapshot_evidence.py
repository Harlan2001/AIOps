"""风控结果库只读快照：诊断时自动查询 RISK_RESULT 当前记录。

在 BIS 缺参（instId）场景下，从同 trace 的 risk 请求关联证据中
提取 result_id，自动查询 risk.risk_result 获取 trade_part 当前值。
"""
from datetime import date

from yaml import YAMLError

from ai_ops.config import load_config
from ai_ops.store.readonly import (
    query_readonly_snapshot,
    readonly_sql_preview,
    snapshot_failure,
    snapshot_result,
    snapshot_target,
)

_RISK_SQL = """
SELECT result_id, order_id, trade_id, trade_part
FROM risk.risk_result
WHERE result_id = :result_id
LIMIT 1
"""


def check(rule_id, related_evidence, environment=None):
    """对 BIS 缺参 instId 场景自动查询风控结果当前快照。

    从 related_evidence 中提取同 trace 的 risk 请求关联证据，
    从中获取 result_id，然后查询 risk.risk_result。

    返回 evidence 列表（诊断时自动附加到结果中）。
    """
    if rule_id != "iquant_log_bis_missing_request_parameter":
        return []

    # 从关联日志中提取 result_id
    result_ids = _extract_result_ids(related_evidence)
    if not result_ids:
        return [{
            "id": "risk_snapshot", "title": "风控结果当前记录",
            "kind": "sql_check", "primary": False,
            "r": {"status": "not_run",
                  "message": "未从关联日志中找到 resultId，无法查询风控结果。"
                         "接入风控日志后平台可自动提取。"},
        }]

    try:
        cfg = load_config("iquant_risk_db")
    except (OSError, ValueError, YAMLError) as e:
        return [{"id": "risk_snapshot", "title": "风控结果当前记录",
                 "kind": "sql_check", "primary": False,
                 "r": {"status": "error",
                       "error": f"无法读取风控库只读配置（{type(e).__name__}）。"}}]

    target = snapshot_target(cfg, "risk.risk_result", environment)
    ev = {"id": "risk_snapshot", "title": "风控结果当前记录",
          "kind": "sql_check", "primary": False}

    # 生成 SQL 预览
    params = {"result_id": result_ids[0]}
    preview = readonly_sql_preview(_RISK_SQL, params)
    ev["r"] = {"target": target, "query": preview}

    if cfg.get("enabled") is not True:
        ev["r"].update(status="not_configured",
                       message="平台风控库只读连接未启用。配置 config/iquant_risk_db.yaml 后诊断可自动查询。")
        return [ev]

    if not environment or cfg.get("environment") != environment:
        ev["r"].update(status="not_run",
                       message=f"风控库连接指向 {cfg.get('environment')} 环境，"
                              f"本次报错来自 {environment} 环境，未匹配。")
        return [ev]

    try:
        cols, rows = query_readonly_snapshot(_RISK_SQL, params, cfg)
    except Exception as error:
        ev["r"].update(snapshot_failure(error))
        return [ev]

    values = [[v.isoformat() if isinstance(v, date) else v for v in row]
              for row in rows]
    result_info = snapshot_result(rows, 1)
    ev["r"].update(result_info, status="ok", cols=cols, rows=values,
                   message=f"按 resultId={params['result_id']} 查询 RISK_RESULT，"
                          f"匹配 {result_info['matched']} 条。")
    return [ev]


def _extract_result_ids(related_evidence):
    """从关联日志证据中提取所有可用的 result_id。"""
    ids = []
    for item in related_evidence:
        rows = (item.get("r") or {}).get("rows") or []
        for row in rows:
            if len(row) >= 2 and "resultId" in str(row[0]):
                ids.append(str(row[1]))
    return list(dict.fromkeys(ids))  # 保持顺序去重