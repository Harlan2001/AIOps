"""技术排障图只使用内存替身。"""
import pytest

from ai_ops.iquant.technical_graph import TechnicalRun


@pytest.mark.parametrize("action", ["query", "reject", "stop"])
def test_registered_tools(action):
    run = TechnicalRun({"kind": "bis", "steps": [
        {"id": "risk_snapshot", "can_query": True, "detail": "private"},
        {"id": "institution_snapshot", "can_query": False},
        {"id": "business_snapshot", "can_query": True},
    ]})
    checkpoint = run.graph.get_state(run.config)
    assert checkpoint.next == ("approval",)
    assert checkpoint.values == {"tools": ["risk_snapshot"], "nodes": ["plan"]}
    calls = []
    ops = {key: lambda key=key: calls.append(key) for key in ("recheck", "execute", "verify")}
    with pytest.raises(ValueError):
        run.resume(action, "business_snapshot", ops)
    nodes = run.resume(action, "risk_snapshot", ops)
    assert calls == (["recheck", "execute", "verify"] if action == "query" else [])
    assert nodes == ["plan", "approval", *calls]
    with pytest.raises(ValueError):
        run.resume(action, "risk_snapshot", ops)


def test_no_registered_tool():
    run = TechnicalRun({"kind": "core", "steps": [{"id": "classify"}]})
    assert not run.pending


def test_versioned_decisions_and_stop(monkeypatch):
    from collections import OrderedDict
    from contextlib import nullcontext

    from ai_ops.iquant import workflow

    calls = []
    monkeypatch.setattr(workflow, "_RUNS", OrderedDict())
    monkeypatch.setattr(workflow.report_analysis, "explain", lambda *_: {})
    monkeypatch.setattr(workflow, "bind_snapshot_scope", lambda _: nullcontext())

    def fake_run(text, diagnostic, *, execute=False, step_id=None):
        if execute:
            calls.append(step_id)
        return {"kind": "core", "key": "clear-curve", "steps": [
            {"id": "business_snapshot", "can_query": True, "detail": "模拟结果",
             "state": "completed" if execute else "ready",
             "snapshot": {"target": "demo", "query": diagnostic}}]}

    monkeypatch.setattr(workflow, "run", fake_run)
    report = workflow.inspect_case("sample", "one")
    key = report["run_id"]

    def decide(action, rev):
        def diagnose():
            assert action == "query"
            return "one"
        return workflow.query_step("sample", diagnose, key, "business_snapshot", action=action, revision=rev)

    rejected = decide("reject", 1)
    assert rejected["revision"] == 2 and calls == []
    with pytest.raises(workflow.WorkflowChanged):
        decide("query", 1)
    result = decide("query", 2)
    assert result["nodes"] == ["plan", "approval", "recheck", "execute", "verify"]
    assert calls == ["business_snapshot"]
    with pytest.raises(workflow.WorkflowChanged):
        decide("query", 2)
    assert not decide("stop", 3)["can_query"]
    with pytest.raises(workflow.WorkflowChanged):
        decide("query", 4)
    assert calls == ["business_snapshot"]
    changed = workflow.inspect_case("sample", "one")
    with pytest.raises(workflow.WorkflowChanged):
        workflow.query_step("sample", "other", changed["run_id"], "business_snapshot")
    assert calls == ["business_snapshot"]


def test_two_bis_tools_require_independent_approvals(monkeypatch):
    from collections import OrderedDict

    from ai_ops.iquant import workflow

    calls = []
    monkeypatch.setattr(workflow, "_RUNS", OrderedDict())
    monkeypatch.setattr(workflow.report_analysis, "explain", lambda *_: {})

    def simulate(case, database_action):
        if database_action:
            calls.append(database_action)
        return {"risk_lookup": {"status": "ready", "target": {"database": "risk"}, "sql": "mock-risk"},
                "institution_lookup": {"status": "ready", "target": {"database": "bis"}, "sql": "mock-bis"},
                "record": None, "candidates": ["demo"], "timeline": [], "parameter_evidence": [],
                "scope": {"summary": "模拟", "blockers": []}, "trace": "sample", "snapshot": [], "cause": {"status": "unknown",
                "detail": "模拟"}, "field_comparison": "", "confirmed_snapshot": None,
                "historical_value": None, "snapshot_diagnosis": None}

    monkeypatch.setattr(workflow.bis_call_investigation, "run", simulate)
    diagnosis = {"call_analysis": {"mock": True}}
    report = workflow.inspect_case("sample", diagnosis)
    rid = report["run_id"]
    assert not calls
    first = workflow.query_step("sample", diagnosis, rid, "risk_snapshot")
    assert first["awaiting_approval"] and calls == ["risk"]
    with pytest.raises(workflow.WorkflowChanged):
        workflow.query_step("sample", diagnosis, rid, "institution_snapshot", revision=1)
    assert calls == ["risk"]
    second = workflow.query_step("sample", diagnosis, rid, "institution_snapshot", revision=2)
    assert calls == ["risk", "institution"]
    assert second["revision"] == 3
    assert [s["id"] for s in second["steps"] if s.get("attempts")] == ["risk_snapshot", "institution_snapshot"]


def test_concurrent_claim_and_unknown_outcome(monkeypatch):
    from collections import OrderedDict
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from ai_ops.iquant import workflow

    entered, release = Event(), Event()
    calls = []
    monkeypatch.setattr(workflow, "_RUNS", OrderedDict())
    monkeypatch.setattr(workflow.report_analysis, "explain", lambda *_: {})

    def prepare(text, diagnostic, *, execute=False, step_id=None):
        if execute:
            calls.append(step_id)
            entered.set()
            assert release.wait(10)
            raise TimeoutError("模拟响应丢失")
        return {"kind": "core", "key": "clear-curve", "steps": [
            {"id": "business_snapshot", "can_query": True, "snapshot": {"target": "demo"}}]}

    monkeypatch.setattr(workflow, "run", prepare)
    report = workflow.inspect_case("sample", {})
    args = ("sample", {}, report["run_id"], "business_snapshot")
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(workflow.query_step, *args)
        try:
            assert entered.wait(10)
            with pytest.raises(workflow.WorkflowChanged):
                workflow.query_step(*args)
        finally:
            release.set()
        with pytest.raises(TimeoutError):
            future.result()
    with pytest.raises(workflow.WorkflowChanged):
        workflow.query_step(*args)
    assert calls == ["business_snapshot"]
