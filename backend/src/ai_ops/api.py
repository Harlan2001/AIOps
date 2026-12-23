# -*- coding: utf-8 -*-
"""FastAPI 薄壳（阶段 2·② / D1 方案 C）：薄封装 ai_ops.service.DiagnosticService。

定位：只加壳、不重写内核。
  - 单例服务：lifespan 启动时构建 DiagnosticService，请求经依赖注入获取；
  - 请求/响应用 pydantic 定义契约，响应统一为 contract.DiagnosisResult 形状，
    不再透传 Engine 内部 dict（action→actions 等重命名在服务层完成）；
  - 默认纯规则零 token；escalate=true 且部署允许时才走可选 LLM 升级。
  - 启动：uv sync --extra api && uvicorn ai_ops.api:app --host 0.0.0.0 --port 8000
"""
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ai_ops import api_operations, api_workspace, config
from ai_ops import inspection_responses as responses
from ai_ops.api_models import (
    AnnotationRequest,
    BatchDiagnoseRequest,
    BatchItemModel,
    BatchResponseModel,
    DiagnoseRequest,
    DiagnosisResultModel,
    InspectionAction,
    InspectionFeedback,
    InspectionHandling,
    InspectionPlan,
    InspectionQuestion,
    InspectionReview,
    InspectionThreshold,
    InspectionUnknown,
    LogInvestigationRequest,
    WorkflowRequest,
)
from ai_ops.application import (
    Conflict,
    InvalidInput,
    NotFound,
    Unavailable,
    diagnosis,
    history,
    inspections,
    investigation,
    monitoring,
)
from ai_ops.platforms import Platform
from ai_ops.scheduler import runner as scheduler_runner
from ai_ops.service import MAX_BATCH, DiagnosticService
from ai_ops.store.workspace import WorkspaceError

# ---------- 应用与依赖注入 ----------


@asynccontextmanager
async def lifespan(app: FastAPI):
    service = DiagnosticService()
    app.state.service = service
    # 调度器按各任务的独立配置注册任务。全部关闭时不启动。
    if (config._setting("AIOPS_SCHEDULER_ENABLED") or "false").lower() not in ("true", "1", "on"):
        app.state.scheduler = None
        yield
        return
    scheduler = scheduler_runner.build_scheduler(service)
    scheduler_runner.start_scheduler(scheduler)
    app.state.scheduler = scheduler
    try:
        yield
    finally:
        scheduler_runner.shutdown_scheduler(scheduler)


app = FastAPI(
    title="DIMPLE AIOps 诊断服务",
    description="GaussDB 报错智能诊断（默认纯规则零 token，可选 LLM 升级 + KB 知识卡）",
    version="0.1.0",
    lifespan=lifespan,
)


api_workspace.install(app)
app.include_router(api_operations.router)

def get_service(request: Request) -> DiagnosticService:
    return request.app.state.service


_ERROR_STATUS = {WorkspaceError: 503, NotFound: 404, Conflict: 409, InvalidInput: 422, Unavailable: 503}


def _error_response(request: Request, exc: Exception):
    status = next(code for kind, code in _ERROR_STATUS.items() if isinstance(exc, kind))
    return JSONResponse(status_code=status, content={"detail": str(exc)})


for error in _ERROR_STATUS:
    app.add_exception_handler(error, _error_response)


def _rec_summary(rec: dict) -> dict:
    return {
        "text": rec.get("text", ""),
        "ldate": rec.get("ldate", ""),
        "source": rec.get("source", ""),
        "source_label": rec.get("source_label", ""),
        "errcode": rec.get("errcode", 0),
        "key": rec.get("key"),
    }


def _batch_item(rec, res) -> BatchItemModel:
    """逐条结果：正常给契约 result；隔离捕获的异常给 error（B7）。"""
    if isinstance(res, dict) and res.get("_diagnose_error"):
        return BatchItemModel(record=_rec_summary(rec), error=res["_diagnose_error"])
    return BatchItemModel(record=_rec_summary(rec), result=res)


# ---------- 端点 ----------


@app.get("/healthz")
def healthz(request: Request, platform: Platform | None = None):
    """检查平台诊断库 TCP 端口和规则加载数。省略平台时检查原 GaussDB。"""
    return monitoring.health(get_service(request), platform)


