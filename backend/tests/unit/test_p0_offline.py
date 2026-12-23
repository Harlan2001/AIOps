"""P0 离线回放。真实规则负责识别，任何取证、模型或写入都不属于计划生成。"""
import socket
import urllib.request
from unittest.mock import Mock

import pytest

from ai_ops import paths
from ai_ops.application.diagnosis import text_record
from ai_ops.dimple import collector
from ai_ops.dimple.client import DimpleError
from ai_ops.engine import db
from ai_ops.engine.rule_engine import Engine
from ai_ops.iquant import bis_evidence, iquant_core, iquant_log_archive
from ai_ops.iquant.ssh_client import SshLogClient
from ai_ops.kb.client import KnowledgeClient
from ai_ops.llm.client import LLMClient
from ai_ops.service import DiagnosticService
from ai_ops.store import connection, persist

_BIS = (
    "[2026-12-02 16:51:56.148 +0800] [DEV] [bis] [101] [http-exec-8] [] [trace1] [] "
    "[/v1/inst/bank_party_info/query] [ERROR] com.kingstar.ceres.bis.config.GlobalExceptionHandler 19 :\n"
    "org.springframework.web.bind.MissingServletRequestParameterException: "
    "Required String parameter 'instId' is not present"
)
_POOL = "[bond] [ERROR] HikariPool-1 - Connection is not available, request timed out after 30000ms"
_RISK = "风控项 在市报价市场偏离"


@pytest.fixture(scope="module")
def engine():
    return Engine()


@pytest.mark.parametrize("platform,text,source,expected", [
    pytest.param("iquant", _BIS, "iquant_log",
                 "iquant_log_bis_missing_request_parameter_unresolved", id="bis-missing"),
    pytest.param("iquant", _POOL, "iquant_log", "iquant_log_db_pool", id="pool-timeout"),
    pytest.param("dimple", "客户交易可用资金不足，无法开仓", "manual_dimple",
                 "strategy_fund_short", id="fund-short"),
    pytest.param("dimple", "glorkx zworp vogon 7771", "manual_dimple", None, id="unknown"),
    pytest.param("dimple", _RISK, "manual_dimple", None, id="same-text-dimple"),
    pytest.param("iquant", _RISK, "iquant_manual",
                 "iquant_quote_market_deviation", id="same-text-iquant"),
])
def test_local_plan(engine, monkeypatch, platform, text, source, expected):
    # 同时在调用处和底层设防。即使上层将错误转成降级结果，调用计数仍能暴露越界。
    blocked = Mock(side_effect=AssertionError("本地匹配不应触发外部操作"))
    for target, method in (
        (engine, "_run_sql"), (db, "get_conn"), (db, "query_readonly_snapshot"),
        (iquant_log_archive, "lookup_missing_parameter"), (iquant_core, "recover_short_event"),
        (bis_evidence, "check"), (SshLogClient, "connect"), (urllib.request, "urlopen"),
        (KnowledgeClient, "diagnose_card"), (LLMClient, "diagnose"), (LLMClient, "chat"),
        (persist, "persist_diagnosis"), (connection, "execute_write"),
    ):
        monkeypatch.setattr(target, method, blocked)
    record = text_record({"platform": platform, "text": text}, engine=engine)
    result = engine.match_record(record)
    blocked.assert_not_called()
    assert record["source"] == source
    assert result["text"] == text
    assert {"class", "errcode", "ldate", "lsection", "loc"} <= result.keys()
    assert (result.get("type") or {}).get("id") == expected
    assert not result.get("evidence")
    assert not {"root", "primary_evidence_ok", "action"} & result.keys()
    if expected is None:
        assert "未识别类型" in result["verdict"]
        assert not result.get("planned_steps")
        return
    assert {"params", "runbook", "planned_steps"} <= result.keys()
    assert all(set(step) == {"id", "title", "kind", "missing"} for step in result["planned_steps"])
    if expected == "strategy_fund_short":
        assert "trade_date" in result["planned_steps"][0]["missing"]


