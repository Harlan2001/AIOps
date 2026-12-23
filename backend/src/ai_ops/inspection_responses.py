"""巡检接口返回模型。可选字段按实际结果输出，禁止夹带未声明的凭据或原始日志。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

from ai_ops.platforms import Platform

Number = int | float
Phase = Literal["pre", "live", "post"]
Status = Literal["normal", "alert", "missing", "unconfigured", "invalid", "stale"]


class Response(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Workflow(Response):
    stage: str
    steps: list[str]
    nodes: list[str]
    can_retry: bool


class HandlingEntry(Response):
    operation: Literal["handle", "pass", "fail"]
    operator: str
    detail: str
    at: str


class Handling(Response):
    state: Literal["pending", "investigating", "resolved"]
    revision: int
    entries: list[HandlingEntry]


class Incident(Response):
    event_id: str
    handling: Handling | None
    last_limit: Number
    stage: str
    advice: str | None
    first_at: str
    last_at: str
    duration_seconds: int
    samples: int
    peak: Number
    priority: Literal["normal", "high"]
    acknowledged: bool
    muted_until: str | None


class SummaryRow(Incident):
    metric: str
    phase: Phase
    state: Literal["active", "unknown", "recovered"]
    recovered_at: str | None = None
    seconds: int | None = None


class Risk(Response):
    metric: str
    event_id: str
    first_at: str
    reasons: list[str]


class Summary(Response):
    day: str
    usable: int
    total: int
    open: int
    unknown: int
    high: int
    recovered: int
    samples: int
    recurrent: int
    mean_recovery_seconds: int | None
    risks: list[Risk]
    hours: dict[str, int]
    incidents: list[SummaryRow]


class Threshold(Response):
    revision: int
    limit: Number | None
    status: Status | None = None
    delta: Number | None = None


class Baseline(Response):
    direction: str
    text: str
    mean: Number | None = None
    low: Number | None = None
    high: Number | None = None
    size: int | None = None


class Check(Response):
    phase: Phase
    status: Status
    delta: Number | None = None
    draft: Threshold | None = None
    baseline: Baseline | None = None
    incident: Incident | None = None
    event_id: str | None = None
    recovered_id: str | None = None
    opened: bool | None = None
    context_id: str | None = None
    workflow: Workflow | None = None
    report: str | None = None
    token: str | None = None


class Measurement(Response):
    value: Number
    limit: Number | None = None
    average: Number | None = None


class Snapshot(Response):
    checked_at: str
    origin: Literal["iquant_preopen"] | None = None
    metrics: dict[str, Measurement]
    bands: dict[str, Baseline] | None = None


class SelfCheck(Response):
    state: Literal["missing", "partial", "ready"]
    rules_ok: bool
    issues: list[str]
    scope: str


class FeedbackSummary(Response):
    total: int
    rated: int
    verified: int
    correct: int
    partial: int
    adopted: int
    assessed: int
    effective: int


class Impact(Response):
    metric: str
    origin: str
    upstream: list[str]
    downstream: list[str]


class ReplayTask(Response):
    state: Literal["pending", "read", "deferred"]
    count: int
    minutes: dict[str, int]
    first_at: str
    last_at: str
    impacts: list[Impact]
    group_id: str | None = None
    revision: int | None = None
    reason: str | None = None
    updated_at: str | None = None


class LogReplay(Response):
    unique: int
    replays: int
    tasks: list[ReplayTask]


class InvalidReplay(Response):
    invalid: Literal[True]


class TradeCounts(Response):
    checked_at: str
    day: str | None = None
    count: int | None = None
    previous_day: str | None = None
    previous_count: int | None = None


class FuturesCounts(TradeCounts):
    status: Literal["available", "missing", "day_mismatch", "unavailable"]


class BondCounts(TradeCounts):
    status: Literal["available", "missing", "review", "unavailable"]
    previous_review: bool | None = None


class BusinessChecks(Response):
    platform: Platform
    source: Literal["mock", "snapshot", "missing"]
    phases: dict[Phase, Snapshot]
    checks: dict[str, Check]
    self_check: SelfCheck
    futures: FuturesCounts | None = None
    bond: BondCounts | None = None
    log_replay: LogReplay | InvalidReplay | None = None
    feedback: FeedbackSummary | None = None
    summary: Summary | None = None


class DailyReport(Response):
    platform: Platform
    source: Literal["mock", "snapshot"]
    text: str
    handover: str


class Feedback(Response):
    revision: int
    corrects: int | None
    verdict: Literal["correct", "partial", "wrong", "unknown"]
    adopted: Literal["yes", "no", "unknown"]
    effect: Literal["yes", "no", "unknown"]
    at: str


class FollowUp(Response):
    state: Literal["pending", "read", "deferred"]
    revision: int
    updated_at: str


class PlanItem(Response):
    status: Status | Literal["failed"]
    value: Number | None = None
    limit: Number | None = None
    average: Number | None = None


class Attempt(Response):
    at: str
    checked_at: str | None
    items: dict[str, PlanItem]


class Plan(Response):
    phase: Phase
    due: str
    metrics: list[str]
    ready: bool
    runs: list[Attempt]


class Totals(Response):
    due: int
    normal: int
    alert: int
    unknown: int
    failed: int
    overdue: int


class Plans(Response):
    platform: Platform
    source: Literal["mock"]
    day: str
    totals: Totals | None
    plans: list[Plan]


class Retry(Response):
    token: str
    workflow: Workflow


class Answer(Response):
    intent: str
    workflow: Workflow
    stage: str
    metric: str
    source: Literal["mock", "snapshot"]
    checked_at: str
    reply: str


class Rejected(Response):
    status: Literal["rejected"]


class Evidence(Response):
    source: Literal["mock_log"]
    status: Literal["matched", "conflict", "missing", "invalid"]
    summary: str
    next_step: str
    case_key: str | None = None
    services: list[str] | None = None


class Experience(Response):
    caseKey: str
    expiresAt: str
    title: str
    scope: str
    method: str
    limit: str
    source: str


class Verified(Response):
    status: Literal["verified"]
    source: Literal["mock"]
    metric: str
    checked_at: str
    value: Number
    limit: Number
    workflow: Workflow
    report_id: str | None = None
    evidence: Evidence | None = None
    experience: Experience | None = None
