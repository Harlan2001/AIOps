"""无需外部服务的分层回归测试。"""

from unittest.mock import Mock

import pytest

from ai_ops.application import Conflict, NotFound, diagnosis, history
from ai_ops.engine import schema_check
from ai_ops.engine.rule_engine import Engine
from ai_ops.iquant import bis_evidence, iquant_core, iquant_log_archive
from ai_ops.iquant.preopen import store as preopen_store
from ai_ops.iquant.probe import store as probe_store
from ai_ops.service import MAX_BATCH


@pytest.fixture(scope="module")
def engine():
    return Engine()


def test_source_checkout_keeps_schema_validation():
    assert schema_check.catalog_available()
    assert "tp_exch_trade_date" in schema_check.load_catalog()


def test_local_business_match_has_plan_but_runs_no_sql(engine, monkeypatch):
    query = Mock(side_effect=AssertionError("local match must not execute SQL"))
    monkeypatch.setattr(engine, "_run_sql", query)
    record = {"source": "manual_dimple", "text": "[合约=>Au(T+D)]结算价不存在"}
    result = engine.match_record(record)
    assert result["type"]["id"] == "settle_price_not_found"
    assert result["planned_steps"][0]["missing"] == ["trade_date"]
    assert all("sql" not in step for step in result["planned_steps"])
    assert not result["evidence"] and "root" not in result
    query.assert_not_called()
    query.side_effect = None
    query.return_value = {"status": "ok", "rows": [], "cols": []}
    full = engine.diagnose(record)
    assert full["type"] == result["type"] and full["evidence"]
    assert query.call_count == len(result["planned_steps"])


def test_local_log_match_skips_archive_and_snapshots(engine, monkeypatch):
    blocked = Mock(side_effect=AssertionError("unexpected external evidence"))
    monkeypatch.setattr(iquant_log_archive, "lookup_missing_parameter", blocked)
    monkeypatch.setattr(iquant_core, "recover_short_event", blocked)
    monkeypatch.setattr(bis_evidence, "check", blocked)
    monkeypatch.setattr(engine, "_run_sql", blocked)
    text = (
        "[2026-12-02 16:51:56.148 +0800] [DEV] [bis] [101] [http-exec-8] [] [trace1] [] "
        "[/v1/inst/bank_party_info/query] [ERROR] com.kingstar.ceres.bis.config.GlobalExceptionHandler 19 :\n"
        "org.springframework.web.bind.MissingServletRequestParameterException"
    )
    result = engine.match_record({"source": "iquant_log", "text": text})
    assert result["type"]["id"] == "iquant_log_bis_missing_request_parameter_unresolved"
    assert not result["evidence"] and "primary_evidence_ok" not in result
    engine.match_record({"source": "iquant_log", "text": "[front] [ERROR] unknown"})
    blocked.assert_not_called()


def test_batch_checks_escalation_even_beyond_limit():
    svc = Mock()
    svc.escalation_allowed.return_value = False
    items = [{"text": "ordinary"}] * MAX_BATCH + [{"text": "last", "escalate": True}]
    with pytest.raises(Conflict):
        diagnosis.batch_diagnose(svc, items=items)
    svc.diagnose_many_isolated.assert_not_called()


@pytest.mark.parametrize("preopen", [False, True])
def test_monitor_reads_snapshot_without_probing(monkeypatch, preopen):
    store = preopen_store if preopen else probe_store
    job = "run_preopen_job" if preopen else "run_probe_job"
    refresh = Mock(return_value={"services": [{"name": "bis"}]})
    monkeypatch.setattr(store, job, refresh)
    monkeypatch.setattr(store, "load_snapshot", lambda: None)
    assert history.snapshot(preopen=preopen)["status"] == "no_data"
    refresh.assert_not_called()
    assert history.snapshot("bis", True, preopen=preopen) == {"name": "bis"}
    refresh.assert_called_once_with()
    with pytest.raises(NotFound):
        history.snapshot("missing", True, preopen=preopen)
