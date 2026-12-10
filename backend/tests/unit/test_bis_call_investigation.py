import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from ai_ops.api import app
from ai_ops.iquant import bis_call_analysis, bis_call_investigation, bis_parameter_evidence

TRACE = "test-bis-trace"
BIS_LOG = (
    f"[2026-12-02 16:51:56.148 +0800] [DEV] [bis] [20] [worker] [acct] [{TRACE}] [] "
    "[/v1/inst/bank_party_info/query] [ERROR] org.example.Handler 19 :\n"
    "org.springframework.web.bind.MissingServletRequestParameterException: "
    "Required request parameter 'instId' for method parameter type String is not present"
)


def _risk_log(time, message):
    return (
        f"[2026-12-02 {time} +0800] [DEV] [risk] [30] [worker-1] [acct] [{TRACE}] [] "
        "[/risk/riskResult/queryRiskResult] [ INFO] com.kingstar.ceres.risk.config.WebLogAspect " + message
    )


@pytest.mark.parametrize("add_second_response", [False, True])
def test_bis_investigation_uses_same_request_candidate_ids(tmp_path, monkeypatch, add_second_response):
    request = _risk_log("16:51:56.051", "68 :Request Args   : " + json.dumps([{
        "pageNo": 1, "pageSize": 20, "data": {"orderId": "O-1", "portfolioName": None, "otherField": "ignore"},
    }]))
    response = _risk_log("16:51:56.175", "87 :Response Args  : " + json.dumps({
        "data": [{"resultId": "R-1", "orderId": "O-1"}, {"resultId": "R-2", "orderId": "O-2"}],
    }))
    history = tmp_path / "risk.log"
    rows = [request, response]
    if add_second_response:
        rows.append(response)
    history.write_text("\n".join(rows), encoding="utf-8")
    gateway = tmp_path / "gateway.log"
    gateway.write_text(
        "[2026-12-02 16:51:56.195 +0800] [DEV] [ks-gateway] [1] [worker] [] [] [] [] [ INFO] "
        'gateway.AccessFilter 188 :127.0.0.1 POST "POST /fiims-risk/risk/riskResult/queryRiskResult HTTP/1.1" '
        f"200 - 127.0.0.1 N {TRACE} -",
        encoding="utf-8",
    )
    log_config = {"risk_live_file": str(history), "gateway_live_file": str(gateway)}
    monkeypatch.setattr(bis_call_analysis, "load_config", lambda _: log_config)
    monkeypatch.setattr(bis_call_investigation, "load_config", lambda name: log_config
                        if name == "iquant_log" else {"enabled": True, "environment": "DEV", "database": "postgres"})
    query = Mock(return_value=(["result_id", "order_id", "trade_id", "trade_part"], []))
    monkeypatch.setattr(bis_call_investigation, "query_readonly_snapshot", query)
    with TestClient(app) as client:
        app.state.service._persist = lambda *args: None
        diagnosis = client.post("/v1/diagnose", json={"text": BIS_LOG}).json()
        response = client.post("/v1/diagnose/bis-missing-parameter/investigate", json={"text": BIS_LOG})
        workflow = client.post("/v1/diagnose/workflow", json={"text": BIS_LOG}).json()
        query.assert_not_called()
        selection = {"text": BIS_LOG, "action": "query", "run_id": workflow["run_id"], "step_id": "risk_snapshot"}
        response_for_query = client.post("/v1/diagnose/workflow", json=selection)
        changed_log = client.post("/v1/diagnose/workflow", json={**selection, "text": BIS_LOG + "\nextra"})
        monkeypatch.setattr(bis_call_investigation, "load_config", lambda name: log_config
                            if name == "iquant_log" else {
                                "enabled": True, "environment": "DEV", "database": "other",
                            })
        changed_target = client.post("/v1/diagnose/workflow", json=selection)
        invalid = client.post("/v1/diagnose/workflow", json={"text": BIS_LOG, "action": "query", "sql": "SELECT 1"})

    assert response.status_code == 200
    analysis = diagnosis["rule_res"]["call_analysis"]
    outcome = response.json()
    assert invalid.status_code == 422
    assert changed_log.status_code == 409
    assert changed_target.status_code == 409
    assert workflow["key"] == "bis-parameter" and workflow["kind"] == "bis"
    planned_steps = {step["id"]: step["state"] for step in workflow["steps"]}
    if add_second_response:
        query.assert_not_called()
        assert [row["service"] for row in analysis["calls"]] == ["ks-gateway", "bis"]
        assert analysis["risk_response"] is None and outcome["candidates"] == []
        assert "未找到" in outcome["steps"][1]["detail"]
        assert outcome["retest_query"] is None
        assert outcome["risk_lookup"] is None
        assert planned_steps["risk_snapshot"] == "blocked" and response_for_query.status_code == 409
        assert outcome["risk_query_template"]["missing"] == ["result_id"]
        assert "WHERE result_id = :result_id" in outcome["risk_query_template"]["sql"]
    else:
        assert response_for_query.status_code == 200
        execution = response_for_query.json()
        executed = execution["evidence"]
        step = next(item for item in execution["steps"] if item["id"] == "risk_snapshot")
        assert execution["run_id"] == workflow["run_id"] and execution["revision"] == 2
        assert step["attempts"][0]["snapshot"]["matched"] == 0
        assert step["snapshot"]["query"]["parameters"] == [
            {"name": "id_0", "value": "R-1"}, {"name": "id_1", "value": "R-2"},
        ]
        assert [row["service"] for row in analysis["calls"]] == ["ks-gateway", "fiims-risk", "bis"]
        assert analysis["risk_response"] == {"count": 2, "omitted": 2}
        assert [row["phase"] for row in executed["timeline"]] == [
            "风控收到列表请求", "BIS 拒绝机构查询", "风控记录列表回包", "网关外层响应",
        ]
        assert [row["result_id"] for row in outcome["candidates"]] == ["R-1", "R-2"]
        assert outcome["retest_query"] == {"page": 1, "page_size": 20, "source": "risk.log:1",
                                           "filters": {"orderId": "O-1", "portfolioName": ""}}
        assert "候选记录（2 条，触发记录待确认）" in outcome["handoff"]
        assert "- resultId R-1 · 订单号 O-1" in outcome["handoff"]
        assert "风控原回包 · risk.log:2" in outcome["handoff"]
        assert "可按 2 个 resultId 核对当前记录" in outcome["handoff"]
        assert outcome["risk_response_source"] == "risk.log:2"
        lookup = outcome["risk_lookup"]
        assert workflow["can_query"] and planned_steps["risk_snapshot"] == "ready"
        assert step["state"] == "completed"
        assert outcome["risk_query_template"] is None
        assert lookup["status"] == "ready"
        assert lookup["sql"].startswith("SELECT result_id, order_id, trade_id, trade_part\nFROM risk.risk_result")
        assert "WHERE result_id IN (\n    'R-1',\n    'R-2'\n)" in lookup["sql"]
        assert executed["risk_lookup"]["matched"] == 0 and executed["risk_lookup"]["checked_at"]
        query.assert_called_once()
        assert query.call_args.args[1] == {"id_0": "R-1", "id_1": "R-2"}
        steps = {step["title"]: step for step in outcome["steps"]}
        assert "2 条未输出 tradePart" in steps["解析历史风控回包"]["detail"]
        assert steps["比对参数传递"]["status"] == "not_run"
    assert [row["state"] for row in outcome["parameter_evidence"]] == ["unknown"] * 4
    assert outcome["cause"]["status"] == "pending"
    assert f"链路 ID {TRACE}" in outcome["handoff"]
    assert "2026-12-02 16:51:56.148 +0800" in outcome["handoff"]