@app.get("/v1/inspections", response_model=responses.BusinessChecks, response_model_exclude_unset=True)
def business_checks(platform: Platform):
    """按平台读取盘前、盘中、盘后汇总。空时段表示尚无数据。"""
    return inspections.business_checks(platform)


@app.get("/v1/inspections/report", response_model=responses.DailyReport, response_model_exclude_unset=True)
def inspection_report(platform: Platform, source: Literal["mock", "snapshot"]):
    """按平台和来源生成当日巡检与复盘文本。"""
    return inspections.report(platform, source)


@app.post("/v1/inspections/feedback", response_model=responses.Feedback, response_model_exclude_unset=True)
def rate_inspection_report(body: InspectionFeedback):
    return inspections.rate_report(**body.model_dump())


@app.post("/v1/inspections/unknown", response_model=responses.FollowUp, response_model_exclude_unset=True)
def review_unknown(body: InspectionUnknown):
    return inspections.review_unknown(**body.model_dump())


@app.post("/v1/inspections/threshold", response_model=responses.Threshold, response_model_exclude_unset=True)
def preview_inspection_threshold(body: InspectionThreshold):
    return inspections.save_threshold(**body.model_dump())


@app.get("/v1/inspections/plans", response_model=responses.Plans, response_model_exclude_unset=True)
def inspection_plans(platform: Platform):
    return inspections.plans(platform)


@app.post("/v1/inspections/plans", response_model=responses.Plans, response_model_exclude_unset=True)
def update_inspection_plans(body: InspectionPlan):
    return inspections.plans(**body.model_dump())


@app.post("/v1/inspections/handling", response_model=responses.Handling, response_model_exclude_unset=True)
def record_handling(body: InspectionHandling):
    return inspections.record_handling(**body.model_dump())


@app.post("/v1/inspections/action", response_model=responses.Incident | responses.Retry, response_model_exclude_unset=True)
def manage_inspection(body: InspectionAction):
    """管理当前模拟告警的提醒，不触发诊断或现场操作。"""
    return inspections.manage_alert(body.platform, body.event_id, body.action, body.context_id)


@app.post("/v1/inspections/ask", response_model=responses.Answer, response_model_exclude_unset=True)
def ask_inspection(body: InspectionQuestion):
    """仅根据本次巡检已取得的证据回答追问，不执行查询。"""
    return inspections.answer_question(body.platform, body.context_id, body.question)


@app.post("/v1/inspections/review", response_model=responses.Verified | responses.Rejected, response_model_exclude_unset=True)
def review_inspection(body: InspectionReview):
    """确认或拒绝一次模拟快照复核。"""
    return inspections.review(body.platform, body.token, body.decision, include_log=body.include_log)


@app.get("/v1/iquant/status")
def iquant_status(service: str | None = None, refresh: bool = False):
    """iQuant 服务状态：初始化状态 / health / 可交易状态（最新快照）。

    refresh=true 时立即执行一次探测并更新快照；否则读取最近一次调度结果。
    service=<name> 仅返回单个服务；从无快照时返回 status=no_data（200，前端可引导）。
    """
    return monitoring.snapshot(service, refresh)


@app.get("/v1/iquant/preopen/status")
def iquant_preopen_status(service: str | None = None, refresh: bool = False):
    """开盘前健康检查：可交易门禁 + bis/commons/front/risk 两维状态（最新快照）。

    refresh=true 立即执行一次检查并更新快照；否则读取最近一次结果。
    service=<name> 仅返回单个服务；从无快照时返回 status=no_data（200，前端可引导）。
    """
    return monitoring.snapshot(service, refresh, preopen=True)


@app.post("/v1/diagnose", response_model=DiagnosisResultModel)
def diagnose(req: DiagnoseRequest, request: Request):
    """单条诊断：默认纯规则零 token；escalate=true 且部署允许时可选 LLM 升级。"""
    return diagnosis.diagnose(get_service(request), **req.model_dump())


@app.post("/v1/diagnose/bis-missing-parameter/investigate")
def investigate_bis_missing_parameter(req: LogInvestigationRequest, request: Request):
    return investigation.investigate_bis(get_service(request), **req.model_dump())


@app.post("/v1/diagnose/workflow")
def investigate_workflow(req: WorkflowRequest, request: Request):
    return investigation.investigate_workflow(get_service(request), **req.model_dump())


@app.post("/v1/diagnose/iquant/investigate")
def investigate_iquant(req: LogInvestigationRequest, request: Request):
    return investigation.investigate_core(get_service(request), **req.model_dump())


