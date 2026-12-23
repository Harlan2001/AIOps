"""运维脚本：查证 BIS 缺参的历史调用与候选风控结果。"""
from yaml import YAMLError

from ai_ops.config import load_config
from ai_ops.iquant import bis_call_analysis, bis_parameter_evidence
from ai_ops.store.readonly import (
    query_readonly_snapshot,
    snapshot_failure,
    snapshot_query_plan,
    snapshot_result,
    snapshot_table,
    snapshot_target,
)

_RISK_SQL = """
SELECT result_id, order_id, trade_id, trade_part
FROM risk.risk_result
WHERE result_id IN ({bindings})
ORDER BY result_id
LIMIT {limit}
"""
_RISK_TEMPLATE = """
SELECT result_id, order_id, trade_id, trade_part
FROM risk.risk_result
WHERE result_id = :result_id
LIMIT 1
"""
_BIS_MASTER_SQL = {
    "inst_id": "SELECT inst_id, party_id FROM {table} WHERE inst_id = :code LIMIT 2",
    "party_id": "SELECT inst_id, party_id FROM {table} WHERE party_id = :code LIMIT 2",
}
_STATE_LABELS = {"unknown": "缺少证据", "null": "NULL", "empty": "空字符串", "value": "有值",
                 "missing": "未携带", "ambiguous": "存在冲突"}


def _step(title, status, detail):
    return {"title": title, "status": status, "detail": detail}


def _risk_snapshot(candidates, sql, params, environment, *, execute):
    if not candidates:
        return _step("核对风控库当前记录", "not_run", "历史回包中暂无可用的结果主键。"), []
    try:
        cfg = load_config("iquant_risk_db")
    except (OSError, ValueError, YAMLError):
        return _step("核对风控库当前记录", "error", "无法读取风控库只读配置。"), []
    target = snapshot_target(cfg, "risk.risk_result", environment)
    if cfg.get("enabled") is not True:
        step = _step("核对风控库当前记录", "not_configured",
                     "平台风控库只读连接未启用。查询 SQL 已准备，配置连接后可在本页执行。")
        return {**step, "target": target}, []
    if not environment or cfg.get("environment") != environment:
        return {**_step("核对风控库当前记录", "not_run", "风控库只读配置与报错环境未匹配。"), "target": target}, []
    if cfg.get("password_dpapi_file") and not cfg.get("password"):
        step = _step("核对风控库当前记录", "not_configured",
                     "后端进程无法解锁本地只读凭据，请核对后端运行的 Windows 用户。")
        return {**step, "target": target}, []
    if not execute:
        return {**_step("核对风控库当前记录", "ready",
                       f"可按 {len(params)} 个 resultId 核对当前记录。"), "target": target}, []

    try:
        cols, rows = query_readonly_snapshot(sql, params, cfg)
    except Exception as error:
        failure = snapshot_failure(error)
        return {**_step("核对风控库当前记录", failure["status"], failure["error"]), "target": target}, []

    snapshot = {}
    for row in rows:
        entry = dict(zip(cols, row))
        trade_part = entry["trade_part"]
        if trade_part is None:
            state = "NULL"
        elif trade_part == "":
            state = "空字符串"
        elif not str(trade_part).strip():
            state = "空白"
        else:
            state = "有值"
        snapshot[str(entry["result_id"])] = {
            "result_id": str(entry["result_id"]), "order_id": str(entry.get("order_id") or ""),
            "trade_id": str(entry.get("trade_id") or ""),
            "state": state, "trade_part": str(trade_part)[:160] if trade_part is not None else None,
        }
    results = [snapshot.get(row["result_id"], {**row, "state": "未查到", "trade_part": None})
               for row in candidates]
    empty_ids = [row["result_id"] for row in results if row["state"] in ("NULL", "空字符串", "空白")]
    step = _step("核对风控库当前记录", "ok",
                 f"按 {len(params)} 个 resultId 查询当前 RISK_RESULT，匹配 {len(snapshot)} 条，"
                 f"其中 {len(empty_ids)} 条的 TRADE_PART 为空。"
                 "当前快照需与报错时的出站日志或审计对照。")
    return {**step, **snapshot_result(rows, len(params)), "target": target,
            "counts": {"requested": len(params), "matched": len(snapshot), "empty": len(empty_ids),
                       "not_found": len(results) - len(snapshot)}, "empty_result_ids": empty_ids}, results


