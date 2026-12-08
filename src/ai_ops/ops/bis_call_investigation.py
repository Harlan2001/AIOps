"""运维脚本：查证 BIS 缺参的历史调用与候选风控结果。"""
from yaml import YAMLError

from ai_ops.config import load_config
from ai_ops.engine import bis_call_analysis, bis_parameter_evidence
from ai_ops.engine.db import query_readonly_snapshot, readonly_sql_preview

_RISK_SQL = """
SELECT result_id, order_id, trade_id, trade_part
FROM risk_result
WHERE result_id IN ({bindings})
ORDER BY result_id
"""
_BIS_MASTER_SQL = {
    "inst_id": "SELECT inst_id, party_id FROM t_bank_party_info WHERE inst_id = :code LIMIT 2",
    "party_id": "SELECT inst_id, party_id FROM t_bank_party_info WHERE party_id = :code LIMIT 2",
}
_STATE_LABELS = {"unknown": "缺少证据", "null": "NULL", "empty": "空字符串", "value": "有值",
                 "missing": "未携带", "ambiguous": "存在冲突"}


def _step(title, status, detail):
    return {"title": title, "status": status, "detail": detail}


def _risk_snapshot(candidates, sql, params):
    if not candidates:
        return _step("核对风控库当前记录", "not_run", "历史回包中暂无可用的结果主键。"), []
    try:
        cfg = load_config("iquant_risk_db")
    except (OSError, ValueError, YAMLError):
        return _step("核对风控库当前记录", "error", "无法读取风控库只读配置。"), []
    if cfg.get("enabled") is not True:
        return _step("核对风控库当前记录", "not_run",
                     "风控库只读取证未启用。已保留历史候选 resultId，可申请只读权限后按主键复查。"), []

    try:
        cols, rows = query_readonly_snapshot(sql, params, cfg)
    except Exception:
        return _step("核对风控库当前记录", "error", "只读查询失败，请核对连接和 RISK_RESULT 表的读取权限。"), []

    snapshot = {}
    empty = 0
    for row in rows:
        entry = dict(zip(cols, row))
        trade_part = entry["trade_part"]
        if trade_part is None:
            state = "NULL"
        elif not str(trade_part).strip():
            state = "空白"
        else:
            state = "有值"
        empty += state != "有值"
        snapshot[str(entry["result_id"])] = {
            "result_id": str(entry["result_id"]), "order_id": str(entry.get("order_id") or ""),
            "trade_id": str(entry.get("trade_id") or ""),
            "state": state, "trade_part": str(trade_part)[:160] if trade_part is not None else None,
        }
    results = [snapshot.get(row["result_id"], {**row, "state": "未查到", "trade_part": None})
               for row in candidates]
    return _step("核对风控库当前记录", "ok",
                 f"按 {len(params)} 个 resultId 查询当前 RISK_RESULT，匹配 {len(rows)} 条，"
                 f"其中 {empty} 条的 TRADE_PART 为 NULL 或空白。"
                 "当前快照需与报错时的出站日志或审计对照。"), results