@app.post("/v1/batch-diagnose", response_model=BatchResponseModel)
def batch_diagnose(req: BatchDiagnoseRequest, request: Request):
    """批量诊断：items 支持逐条 escalate；source+date 整表回放始终纯规则。"""
    pairs, truncated = diagnosis.batch_diagnose(get_service(request), **req.model_dump())
    return BatchResponseModel(
        count=len(pairs), truncated=truncated, max_batch=MAX_BATCH,
        results=[_batch_item(r, res) for r, res in pairs])


@app.get("/v1/records")
def records(source: str, date: str, request: Request, limit: int | None = None):
    """按来源/日期查询错误记录（供前端表格/调度取数）；limit 有硬上限，默认封顶。"""
    recs, eff_limit = diagnosis.records(get_service(request), source, date, limit)
    return {"count": len(recs), "limit": eff_limit,
            "records": [_rec_summary(r) for r in recs]}


@app.get("/v1/rules")
def rules(request: Request, platform: Platform | None = None):
    """规则清单（类型/runbook/关键词）；覆盖率由 scripts/coverage_scan.py 离线扫描。"""
    return diagnosis.rules(get_service(request), platform)


@app.get("/v1/diagnoses/monitor-summary")
def monitor_summary(business_date: str, line: Literal["metal", "ficc"]):
    """指定平台、业务日的实时异常数量，失败数是诊断执行失败的子集。"""
    return monitoring.monitor_summary(business_date, line)


@app.get("/v1/diagnoses/stats")
def diagnosis_stats(request: Request, start_date: str | None = None,
                    end_date: str | None = None, top_n: int = 10,
                    breakdown: bool = False,
                    line: Literal["all", "metal", "ficc"] = "all"):
    """按业务日期汇总诊断记录。breakdown=true 时额外返回按记录来源及展示分类分组的数量。

    line：业务条线一级分类（all 全部 / metal 贵金属 / ficc 固收）。
    """
    return history.stats(start_date, end_date, top_n, line, breakdown)


@app.get("/v1/diagnoses")
def diagnosis_list(request: Request, source: str | None = None,
                   diag_class: str | None = None, diag_type: str | None = None,
                   category: str | None = None, missing_type: bool = False,
                   diag_status: Literal["success", "error"] | None = None,
                   escalated: bool | None = None,
                   annot_status: str | None = None,
                   start_date: str | None = None, end_date: str | None = None,
                   anomaly_only: bool = False, dimple_only: bool = False,
                   realtime_only: bool = False,
                   line: Literal["all", "metal", "ficc"] = "all",
                   offset: int = 0, limit: int = 50):
    """分页查询历史诊断（支持来源/类型/分类/标注/日期/条线筛选）。

    anomaly_only=True：只返回真实异常（排除行情/持仓/资金等业务数据）。
    dimple_only=True：仅返回 Dimple 来源（向后兼容）。
    realtime_only=True：返回全部实时监控来源（Dimple 或 iQuant），供统一实时页使用；
    历史页均不传，默认查看全部。
    line：业务条线一级分类（all 全部 / metal 贵金属 / ficc 固收）。
    """
    return history.list_logs(
        source=source, diag_class=diag_class, diag_type=diag_type,
        annot_status=annot_status, start_date=start_date, end_date=end_date,
        offset=offset, limit=limit, anomaly_only=anomaly_only, dimple_only=dimple_only,
        realtime_only=realtime_only, line=line, category=category,
        missing_type=missing_type, diag_status=diag_status, escalated=escalated)


@app.get("/v1/diagnoses/{log_id}")
def diagnosis_detail(log_id: int, request: Request, platform: Platform | None = None):
    return history.scoped_log(log_id, platform)


@app.post("/v1/diagnoses/{log_id}/escalate", response_model=DiagnosisResultModel)
def diagnosis_escalate(log_id: int, request: Request, platform: Platform | None = None):
    """已有日志的按需升级预览，不新增手工诊断事件、不覆盖原始日志。"""
    return history.preview(get_service(request), log_id, platform)


@app.post("/v1/diagnoses/{log_id}/annotation")
def annotate_diagnosis(log_id: int, req: AnnotationRequest, request: Request,
                       platform: Platform | None = None):
    """人工确认/纠错：写回标注字段并记录标注人与时间。"""
    return history.annotate(log_id, platform, **req.model_dump())