def _institution(parameter, environment, *, execute):
    title = "核验 BIS 机构主数据"
    if parameter.get("no_counterparty"):
        return _step(title, "not_run",
                     f"原单据允许无对手方且无机构标识（{parameter['order_source']}）。"), None, None
    if not (identity := parameter.get("identity")):
        return _step(title, "not_run", "需先锁定触发记录，并取得同一订单或成交的机构标识。"), None, None
    try:
        cfg = load_config("iquant_bis_db")
    except (OSError, ValueError, YAMLError):
        return _step(title, "error", "无法读取 BIS 只读配置。"), None, None
    table = snapshot_table(cfg, "t_bank_party_info")
    target = snapshot_target(cfg, table or "t_bank_party_info", environment)
    lookup = (_BIS_MASTER_SQL[identity["kind"]].format(table=table or "t_bank_party_info"),
              {"code": identity["code"]})
    display = {"query": snapshot_query_plan(*lookup), "target": target}
    if cfg.get("enabled") is not True:
        step = _step(title, "not_run", "已取得订单的机构标识，仍需授权读取 BIS 机构主数据。")
        return step, None, {**display, **step}
    if not table or not environment or cfg.get("environment") != environment:
        step = _step(title, "not_run", "BIS 只读配置需匹配报错环境和目标 schema。")
        return step, None, {**display, **step}
    if not execute:
        step = _step(title, "ready", "可用已核对的机构标识查询当前 BIS 主数据。")
        return step, None, {**display, **step}
    try:
        _, rows = query_readonly_snapshot(*lookup, cfg)
    except Exception as error:
        failure = snapshot_failure(error)
        step = _step(title, failure["status"], failure["error"])
        return step, None, {**display, **step}
    display.update(snapshot_result(rows, 2), cols=["inst_id", "party_id"],
                   rows=[[None if value is None else str(value)[:160] for value in row] for row in rows])
    if len(rows) != 1:
        detail = "未查到机构映射。" if not rows else "匹配到多条机构记录，机构映射待核实。"
        step = _step(title, "ok", detail)
        return step, None, {**display, **step}
    inst_id, party_id = rows[0]
    matched = inst_id if identity["kind"] == "inst_id" else party_id
    if (matched != identity["code"] or not isinstance(inst_id, str)
            or len(inst_id) != 21 or not inst_id.isascii() or not inst_id.isalnum()):
        step = _step(title, "ok", "主数据记录未提供一致的 21 位机构码。")
        return step, None, {**display, **step}
    step = _step(title, "ok", "已用订单记录里的机构标识查到唯一的 21 位机构码。")
    return step, {
        "inst_id": inst_id, "order_source": identity["source"],
        "lookup_field": identity["kind"].upper(), "lookup_value": identity["code"],
        "source": "BIS 当前 T_BANK_PARTY_INFO",
    }, {**display, **step}


def _record_keys(row):
    return " · ".join(f"{label} {row[key]}" for label, key in (
        ("resultId", "result_id"), ("订单号", "order_id"), ("成交号", "trade_id"),
    ) if row.get(key))


def _risk_lookup(db_step, sql, params):
    """生成当前快照的手工核查查询；实际执行仍使用单独的参数绑定。"""
    if not params or not all(isinstance(value, str) and bis_call_analysis.BUSINESS_ID.fullmatch(value)
                             for value in params.values()):
        return None
    query = snapshot_query_plan(sql, params)
    return {**db_step, "sql": query["sql"], "query": query}


def _scope(candidates, record, call_id, parameter, risk_archive):
    if record:
        summary = f"已从同次子调用定位到 1 条触发记录（resultId={record['result_id']}）。"
    elif candidates:
        summary = f"历史回包定位到 {len(candidates)} 条候选风控记录，触发记录尚未锁定。"
    elif call_id:
        summary = f"已定位子调用 {call_id}，尚未取得可归属的风控记录。"
    else:
        summary = "已定位 BIS 缺参事件，尚未取得同次子调用和候选记录。"
    blockers = []
    if not record:
        if not candidates and not risk_archive:
            blockers.append("诊断未读到风控归档。接入同一时段的风控日志后，平台才能从请求回包提取 resultId。")
        else:
            blockers.append("调取本次风控 Feign 出站或调用前记录，需要同一子调用的 resultId 和 instId，才能锁定触发记录。")
    elif (parameter.get("historical_value") or {}).get("state") == "ambiguous":
        blockers.append("故障时在库字段的历史快照存在冲突，需核对归档版本。")
    elif (parameter.get("finding") or {}).get("status") != "localized":
        blockers.append("已锁定触发记录。核对同次调用前、出站和 BIS 入站的参数值，以定位丢失环节。")
    return {"summary": summary, "blockers": blockers}


def _compare_stored_field(historical, current):
    """Compare two snapshots of the same stored field, separately from the request."""
    if not historical or historical["state"] == "ambiguous" or not current:
        return None
    if current["state"] == "未查到":
        return "故障时有历史字段证据，当前库未查到该 resultId。"
    old_empty = historical["state"] in ("null", "empty")
    new_empty = current["state"] != "有值"
    if old_empty != new_empty:
        return "同一 resultId 的故障时字段与当前字段在是否有值上不同。"
    if old_empty:
        return "故障时与当前字段均为空，实际接口参数仍以同次调用证据为准。"
    old_value, new_value = historical["value"], current["trade_part"]
    if not old_value or not new_value or max(len(old_value), len(new_value)) >= 160:
        return None
    if old_value != new_value:
        return "同一 resultId 的故障时在库值与当前在库值不同。"
    return "故障时与当前在库值一致，实际接口参数仍以同次调用证据为准。"