def _institution(parameter, lookup):
    title = "核验 BIS 机构主数据"
    if parameter.get("no_counterparty"):
        return _step(title, "not_run",
                     f"原单据允许无对手方且无机构标识（{parameter['order_source']}）。"), None
    if not lookup:
        return _step(title, "not_run", "需先锁定触发记录，并取得同一订单或成交的机构标识。"), None
    identity = parameter["identity"]
    try:
        cfg = load_config("iquant_bis_db")
    except (OSError, ValueError, YAMLError):
        return _step(title, "error", "无法读取 BIS 只读配置。"), None
    if cfg.get("enabled") is not True:
        return _step(title, "not_run", "已取得订单的机构标识，仍需授权读取 BIS 机构主数据。"), None
    try:
        _, rows = query_readonly_snapshot(*lookup, cfg)
    except Exception:
        return _step(title, "error", "BIS 只读查询失败，请核对连接和机构主数据表的读取权限。"), None
    if len(rows) != 1:
        detail = "未查到机构映射。" if not rows else "匹配到多条机构记录，机构映射待核实。"
        return _step(title, "not_run", detail), None
    inst_id, party_id = rows[0]
    matched = inst_id if identity["kind"] == "inst_id" else party_id
    if (matched != identity["code"] or not isinstance(inst_id, str)
            or len(inst_id) != 21 or not inst_id.isascii() or not inst_id.isalnum()):
        return _step(title, "not_run", "主数据记录未提供一致的 21 位机构码。"), None
    return _step(title, "ok", "已用订单记录里的机构标识查到唯一的 21 位机构码。"), {
        "inst_id": inst_id, "order_source": identity["source"],
        "lookup_field": identity["kind"].upper(), "lookup_value": identity["code"],
        "source": "BIS 当前 T_BANK_PARTY_INFO",
    }


def _record_keys(row):
    return " · ".join(f"{label} {row[key]}" for label, key in (
        ("resultId", "result_id"), ("订单号", "order_id"), ("成交号", "trade_id"),
    ) if row.get(key))


def _risk_lookup(db_step, sql, params):
    """生成当前快照的手工核查查询；实际执行仍使用单独的参数绑定。"""
    if not params or not all(isinstance(value, str) and bis_call_analysis.BUSINESS_ID.fullmatch(value)
                             for value in params.values()):
        return None
    return {**db_step, "sql": readonly_sql_preview(sql, params)["sql"]}


def _handoff(case, outcome, call_id, db_step):
    cause = outcome["cause"]
    lines = ["BIS 缺 instId 运维取证单",
             f"环境 {case.get('environment') or '待确认'}",
             f"报错时间 {case.get('error_time') or '待确认'}",
             f"链路 ID {case['trace']}",
             f"子调用标识 {call_id or '待确认'}",
             f"接口 GET {bis_call_analysis.BIS_PATH}",
             f"当前定位 {cause['title']}。{cause['detail']}",
             f"建议联系 {cause['team']}",
             f"下一步 {outcome['next_action']}"]
    if case.get("impact"):
        lines.append(case["impact"])
    if case["calls"]:
        lines.extend(["", "调用日志"])
        lines.extend(f"- {row['time']} {row['service']} {row['request']} · {row['source'] or '提交日志'}"
                     for row in case["calls"])
    if case.get("risk_response_source"):
        lines.append(f"- 风控原回包 · {case['risk_response_source']}")
    if record := outcome["record"]:
        lines.extend(["", f"触发记录 {_record_keys(record)} · {record['source']}"])
    elif outcome["candidates"]:
        lines.extend(["", f"历史回包候选记录（{len(outcome['candidates'])} 条，触发记录待确认）"])
        lines.extend(f"- {_record_keys(row)}" for row in outcome["candidates"])
    observed = [row for row in outcome["parameter_evidence"] if row["state"] != "unknown"]
    if observed:
        lines.extend(["", "报错时的参数证据"])
        lines.extend(f"- {row['label']} {row['value'] or _STATE_LABELS[row['state']]} · {row['source'] or '来源待核实'}"
                     for row in observed)
    lines.extend(["", f"风控当前快照 {db_step['detail']}"])
    if current := outcome["confirmed_snapshot"]:
        value = current["trade_part"] if current["state"] == "有值" else current["state"]
        lines.append(f"- 触发记录当前 TRADE_PART {value}")
    if institution := outcome["institution"]:
        lines.append(f"机构码 {institution['inst_id']} · 原单据 {institution['order_source']} · "
                     f"{institution['source']} {institution['lookup_field']}={institution['lookup_value']}")
    return "\n".join(lines)


