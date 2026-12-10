import json

import pytest
from fastapi.testclient import TestClient

from ai_ops.api import app
from ai_ops.engine.rule_engine import Engine
from ai_ops.iquant import iquant_core, iquant_core_db


def log(service, second, message, *, level="INFO", thread="worker", pid="9", trace="", path=""):
    return (f"[2026-12-02 08:00:{second:02d}.100 +0800] [DEV] [{service}] [{pid}] "
            f"[{thread}] [] [{trace}] [] [{path}] [{level}] {message}")


def attach(tmp_path, monkeypatch, files):
    config = {"core_log_files": {}}
    for service, events in files.items():
        archive = tmp_path / f"{service}.log"
        archive.write_text("\n".join(events), encoding="utf-8")
        config["core_log_files"][service] = str(archive)
    monkeypatch.setattr(iquant_core, "load_config", lambda _: config)
    return config


def run(event):
    result = Engine().diagnose({"source": "iquant_log", "text": event})
    assert result["core_investigation"]
    return iquant_core.run(event, result)


def test_script_joins_same_socket_attempt_from_short_log(tmp_path, monkeypatch):
    target = (
        "com.kingstar.front.client.KsSocketClient 36 :begin connect tcp server,config:"
        "KsSocketClientConfig{name='front', host='localhost', port=8050,"
    )
    event = log("front", 10, "com.kingstar.front.client.KsSocketClient 88 :发送心跳 session not Alive", level="ERROR")
    attach(tmp_path, monkeypatch, {"front": [
        event,
        log("front", 10, target.replace("8050", "9977"), thread="other"),
        log("front", 10, target),
        log("front", 10, "com.kingstar.front.client.KsSocketClient 42 :start tcp error:", level="ERROR"),
        "java.net.ConnectException: Connection refused",
    ]})
    outcome = run(event)
    assert outcome["status"] == "observed"
    assert [row["source"] for row in outcome["evidence"]] == ["front.log:1", "front.log:3", "front.log:4"]
    assert "localhost:8050" in outcome["handoff"] and "9977" not in outcome["handoff"]