def _snapshot_diagnosis(case, record, snapshot):
    """Keep the current snapshot and the historical call conclusion separate."""
    if not snapshot or not all(row["state"] == "NULL" for row in snapshot):
        return None
    if record:
        return {"summary": "已锁定的触发记录当前 TRADE_PART 为 NULL。故障时的值以历史取证为准。"}
    result = {
        "summary": f"当前风控库查到的 {len(snapshot)} 条记录，TRADE_PART 全部为 NULL。"
                   "源码会把这个字段直接传给 BIS；空值筛查无法区分哪条记录触发了历史报错。",
    }
    candidates = case["candidates"]
    response_count = (case.get("risk_response") or {}).get("count")
    if len(snapshot) == len(candidates) == response_count and len(snapshot) > 1:
        # The source walks this page in order and caches lookups by tradePart,
        # including a null key. The current snapshot is not the historical input.
        result["first_candidate"] = candidates[0]
        result["condition"] = (
            "如果故障时这些记录也全为 NULL，且现场运行的是已核对的源码版本，"
            "列表会先对首条记录发起机构查询。同页按 TRADE_PART 缓存机构结果。"
        )
    return result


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
    if historical := outcome["historical_value"]:
        value = historical["value"] or _STATE_LABELS[historical["state"]]
        lines.append(f"- 故障时在库 TRADE_PART {value} · {historical['source']}")
    lines.extend(["", f"风控当前快照 {db_step['detail']}"])
    if current := outcome["confirmed_snapshot"]:
        value = current["trade_part"] if current["state"] == "有值" else current["state"]
        lines.append(f"- 触发记录当前 TRADE_PART {value}")
    if institution := outcome["institution"]:
        lines.append(f"机构码 {institution['inst_id']} · 原单据 {institution['order_source']} · "
                     f"{institution['source']} {institution['lookup_field']}={institution['lookup_value']}")
    return "\n".join(lines)


def run(call_analysis, *, database_action=None):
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
    environment = call_analysis.get("environment")
    # 手工补充的请求与回包可解释关联范围，不能直接提供查库主键。
    submitted_only = not record and call_analysis.get("submitted_risk_pair")
    risk_keys = [record] if record else candidates[:20]
    if submitted_only:
        risk_keys = []
    risk_params = {f"id_{i}": row["result_id"] for i, row in enumerate(risk_keys)}
    risk_bindings = ",\n    ".join(f":{name}" for name in risk_params)
    risk_sql = _RISK_SQL.format(bindings=f"\n    {risk_bindings}\n", limit=len(risk_params))
    db_step, snapshot = _risk_snapshot(
        risk_keys, risk_sql, risk_params, environment, execute=database_action in ("risk", "all"),
    )
    if submitted_only:
        db_step["detail"] = "手工补充的日志仅供分析，请先用授权归档或子调用记录核验 resultId。"
    confirmed_snapshot = next((row for row in snapshot if record and row["result_id"] == record["result_id"]), None)
    steps.append(db_step)
    steps.append(_step("比对参数传递", parameter["status"], parameter["detail"]))
    institution_step, institution, institution_lookup = _institution(
        parameter, environment, execute=database_action in ("institution", "all"),
    )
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
        "trace": call_analysis["trace"], "timeline": call_analysis.get("timeline", []),
        "call_id": parameter.get("call_id") or call_analysis.get("span"),
        "steps": steps, "candidates": candidates,
        "risk_response_source": call_analysis.get("risk_response_source"),
        "risk_lookup": _risk_lookup(db_step, risk_sql, risk_params),
        "risk_lookup_detail": db_step["detail"],
        "retest_query": call_analysis.get("retest_query"),
        "snapshot": snapshot, "confirmed_snapshot": confirmed_snapshot, "record": record,
        "caller": parameter.get("caller"), "parameter_evidence": parameter.get("evidence", []),
        "historical_value": parameter.get("historical_value"),
        "field_comparison": _compare_stored_field(parameter.get("historical_value"), confirmed_snapshot),
        "snapshot_diagnosis": _snapshot_diagnosis(call_analysis, record, snapshot),
        "scope": _scope(candidates, record, parameter.get("call_id"), parameter, call_analysis.get("risk_archive")),
        "risk_query_template": snapshot_query_plan(_RISK_TEMPLATE) if not risk_params else None,
        "institution": institution, "cause": cause, "next_action": next_action,
        "institution_lookup": institution_lookup,
        "institution_input_source": (parameter.get("identity") or {}).get("source"),
    }
    outcome["handoff"] = _handoff(call_analysis, outcome, parameter.get("call_id") or call_analysis.get("span"), db_step)
    return outcome
