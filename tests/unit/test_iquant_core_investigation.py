from fastapi.testclient import TestClient

from ai_ops.api import app
from ai_ops.engine import iquant_core
from ai_ops.engine.rule_engine import Engine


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
        diagnosis = client.post("/v1/diagnose", json={"text": event, "text_source": "iquant_log"})
        assert diagnosis.json()["rule_res"]["core_investigation"]
        response = client.post("/v1/diagnose/iquant/investigate", json={"text": event})
    assert response.status_code == 200
    outcome = response.json()
    assert outcome["status"] == "partial"
    assert len(outcome["evidence"]) == 1
    assert outcome["evidence"][0]["source"] == "bond.log:1"
