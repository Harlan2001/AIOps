"""用本次取证结果解释影响与下一步。业务依赖仅供调查，不能当作现场事实。"""
from typing import NamedTuple


class Scenario(NamedTuple):
    function: str
    path: str
    exposure: str
    check: str


_IMPORT = Scenario("参考数据导入", "上游投递 → RDI 下载 → BIS 导入 → 当日资料",
                   "同批文件对应的资料可能未更新。需核对预期数据和实际使用方。",
                   "按业务日、类别、任务和步骤，区分父任务结果与单步失败。")
_SOCKET = Scenario("接入通道", "客户端 → TCP 目标 → 心跳 → 消息接收",
                   "该通道的消息可能中断。其他通道及整个交易系统的状态需分别验证。",
                   "核对同一目标的重连结果、最后一条成功心跳和业务消息时间。")
_MQ = Scenario("消息投递", "生产者 → 队列 → 消费者 → 业务落库",
               "对应消息可能延迟或未处理。重试和重复落库风险待查。",
               "按消息键核对发送、确认、重试和消费落库记录。")
_MULTI = Scenario("单行查询", "调用参数 → 查询条件 → 结果映射",
                  "本次单行读取可能阻断调用方。多行结果本身不能证明数据重复。",
                  "核对入参、有效期和关联条件，区分筛选缺失与重复记录。")
_PROFILES = {
    "bis_missing_request_parameter": Scenario("接口参数校验", "调用方 → BIS 参数绑定",
        "该次调用未通过参数校验，需查外层业务响应。", "按同次出站与入站请求对照缺失字段。"),
    "bis_rdi_file_missing": _IMPORT, "bis_rdi_table_import_failed": _IMPORT,
    "rdi_ftp_remote_missing": _IMPORT, "rdi_download_failure_summary": _IMPORT,
    "ftp_login_failure": Scenario("文件传输认证", "下载任务 → FTP 认证 → 文件传输",
        "本轮任务可能未能取得文件。认证失败无法证明远端文件缺失。", "先查登录结果和后续成功传输记录。"),
    "clear_curve_missing": Scenario("债券日度指标", "计算日与债券 → 曲线加载 → 日度指标 → 清算结果",
        "该日该券的指标可能缺失，整批清算与持仓影响待核实。", "检查同一计算日和债券的指标产出，区分重试成功与持续缺失。"),
    "clear_maturity_bond_detail": Scenario("到期持仓处理", "到期持仓 → 债券资料读取 → 结转",
        "该券持仓结转可能受阻，任务起始持仓数仅表示检查范围。", "按债券和清算日核对基础资料及结转结果。"),
    "front_quote_multiple_rows": Scenario("行情汇总", "行情消息 → fiims-front 汇总查询 → 日行情统计",
        "该券当日行情汇总可能没有更新，原始行情及交易执行需独立核对。", "按同券同日检查当前匹配行数和数量统计。"),
    "mybatis_select_one_multiple_rows": _MULTI,
    "bis_trader_relation_multiple_rows": Scenario("交易员映射", "交易员入参 → BIS 关系筛选 → 机构映射",
        "本次映射可能无法唯一确定所属机构。", "核对 operatorId 和 traderId 是否使筛选条件生效。"),
    "socket_heartbeat_inactive": _SOCKET, "socket_reconnect_refused": _SOCKET,
    "mq_producer_fail": _MQ, "mq_consumer_handle_failed": _MQ,
    "swap_xxl_registry_timeout": Scenario("互换任务注册", "执行器 → 调度中心 → 调度实例",
        "该执行器可能未收到后续任务。需核对故障期间应执行的实例。", "比较注册结果和实际任务记录。"),
    "tomcat_socket_accept_failed": Scenario("应用请求接入", "网关 → 应用监听端口 → 业务请求",
        "新连接可能失败，不能推断存量订单失败。", "对照网关、客户端回包和业务状态。"),
    "pg_connection_io": Scenario("数据库连接", "应用请求 → 数据库连接 → 读写结果",
        "同一连接上的操作可能中断，提交状态未知时不得盲目重试。", "核对同次请求的事务结果和重连记录。"),
    "pool_validation_failed": Scenario("连接池校验", "连接校验 → 连接申请 → 业务请求",
        "失效连接可能被替换。需核实是否有同池申请超时。", "按进程和连接池比对超时记录。"),
    "auth_role_cache_miss": Scenario("角色鉴权", "角色标识 → 权限缓存 → 权限判断",
        "该角色的权限判断可能受影响。缓存未命中不等于拒绝访问。", "核实角色有效性、回源查询和最终鉴权结果。"),
    "outbound_user_context_missing": Scenario("下游调用身份", "入口或任务 → 上下文传递 → 下游请求",
        "下游可能无法识别调用身份。后台任务需先核对是否要求登录用户。", "区分定时任务与交互请求，再核对下游响应。"),
    "websocket_user_header_missing": Scenario("订阅会话", "握手 → 用户识别 → 消息订阅",
        "该连接的订阅或推送可能中断。", "按会话核对握手、重连和后续推送。"),
    "api_login_http_400": Scenario("API 登录", "客户端 → 认证接口 → 会话建立",
        "本次登录可能无法建立新会话，不推断已有会话失效。", "核对响应码、必填项及后续登录结果，勿提交口令。"),
}
_BIS = Scenario("风控列表 · 机构简称补充", "风控结果 → 交易对手 → BIS 机构查询 → 简称回填",
                "交易对手简称可能缺失。需核对页面展示，订单执行、成交和风控计算需另查业务回报。",
                "区分当前字段为空与历史传参缺失，查明具体子调用。")
