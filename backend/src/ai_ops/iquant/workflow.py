"""Select and describe executable iQuant investigations from the matched rule."""

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from threading import Lock
from uuid import uuid4

from ai_ops.iquant import bis_call_investigation, iquant_core, report_analysis
from ai_ops.iquant.technical_graph import TOOLS, TechnicalRun
from ai_ops.store.readonly import bind_snapshot_scope


@dataclass(frozen=True)
class Plan:
    key: str
    title: str
    correlate: str
    query: str = ""


_BIS_PARAMETER = Plan(
    "bis-parameter", "接口缺参", "关联风控回包和 BIS 子调用", "核对风控记录和机构主数据",
)
_CURVE = Plan("clear-curve", "清算曲线缺失", "关联债券、计算日及曲线构建", "核对债券日度指标")
_CLEAR = Plan("clear-bond-data", "清算债券资料", "定位受影响持仓和下游资料请求")
_BIS_RELATION = Plan("bis-relation", "交易员关系查询", "追溯原查询条件", "核对交易员关系记录")
_RDI_IMPORT = Plan("rdi-import", "文件下载与导入", "关联文件、批次和导入步骤", "核对导入任务状态")
_RDI_DOWNLOAD = Plan("rdi-download", "参考数据下载", "按业务日和文件名关联 FTP 与导入日志")
_MQ = Plan("market-message", "行情消息", "按业务键关联发布端和消费端")
_MARKET_SUMMARY = Plan("market-summary", "行情汇总", "定位消费消息、债券和汇总异常", "核对行情汇总记录")
_SOCKET = Plan("tcp-reconnect", "TCP 重连", "关联同轮心跳、目标地址和重连结果")
_POOL = Plan("db-connection-pool", "数据库连接池", "关联同连接池的校验和超时记录")
_SCHEDULE = Plan("schedule-registry", "调度注册", "关联执行器、调度中心和注册结果")
_CONNECTION = Plan("service-connection", "服务接入", "关联监听实例和原业务请求")
_CONTEXT = Plan("request-context", "调用上下文", "关联后台任务或请求的执行身份")
_GENERIC = Plan("log-evidence", "通用日志取证", "查找同次请求的上下游记录")

_PLANS = {
    "clear_curve_missing": _CURVE,
    "clear_maturity_bond_detail": _CLEAR,
    "bis_trader_relation_multiple_rows": _BIS_RELATION,
    "bis_rdi_file_missing": _RDI_IMPORT,
    "bis_rdi_table_import_failed": _RDI_IMPORT,
    "rdi_ftp_remote_missing": _RDI_DOWNLOAD,
    "rdi_download_failure_summary": _RDI_DOWNLOAD,
    "front_quote_multiple_rows": _MARKET_SUMMARY,
    "mq_consumer_handle_failed": _MQ,
    "mq_producer_fail": _MQ,
    "socket_heartbeat_inactive": _SOCKET,
    "socket_reconnect_refused": _SOCKET,
    "pool_validation_failed": _POOL,
    "swap_xxl_registry_timeout": _SCHEDULE,
    "tomcat_socket_accept_failed": _CONNECTION,
    "outbound_user_context_missing": _CONTEXT,
}


class WorkflowUnavailable(ValueError):
    """The log has no supported workflow or the requested action is out of scope."""


def _step(key, title, state, detail, source=None, **data):
    return {"id": key, "title": title, "state": state, "detail": detail, "source": source, **data}


def _lookup_step(key, title, snapshot, fallback, *, input_source=None):
    if not snapshot:
        return _step(key, title, "blocked", fallback)
    status = snapshot.get("status")
    state = {"ready": "ready", "ok": "completed", "error": "failed", "denied": "failed"}.get(status, "blocked")
    detail = snapshot.get("detail") or snapshot.get("message") or snapshot.get("error") or fallback
    return _step(key, title, state, detail, input_source, kind="sql", snapshot=snapshot,
                 can_query=_can_query(snapshot), depends_on=["correlate"])


def _can_query(snapshot):
    if not snapshot or snapshot.get("status") not in {"ready", "ok", "error"}:
        return False
    return bool((snapshot.get("target") or {}).get("database") and (
        snapshot.get("sql") or (snapshot.get("query") and not snapshot["query"].get("missing"))
    ))


