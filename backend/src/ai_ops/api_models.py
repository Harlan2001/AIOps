"""HTTP 传输模型。仅处理字段格式，平台范围、升级条件等业务约束由应用层判断。"""
from typing import Literal

from pydantic import BaseModel, Field, StrictBool

from ai_ops.platforms import Platform

# ---------- 请求契约（pydantic） ----------


class InspectionFeedback(BaseModel):
    model_config = {"extra": "forbid"}
    platform: Platform
    report_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    revision: int = Field(strict=True, ge=0)
    verdict: Literal["correct", "partial", "wrong", "unknown"]
    adopted: Literal["yes", "no", "unknown"]
    effect: Literal["yes", "no", "unknown"]


class InspectionUnknown(BaseModel):
    model_config = {"extra": "forbid"}
    platform: Platform
    group_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    revision: int = Field(strict=True, ge=0)
    operation: Literal["read", "defer", "resume"]


class InspectionThreshold(BaseModel):
    model_config = {"extra": "forbid"}
    platform: Platform
    metric: str = Field(min_length=1, max_length=32)
    checked_at: str = Field(max_length=64)
    limit: float | None = Field(strict=True, ge=0, allow_inf_nan=False)
    revision: int = Field(strict=True, ge=0)


class InspectionPlan(BaseModel):
    model_config = {"extra": "forbid"}
    platform: Platform
    phase: Literal["pre", "live", "post"]
    day: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    at: str = Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    operation: Literal["schedule", "run"]


class InspectionHandling(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    platform: Platform
    event_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    revision: int = Field(strict=True, ge=0)
    operation: Literal["handle", "pass", "fail"]
    operator: str = Field(min_length=1, max_length=24)
    detail: str = Field(min_length=1, max_length=160)


class InspectionAction(BaseModel):
    model_config = {"extra": "forbid"}
    platform: Platform
    event_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    action: Literal["ack", "mute", "resume", "escalate", "retry"]
    context_id: str | None = None


class InspectionQuestion(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    platform: Platform
    context_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    question: str = Field(min_length=1, max_length=300)


class InspectionReview(BaseModel):
    model_config = {"extra": "forbid"}
    platform: Platform
    token: str
    decision: Literal["confirm", "reject"]
    include_log: StrictBool = False


class RecordQuery(BaseModel):
    """按来源/日期/主键定位错误记录（用于 diagnose 的取数模式）。"""
    source: str | None = None
    date: str = ""
    key: dict | None = None


class DiagnoseRequest(BaseModel):
    """单条诊断：传文本（text 模式），或 source+key 从 GaussDB 取数（record 模式）。

    escalate：D1 方案 C 升级开关，默认 false（零 token、不检索 KB、不调 LLM）。
    """
    text: str | None = None
    platform: Platform | None = None
    auto_fallback: bool = False
    text_source: Literal["iquant_log"] | None = None
    ldate: str = ""
    errcode: int = 0
    lsection: str = ""
    record: RecordQuery | None = None
    include_report: bool = False
    escalate: bool = False


class BatchDiagnoseRequest(BaseModel):
    """批量诊断：items 传文本列表（逐条 escalate），或 source+date 整表回放（纯规则）。"""
    items: list[DiagnoseRequest] | None = None
    source: str | None = None
    date: str = ""


class LogInvestigationRequest(BaseModel):
    model_config = {"extra": "forbid"}
    text: str
    database_action: Literal["risk", "institution", "service", "all"] | None = None


class WorkflowRequest(BaseModel):
    model_config = {"extra": "forbid"}
    text: str
    action: Literal["inspect", "query", "reject", "stop"] = "inspect"
    revision: int = Field(default=1, ge=1, strict=True)
    run_id: str | None = None
    step_id: str | None = None


class AnnotationRequest(BaseModel):
    """人工纠错入参：标注结论 + 正确答案 + 标注人（留痕）。"""
    annot_status: str                       # correct / wrong
    correct_answer: str | None = None
    annotator: str


# ---------- 响应契约（对齐 contract.DiagnosisResult） ----------


class AnswerModel(BaseModel):
    root: str | None = None
    actions: list[str] = []
    confidence: float | None = None
    secondary: list[dict] = []
    evidence_note: str | None = None
    # 语义召回方式：keyword 精确 / synonym 口语同义词 / fuzzy 字符模糊（默认 None）
    match_kind: str | None = None


class DiagnosisResultModel(BaseModel):
    text: str = ""
    errcode: int = 0
    ldate: str = ""
    loc: str = ""
    rule_res: dict | None = None
    kb_card: dict | None = None
    answer: AnswerModel | None = None
    source: str = ""
    escalated: bool = False
    telemetry: dict | None = None
    report: str | None = None


class BatchItemModel(BaseModel):
    record: dict
    result: DiagnosisResultModel | None = None
    error: str | None = None


class BatchResponseModel(BaseModel):
    count: int
    truncated: bool = False
    max_batch: int
    results: list[BatchItemModel]
