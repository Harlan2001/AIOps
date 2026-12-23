"""只传递脱敏样本，验证 LangGraph 实际暂停、恢复与分支。"""
import pytest

from ai_ops.application.inspection_graph import InspectionRun


@pytest.mark.parametrize("decision,include,expected", [
    ("reject", True, []), ("confirm", False, ["snapshot"]), ("confirm", True, ["snapshot", "log"]),
])
def test_graph_pause_and_routes(decision, include, expected):
    calls = []

    def collect():
        calls.append("log")
        return {"source": "mock_log", "status": "matched"}

    run = InspectionRun("volume", 4, 3, lambda: calls.append("snapshot"), collect)
    assert calls == [] and run.nodes == ["match", "plan"]
    assert run.graph.get_state(run.config).next == ("approval",)
    output = run.resume(decision, include)
    assert output["nodes"][-1] == "finish"
    assert calls == expected
    assert not run.graph.get_state(run.config).next
    assert output["stage"] == ("rejected" if decision == "reject" else "matched" if include else "verified")
