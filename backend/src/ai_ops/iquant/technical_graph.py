"""iQuant 单次授权图。只把步骤标识和决定放入检查点，日志、参数和结果留在调用方。"""
from collections.abc import Callable
from typing import TypedDict
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, interrupt
from langsmith import tracing_context

# 键由后端产生，值是既有适配器的动作。不能从客户端传入 SQL 或任意函数名。
TOOLS = {
    "bis": {"risk_snapshot": "risk", "institution_snapshot": "institution"},
    "core": {"business_snapshot": "service"},
}


class State(TypedDict, total=False):
    tools: list[str]
    nodes: list[str]
    action: str
    step: str


class Operations(TypedDict):
    recheck: Callable[[], None]
    execute: Callable[[], None]
    verify: Callable[[], None]


def _plan(state: State):
    return {"nodes": ["plan"]}


def _approve(state: State):
    choice = interrupt({"tools": state["tools"]})
    if choice["step"] not in state["tools"] or choice["action"] not in ("query", "reject", "stop"):
        raise ValueError("无效的步骤或决定")
    return {**choice, "nodes": [*state["nodes"], "approval"]}


def _operation(name):
    def perform(state: State, runtime: Runtime[Operations]):
        runtime.context[name]()
        return {"nodes": [*state["nodes"], name]}
    return perform


def _build():
    graph = StateGraph(State, context_schema=Operations)
    graph.add_node("plan", _plan)
    graph.add_node("approval", _approve)
    for name in ("recheck", "execute", "verify"):
        graph.add_node(name, _operation(name))
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", lambda s: "approval" if s["tools"] else END)
    graph.add_conditional_edges("approval", lambda s: "recheck" if s["action"] == "query" else END)
    graph.add_edge("recheck", "execute")
    graph.add_edge("execute", "verify")
    graph.add_edge("verify", END)
    return graph


_GRAPH = _build()


class TechnicalRun:
    """一个报告版本只运行一次。下一步用新检查点，避免无限累积执行历史。"""

    def __init__(self, report):
        registry = TOOLS[report["kind"]]
        tools = [step["id"] for step in report["steps"]
                 if step.get("can_query") and step["id"] in registry]
        self.graph = _GRAPH.compile(checkpointer=InMemorySaver())
        self.config = {"configurable": {"thread_id": uuid4().hex}}
        with tracing_context(enabled=False):
            state = self.graph.invoke({"tools": tools}, self.config)
        self.pending = bool(state.get("__interrupt__"))
        self.tools = tuple(tools)

    def resume(self, action, step, operations):
        if not self.pending or step not in self.tools or action not in ("query", "reject", "stop"):
            raise ValueError("审批已失效或工具不在计划内")
        self.pending = False
        with tracing_context(enabled=False):
            return self.graph.invoke(Command(resume={"step": step, "action": action}),
                                     self.config, context=operations)["nodes"]