@pytest.mark.parametrize("configured_environment", ["DEV", "TEST"])
def test_clear_queries_only_verified_bond_date_and_database_environment(tmp_path, monkeypatch, configured_environment):
    event = log("clear", 19, "com.kingstar.ceres.clear.service.impl.DailyDVServiceImpl 178 :债券指标计算调用kslib出错-e",
                level="ERROR") + "\ncom.kingstar.ceres.exception.AppException: 曲线不存在，请先构建曲线"
    config = attach(tmp_path, monkeypatch, {"clear": [
        log("clear", 11, "com.kingstar.ceres.clear.service.impl.DailyDVServiceImpl 104 :开始生成日期=20261202的dailyDv01数据"),
        log("clear", 12, "com.kingstar.ceres.clear.service.impl.DailyDVServiceImpl 150 :开始计算bondCode=111905159的债券每日指标"),
        log("clear", 18, "com.kingstar.ceres.clear.service.impl.DailyDVServiceImpl 150 :开始计算bondCode=WRONG的债券每日指标",
            thread="unrelated"),
        event,
    ]})
    audit = tmp_path / "curves.jsonl"
    selection = {"stage": "curve_selected", "env": "DEV", "calc_date": "20261202",
                 "bond_code": "111905159", "pid": "9", "thread": "worker",
                 "error_time": "2026-12-02T08:00:19.100+08:00", "curve_id": "CNY-GOV"}
    build = {"stage": "curve_build_at_error", "env": "DEV", "calc_date": "20261202",
             "as_of": selection["error_time"], "curve_id": "CNY-GOV", "state": "failed"}
    audit.write_text("\n".join(map(json.dumps, [
        selection, build, {**selection, "thread": "unrelated", "curve_id": "WRONG"},
        {**build, "as_of": "2026-12-02T08:00:20.100+08:00", "state": "available"},
    ])), encoding="utf-8")
    config["clear_curve_evidence_file"] = str(audit)
    monkeypatch.setattr(iquant_core_db, "load_config", lambda _: {"clear": {
        "enabled": True, "environment": configured_environment, "log_file": "clear.log",
        "schema": "clear", "database": "postgres",
    }})
    calls = []

    def select(sql, binds, cfg):
        calls.append((sql, binds))
        return ["id", "bond_code", "calc_date"], [("R1", "111905159", 20261202)]

    monkeypatch.setattr(iquant_core_db, "query_readonly_snapshot", select)
    with TestClient(app) as client:
        inspect = client.post("/v1/diagnose/workflow", json={"text": event}).json()
        assert inspect["key"] == "clear-curve" and not calls
        assert inspect["can_query"] is (configured_environment == "DEV")
        response = client.post("/v1/diagnose/workflow", json={
            "text": event, "action": "query", "run_id": inspect["run_id"], "step_id": "business_snapshot",
        })
    assert response.status_code == (200 if configured_environment == "DEV" else 409)
    flow = response.json() if response.status_code == 200 else inspect
    outcome = flow["evidence"]
    assert outcome["status"] == "observed"
    assert "111905159" in outcome["detail"] and "WRONG" not in outcome["handoff"]
    assert "CNY-GOV" in outcome["scope"]["summary"] and "当时构建失败" in outcome["scope"]["summary"]
    assert any(row["source"] == "curves.jsonl:2" for row in outcome["evidence"])
    assert "WHERE bond_code = '111905159' AND calc_date = 20261202" in outcome["snapshot"]["query"]["sql"]
    if configured_environment == "DEV":
        assert calls[0][1] == {"bond": "111905159", "day": 20261202}
        assert "WHERE bond_code = :bond AND calc_date = :day" in calls[0][0]
        assert outcome["snapshot"]["rows"] == [["R1", "111905159", 20261202]]
        assert next(row for row in flow["steps"] if row["id"] == "business_snapshot")["state"] == "completed"
    else:
        assert not calls and outcome["snapshot"]["status"] == "not_run"


def test_rdi_matches_exact_file_in_batch_and_does_not_copy_ftp_login_line(tmp_path, monkeypatch):
    event = log("rdi", 10, "FileDownLoad ? :fail file info:bond_20261202.xml.zip", level="ERROR")
    attach(tmp_path, monkeypatch, {
        "rdi": [
            log("rdi", 1, "FileDownLoad ? :openDownloadTask check complete: 2"),
            log("rdi", 2, "FtpUtil ? :ftpHost:localhost ftpUserName:u ftpPassword:plaintext"),
            log("rdi", 7, "FtpUtil ? :/CNYTS/20261202/bond_20261202.xml.zip: No such file or directory.", level="ERROR"),
            event,
        ],
        "bis": [log("bis", 11, "RDIParseHandler 111 :/home/store/20261201/bond_20261202.xml.zip", level="ERROR")],
    })
    outcome = run(event)
    assert any(row["source"] == "rdi.log:3" for row in outcome["evidence"])
    assert all("bis.log" not in row["source"] for row in outcome["evidence"])
    assert "plaintext" not in outcome["handoff"]


