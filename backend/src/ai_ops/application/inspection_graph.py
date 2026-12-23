"""三项巡检的单步取证图。每个活动上下文独占内存检查点，不使用模型或远程追踪。"""
from typing import TypedDict
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from langsmith import tracing_context

from ai_ops.application import Conflict


class State(TypedDict, total=False):
    metric: str
    value: float
    limit: float
    decision: str
    include_log: bool
    stage: str
    evidence: dict
    nodes: list[str]


def _step(state, node, **updates):
    return {"nodes": [*state.get("nodes", []), node], **updates}


def _match(state):
    if state["value"] <= state["limit"]:
        raise Conflict("当前指标未超限")
    return _step(state, "match")


def _plan(state):
    return _step(state, "plan", stage="pending")


def _approval(state):
    # 中断前不读文件。恢复时本节点从头执行，不能在此提前消费授权。
    choice = interrupt({"metric": state["metric"], "operation": "review_mock"})
    if choice["decision"] not in ("confirm", "reject"):
        raise Conflict("无效决定")
    return _step(state, "approval", decision=choice["decision"], include_log=choice["include_log"])


def _finish(state):
    stage = "rejected" if state["decision"] == "reject" else state["stage"]
    return _step(state, "finish", stage=stage)


class InspectionRun:
    """调用者在锁内领取令牌，图只持有脱敏数值与受限回调，不保存令牌和原始文件。"""

    def __init__(self, metric, value, limit, verify, collect):
        def snapshot(state):
            verify()
            return _step(state, "snapshot", stage="verified")

        def evidence(state):
            return _step(state, "evidence", evidence=collect())

        def validate(state):
            proof = state["evidence"]
            if proof.get("source") != "mock_log" or proof.get("status") not in (
                "matched", "missing", "invalid", "conflict"
            ):
                raise Conflict("证据来源或状态不合法")
            return _step(state, "validate", stage=proof["status"])

        graph = StateGraph(State)
        for name, node in (("match", _match), ("plan", _plan), ("approval", _approval),
                           ("snapshot", snapshot), ("evidence", evidence), ("validate", validate),
                           ("finish", _finish)):
            graph.add_node(name, node)
        graph.add_edge(START, "match")
        graph.add_edge("match", "plan")
        graph.add_edge("plan", "approval")
        graph.add_conditional_edges("approval", lambda s: "snapshot" if s["decision"] == "confirm" else "finish",
                                    ["snapshot", "finish"])
        graph.add_conditional_edges("snapshot", lambda s: "evidence" if s["include_log"] else "finish",
                                    ["evidence", "finish"])
        graph.add_edge("evidence", "validate")
        graph.add_edge("validate", "finish")
        graph.add_edge("finish", END)
        self.graph = graph.compile(checkpointer=InMemorySaver())
        self.config = {"configurable": {"thread_id": uuid4().hex}}
        with tracing_context(enabled=False):
            pending = self.graph.invoke({"metric": metric, "value": value, "limit": limit}, self.config)
        if not pending.get("__interrupt__"):
            raise Conflict("排障流程未进入待确认状态")
        self.nodes = pending["nodes"]

    def resume(self, decision, include_log):
        choice = {"decision": decision, "include_log": include_log}
        with tracing_context(enabled=False):
            return self.graph.invoke(Command(resume=choice), self.config)