def run(call_analysis):
    """核对历史证据、参数传递情况及可选的业务库当前快照。"""
    candidates = call_analysis["candidates"]
    summary = call_analysis["risk_response"]
    try:
        log_config = load_config("iquant_log")
        parameter = bis_parameter_evidence.inspect(log_config.get("parameter_evidence_file"), call_analysis)
    except (OSError, ValueError, YAMLError):
        parameter = {"status": "error", "detail": "无法读取 iQuant 参数取证配置。"}
    record = parameter.get("record")
    linked = " → ".join(f"{row['service']} {row['request']}" for row in call_analysis["calls"])
    steps = [_step("关联调用链", "ok" if summary else "not_run",
                   linked if summary else f"目前日志定位到 {linked or 'BIS 报错'}，完整调用链待核对。")]
    if summary:
        steps.append(_step("解析历史风控回包", "ok",
                           f"回包 {summary['count']} 条，其中 {summary['omitted']} 条未输出 tradePart。"
                           "回包字段需与报错时的原始 TRADE_PART 核对。"))
    else:
        steps.append(_step("解析历史风控回包", "not_run", "未找到与报错唯一对应的风控请求和回包。"))
    steps.append(_step("锁定触发记录", "ok" if record else "not_run",
                       f"同一子调用记录关联到 resultId={record['result_id']}。"
                       if record else "触发记录待核实，可从候选范围和出站业务标识继续查证。"))
    risk_keys = [record] if record else candidates
    risk_params = {f"id_{i}": row["result_id"] for i, row in enumerate(risk_keys)}
    risk_bindings = ",\n    ".join(f":{name}" for name in risk_params)
    risk_sql = _RISK_SQL.format(bindings=f"\n    {risk_bindings}\n")
    db_step, snapshot = _risk_snapshot(risk_keys, risk_sql, risk_params)
    confirmed_snapshot = next((row for row in snapshot if record and row["result_id"] == record["result_id"]), None)
    steps.append(db_step)
    steps.append(_step("比对参数传递", parameter["status"], parameter["detail"]))
    identity = parameter.get("identity")
    institution_lookup = (_BIS_MASTER_SQL[identity["kind"]], {"code": identity["code"]}) if identity else None
    institution_step, institution = _institution(parameter, institution_lookup)
    steps.append(institution_step)
    cause = parameter.get("finding") or {
        "status": "pending", "title": "参数取证未完成", "detail": parameter["detail"],
        "team": "风控调用方运维", "action": "核对取证配置，再调取同一链路的出站或调用前日志。",
    }
    if (cause["status"] == "pending" and cause["team"] == "风控调用方运维"
            and not (record or parameter.get("caller"))
            and not any(row["service"] == "fiims-risk" for row in call_analysis["calls"])):
        cause = {**cause, "team": "BIS 运维",
                 "action": "先按链路 ID 和报错时间查 BIS 入站访问记录，确认上游服务和子调用标识。"}
    next_action = cause["action"]
    if parameter.get("no_counterparty"):
        next_action += " 原单据允许无交易对手，保留业务空值并交接调用证据。"
    elif institution:
        next_action += " 机构码已核验，可在授权范围内验证 BIS 查询。"
    outcome = {
        "trace": call_analysis["trace"], "steps": steps, "candidates": candidates,
        "risk_response_source": call_analysis.get("risk_response_source"),
        "risk_lookup": _risk_lookup(db_step, risk_sql, risk_params),
        "retest_query": call_analysis.get("retest_query"),
        "snapshot": snapshot, "confirmed_snapshot": confirmed_snapshot, "record": record,
        "caller": parameter.get("caller"), "parameter_evidence": parameter.get("evidence", []),
        "institution": institution, "cause": cause, "next_action": next_action,
        "institution_lookup": {**institution_step, "query": readonly_sql_preview(*institution_lookup)}
        if institution_lookup else None,
    }
    outcome["handoff"] = _handoff(call_analysis, outcome, parameter.get("call_id") or call_analysis.get("span"), db_step)
    return outcome