def test_bis_readonly_script_reports_snapshot_without_confirming_historical_value(monkeypatch):
    monkeypatch.setattr(bis_call_investigation, "load_config", lambda _: {"enabled": True, "environment": "DEV"})
    query = Mock(return_value=(
        ["result_id", "order_id", "trade_part"], [("R-1", "O-1", None), ("R-2", "O-2", " ")],
    ))
    monkeypatch.setattr(bis_call_investigation, "query_readonly_snapshot", query)
    result = bis_call_investigation.run({
        "trace": TRACE, "environment": "DEV", "calls": [], "risk_response": {"count": 3, "omitted": 3},
        "candidates": [{"result_id": "R-1", "order_id": "O-1"}, {"result_id": "R-2", "order_id": "O-2"},
                       {"result_id": "R-3", "order_id": "O-3"}],
    }, database_action="risk")

    sql, bind, _ = query.call_args.args
    assert "WHERE result_id IN ( :id_0, :id_1, :id_2 )" in " ".join(sql.split())
    assert bind == {"id_0": "R-1", "id_1": "R-2", "id_2": "R-3"}
    assert [row["state"] for row in result["snapshot"]] == ["NULL", "空白", "未查到"]
    assert result["risk_lookup"]["counts"] == {"requested": 3, "matched": 2, "empty": 2, "not_found": 1}
    assert result["risk_lookup"]["empty_result_ids"] == ["R-1", "R-2"]
    assert "3 条候选" in result["scope"]["summary"] and result["historical_value"] is None
    assert result["cause"]["status"] == "pending" and result["confirmed_snapshot"] is None
    steps = {step["title"]: step for step in result["steps"]}
    assert steps["核对风控库当前记录"]["status"] == "ok"
    assert "当前快照" in steps["核对风控库当前记录"]["detail"]
    assert steps["比对参数传递"]["status"] == "not_run"


