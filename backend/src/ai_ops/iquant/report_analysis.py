"""用本次取证结果解释影响与下一步。业务依赖仅供调查，不能当作现场事实。

B0 分支状态框架（交接书 §4）：现象、原因、影响、恢复四维度独立计算。
分支状态：已支持 / 已排除 / 待核实 / 有冲突 / 不适用。
证据需有 ID、来源类型、观测时间、对象键、字段状态、值摘要和可信范围。
"""

from typing import NamedTuple

# ---- B0 分支状态 ----
# 五种状态对应交接书 §4 的判定规则表。
BRANCH_STATES = ("supported", "excluded", "pending", "conflict", "not_applicable")
_STATE_CN = {
    "supported": "已支持",
    "excluded": "已排除",
    "pending": "待核实",
    "conflict": "有冲突",
    "not_applicable": "不适用",
}
# 四维度独立计算：现象可已确认、原因仍待核实、影响只有候选、恢复尚未验证。
DIMENSIONS = ("phenomenon", "cause", "impact", "recovery")
_DIM_CN = {"phenomenon": "现象", "cause": "原因", "impact": "影响", "recovery": "恢复"}


class Scenario(NamedTuple):
    function: str
    path: str
    exposure: str
    check: str


_IMPORT = Scenario(
    "参考数据导入",
    "上游投递 → RDI 下载 → BIS 导入 → 当日资料",
    "同批文件对应的资料可能未更新。需核对预期数据和实际使用方。",
    "按业务日、类别、任务和步骤，区分父任务结果与单步失败。",
)
_SOCKET = Scenario(
    "接入通道",
    "客户端 → TCP 目标 → 心跳 → 消息接收",
    "该通道的消息可能中断。其他通道及整个交易系统的状态需分别验证。",
    "核对同一目标的重连结果、最后一条成功心跳和业务消息时间。",
)
_MQ = Scenario(
    "消息投递",
    "生产者 → 队列 → 消费者 → 业务落库",
    "对应消息可能延迟或未处理。重试和重复落库风险待查。",
    "按消息键核对发送、确认、重试和消费落库记录。",
)
_MULTI = Scenario(
    "单行查询",
    "调用参数 → 查询条件 → 结果映射",
    "本次单行读取可能阻断调用方。多行结果本身不能证明数据重复。",
    "核对入参、有效期和关联条件，区分筛选缺失与重复记录。",
)
_PROFILES = {
    "bis_missing_request_parameter": Scenario(
        "接口参数校验",
        "调用方 → BIS 参数绑定",
        "该次调用未通过参数校验，需查外层业务响应。",
        "按同次出站与入站请求对照缺失字段。",
    ),
    "bis_rdi_file_missing": _IMPORT,
    "bis_rdi_table_import_failed": _IMPORT,
    "rdi_ftp_remote_missing": _IMPORT,
    "rdi_download_failure_summary": _IMPORT,
    "ftp_login_failure": Scenario(
        "文件传输认证",
        "下载任务 → FTP 认证 → 文件传输",
        "本轮任务可能未能取得文件。认证失败无法证明远端文件缺失。",
        "先查登录结果和后续成功传输记录。",
    ),
    "clear_curve_missing": Scenario(
        "债券日度指标",
        "计算日与债券 → 曲线加载 → 日度指标 → 清算结果",
        "该日该券的指标可能缺失，整批清算与持仓影响待核实。",
        "检查同一计算日和债券的指标产出，区分重试成功与持续缺失。",
    ),
    "clear_maturity_bond_detail": Scenario(
        "到期持仓处理",
        "到期持仓 → 债券资料读取 → 结转",
        "该券持仓结转可能受阻，任务起始持仓数仅表示检查范围。",
        "按债券和清算日核对基础资料及结转结果。",
    ),
    "front_quote_multiple_rows": Scenario(
        "行情汇总",
        "行情消息 → fiims-front 汇总查询 → 日行情统计",
        "该券当日行情汇总可能没有更新，原始行情及交易执行需独立核对。",
        "按同券同日检查当前匹配行数和数量统计。",
    ),
    "mybatis_select_one_multiple_rows": _MULTI,
    "bis_trader_relation_multiple_rows": Scenario(
        "交易员映射",
        "交易员入参 → BIS 关系筛选 → 机构映射",
        "本次映射可能无法唯一确定所属机构。",
        "核对 operatorId 和 traderId 是否使筛选条件生效。",
    ),
    "socket_heartbeat_inactive": _SOCKET,
    "socket_reconnect_refused": _SOCKET,
    "mq_producer_fail": _MQ,
    "mq_consumer_handle_failed": _MQ,
    "swap_xxl_registry_timeout": Scenario(
        "互换任务注册",
        "执行器 → 调度中心 → 调度实例",
        "该执行器可能未收到后续任务。需核对故障期间应执行的实例。",
        "比较注册结果和实际任务记录。",
    ),
    "tomcat_socket_accept_failed": Scenario(
        "应用请求接入",
        "网关 → 应用监听端口 → 业务请求",
        "新连接可能失败，不能推断存量订单失败。",
        "对照网关、客户端回包和业务状态。",
    ),
    "pg_connection_io": Scenario(
        "数据库连接",
        "应用请求 → 数据库连接 → 读写结果",
        "同一连接上的操作可能中断，提交状态未知时不得盲目重试。",
        "核对同次请求的事务结果和重连记录。",
    ),
    "pool_validation_failed": Scenario(
        "连接池校验",
        "连接校验 → 连接申请 → 业务请求",
        "失效连接可能被替换。需核实是否有同池申请超时。",
        "按进程和连接池比对超时记录。",
    ),
    "auth_role_cache_miss": Scenario(
        "角色鉴权",
        "角色标识 → 权限缓存 → 权限判断",
        "该角色的权限判断可能受影响。缓存未命中不等于拒绝访问。",
        "核实角色有效性、回源查询和最终鉴权结果。",
    ),
    "outbound_user_context_missing": Scenario(
        "下游调用身份",
        "入口或任务 → 上下文传递 → 下游请求",
        "下游可能无法识别调用身份。后台任务需先核对是否要求登录用户。",
        "区分定时任务与交互请求，再核对下游响应。",
    ),
    "websocket_user_header_missing": Scenario(
        "订阅会话",
        "握手 → 用户识别 → 消息订阅",
        "该连接的订阅或推送可能中断。",
        "按会话核对握手、重连和后续推送。",
    ),
    "api_login_http_400": Scenario(
        "API 登录",
        "客户端 → 认证接口 → 会话建立",
        "本次登录可能无法建立新会话，不推断已有会话失效。",
        "核对响应码、必填项及后续登录结果，勿提交口令。",
    ),
}
_BIS = Scenario(
    "风控列表 · 机构简称补充",
    "风控结果 → 交易对手 → BIS 机构查询 → 简称回填",
    "交易对手简称可能缺失。需核对页面展示，订单执行、成交和风控计算需另查业务回报。",
    "区分当前字段为空与历史传参缺失，查明具体子调用。",
)
_GENERIC = Scenario(
    "请求或任务",
    "异常位置 → 原始业务请求 → 最终响应",
    "尚无法确定业务影响，需同次请求或任务的最终结果。",
    "核对原始堆栈、调用参数和同次业务回包。",
)
_FIELDS = {
    "resultId": "风控结果主键，限定候选记录",
    "orderId": "关联订单标识",
    "tradeId": "关联成交标识",
    "TRADE_PART": "风控记录中的交易对手字段",
    "tradePart": "调用前的 Java 属性，回包时可能被简称覆盖",
    "instId": "BIS 机构查询的必填标识",
    "categoryCode": "初始化任务类别",
    "taskId": "父任务编号",
    "stepId": "任务内的执行步骤",
    "业务日期": "文件和任务所属业务日，可能与自然日不同",
    "债券代码": "本次计算或行情处理的证券标识",
    "计算日期": "日度指标归属日期",
    "消息标识": "关联同一投递与消费记录",
    "TCP 目标": "本轮实际连接的主机及端口",
    "operatorId": "操作员筛选键",
    "traderId": "交易员筛选键",
    "文件名": "用于关联同日下载及导入的完整文件名",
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
        return {
            "denied": "读取被拒绝，请核对表级权限。",
            "error": "查询失败，请核对数据源和字段定义。",
            "not_configured": "数据源未配置，联系管理员核对授权环境。",
            "not_run": "查询条件或授权范围不满足，先补齐业务键并核对环境。",
            "ready": "已准备查询，尚未取得当前快照。",
        }.get(status, "尚无取证结果。")
    # B0：截断时显示已核对范围、未核对项，不把上限当成总量
    truncated = snapshot.get("truncated")
    if counts := snapshot.get("counts"):
        return _interpret_counts(counts, truncated)
    n = snapshot.get("matched", len(snapshot.get("rows") or []))
    if not n:
        return "当前条件未匹配记录，请复核业务键、数据日期与环境。"
    if key == "rdi-import":
        rows = [dict(zip(snapshot.get("cols", []), row)) for row in snapshot.get("rows", [])]
        parents = [r for r in rows if str(r.get("step_id")) == "0"]
        steps = [r for r in rows if str(r.get("step_id")) != "0"]
        if truncated or len(parents) != 1 or len(steps) != 1:
            return "父任务和步骤未形成唯一的一对，需补查执行批次和重试记录。"
        task = str(parents[0].get("task_status"))
        return {
            "-1": "父任务当前失败，核对步骤错误和上游投递回执。",
            "2": "父任务当前成功，仍需核对步骤、重试时间、目标数据及下游读取。",
            "0": "父任务当前未执行，核对计划时间和前置任务。",
            "1": "父任务仍在执行，等待最终状态并核对是否超时。",
        }.get(task, "核对任务状态字典和最终产出。")
    if key == "clear-curve":
        return "已找到当前日度指标，需复核生成时间、指标完整性与同日曲线发布。"
    if n > 1:
        note = "当前匹配多行，核对筛选条件、有效期与业务唯一键，不直接清理记录。"
        if truncated:
            note += f"结果已截断（至少 {n} 条），不能当作总量，不外推整批。"
        return note
    return "当前仅匹配一行。请对照故障时的筛选条件和记录状态。"


def _evidence_index(finding, evidence):
    """从 finding.fields 和流程证据构建证据索引（B0 §2）。

    每条证据：ID、来源类型、观测时间、对象键、字段状态、值摘要、可信范围。
    历史值和当前值不共用一个字段——分别建条目。
    """

    def preview(value):
        return "" if value is None else str(value)[:160]

    index = {}
    eid = 0
    for field in finding.get("fields", []) + (evidence.get("facts") or []):
        eid += 1
        key = "E%d" % eid
        index[key] = {
            "source": "日志所见字段",
            "field": field["label"],
            "state": "value" if field.get("value") not in (None, "") else "missing",
            "value": preview(field.get("value")),
            "scope": "本次报错日志",
        }
    for item in evidence.get("evidence") or []:
        eid += 1
        key = "E%d" % eid
        index[key] = {
            "source": item.get("source", "同次日志"),
            "field": item.get("label", ""),
            "state": "value" if item.get("detail") not in (None, "") else "observed",
            "value": preview(item.get("detail")),
            "scope": "关联日志，需核对业务键",
            "observed_at": item.get("time"),
        }
    # BIS 专项的参数证据（调用前/出站/入站）
    for row in evidence.get("parameter_evidence") or []:
        eid += 1
        key = "E%d" % eid
        index[key] = {
            "source": row.get("source", "参数取证"),
            "field": row.get("label", ""),
            "state": row.get("state", "unknown"),
            "value": preview(row.get("value")),
            "scope": "同次子调用",
            "call_id": evidence.get("call_id"),
        }
    return index


def _branches(finding, evidence, rule=""):
    """只使用本分支的结构化证据。中文判据用于展示，不参与字符串推理。"""
    index = _evidence_index(finding, evidence)
    cause = evidence.get("cause") or {}
    fields = {ev["field"]: key for key, ev in index.items()}
    out = []
    for branch in finding.get("cause_branches", []):
        bid = branch["id"]
        state, ids = "pending", []
        gap = branch.get("entry_evidence") or branch.get("condition") or "需人工核实现场证据"
        if rule == "bis_missing_request_parameter":
            state, ids, gap = _parameter_branch(bid, fields, index, evidence, cause, gap)
        elif rule == "front_quote_multiple_rows" and bid == "A":
            count_id = fields.get("实际返回行数")
            value = index[count_id]["value"] if count_id else ""
            if value.isdecimal() and int(value) > 1:
                state, ids = "supported", [count_id]
        elif rule == "bis_trader_relation_multiple_rows" and bid in ("A", "B"):
            ids = [fields[k] for k in ("operatorId", "traderId") if k in fields]
            values = [index[k]["value"] for k in ids]
            if values == ["（空）", "（空）"]:
                state = "supported" if bid == "A" else "excluded"
            elif bid == "A" and any(v not in ("", "（空）", "null", "（缺失）") for v in values):
                state = "excluded"
            gap = "核对同次查询的 operatorId 和 traderId 原始入参"
        out.append(
            {
                "id": bid,
                "name": branch["name"],
                "state": state,
                "state_cn": _STATE_CN[state],
                "summary": branch["name"],
                "evidence_ids": ids,
                "missing": [gap] if state in ("pending", "conflict") else [],
            }
        )
    return out, index


def _dimensions(diagnostic, finding, evidence, branches):
    """四维度独立计算（B0 §4）：现象/原因/影响/恢复各自有状态。

    现象可已确认、原因仍待核实、影响只有候选、恢复尚未验证。
    多个支持分支可同时成立，不按列表第一项强行择一。
    """
    cause = evidence.get("cause") or {}
    any_supported = any(b["state"] == "supported" for b in branches)
    any_conflict = any(b["state"] == "conflict" for b in branches) or bool(cause.get("conflict"))
    # 现象：finding.status=observed 即现象已确认
    phenomenon = "confirmed" if finding.get("status") == "observed" else "pending"
    # 原因：有 supported 分支且无冲突才算 confirmed；否则 pending
    cause_state = (
        "confirmed" if (any_supported or cause.get("status") == "localized") else "pending"
    )
    if any_conflict:
        cause_state = "conflict"
    # 只有同一业务对象的明确回执才能提升状态。任务成功和查询成功均不代表业务恢复。
    candidates = (diagnostic.get("call_analysis") or {}).get("candidates") or evidence.get(
        "candidates"
    )
    impact_state = "candidate" if candidates else "pending"
    recovery_state = "unverified"
    receipt = evidence.get("business_receipt") or {}
    object_key = evidence.get("object_key")
    if (
        object_key
        and receipt.get("object_key") == object_key
        and receipt.get("source")
        and receipt.get("checked_at")
        and receipt.get("verified") is True
    ):
        if receipt.get("impacted") is True:
            impact_state = "confirmed"
        if receipt.get("recovered") is True:
            recovery_state = "recovered"
    return {
        "phenomenon": {"state": phenomenon, "state_cn": _DIM_STATE_CN.get(phenomenon, phenomenon)},
        "cause": {"state": cause_state, "state_cn": _DIM_STATE_CN.get(cause_state, cause_state)},
        "impact": {
            "state": impact_state,
            "state_cn": _DIM_STATE_CN.get(impact_state, impact_state),
        },
        "recovery": {
            "state": recovery_state,
            "state_cn": _DIM_STATE_CN.get(recovery_state, recovery_state),
        },
    }


_DIM_STATE_CN = {
    "confirmed": "已确认",
    "pending": "待核实",
    "conflict": "有冲突",
    "candidate": "候选",
    "unverified": "未验证",
    "recovered": "已恢复",
}


def explain(diagnostic: dict, flow: dict | None = None) -> dict:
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
    guide = diagnostic.get("action") if finding.get("technical_case") else None
    next_action = (
        evidence.get("next_action")
        or evidence.get("action")
        or (guide[0] if guide else profile.check)
    )
    team = cause.get("team") or evidence.get("team") or f"{service} 值班人员"
    pending = (evidence.get("scope") or {}).get("blockers") or evidence.get("pending") or []
    if guide:
        pending = list(dict.fromkeys([*pending, *finding.get("pending", [])]))
    sources, glossary = _source_fields(finding, fields, case, risk, profile, rule)
    impact, metrics, candidates = _impact(
        case, evidence, rule, fields, service, diagnostic, profile
    )
    checks = _snapshot_checks(flow, profile, metrics)
    if checks and not localized:
        next_action = checks[0]["text"] + " " + next_action
    # B0 分支状态框架：四维度独立计算 + 分支结论 + 证据索引 + 影响范围 + 恢复状态
    branches, evidence_index = _branches(finding, evidence, rule)
    dimensions = _dimensions(diagnostic, finding, evidence, branches)
    localized = dimensions["cause"]["state"] == "confirmed"
    conclusion, next_action = _case_guidance(
        rule, fields, branches, dimensions, conclusion, next_action
    )
    orders = {row["order_id"] for row in candidates if row.get("order_id")}
    impact_scope = {"candidate_orders": len(orders) or None, "confirmed_failed_orders": None}
    recovery_state = dimensions["recovery"]["state"]
    return {
        "function": profile.function,
        "path": profile.path.split(" → "),
        "service": service,
        "localized": localized,
        "conclusion": conclusion or "需要更多现场证据。",
        "team": team,
        "next_action": next_action,
        "pending": pending,
        "metrics": metrics,
        "fields": glossary,
        "sources": list(dict.fromkeys(sources)),
        "impact": impact,
        "checks": checks,
        "recovery": evidence.get("recovery")
        or finding.get("recovery")
        or ["从原业务入口复测，核对最终结果及后续日志。"],
        # B0 新增字段（旧报告缺这些字段时仍可读取——前端用 ?? 兜底）
        "branches": branches,
        "evidence_index": evidence_index,
        "dimensions": dimensions,
        "impact_scope": impact_scope,
        "recovery_state": recovery_state,
    }


def _source_fields(finding, fields, case, risk, profile, rule):
    sources = list(finding.get("source_refs", []))
    if risk:
        sources.append(
            "RiskResultServiceImpl.java:78–93 · 风控列表逐条读取交易对手，按标识复用查询，取得机构后回填简称。"
        )
    if not sources:
        sources = [fields[k] for k in ("应用栈位置", "日志位置") if k in fields]
    keys = [k for k in _FIELDS if k in fields]
    if case:
        keys = (
            ["resultId", "orderId", "tradeId", "TRADE_PART", "tradePart", "instId"]
            if risk
            else ["instId"]
        )
    elif profile == _IMPORT:
        keys = ["业务日期", "文件名", "categoryCode", "taskId", "stepId"]
    elif rule == "bis_trader_relation_multiple_rows":
        keys = ["operatorId", "traderId"]
    glossary = [{"name": k, "meaning": _FIELDS[k], "value": fields.get(k)} for k in keys]
    return sources, glossary


def _impact(case, evidence, rule, fields, service, diagnostic, profile):
    impact = []
    metrics = []
    candidates = case.get("candidates") or evidence.get("candidates") or []
    if case:
        if rule == "bis_missing_request_parameter" and fields.get("缺失参数") == "instId":
            impact.append(
                {"state": "已确认", "text": "BIS 缺少 instId，本次机构查询未通过参数校验。"}
            )
        if gateway := next((c for c in case.get("calls", []) if c.get("http_status")), None):
            impact.append(
                {
                    "state": "已观测",
                    "text": f"网关外层 HTTP {gateway['http_status']}，需单独核对业务内容。",
                }
            )
        if summary := case.get("risk_response"):
            impact.append(
                {
                    "state": "已观测",
                    "text": f"本页返回 {summary['count']} 条，"
                    f"{summary['omitted']} 条未输出 tradePart。回包省略字段不等同于数据库空值。",
                }
            )
            metrics.append({"label": "候选记录", "value": len(candidates)})
            for field, label in [
                ("order_id", "关联订单"),
                ("portfolio", "组合名称"),
                ("trade_id", "关联成交"),
            ]:
                values = {r[field] for r in candidates if r.get(field)}
                if values:
                    metrics.append({"label": label, "value": len(values)})
    else:
        impact.append(
            {
                "state": "现场线索",
                "text": f"{service} · {diagnostic.get('root') or diagnostic['type'].get('title') or profile.function}",
            }
        )
    if profile == _IMPORT:
        if fields.get("文件名") and fields.get("业务日期"):
            impact.append(
                {"state": "核对对象", "text": f"{fields['业务日期']} · {fields['文件名']}"}
            )
        if count := fields.get("同日同文件跨服务错误行数"):
            impact.append(
                {
                    "state": "已观测",
                    "text": f"另一服务存在 {count} 行同环境、同业务日、同文件的错误。"
                    "可能包含重试，未据此认定同一批次或丢失文件数。",
                }
            )
    impact.append({"state": "待核实", "text": profile.exposure})
    return impact, metrics, candidates


def _snapshot_checks(flow, profile, metrics):
    """在报告步骤上保留逐步解释，只汇总本轮取得的快照。"""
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
                for k, label in [
                    ("matched", "当前匹配"),
                    ("empty", "字段为空"),
                    ("not_found", "未匹配"),
                ]:
                    metrics.append({"label": label, "value": counts[k]})
        elif snapshot.get("status") in {"error", "denied"}:
            checks.append({"state": "取证受阻", "text": step["interpretation"]})
    return checks


def _case_guidance(rule, fields, branches, dimensions, conclusion, next_action):
    if dimensions["cause"]["state"] == "conflict":
        conclusion = "同次调用证据冲突，暂不能确认原因。"
        next_action = "核对子调用标识、参数采集位置和业务键。"
    if rule == "ftp_login_failure" and fields.get("FTP 同线程前序响应码") == "530":
        conclusion = "同一线程紧邻登录失败前收到 FTP 530。服务端未接受登录，具体认证原因待查。"
        next_action = "按该实例和时间核对服务端认证审计与客户端配置版本，勿反复试登。"
    if (
        rule == "bis_trader_relation_multiple_rows"
        and any(b["id"] == "A" and b["state"] == "supported" for b in branches)
        and dimensions["cause"]["state"] != "conflict"
    ):
        count = fields.get("实际返回行数")
        conclusion = "同次查询的 operatorId 和 traderId 均为空，源码中的两个业务筛选条件都未生效。"
        if count:
            conclusion += f"单行查询实际返回 {count} 条。"
        next_action = "沿同一调用核实上游参数生成与入口校验。无有效键，不复现无条件查询。"
        for label in ("Bond 入参线索", "Bond 返回"):
            if fields.get(label):
                conclusion += fields[label]
    return conclusion, next_action


def _interpret_counts(counts: dict, truncated: bool) -> str:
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
    if truncated:
        note += f"结果已截断（至少 {matched} 条），不能当作总量，不外推整批。"
    return note + " 当前快照不能单独证明故障时的值。"


def _parameter_branch(bid, fields, index, evidence, cause, gap):
    """先处理不适用和证据冲突，避免将模糊证据判为支持。"""
    state, ids = "pending", []
    field = fields.get("缺失参数")
    outbound = fields.get("调用方出站 instId")
    inbound = fields.get("BIS 入站 instId")
    if field and index[field]["value"] != "instId":
        state, ids = "not_applicable", [field]
    elif evidence.get("parameter_evidence"):
        ids = [key for key in (outbound, inbound) if key and index[key]["state"] != "unknown"]
        sent = index[outbound]["state"] if outbound else "unknown"
        received = index[inbound]["state"] if inbound else "unknown"
        ambiguous = [key for key, ev in index.items() if ev["state"] == "ambiguous"]
        if ambiguous or received == "value" or cause.get("conflict"):
            state = "conflict"
            ids = list(dict.fromkeys(ids + ambiguous))
            gap = "核对子调用、入站采集点和参数绑定记录"
        else:
            state, gap = _parameter_gap(bid, sent, received, cause, gap)
    return state, ids, gap


def _parameter_gap(bid, sent, received, cause, gap):
    state = "pending"
    if bid == "A":
        gap = "取得同次子调用完整出站请求，确认是否携带 instId"
        if sent == "value":
            state = "excluded"
        elif sent == "missing" and cause.get("status") == "localized":
            state = "supported"
    elif bid == "B":
        gap = "对比同次子调用的完整出站与入站记录"
        if sent == "missing":
            state = "excluded"
        elif sent == "value" and received == "missing" and cause.get("status") == "localized":
            state = "supported"
    elif bid == "C":
        gap = "核对原始请求中的参数拼写和大小写"
    return state, gap
