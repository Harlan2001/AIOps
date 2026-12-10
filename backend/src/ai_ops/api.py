# -*- coding: utf-8 -*-
"""FastAPI 薄壳（阶段 2·② / D1 方案 C）：薄封装 ai_ops.service.DiagnosticService。

定位：只加壳、不重写内核。
  - 单例服务：lifespan 启动时构建 DiagnosticService，请求经依赖注入获取；
  - 请求/响应用 pydantic 定义契约，响应统一为 contract.DiagnosisResult 形状，
    不再透传 Engine 内部 dict（action→actions 等重命名在服务层完成）；
  - 默认纯规则零 token；escalate=true 且部署允许时才走可选 LLM 升级。
  - 启动：uv sync --extra api && uvicorn ai_ops.api:app --host 0.0.0.0 --port 8000
"""
import json
import re
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

from ai_ops import reporting
from ai_ops.engine.db import DatabaseUnavailable
from ai_ops.engine.error_records import RecordKeyError
from ai_ops.iquant import bis_call_investigation, iquant_core, iquant_log, workflow
from ai_ops.iquant.preopen import store as preopen_store
from ai_ops.iquant.probe import store as probe_store
from ai_ops.scheduler import runner as scheduler_runner
from ai_ops.service import MAX_BATCH, DiagnosticService
from ai_ops.store import diag_repo

# ---------- 请求契约（pydantic） ----------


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
    action: Literal["inspect", "query"] = "inspect"
    run_id: str | None = None
    step_id: str | None = None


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


# ---------- 应用与依赖注入 ----------


@asynccontextmanager
async def lifespan(app: FastAPI):
    service = DiagnosticService()
    app.state.service = service
    # 方案 A：仅在 schedule.enabled=true 时创建并启动进程内巡检，默认 None 不启动。
    scheduler = scheduler_runner.build_scheduler(service)
    scheduler_runner.start_scheduler(scheduler)
    app.state.scheduler = scheduler
    yield
    scheduler_runner.shutdown_scheduler(scheduler)


app = FastAPI(
    title="DIMPLE AIOps 诊断服务",
    description="GaussDB 报错智能诊断（默认纯规则零 token，可选 LLM 升级 + KB 知识卡）",
    version="0.1.0",
    lifespan=lifespan,
)


def get_service(request: Request) -> DiagnosticService:
    return request.app.state.service


def _require_source(svc, source):
    """统一 source 校验（B5）：未知来源一律 404，杜绝 KeyError→500。"""
    sources = svc.sources()
    if source not in sources:
        raise HTTPException(404, "未知错误来源：%s（可选：%s）"
                            % (source, "、".join(sources)))
    return sources[source]


_IQUANT_ERROR_HEADER = re.compile(
    r"(?m)^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}[^\]\r\n]*\][^\r\n]*\[ERROR\]"
)