def test_all_null_results_only_offer_a_conditional_first_candidate():
    case = {"risk_response": {"count": 2}, "candidates": [
        {"result_id": "R-2", "order_id": "O-2"}, {"result_id": "R-1", "order_id": "O-1"},
    ]}
    snapshot = [{"result_id": "R-2", "state": "NULL"}, {"result_id": "R-1", "state": "NULL"}]
    finding = bis_call_investigation._snapshot_diagnosis(case, None, snapshot)
    assert finding["first_candidate"]["result_id"] == "R-2"
    assert "如果故障时" in finding["condition"]
    assert "无法区分" in finding["summary"]
    assert "first_candidate" not in bis_call_investigation._snapshot_diagnosis(case, None, snapshot[:1])


@pytest.mark.parametrize("has_error_row", [True, False])
def test_run_compares_historical_stages_and_verifies_unique_institution(tmp_path, monkeypatch, has_error_row):
    case = {
        "trace": TRACE, "environment": "DEV", "error_time": "2026-12-02 16:51:56.148 +0800",
        "calls": [], "risk_response": {"count": 2, "omitted": 2},
        "candidates": [{"result_id": "R-1", "order_id": "O-1"}, {"result_id": "R-2", "order_id": "O-2"}],
    }
    base = {"trace_id": TRACE, "env": "DEV", "path": bis_call_analysis.BIS_PATH, "call_id": "child-1"}
    inst_id = "990000000000000000001"
    rows = [
        {"stage": "bis_error", "service": "bis", "time": "2026-12-02T16:51:56.148+08:00"},
        {"stage": "risk_before_call", "service": "fiims-risk", "result_id": "R-2",
         "trade_part": inst_id, "inst_id": inst_id},
        {"stage": "risk_outbound", "service": "fiims-risk", "request_url": bis_call_analysis.BIS_PATH},
        {"stage": "bis_inbound", "service": "bis", "request_url": bis_call_analysis.BIS_PATH},
        {"stage": "order_counterparty", "result_id": "R-2", "order_id": "O-2",
         "id_kind": "party_id", "institution_id": "991001"},
        {"stage": "risk_snapshot_at_error", "service": "fiims-risk", "result_id": "R-2",
         "as_of": case["error_time"], "trade_part": "HISTORICAL"},
        {"stage": "risk_snapshot_at_error", "service": "fiims-risk", "result_id": "R-2",
         "as_of": "2026-12-02T16:51:57.148+08:00", "trade_part": "AFTER_ERROR"},
        {"stage": "risk_snapshot_at_error", "service": "fiims-risk", "result_id": "R-1",
         "as_of": case["error_time"], "trade_part": "OTHER_RESULT"},
        {"stage": "risk_before_call", "service": "fiims-risk", "result_id": "R-1",
         "trade_part": "belongs-to-another-call", "call_id": "child-2"},
    ]
    if not has_error_row:
        case["span"] = "child-1"
        rows = rows[1:]
    history = tmp_path / "parameter-evidence.jsonl"
    history.write_text("\n".join(json.dumps({**base, **row}) for row in rows), encoding="utf-8")
    monkeypatch.setattr(bis_call_investigation, "load_config",
                        lambda profile: {"parameter_evidence_file": str(history)}
                        if profile == "iquant_log" else {"enabled": True, "environment": "DEV", "schema": "commons"})
    query = Mock(side_effect=[
        (["result_id", "order_id", "trade_part"], [("R-2", "O-2", "CURRENT")]),
        (["inst_id", "party_id"], [(inst_id, "991001")]),
    ])
    monkeypatch.setattr(bis_call_investigation, "query_readonly_snapshot", query)

    output = bis_call_investigation.run(case, database_action="all")

    assert output["record"]["result_id"] == "R-2"
    assert output["caller"] == "fiims-risk"
    assert output["cause"]["status"] == "localized"
    assert "请求构造" in output["cause"]["title"]
    assert "Feign 参数序列化" in output["next_action"]
    assert output["parameter_evidence"][0]["value"] == inst_id
    assert output["historical_value"]["value"] == "HISTORICAL"
    assert output["field_comparison"] == "同一 resultId 的故障时在库值与当前在库值不同。"
    assert "1 条触发记录" in output["scope"]["summary"]
    assert output["parameter_evidence"][2]["state"] == "missing"
    assert output["snapshot"][0]["trade_part"] == "CURRENT"
    assert output["confirmed_snapshot"]["trade_part"] == "CURRENT"
    assert "WHERE result_id IN (\n    'R-2'\n)" in output["risk_lookup"]["sql"]
    assert output["institution"]["inst_id"] == inst_id
    assert "WHERE party_id = '991001'" in output["institution_lookup"]["query"]["sql"]
    assert output["institution_lookup"]["rows"] == [[inst_id, "991001"]]
    assert query.call_args_list[0].args[1] == {"id_0": "R-2"}
    assert query.call_args_list[1].args[1] == {"code": "991001"}
    assert "子调用标识 child-1" in output["handoff"]
    assert "触发记录 resultId R-2 · 订单号 O-2" in output["handoff"]
    assert "触发记录当前 TRADE_PART CURRENT" in output["handoff"]
    assert f"当次原始 TRADE_PART {inst_id}" in output["handoff"]
    assert f"机构码 {inst_id}" in output["handoff"]