_GENERIC = Scenario("请求或任务", "异常位置 → 原始业务请求 → 最终响应",
                    "尚无法确定业务影响，需同次请求或任务的最终结果。", "核对原始堆栈、调用参数和同次业务回包。")
_FIELDS = {
    "resultId": "风控结果主键，限定候选记录", "orderId": "关联订单标识", "tradeId": "关联成交标识",
    "TRADE_PART": "风控记录中的交易对手字段", "tradePart": "调用前的 Java 属性，回包时可能被简称覆盖",
    "instId": "BIS 机构查询的必填标识", "categoryCode": "初始化任务类别", "taskId": "父任务编号",
    "stepId": "任务内的执行步骤", "业务日期": "文件和任务所属业务日，可能与自然日不同",
    "债券代码": "本次计算或行情处理的证券标识", "计算日期": "日度指标归属日期",
    "消息标识": "关联同一投递与消费记录", "TCP 目标": "本轮实际连接的主机及端口",
    "operatorId": "操作员筛选键", "traderId": "交易员筛选键", "文件名": "用于关联同日下载及导入的完整文件名",
    "角色 ID": "用于查找权限和角色绑定的标识",
}
_PURPOSE = {
    "classify": "确认实际报错点，区分异常现象与根因。",
    "correlate": "限定环境、时间与业务对象，避免把其他请求算入本次故障。",
    "risk_snapshot": "比较候选记录的当前交易对手字段，确定优先核查范围。",
    "institution_snapshot": "用已经核实的机构标识检查主数据，避免用简称反查。",
    "compare": "定位第一个有证据的参数变化点，保留无法还原的环节。",
    "missing_evidence": "列出继续判因所需的最小信息。",
}


def _interpret(snapshot, key):
    status = snapshot.get("status")
    if status != "ok":
        return {"denied": "读取被拒绝，请核对表级权限。", "error": "查询失败，请核对数据源和字段定义。",
                "not_configured": "数据源未配置，联系管理员核对授权环境。",
                "not_run": "查询条件或授权范围不满足，先补齐业务键并核对环境。",
                "ready": "已准备查询，尚未取得当前快照。"}.get(status, "尚无取证结果。")
    if counts := snapshot.get("counts"):
        matched, empty = counts["matched"], counts["empty"]
        missing = counts["not_found"]
        if not matched:
            return "未匹配候选记录。先核对环境、主键与历史归档，不能认定字段为空。"
        if empty == matched:
            note = "已匹配记录的字段均为空，先核对业务类型是否允许无对手方。"
        elif empty:
            note = "空值与有效值并存，优先核查空值候选的子调用。"
        else:
            note = "已匹配记录当前均有值，优先对照历史值与出站参数。"
        if missing:
            note += f"另有 {missing} 条未匹配，需核对历史归档。"
        return note + " 当前快照不能单独证明故障时的值。"
    n = snapshot.get("matched", len(snapshot.get("rows") or []))
    if not n:
        return "当前条件未匹配记录，请复核业务键、数据日期与环境。"
    if key == "rdi-import":
        rows = [dict(zip(snapshot.get("cols", []), row)) for row in snapshot.get("rows", [])]
        parents = [r for r in rows if str(r.get("step_id")) == "0"]
        steps = [r for r in rows if str(r.get("step_id")) != "0"]
        if snapshot.get("truncated") or len(parents) != 1 or len(steps) != 1:
            return "父任务和步骤未形成唯一的一对，需补查执行批次和重试记录。"
        task = str(parents[0].get("task_status"))
        return {"-1": "父任务当前失败，核对步骤错误和上游投递回执。",
                "2": "父任务当前成功，仍需核对步骤、重试时间、目标数据及下游读取。",
                "0": "父任务当前未执行，核对计划时间和前置任务。",
                "1": "父任务仍在执行，等待最终状态并核对是否超时。"}.get(task, "核对任务状态字典和最终产出。")
    if key == "clear-curve":
        return "已找到当前日度指标，需复核生成时间、指标完整性与同日曲线发布。"
    if n > 1:
        return "当前匹配多行，核对筛选条件、有效期与业务唯一键，不直接清理记录。"
    return "当前仅匹配一行。请对照故障时的筛选条件和记录状态。"

