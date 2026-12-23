"""将同次调用的 iQuant 日志转为诊断证据，业务快照只在允许查询时补充。"""

from ai_ops.iquant import bis_call_analysis, bis_evidence, iquant_core, iquant_log
from ai_ops.iquant.log_matching import LogMatch


def _log_evidence(rb, params, header=None):
    rows = iquant_log.event_fields(header)
    rows.extend(
        [cfg["evidence_label"], params[name]]
        for name, cfg in (rb.get("extra_params") or {}).items()
        if cfg.get("evidence_label") and params.get(name)
    )
    if not rows:
        return []
    return [
        {
            "id": "log_extract",
            "title": "原始日志中的证据",
            "kind": "log",
            "primary": True,
            "r": {"status": "ok", "cols": ["字段", "日志内容"], "rows": rows},
        }
    ]


def append_evidence(res: dict, rb: dict, log: LogMatch, *, defer_snapshot: bool) -> None:
    tcfg, params = res["type"], res["params"]
    header, headers = log.header, log.headers
    evidence_header = header if tcfg.get("service") else None
    res["evidence"].extend(_log_evidence(rb, params, evidence_header))
    related = iquant_log.related_evidence(tcfg["id"], header, headers)
    res["evidence"].extend(related)
    if not defer_snapshot:
        res["evidence"].extend(
            bis_evidence.check(
                tcfg["id"],
                related,
                environment=header.groupdict().get("env") if header else None,
            )
        )
    for item in related:
        item.pop("query_keys", None)


def _link_investigation(res, record, log, result) -> None:
    tcfg, params, header = res["type"], res["params"], log.header
    if tcfg["id"] == bis_call_analysis.BIS_MISSING_PARAMETER_RULE and not result.get("queries"):
        res["action"] = result["pending"] + result["recovery"]
    if (
        tcfg["id"] == bis_call_analysis.BIS_MISSING_PARAMETER_RULE
        and params.get("missing_field") == "instId"
    ):
        fields = {item["label"]: item["value"] for item in result["fields"]}
        origin = "本次采集的 BIS ERROR" if record.get("log_event") else "本次提交的 BIS ERROR"
        analysis = bis_call_analysis.analyze(
            header, fields.get("归档来源", origin), log.diagnostic_text
        )
        if analysis:
            res["call_analysis"] = analysis
    if "call_analysis" not in res and iquant_core.supports(tcfg["id"], header):
        res["core_investigation"] = True


def _apply_case(res, case, result) -> None:
    tcfg, params = res["type"], res["params"]
    res["root"] = case["summary"]
    if params.get("rdi_file_path"):
        res["root"] += f" 日志文件路径：{params['rdi_file_path']}。"
    if str(params.get("returned_rows", "")).isdecimal():
        res["root"] += f" 日志记录实际返回 {params['returned_rows']} 条。"
    res["action"] = [case["check"], *result["pending"], case["verify"]]
    if tcfg["id"] == "iquant_log_bis_trader_relation_multiple_rows":
        values = {f["label"]: f["value"] for f in result["fields"]}
        if values.get("operatorId") == values.get("traderId") == "（空）":
            res["root"] = "交易员双键为空，两个业务筛选条件均未生效。" + (
                f"实际返回 {params['returned_rows']} 条。" if params.get("returned_rows") else ""
            )
            res["action"] = [*result["pending"], case["verify"]]


def apply_finding(res: dict, record: dict, rb: dict, log: LogMatch, format_text) -> None:
    """先判定现有证据是否充分，再用专项场景补充结论及复核步骤。"""
    tcfg, params = res["type"], res["params"]
    header = log.header
    case = iquant_log.technical_case(rb, header, log.event_text)
    result = iquant_log.finding(
        tcfg, rb, params, log.event_text, header, res["evidence"], case=case
    )
    res["finding"] = result
    _link_investigation(res, record, log, result)
    for key in ("pending", "recovery"):
        result[key] = [format_text(item, params) for item in result[key]]
    if result["pending"]:
        res["evidence_complete"] = False
    if result["status"] == "partial":
        res["primary_evidence_ok"] = False
        res["evidence_complete"] = False
    elif observed_root := (rb.get("finding") or {}).get("root_observed"):
        res["root"] = format_text(observed_root, params)
    if case:
        _apply_case(res, case, result)
    if record.get("input_mode") == "text":
        from ai_ops.iquant.report_analysis import explain

        res["analysis"] = explain(res)