def _text_record(req: DiagnoseRequest, *, detect_iquant=False) -> dict:
    rec = {"text": req.text or "", "ldate": req.ldate,
           "errcode": req.errcode, "lsection": req.lsection}
    source = req.text_source
    if not source and (
        (detect_iquant and iquant_log.is_structured_event(rec["text"]))
        or iquant_log.is_bis_missing_parameter_event(rec["text"])
    ):
        source = "iquant_log"
    if source:
        if len(_IQUANT_ERROR_HEADER.findall(rec["text"])) > 1:
            raise HTTPException(422, "请每次粘贴一条 iQuant ERROR 首行及其堆栈")
        rec.update(source=source, input_mode="text")
    return rec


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
def healthz(request: Request):
    """存活 + 深度自检：GaussDB 连接、规则加载数。"""
    svc = get_service(request)
    gauss = svc.check_gauss()
    return {
        "status": "ok" if gauss["ok"] else "degraded",
        "service": "ai-ops-api",
        "gauss": {"ok": gauss["ok"], "msg": gauss["msg"]},
        "rules_count": len(svc.eng.types),
        "noise_keywords": len(svc.eng.noise_kw),
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


@app.get("/v1/iquant/status")
def iquant_status(service: str | None = None, refresh: bool = False):
    """iQuant 服务状态：初始化状态 / health / 可交易状态（最新快照）。

    refresh=true 时立即执行一次探测并更新快照；否则读取最近一次调度结果。
    service=<name> 仅返回单个服务；从无快照时返回 status=no_data（200，前端可引导）。
    """
    if refresh:
        snapshot = probe_store.run_probe_job()
    else:
        snapshot = probe_store.load_snapshot()
    if not snapshot:
        return {"status": "no_data",
                "message": "尚未完成首次探测，可传 refresh=true 立即探测"}
    if service:
        found = next((s for s in snapshot.get("services", [])
                      if s.get("name") == service), None)
        if found is None:
            raise HTTPException(404, "服务不存在：%s" % service)
        return found
    return snapshot


@app.get("/v1/iquant/preopen/status")
def iquant_preopen_status(service: str | None = None, refresh: bool = False):
    """开盘前健康检查：可交易门禁 + bis/commons/front/risk 两维状态（最新快照）。

    refresh=true 立即执行一次检查并更新快照；否则读取最近一次结果。
    service=<name> 仅返回单个服务；从无快照时返回 status=no_data（200，前端可引导）。
    """
    if refresh:
        snapshot = preopen_store.run_preopen_job()
    else:
        snapshot = preopen_store.load_snapshot()
    if not snapshot:
        return {"status": "no_data",
                "message": "尚未完成首次检查，可传 refresh=true 立即检查"}
    if service:
        found = next((s for s in snapshot.get("services", [])
                      if s.get("name") == service), None)
        if found is None:
            raise HTTPException(404, "服务不存在：%s" % service)
        return found
    return snapshot


@app.post("/v1/diagnose", response_model=DiagnosisResultModel)
def diagnose(req: DiagnoseRequest, request: Request):
    """单条诊断：默认纯规则零 token；escalate=true 且部署允许时可选 LLM 升级。"""
    svc = get_service(request)

    # D1 硬熔断：部署未启用升级能力时，escalate=true 直接 409（可审计、不静默）
    if req.escalate and not svc.escalation_allowed():
        raise HTTPException(
            409, "当前部署未启用 LLM 升级能力（config/llm.yaml allow_escalation=false），"
                 "拒绝升级；如需升级请由部署方开启允许位")

    if req.record and req.record.source:
        if req.text_source:
            raise HTTPException(422, "请在粘贴技术日志和从来源取数中选择一种方式")
        # record 模式：从 GaussDB 错误表取数
        src = _require_source(svc, req.record.source)
        key = dict(req.record.key or {})
        if req.record.date and src.date_col not in key:
            key[src.date_col] = req.record.date
        try:
            rec = svc.get_record(req.record.source, key)
        except RecordKeyError as e:
            raise HTTPException(422, str(e))
        except DatabaseUnavailable as e:
            raise HTTPException(503, str(e))
        if rec is None:
            raise HTTPException(404, "记录不存在：%s %s" % (req.record.source, key))
    else:
        rec = _text_record(req, detect_iquant=True)
        if rec.get("source") == "iquant_log":
            rec["defer_business_snapshot"] = True

    if not (rec.get("text") or "").strip():
        raise HTTPException(422, "text 为空：请提供报错文本或有效的取数主键")

    if req.escalate:
        out = svc.diagnose_escalated(rec)  # LLM 不可用时内部已优雅降级，200 返回
    else:
        out = svc.diagnose_rule_only(rec)

    if req.include_report:
        # 纯规则/升级路径的 rule_res 都可渲染为文本报告
        out["report"] = reporting.render_rule(out["rule_res"])
    return out


@app.post("/v1/diagnose/bis-missing-parameter/investigate")
def investigate_bis_missing_parameter(req: LogInvestigationRequest, request: Request):
    if req.database_action == "service":
        raise HTTPException(422, "此诊断仅支持风控结果或 BIS 机构记录查询。")
    record = _text_record(DiagnoseRequest(text=req.text, text_source="iquant_log"))
    rule_result = get_service(request).eng.diagnose(record, check_bis_snapshot=False)
    if not (analysis := rule_result.get("call_analysis")):
        raise HTTPException(422, "请提供包含请求路径和链路标识的 BIS 机构查询缺参日志。")
    return bis_call_investigation.run(analysis, database_action=req.database_action)


@app.post("/v1/diagnose/workflow")
def investigate_workflow(req: WorkflowRequest, request: Request):
    record = _text_record(DiagnoseRequest(text=req.text, text_source="iquant_log"))
    diagnostic = get_service(request).eng.diagnose(record, check_bis_snapshot=False)
    try:
        if req.action == "inspect":
            return workflow.inspect_case(record["text"], diagnostic)
        if not req.run_id or not req.step_id:
            raise HTTPException(422, "请先关联证据，再执行本次报告中的具体查询步骤。")
        return workflow.query_step(record["text"], diagnostic, req.run_id, req.step_id)
    except workflow.WorkflowChanged as error:
        raise HTTPException(409, str(error)) from error
    except workflow.WorkflowUnavailable as error:
        raise HTTPException(422, str(error)) from error


@app.post("/v1/diagnose/iquant/investigate")
def investigate_iquant(req: LogInvestigationRequest, request: Request):
    if req.database_action not in (None, "service"):
        raise HTTPException(422, "此诊断仅支持匹配的服务库查询。")
    record = _text_record(DiagnoseRequest(text=req.text, text_source="iquant_log"))
    # 此处先识别规则，业务库查询由专项取证执行。
    result = get_service(request).eng.diagnose(record, check_bis_snapshot=False)
    if result.get("core_investigation"):
        if investigation := iquant_core.run(record["text"], result, query_database=req.database_action == "service"):
            return investigation
    raise HTTPException(422, "请提供受支持的 iQuant 核心服务报错，保留完整日志首行。")


@app.post("/v1/batch-diagnose", response_model=BatchResponseModel)
def batch_diagnose(req: BatchDiagnoseRequest, request: Request):
    """批量诊断：items 支持逐条 escalate；source+date 整表回放始终纯规则。"""
    svc = get_service(request)
    truncated = False

    if req.items:
        recs, flags = [], []
        for it in req.items:
            # 任一条目要求升级而部署不允许 → 整体 409（显式、可审计）
            if it.escalate and not svc.escalation_allowed():
                raise HTTPException(
                    409, "当前部署未启用 LLM 升级能力，条目 %s 的 escalate=true 被拒绝"
                         % (it.text or "")[:40])
            recs.append(_text_record(it))
            flags.append(it.escalate)
        keep = [i for i, r in enumerate(recs) if r["text"].strip()]
        recs = [recs[i] for i in keep]
        flags = [flags[i] for i in keep]
        # 与 source+date 路径一致的硬上限，防止超大 items 长期占用 worker
        if len(recs) > MAX_BATCH:
            recs = recs[:MAX_BATCH]
            flags = flags[:MAX_BATCH]
            truncated = True
    elif req.source and req.date:
        _require_source(svc, req.source)
        # 整表回放：纯规则、不做 LLM 扇出；取数带上限（+1 探测截断）
        try:
            recs = svc.list_records(req.source, req.date, limit=MAX_BATCH + 1)
        except DatabaseUnavailable as e:
            raise HTTPException(503, str(e))
        if len(recs) > MAX_BATCH:
            recs = recs[:MAX_BATCH]
            truncated = True
        flags = None
    else:
        raise HTTPException(422, "需提供 items（文本列表）或 source+date（取数回放）")

    pairs = svc.diagnose_many_isolated(recs, escalate_flags=flags)
    return BatchResponseModel(
        count=len(pairs), truncated=truncated, max_batch=MAX_BATCH,
        results=[_batch_item(r, res) for r, res in pairs])


@app.get("/v1/records")
def records(source: str, date: str, request: Request, limit: int | None = None):
    """按来源/日期查询错误记录（供前端表格/调度取数）；limit 有硬上限，默认封顶。"""
    svc = get_service(request)
    _require_source(svc, source)
    eff_limit = MAX_BATCH if limit is None else max(1, min(limit, MAX_BATCH))
    try:
        recs = svc.list_records(source, date, limit=eff_limit)
    except DatabaseUnavailable as e:
        raise HTTPException(503, str(e))
    return {"count": len(recs), "limit": eff_limit,
            "records": [_rec_summary(r) for r in recs]}


@app.get("/v1/rules")
def rules(request: Request):
    """规则清单（类型/runbook/关键词）；覆盖率由 scripts/coverage_scan.py 离线扫描。"""
    svc = get_service(request)
    items = [{
        "id": t.get("id"),
        "title": t.get("title"),
        "runbook": t.get("runbook"),
        "keywords": t.get("keywords", []),
        "err_codes": t.get("err_codes", []),
    } for t in svc.eng.types]
    return {
        "total": len(items),
        "noise_keywords": svc.eng.noise_kw,
        "rules": items,
        "coverage": "覆盖率由 scripts/coverage_scan.py 离线扫描（口径：7 张历史表全量条数为分母、TOP200 骨架命中为分子）",
    }


# ---------- M2：历史诊断与统计（只读持久化表） ----------


def _store_unavailable(e):
    """存储未就绪（表未建/库不可达）统一转 503，不抛 500。"""
    raise HTTPException(
        503, "诊断结果存储未就绪（请先执行 scripts/init_diag_log.sql 并开启 store）：%s"
        % (type(e).__name__))


@app.get("/v1/diagnoses/stats")
def diagnosis_stats(request: Request, start_date: str | None = None,
                    end_date: str | None = None, top_n: int = 10,
                    line: Literal["all", "metal", "ficc"] = "all"):
    """聚合统计：按日趋势、高频类型 TOP、分类分布、升级/异常率、标注量。

    line：业务条线一级分类（all 全部 / metal 贵金属 / ficc 固收）。
    """
    try:
        return diag_repo.stats(
            start_date=start_date, end_date=end_date,
            top_n=max(1, min(top_n, 50)), line=line)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        _store_unavailable(e)


@app.get("/v1/diagnoses")
def diagnosis_list(request: Request, source: str | None = None,
                   diag_class: str | None = None, diag_type: str | None = None,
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
    try:
        return diag_repo.list_logs(
            source=source, diag_class=diag_class, diag_type=diag_type,
            annot_status=annot_status, start_date=start_date,
            end_date=end_date, offset=max(0, offset),
            limit=max(1, min(limit, 200)),
            exclude_business=anomaly_only, dimple_only=dimple_only,
            realtime_only=realtime_only, line=line)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        _store_unavailable(e)


@app.get("/v1/diagnoses/{log_id}")
def diagnosis_detail(log_id: int, request: Request):
    """单条历史诊断详情（含完整结果快照）。"""
    try:
        row = diag_repo.get_log(log_id)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        _store_unavailable(e)
    if row is None:
        raise HTTPException(404, "诊断记录不存在：%s" % log_id)
    return row


def _json_dict(raw):
    """读取日志中的 JSON 对象；历史脏数据/空值统一降级为空 dict。"""
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _record_from_log(row):
    """从已有日志重建诊断输入，并恢复原快照中的采集/反查参数。"""
    snapshot = _json_dict(row.get("result_json"))
    rule_res = snapshot.get("rule_res")
    params = rule_res.get("params") if isinstance(rule_res, dict) else None
    rec = {
        "text": row.get("error_text") or "",
        "ldate": row.get("business_date") or "",
        "errcode": row.get("error_code") or 0,
        "lsection": "",
        "source": row.get("source") or "",
        "key": _json_dict(row.get("key_json")),
    }
    if isinstance(params, dict):
        rec["params"] = params
    return rec


@app.post("/v1/diagnoses/{log_id}/escalate", response_model=DiagnosisResultModel)
def diagnosis_escalate(log_id: int, request: Request):
    """已有日志的按需升级预览，不新增手工诊断事件、不覆盖原始日志。"""
    svc = get_service(request)
    if not svc.escalation_allowed():
        raise HTTPException(
            409, "当前部署未启用 LLM 升级能力（config/llm.yaml allow_escalation=false），"
                 "拒绝升级；如需升级请由部署方开启允许位")
    try:
        row = diag_repo.get_log(log_id)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        _store_unavailable(e)
    if row is None:
        raise HTTPException(404, "诊断记录不存在：%s" % log_id)
    rec = _record_from_log(row)
    if not rec["text"].strip():
        raise HTTPException(422, "日志 %s 的报错文本为空，无法升级诊断" % log_id)
    return svc.diagnose_escalated_ephemeral(rec)


class AnnotationRequest(BaseModel):
    """人工纠错入参：标注结论 + 正确答案 + 标注人（留痕）。"""
    annot_status: str                       # correct / wrong
    correct_answer: str | None = None
    annotator: str


@app.post("/v1/diagnoses/{log_id}/annotation")
def annotate_diagnosis(log_id: int, req: AnnotationRequest, request: Request):
    """人工确认/纠错：写回标注字段并记录标注人与时间。"""
    if req.annot_status not in ("correct", "wrong"):
        raise HTTPException(422, "annot_status 仅支持 correct / wrong")
    if not req.annotator.strip():
        raise HTTPException(422, "annotator 不能为空（需标注人留痕）")
    try:
        if diag_repo.get_log(log_id) is None:
            raise HTTPException(404, "诊断记录不存在：%s" % log_id)
        diag_repo.update_annotation(
            log_id, req.annot_status,
            req.correct_answer, req.annotator.strip())
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        _store_unavailable(e)
    return {"id": log_id, "annot_status": req.annot_status,
            "annotator": req.annotator.strip(), "status": "updated"}
