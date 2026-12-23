"""Offline workspace contracts for platform selection and model policy."""
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from ai_ops.api import app
from ai_ops.service import DiagnosticService
from ai_ops.store import diag_repo


@pytest.fixture(scope="module")
def client():
    # Avoid the live scheduler and database during API contract tests.
    with pytest.MonkeyPatch.context() as patch:
        svc = DiagnosticService()
        patch.setattr(app.state, "service", svc, raising=False)
        patch.setattr(svc.eng, "_run_sql", lambda *_: {"status": "missing_params"})
        patch.setattr(svc, "_persist", Mock())
        yield TestClient(app)


def test_same_text_is_scoped(client):
    body = {"text": "风控项 在市报价市场偏离"}
    svc = app.state.service
    for platform, source in [("dimple", "manual_dimple"), ("iquant", "iquant_manual")]:
        result = client.post("/v1/diagnose", json={**body, "platform": platform}).json()
        assert svc._persist.call_args.args[0]["source"] == source
        kind = (result["rule_res"].get("type") or {}).get("id", "")
        if platform == "iquant":
            assert kind == "iquant_quote_market_deviation"
            assert not result["rule_res"]["primary_evidence_ok"]
        else:
            assert not kind.startswith("iquant_")
    assert client.post("/v1/diagnose", json={
        "platform": "iquant", "record": {"source": "ftr_err"}}).status_code == 422


def test_scoped_rules(client):
    for platform in ("dimple", "iquant"):
        rules = client.get("/v1/rules", params={"platform": platform}).json()["rules"]
        assert rules and all(r["id"].startswith("iquant_") == (platform == "iquant") for r in rules)
        assert any(r["id"].startswith("iquant_log_") for r in rules) == (platform == "iquant")


def test_detail_and_writes_are_scoped(client, monkeypatch):
    monkeypatch.setattr(diag_repo, "get_log", lambda _, **kwargs: {"source": "ftr_err"})
    monkeypatch.setattr(app.state.service, "escalation_allowed", lambda: True)
    update = Mock()
    monkeypatch.setattr(diag_repo, "update_annotation", update)
    path = "/v1/diagnoses/7"
    assert client.get(path + "?platform=dimple").status_code == 200
    assert client.get(path + "?platform=iquant").status_code == 404
    assert client.post(path + "/escalate?platform=iquant").status_code == 404
    assert client.post(path + "/annotation?platform=iquant", json={
        "annot_status": "correct", "annotator": "tester"}).status_code == 404
    update.assert_not_called()


def test_model_policy_and_persistence(client, monkeypatch):
    svc = app.state.service
    model, kb, persist = Mock(), Mock(), Mock()
    model.available.return_value = True
    model.diagnose.return_value = {"root": "mock", "confidence": 0.5, "actions": []}
    monkeypatch.setattr(svc, "llm", model)
    monkeypatch.setattr(svc, "kb", kb)
    monkeypatch.setattr(svc, "_persist", persist)
    body = {"text": "unknown", "platform": "iquant", "auto_fallback": True}
    monkeypatch.setattr(svc, "escalation_allowed", lambda: False)
    assert not client.post("/v1/diagnose", json=body).json()["escalated"]
    assert client.post("/v1/diagnose", json={**body, "escalate": True}).status_code == 409
    model.diagnose.assert_not_called()
    monkeypatch.setattr(svc, "escalation_allowed", lambda: True)
    log = ("[2026-12-02 08:00:00.840 +0800] [DEV] [bis] [ERROR] RDIParseHandler 111 :"
           "\njava.io.FileNotFoundException: /rdi/标准利率互换_20261202.xml.zip (No such file or directory)"
           "\nat com.kingstar.ceres.bis.handler.RDIParseHandler.parserHandler(RDIParseHandler.java:94)")
    result = client.post("/v1/diagnose", json={**body, "text": log}).json()
    assert result["rule_res"]["primary_evidence_ok"]
    assert not result["escalated"]
    assert client.post("/v1/diagnose", json=body).json()["escalated"]
    assert persist.call_count == 3
    model.diagnose.assert_called_once()
    kb.diagnose_card.assert_not_called()