def test_quote_queries_same_processing_keys_when_original_message_is_logged(tmp_path, monkeypatch):
    event = log("front", 12, "com.kingstar.ceres.mq.component.ConsumerThreads 117 :code:MSG_HANDLE_ERROR",
                level="ERROR", thread="cashbondSimu::XBOND_QUOTATION_QUEUE_8") + (
        "\norg.apache.ibatis.exceptions.TooManyResultsException: Expected one result (or null) to be returned by selectOne(), but found: 2"
        "\n at com.kingstar.ceres.front.service.impl.AutoSampleBondSummaryQuotesServiceImpl.updateOrderCounts(AutoSampleBondSummaryQuotesServiceImpl.java:54)"
        "\n at com.kingstar.ceres.front.listener.mq.OriginalQuotationDataListener.receiveMessage(OriginalQuotationDataListener.java:109)"
    )
    attach(tmp_path, monkeypatch, {"front": [
        log("front", 11, "OriginalQuotationDataListener 79 :Receive Message :{}", thread="cashbondSimu::XBOND_QUOTATION_QUEUE_8"),
        log("front", 11, "OriginalQuotationDataListener 85 :masterEntity :Entity(securityId=BOND123)",
            thread="cashbondSimu::XBOND_QUOTATION_QUEUE_8"),
        event,
    ]})
    monkeypatch.setattr(iquant_core_db, "load_config", lambda _: {"front": {
        "enabled": True, "environment": "DEV", "log_file": "front.log", "schema": "front",
    }})

    def select(sql, binds, cfg):
        assert "update_time = :day" in sql
        assert binds == {"bond": "BOND123", "day": "20261202"}
        return ["id", "bond_code"], [("Q1", "BOND123")]

    monkeypatch.setattr(iquant_core_db, "query_readonly_snapshot", select)
    outcome = run(event)
    assert outcome["snapshot"]["rows"] == [["Q1", "BOND123"]]
    assert "WHERE bond_code = 'BOND123' AND update_time = '20261202'" in outcome["snapshot"]["query"]["sql"]
    assert any(row["source"] == "front.log:2" for row in outcome["evidence"])


def test_market_can_link_same_id_but_does_not_equate_order_and_message_keys(tmp_path, monkeypatch):
    event = log("mds", 10, "IndicatorMessageSender 32 :mds.indicator.send.finalError messageId=M-1", level="ERROR")
    attach(tmp_path, monkeypatch, {
        "mds": [event],
        "ctmmstrategy": [log("ctmmstrategy", 10, "Consumer 1 :MDS_INDICATOR messageId=M-1")],
        "bond": [log("bond", 11, "Consumer 1 :BOND_EXECUTION_COMMAND commandId=M-1")],
    })
    outcome = run(event)
    assert any(row["detail"] == "MDS_INDICATOR" for row in outcome["evidence"])
    assert all("bond.log" not in row["source"] for row in outcome["evidence"])


def test_workbench_only_confirms_pool_failure_scope_from_same_process(tmp_path, monkeypatch):
    event = log("bond", 5, "com.zaxxer.hikari.pool.PoolBase 184 :HikariPool-1 - Failed to validate connection "
                "org.postgresql.jdbc.PgConnection@abcdef (This connection has been closed.).", level="WARN")
    attach(tmp_path, monkeypatch, {"bond": [
        event,
        log("bond", 6, "Pool 1 :HikariPool-2 - Connection is not available, request timed out", level="ERROR"),
        log("bond", 7, "Pool 1 :HikariPool-1 - Connection is not available, request timed out", level="ERROR", pid="10"),
    ]})
    with TestClient(app) as client:
        diagnosis = client.post("/v1/diagnose", json={"text": event})
        assert diagnosis.json()["rule_res"]["core_investigation"]
        response = client.post("/v1/diagnose/iquant/investigate", json={"text": event})
        workflow = client.post("/v1/diagnose/workflow", json={"text": event}).json()
        forbidden = client.post("/v1/diagnose/workflow", json={
            "text": event, "action": "query", "run_id": workflow["run_id"], "step_id": "business_snapshot",
        })
    assert response.status_code == 200
    outcome = response.json()
    assert outcome["status"] == "partial"
    assert len(outcome["evidence"]) == 1
    assert outcome["evidence"][0]["source"] == "bond.log:1"
    assert workflow["key"] == "db-connection-pool" and not workflow["can_query"]
    assert all(step["id"] != "business_snapshot" for step in workflow["steps"])
    assert forbidden.status_code == 409