def _bis_steps(case, evidence):
    risk, institution = evidence["risk_lookup"], evidence["institution_lookup"]
    record = evidence["record"]
    candidate_count = len(evidence["candidates"])
    failure_source = next((item["source"] for item in evidence["timeline"]
                           if item["phase"] == "BIS 拒绝机构查询"), None)
    if risk:
        risk = {**risk, "cols": ["result_id", "order_id", "trade_id", "trade_part", "状态"],
                "rows": [[row.get(key) for key in ("result_id", "order_id", "trade_id", "trade_part", "state")]
                         for row in evidence["snapshot"]]}
    elif evidence.get("risk_query_template"):
        risk = {"status": "not_run", "query": evidence["risk_query_template"],
                "detail": evidence.get("risk_lookup_detail")}
    source = record["source"] if record else case.get("risk_response_source")
    field_evidence = ([evidence["historical_value"]] if evidence.get("historical_value") else [])
    field_evidence.extend(row for row in evidence["parameter_evidence"] if row["state"] != "unknown")
    steps = [
        _step("classify", "确认 BIS 缺少必填参数", "completed",
              "接口拒绝请求：instId 缺失。", failure_source, kind="log"),
        _step("correlate", _BIS_PARAMETER.correlate, "completed" if record or candidate_count else "blocked",
              evidence["scope"]["summary"], source, kind="log", timeline=evidence["timeline"],
              inputs=[{"label": "trace", "value": evidence["trace"]}],
              candidates=evidence["candidates"], depends_on=["classify"]),
        _lookup_step("risk_snapshot", "查询 RISK_RESULT 当前记录", risk,
                     "尚未从回包或子调用取得可绑定的 resultId。", input_source=source),
        _lookup_step("institution_snapshot", "核对 BIS 机构主数据", institution,
                     "需要已锁定的原订单或成交，以及该记录的机构标识。",
                     input_source=evidence.get("institution_input_source")),
        _step("compare", "比对故障时参数和当前快照",
              "completed" if evidence["cause"]["status"] == "localized" else "blocked",
              evidence["field_comparison"] or next(iter(evidence["scope"]["blockers"]), evidence["cause"]["detail"]),
              kind="decision", fields=field_evidence, depends_on=["correlate"]),
    ]
    return steps, _can_query(risk) or _can_query(institution)


def _core_steps(plan, result):
    snapshot = result.get("snapshot")
    primary = result["evidence"][0] if result["evidence"] else {}
    correlated = len(result["evidence"]) > 1
    steps = [
        _step("classify", "识别故障类型和发生实例", "completed", result["title"], primary.get("source"), kind="log"),
        _step("correlate", plan.correlate, "completed" if correlated or result["status"] == "observed" else "blocked",
              (result.get("scope") or {}).get("summary") or result["detail"], kind="log",
              inputs=result["facts"], logs=result["evidence"], depends_on=["classify"]),
    ]
    if plan.query:
        steps.append(_lookup_step("business_snapshot", plan.query, snapshot,
                                  "尚未取得可用于该查询的业务键或已授权数据源。",
                                  input_source="同次日志与业务定位（见关联步骤）"))

    missing = (result.get("scope") or {}).get("blockers") or result["pending"]
    if missing:
        steps.append(_step("missing_evidence", "补齐决定性证据", "blocked", missing[0],
                           kind="decision", depends_on=["correlate"]))
    return steps, _can_query(snapshot)


def run(text, diagnostic, *, execute=False, step_id=None):
    """Route by the server's diagnosis. The input never contains a SQL statement or a data source."""
    rule_id = (diagnostic.get("type") or {}).get("id", "")
    if case := diagnostic.get("call_analysis"):
        actions = TOOLS["bis"]
        if execute and step_id not in actions:
            raise WorkflowUnavailable("此流程没有该查询步骤。")
        evidence = bis_call_investigation.run(case, database_action=actions[step_id] if execute else None)
        steps, can_query = _bis_steps(case, evidence)
        plan = _BIS_PARAMETER
        kind = "bis"
    elif diagnostic.get("core_investigation"):
        plan = _PLANS.get(rule_id.removeprefix("iquant_log_"), _GENERIC)
        if execute and (not plan.query or step_id not in TOOLS["core"]):
            raise WorkflowUnavailable("此流程使用日志和调用证据，没有业务库查询步骤。")
        evidence = iquant_core.run(text, diagnostic, query_database=execute)
        if not evidence:
            raise WorkflowUnavailable("未找到可定位实例的完整 iQuant 日志首行。")
        steps, can_query = _core_steps(plan, evidence)
        kind = "core"
    else:
        raise WorkflowUnavailable("此报错尚未关联到可执行的 iQuant 排障流程。")
    return {"key": plan.key, "title": plan.title, "rule_id": rule_id, "kind": kind,
            "steps": steps, "can_query": can_query, "evidence": evidence}


_RUN_LIMIT = 48
_RUN_AGE_SECONDS = 3600
_RUNS = OrderedDict()
_LOCK = Lock()


class WorkflowChanged(WorkflowUnavailable):
    """The inspected scope is unavailable or has changed; prepare a new run."""


def _clock():
    return datetime.now(timezone.utc)