def test_conflicting_subcalls_cannot_supply_a_record(tmp_path):
    case = {"trace": TRACE, "environment": "DEV", "error_time": "2026-12-02 16:51:56.148 +0800"}
    base = {"trace_id": TRACE, "env": "DEV", "path": bis_call_analysis.BIS_PATH,
            "stage": "bis_error", "service": "bis", "time": case["error_time"]}
    history = tmp_path / "ambiguous.jsonl"
    history.write_text("\n".join(json.dumps({**base, "call_id": child})
                                 for child in ("child-1", "child-2")), encoding="utf-8")

    output = bis_parameter_evidence.inspect(str(history), case)

    assert output["status"] == "not_run"
    assert "record" not in output
    assert output["finding"]["team"] == "调用链日志维护人员"


def test_same_span_feign_evidence_is_used_without_export():
    output = bis_parameter_evidence.inspect(None, {
        "native_outbound": {"state": "missing", "value": None, "source": "risk.log:42"},
    })

    assert output["caller"] == "fiims-risk"
    assert output["evidence"][2]["state"] == "missing"
    assert output["finding"]["status"] == "partial"
    assert "调用前 TRADE_PART" in output["finding"]["action"]


@pytest.mark.parametrize(("stages", "status", "team"), [
    (("value", "value", "value", "missing"), "localized", "调用链转发侧运维"),
    (("value", "value", "missing", "value"), "pending", "BIS 运维"),
    (("value", "value", "ambiguous", "missing"), "pending", "调用链日志维护人员"),
    (("null", "missing", "missing", "missing"), "localized", "风控业务数据运维"),
])
def test_bis_cause_uses_observed_stages(stages, status, team):
    finding = bis_parameter_evidence._localize(*({"state": state} for state in stages))
    assert finding["status"] == status
    assert finding["team"] == team