@pytest.mark.parametrize("stage", ["login", "query"])
def test_dimple_failure_is_not_a_clean_scan(monkeypatch, tmp_path, stage, caplog):
    """失败不能被当成零条告警，不能推进已有游标或发起诊断。"""
    monkeypatch.setenv("AIOPS_STATE_DIR", str(tmp_path))
    endpoint = next(iter(collector.ENDPOINTS))
    cfg = {"enabled": True, "endpoints": [endpoint], "base_url": "https://example.invalid",
           "username": "tester", "password": "fake"}
    monkeypatch.setattr(collector, "load_dimple_config", lambda: cfg)
    client = collector.build_client(cfg)
    login = Mock(side_effect=DimpleError("模拟鉴权失败 private-response"))
    query = Mock(side_effect=DimpleError("模拟分页失败 private-response"))
    monkeypatch.setattr(client, "login", login)
    monkeypatch.setattr(client, "_http", query)
    if stage == "query":
        monkeypatch.setattr(client, "ensure_token", lambda: "mock")
    monkeypatch.setattr(collector, "build_client", lambda _: client)
    cursor = collector.CursorStore()
    cursor.mark(endpoint, "old", {"id": 1})
    cursor.save()
    service = Mock()
    summary = collector.run_realtime_collection(service)
    assert login.call_count == int(stage == "login")
    assert query.call_count == int(stage == "query")
    assert summary["endpoints"][endpoint]["fetch_errors"] == 1
    assert collector.collection_status()["failed"] == 1
    assert "private-response" not in caplog.text
    assert collector.CursorStore().data["endpoints"] == cursor.data["endpoints"]
    service.diagnose_many_isolated.assert_not_called()


def test_missing_credentials_stop_before_login(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv("AIOPS_STATE_DIR", str(tmp_path))
    cfg = {"enabled": True, "base_url": "https://example.invalid",
           "username": "private-user", "password": ""}
    monkeypatch.setattr(collector, "load_dimple_config", lambda: cfg)
    build = Mock(side_effect=AssertionError("缺少凭据不得创建客户端"))
    monkeypatch.setattr(collector, "build_client", build)
    assert collector.run_realtime_collection() == {"status": "unavailable", "missing": ["password"]}
    assert collector.collection_status() == {"state": "unavailable"}
    build.assert_not_called()
    assert not list(tmp_path.iterdir())
    assert "private-user" not in caplog.text


@pytest.mark.parametrize("cfg", [{}, {"host": "example.invalid", "port": "PORT"},
                                 {"host": "example.invalid", "port": 65536}])
def test_health_without_valid_target_does_not_connect(monkeypatch, cfg):
    connect = Mock(side_effect=AssertionError("无效配置不应探测网络"))
    monkeypatch.setattr("ai_ops.service.load_config", lambda _: cfg)
    monkeypatch.setattr("ai_ops.service.create_connection", connect)
    status = DiagnosticService.check_gauss(force=True)
    assert status["ok"] is False and "未配置或无效" in status["msg"]
    connect.assert_not_called()


def test_missing_knowledge_resource_is_explicit(tmp_path):
    kb = KnowledgeClient(kb_root=str(tmp_path / "missing"), enabled=True)
    assert kb.diagnose_card("资金不足") is None
    assert not kb.available()
    assert "目录不存在" in kb.engine_error()


def test_isolation_blocks_external_access():
    assert paths.config_dir() != paths.REPO_ROOT / "config"
    assert paths.state_dir() != paths.REPO_ROOT / "var/state"
    assert paths.reports_dir() != paths.REPO_ROOT / "var/reports"
    with pytest.raises(pytest.fail.Exception, match="离线测试"):
        socket.getaddrinfo("example.invalid", 443)
    with socket.socket() as sock, pytest.raises(pytest.fail.Exception, match="离线测试"):
        sock.connect(("192.0.2.1", 443))