def _fingerprint(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _scope_of(step):
    snapshot = step.get("snapshot") or {}
    return snapshot.get("target"), snapshot.get("query"), snapshot.get("sql")


def _previous_results(old, fresh, selected):
    previous = {item["id"]: item for item in old["steps"]}
    for index, step in enumerate(fresh["steps"]):
        prior = previous.get(step["id"])
        if (step["id"] != selected and step.get("can_query") and prior and prior.get("attempts")
                and _scope_of(step) == _scope_of(prior)):
            fresh["steps"][index] = prior

    if fresh["kind"] == "bis":
        prior = old["evidence"]
        current = fresh["evidence"]
        if selected == "institution_snapshot" and any(
            item["id"] == "risk_snapshot" and item.get("attempts") for item in fresh["steps"]
        ):
            for key in ("risk_lookup", "snapshot", "confirmed_snapshot", "snapshot_diagnosis"):
                current[key] = prior[key]
            if prior["historical_value"] == current["historical_value"]:
                current["field_comparison"] = prior["field_comparison"]
        if selected == "risk_snapshot" and any(
            item["id"] == "institution_snapshot" and item.get("attempts") for item in fresh["steps"]
        ):
            current["institution_lookup"] = prior["institution_lookup"]
            current["institution"] = prior["institution"]


@dataclass
class _Entry:
    created: datetime
    fingerprint: str
    report: dict
    graph: TechnicalRun
    busy: bool = False


def _entry(created, fingerprint, report):
    graph = TechnicalRun(report)
    report["awaiting_approval"] = graph.pending
    report["can_query"] = graph.pending
    return _Entry(created, fingerprint, report, graph)


def inspect_case(text, diagnostic):
    result = run(text, diagnostic)
    result["analysis"] = report_analysis.explain(diagnostic, result)
    now = _clock()
    result.update(run_id=uuid4().hex, version="1", revision=1, inspected_at=now.isoformat(),
                  nodes=["plan"], decision="inspect")
    entry = _entry(now, _fingerprint(text), result)
    with _LOCK:
        if len(_RUNS) >= _RUN_LIMIT:
            victim = next((key for key, item in _RUNS.items() if not item.busy), None)
            if victim is None:
                raise WorkflowChanged("所有排障任务均在执行，请稍后重试。")
            del _RUNS[victim]
        _RUNS[result["run_id"]] = entry
    return result


def query_step(text, diagnostic, run_id, step_id, *, revision=1, action="query"):
    """锁内领取报告版本，锁外运行单步。拒绝/停止不解析日志、不访问数据源。"""
    with _LOCK:
        entry = _RUNS.get(run_id)
        if (not entry or entry.busy or entry.report["revision"] != revision
                or (_clock() - entry.created).total_seconds() > _RUN_AGE_SECONDS
                or entry.fingerprint != _fingerprint(text) or step_id not in entry.graph.tools
                or action not in ("query", "reject", "stop")):
            raise WorkflowChanged("步骤不可执行、报告已变化或已过期，请重新关联证据。")
        entry.busy = True
    previous = entry.report
    selected = next(item for item in previous["steps"] if item["id"] == step_id)
    result = dict(previous)
    plan = started = diagnosis = None

    def recheck():
        nonlocal plan, diagnosis
        diagnosis = diagnostic() if callable(diagnostic) else diagnostic
        fresh = run(text, diagnosis)
        plan = next((item for item in fresh["steps"] if item["id"] == step_id and item.get("can_query")), None)
        if (fresh["key"] != previous["key"] or fresh["kind"] != previous["kind"] or not plan
                or _scope_of(plan) != _scope_of(selected)):
            raise WorkflowChanged("业务键或目标数据源已变化，请重新关联证据。")

    def execute():
        nonlocal started, result
        started = _clock()
        with bind_snapshot_scope(plan["snapshot"]):
            result = run(text, diagnosis, execute=True, step_id=step_id)

    def verify():
        step = next((item for item in result["steps"] if item["id"] == step_id), None)
        if not step or result["key"] != previous["key"]:
            raise WorkflowChanged("本次查询条件已变化，请重新关联证据。")
        attempts = selected.get("attempts", [])
        step["attempts"] = [*attempts[-4:], {"number": attempts[-1]["number"] + 1 if attempts else 1,
                            "at": started.isoformat(), "state": step["state"],
                            "detail": step["detail"], "snapshot": step.get("snapshot") or {}}]
        _previous_results(previous, result, step_id)
        result["analysis"] = report_analysis.explain(diagnosis, result)

    try:
        nodes = entry.graph.resume(action, step_id, {"recheck": recheck, "execute": execute, "verify": verify})
        result.update(run_id=run_id, version=previous["version"], revision=revision + 1,
                      inspected_at=previous["inspected_at"], nodes=nodes, decision=action)
        if action == "stop":
            result.update(can_query=False, awaiting_approval=False,
                          steps=[{**step, "can_query": False} for step in result["steps"]])
        else:
            updated = _entry(entry.created, entry.fingerprint, result)
            with _LOCK:
                _RUNS[run_id] = updated
                _RUNS.move_to_end(run_id)
        return result
    finally:
        # 失败时无法证明外部操作没有发生，废弃旧授权，禁止自动重放。
        with _LOCK:
            if _RUNS.get(run_id) is entry:
                del _RUNS[run_id]