def explain(diagnostic, flow=None):
    """在合并本次和前序步骤后重新计算，避免把上次查询带入新报告。"""
    rule = diagnostic["type"]["id"].removeprefix("iquant_log_")
    finding = diagnostic.get("finding", {})
    case = diagnostic.get("call_analysis") or {}
    evidence = (flow or {}).get("evidence", {})
    fields = {f["label"]: f["value"] for f in finding.get("fields", []) + evidence.get("facts", [])}
    service = evidence.get("service") or fields.get("服务", "服务待核实")
    risk = any(c["service"] == "fiims-risk" for c in case.get("calls", []))
    profile = _BIS if risk else _PROFILES.get(rule, _GENERIC)
    cause = evidence.get("cause") or {}
    localized = cause.get("status") == "localized"
    conclusion = cause.get("detail") or diagnostic.get("root") or evidence.get("detail")
    if cause.get("title") and cause.get("detail"):
        conclusion = f"{cause['title']}。{cause['detail']}"
    next_action = evidence.get("next_action") or evidence.get("action") or profile.check
    team = cause.get("team") or evidence.get("team") or f"{service} 值班人员"
    pending = (evidence.get("scope") or {}).get("blockers") or evidence.get("pending") or []
    sources = list(finding.get("source_refs", []))
    if risk:
        sources.append("RiskResultServiceImpl.java:78–93 · 风控列表逐条读取交易对手，按标识复用查询，取得机构后回填简称。")
    if not sources:
        sources = [fields[k] for k in ("应用栈位置", "日志位置") if k in fields]
    keys = [k for k in _FIELDS if k in fields]
    if case:
        keys = ["resultId", "orderId", "tradeId", "TRADE_PART", "tradePart", "instId"] if risk else ["instId"]
    elif profile == _IMPORT:
        keys = ["业务日期", "文件名", "categoryCode", "taskId", "stepId"]
    elif rule == "bis_trader_relation_multiple_rows":
        keys = ["operatorId", "traderId"]
    glossary = [{"name": k, "meaning": _FIELDS[k], "value": fields.get(k)} for k in keys]
    impact = []
    metrics = []
    if case:
        impact.append({"state": "已确认", "text": "BIS 缺少 instId，本次机构查询未通过参数校验。"})
        if gateway := next((c for c in case["calls"] if c.get("http_status")), None):
            impact.append({"state": "已观测", "text": f"网关外层 HTTP {gateway['http_status']}，需单独核对业务内容。"})
        if summary := case.get("risk_response"):
            impact.append({"state": "已观测", "text": f"本页返回 {summary['count']} 条，"
                           f"{summary['omitted']} 条未输出 tradePart。回包省略字段不等同于数据库空值。"})
            candidates = case["candidates"]
            metrics.append({"label": "候选记录", "value": len(candidates)})
            for field, label in [("order_id", "关联订单"), ("portfolio", "组合名称"), ("trade_id", "关联成交")]:
                values = {r[field] for r in candidates if r.get(field)}
                if values:
                    metrics.append({"label": label, "value": len(values)})
    else:
        impact.append({"state": "现场线索", "text": f"{service} · {diagnostic.get('root') or diagnostic['type'].get('title') or profile.function}"})
    if profile == _IMPORT:
        if fields.get("文件名") and fields.get("业务日期"):
            impact.append({"state": "核对对象", "text": f"{fields['业务日期']} · {fields['文件名']}"})
        if count := fields.get("同日同文件跨服务错误行数"):
            impact.append({"state": "已观测", "text": f"另一服务存在 {count} 行同环境、同业务日、同文件的错误。"
                           "可能包含重试，未据此认定同一批次或丢失文件数。"})
    impact.append({"state": "待核实", "text": profile.exposure})
    checks = []
    for step in (flow or {}).get("steps", []):
        step["purpose"] = _PURPOSE.get(step["id"], profile.check)
        snapshot = step.get("snapshot")
        if not snapshot:
            continue
        step["interpretation"] = _interpret(snapshot, flow["key"])
        if snapshot.get("status") == "ok":
            checks.append({"state": "当前快照", "text": step["interpretation"]})
            if counts := snapshot.get("counts"):
                for k, label in [("matched", "当前匹配"), ("empty", "字段为空"), ("not_found", "未匹配")]:
                    metrics.append({"label": label, "value": counts[k]})
        elif snapshot.get("status") in {"error", "denied"}:
            checks.append({"state": "取证受阻", "text": step["interpretation"]})
    if checks and not localized:
        next_action = checks[0]["text"] + " " + next_action
    return {"function": profile.function, "path": profile.path.split(" → "), "service": service,
            "localized": localized, "conclusion": conclusion or "需要更多现场证据。",
            "team": team, "next_action": next_action, "pending": pending, "metrics": metrics,
            "fields": glossary, "sources": list(dict.fromkeys(sources)), "impact": impact, "checks": checks,
            "recovery": evidence.get("recovery") or finding.get("recovery") or ["从原业务入口复测，核对最终结果及后续日志。"]}
