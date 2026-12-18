"""核心服务的可执行取证。诊断结果来自已授权日志和已有 BIS 只读查询。"""
import re
from urllib.parse import urlsplit

from yaml import YAMLError

from ai_ops.config import load_config
from ai_ops.iquant import bis_evidence, clear_curve_evidence, iquant_core_db, iquant_log
from ai_ops.iquant.iquant_core_logs import (
    CORE_SERVICES,
    archived_files,
    find_anchor,
    linked_requests,
    local_window,
    related_history,
)

_PREFIX = "iquant_log_"
_SOCKET = {"socket_heartbeat_inactive", "socket_reconnect_refused"}
_CLEAR = {"clear_curve_missing", "clear_maturity_bond_detail"}
_BIS = {"bis_trader_relation_multiple_rows", "bis_rdi_file_missing", "bis_rdi_table_import_failed"}
_RDI = {"rdi_ftp_remote_missing", "rdi_download_failure_summary"}
_MQ = {"front_quote_multiple_rows", "mq_consumer_handle_failed", "mq_producer_fail"}
_CHAIN = {"null_pointer", "query_expected_record_missing", "db_not_null_constraint", "pg_connection_io",
          "mybatis_select_one_multiple_rows", "downstream_lb", "encrypt_config", "service_exception",
          "business_exception", "app_exception", "kexception", "db_data_mismatch", "outbound_user_context_missing",
          "bis_missing_request_parameter"}
_SOCKET_TARGET = re.compile(
    r"KsSocketClient \d+ :begin connect tcp server,config:KsSocketClientConfig"
    r"\{name='([\w-]+)', host='([\w.:-]+)', port=(\d+),"
)
_CLEAR_BOND = re.compile(r"DailyDVServiceImpl \d+ :开始计算bondCode=([\w.-]+)的债券每日指标")
_CLEAR_DAY = re.compile(r"DailyDVServiceImpl \d+ :开始生成日期=(\d{8})的dailyDv01数据")
_POSITION_DAY = re.compile(r"BondPositionMonitorTodayServiceImpl \d+ :开始清算持仓,日期:(\d{8}), 持仓数量:(\d+)")
_MATURITY_BOND = re.compile(r"处理到期券持仓，获取债券：([A-Za-z0-9_.-]{1,40})\s*相关信息失败")
_DONE_BOND = re.compile(r"DailyDVServiceImpl \d+ :bondCode=([\w.-]+)的债券每日指标计算成功")
_REGISTRY = re.compile(r"registry (fail|success), registryParam:RegistryParam\{registryGroup='EXECUTOR', "
                       r"registryKey='([\w.-]+)', registryValue='([^']+)'")
_POOL_TIMEOUT = re.compile(r"([\w.-]+) - Connection is not available, request timed out", re.IGNORECASE)
_BATCH = re.compile(r"FileDownLoad (?:\d+|\?) :openDownloadTask check complete:")
_FILE = re.compile(r"(?P<path>/(?:[^/\r\n:]+/)*[^/\r\n:]+\.zip)(?=[: (\r\n]|$)", re.IGNORECASE)
_FILE_DAY = re.compile(r"/(20\d{6})/")
_FAILED_FILE = re.compile(r"FileDownLoad (?:\d+|\?) :fail file info:([^/\r\n]+\.zip)$", re.IGNORECASE)
_BIS_FILE_RULE = "iquant_log_bis_rdi_file_missing"
_MSG_KEY = re.compile(r"\b(?:messageId|msgId|messageKey)\s*[:=]\s*[\"']?([A-Za-z0-9_.-]{1,96})\b")
_QUEUE = re.compile(r"[\w-]+::([\w.-]+)_(\d+)$")
_QUOTE_MASTER = re.compile(r"OriginalQuotationDataListener \d+ :masterEntity :.*?\bsecurityId=([A-Za-z0-9_.-]{1,40})\b")
_MARKET_KEY = re.compile(r'\b(commandId|messageId|msgId|messageKey)["\']?\s*[:=]\s*["\']?([A-Za-z0-9_.-]{1,96})\b')
_MARKET_SERVICES = ("mds", "ctmmstrategy", "bond")
_MARKET_TOPIC = re.compile(r"\b(MDS_INDICATOR|BOND_EXECUTION_COMMAND)\b")
_KEEP_FIELDS = {"失败债券", "债券代码", "文件路径", "目标表", "实际行数", "返回行数", "日志位置",
                "应用栈位置", "异常类型", "最内层异常", "缺失参数", "空引用表达式", "非空约束列",
                "数据库目标", "表名", "实际返回行数", "失败位置", "非空字段", "JVM 指出的空引用表达式",
                "客户端与数据库连接地址", "技术排查手册", "消费入口", "FTP 同线程前序响应码"}


def supports(rule_id, header):
    return bool(header and header.groupdict().get("pid") and rule_id.startswith(_PREFIX)
                and rule_id != "iquant_log_unclassified")


def _log_config():
    try:
        return load_config("iquant_log")
    except (OSError, ValueError, YAMLError):
        return {}


def recover_short_event(text, event_text, header):
    """只有同一条 ERROR 可唯一对齐时才补齐短日志里的堆栈。"""
    context = header.groupdict() if header else {}
    if not (context.get("pid") and context["service"] in CORE_SERVICES and context["level"] == "ERROR"
            and len(event_text.splitlines()) <= 3):
        return None
    anchor = find_anchor(text, header, _log_config())
    if anchor and anchor.file.name != "提交文本" and len(anchor.body.strip()) > len(event_text):
        return anchor.body.rstrip(), anchor.source
    return None


class Investigation:
    def __init__(self, anchor, diagnostic, query_database):
        self.anchor = anchor
        self.status = "partial"
        self.title = diagnostic["type"]["title"]
        self.detail = "已确认异常发生的位置。"
        self.team = f"{CORE_SERVICES.get(anchor['service'], anchor['service'])} 运维"
        self.facts = {}
        self.points = []
        finding = diagnostic.get("finding", {})
        self.recovery = finding.get("recovery", [])
        self.pending = list(finding.get("pending", []))
        self.action = next(iter(diagnostic.get("action", [])), "按原请求或任务标识核对同次业务处理结果。")
        self.snapshot = None
        self.scope = None
        self.query_database = query_database
        self.point("故障日志", anchor)
        for field in finding.get("fields", []):
            if field["label"] in _KEEP_FIELDS:
                self.fact(field["label"], field["value"])

    def fact(self, label, value):
        if value:
            self.facts[label] = str(value)[:240]

    def point(self, label, row, detail=""):
        self.points.append({"label": label, "time": row["time"], "source": row.source, "detail": detail})

    def output(self, history):
        row = self.anchor
        service = CORE_SERVICES.get(row["service"], row["service"])
        trace = row["trace"] or ""
        facts = [{"label": key, "value": value} for key, value in self.facts.items()]
        lines = [f"{service} 技术故障取证单", f"故障 {self.title}", f"环境 {row['env'] or '待查'}",
                 f"时间 {row['time']}", f"链路 ID {trace or '未记录'}", f"发现 {self.detail}",
                 f"建议联系 {self.team}", f"下一步 {self.action}", "", "现场证据"]
        lines.extend(f"- {item['label']} {item['value']}" for item in facts)
        lines.extend(f"- {item['label']} · {item['source']} · {item['time']}"
                     + (f" · {item['detail']}" if item["detail"] else "") for item in self.points)
        if self.snapshot:
            lines.append(f"当前库查询 {self.snapshot.get('message') or self.snapshot.get('error')}")
        if history:
            lines.extend(["", "历史相似日志（同环境、同服务、同日志位置）"])
            lines.extend(f"- {item['time']} · {item['source']}" for item in history)
        lines.extend(f"待取证 {item}" for item in self.pending)
        lines.extend(f"恢复验证 {item}" for item in self.recovery)
        return {"title": self.title, "detail": self.detail, "status": self.status, "service": service,
                "team": self.team, "action": self.action, "facts": facts, "evidence": self.points,
                "pending": self.pending, "recovery": self.recovery, "snapshot": self.snapshot, "history": history,
                "scope": self.scope,
                "handoff": "\n".join(lines)}


def _socket(report, window):
    anchor = report.anchor
    index = next(i for i, row in enumerate(window) if row.source == anchor.source)
    start = next((i for i in range(index, -1, -1) if "session not Alive" in window[i]["message"]), 0)
    end = next((i for i in range(index + 1, len(window)) if "session not Alive" in window[i]["message"]), len(window))
    attempt = window[start:end]
    targets = [(row, match) for row in attempt if (match := _SOCKET_TARGET.search(row["message"]))]
    if len(targets) != 1:
        report.action = "调取同一进程和线程的一轮心跳、重连初始化及结果日志，确认 TCP 目标和结果。"
        return
    target, match = targets[0]
    host_port = f"{match[2]}:{match[3]}"
    report.fact("TCP 客户端", match[1])
    report.fact("TCP 目标", host_port)
    report.point("同轮 TCP 初始化", target, host_port)
    failed = next((row for row in attempt if row.time >= target.time and row["level"] == "ERROR"
                   and "start tcp error" in row["message"] and "Connection refused" in row.body), None)
    if failed:
        report.status = "observed"
        report.detail = f"该轮重连向 {host_port} 建立连接时收到 Connection refused。"
        report.point("同轮重连拒绝", failed)
    else:
        report.detail = f"已找到该轮重连的目标 {host_port}，连接结果仍需核对。"
    report.team = "管理端接入与目标服务值班人员"
    report.action = f"在目标服务核对 {host_port} 的监听状态、部署时间与同轮连接日志。"
    report.recovery = ["恢复后从原客户端确认连接建立、心跳通过并恢复实际消息接收。"]


def _clear(report, window, rule, config):
    anchor = report.anchor
    preceding = [row for row in window if row.header.start() < anchor.header.start()]
    if rule == "clear_curve_missing":
        bond = next(((row, m) for row in reversed(preceding) if (m := _CLEAR_BOND.search(row["message"]))), None)
        day = next(((row, m) for row in reversed(preceding) if (m := _CLEAR_DAY.search(row["message"]))), None)
        if bond:
            report.fact("债券代码", bond[1][1])
            report.point("单券计算起点", bond[0], bond[1][1])
        if day and bond and day[0].header.start() < bond[0].header.start():
            report.fact("计算日期", day[1][1])
            report.point("日指标任务日期", day[0], day[1][1])
        report.snapshot = iquant_core_db.snapshot(
            anchor, report.facts.get("债券代码"), report.facts.get("计算日期"),
            query_database=report.query_database,
        )
        if bond and "曲线不存在" in anchor.body:
            report.status = "observed"
            report.detail = f"日度指标计算在债券 {bond[1][1]} 调用 kslib 时返回曲线不存在。"
        if day and bond:
            for row in window:
                if row.header.start() <= anchor.header.start():
                    continue
                if _CLEAR_DAY.search(row["message"]):
                    break
                if (success := _DONE_BOND.search(row["message"])) and success[1] == bond[1][1]:
                    report.point("同任务随后记录单券计算成功", row, success[1])
                    break
        report.action = "按计算日期和债券代码查实际曲线配置、曲线标识及当天构建结果。"
        keys = [report.facts.get("债券代码"), report.facts.get("计算日期")]
        curve = clear_curve_evidence.inspect(config.get("clear_curve_evidence_file"), anchor, *keys)
        report.points.extend(curve["points"])
        report.fact("当次曲线标识", curve.get("curve_id"))
        report.pending = []
        if not curve.get("build_state"):
            report.pending.append(curve["summary"])
        elif curve["build_state"] == "available":
            report.pending.append("归档已记录发布可用，请核对计算实例实际读取的部署版本和曲线加载状态。")
        scope_summary = (f"已定位到计算日 {keys[1]} 的债券 {keys[0]}。"
                         if all(keys) else "已定位 CLEAR 计算异常，尚未同时取得计算日和债券代码。")
        report.scope = {"summary": scope_summary + curve["summary"], "blockers": report.pending.copy()}
        report.recovery = ["从原计算入口复核同日同券的指标是否产出，再核对批次处理结果。"]
    else:
        if bond := _MATURITY_BOND.search(anchor["message"]):
            report.fact("失败债券", bond[1])
        job = next(((row, m) for row in reversed(preceding) if (m := _POSITION_DAY.search(row["message"]))), None)
        if job:
            report.fact("清算业务日", job[1][1])
            report.fact("开始时的持仓数", job[1][2])
            report.point("同线程清算起点", job[0], job[1][1])
        report.detail = "到期持仓处理在读取债券资料时失败。"
        report.action = "用失败债券与清算业务日核对同次基础资料请求、返回及在库证券状态。"
        report.recovery = ["确认该券基础资料能读取，并核对同笔到期持仓的结转和清算结果。"]


def _quote_source(anchor):
    master = None
    for row in reversed(list(local_window(anchor, 3))):
        if row.header.start() >= anchor.header.start():
            continue
        if row["level"] == "ERROR":
            break
        if not master and (match := _QUOTE_MASTER.search(row["message"])):
            master = row, match[1]
        if "OriginalQuotationDataListener " in row["message"] and " :Receive Message :" in row["message"]:
            if master and row.time.date() == anchor.time.date():
                return master
            break
    return None


def _mq(report, anchor, rule):
    if queue := _QUEUE.fullmatch(anchor["thread"] or ""):
        report.fact("队列", queue[1])
        report.fact("消费者线程编号", queue[2])
    if key := _MSG_KEY.search(anchor.body):
        report.fact("消息标识", key[1])
    if rule == "front_quote_multiple_rows":
        count = re.search(r"but found:\s*(\d+)", anchor.body)
        report.fact("单查实际行数", count[1] if count else "")
        report.detail = "行情消费已进入汇总单查，查询返回多行，汇总操作在该步中止。"
        report.action = "按消息标识或债券与业务日取得原始行情，核对汇总查询键与实际匹配记录。"
        report.recovery = ["先核对原行情明细是否已保存，再用同一业务键核验汇总唯一性和结果。"]
        if linked := _quote_source(anchor):
            master, bond = linked
            day = anchor.time.strftime("%Y%m%d")
            report.status = "observed"
            report.fact("债券代码", bond)
            report.fact("服务处理日期", day)
            report.point("同一消费者的行情主记录", master, bond)
            report.action = "核对当前匹配行及报错时的查询快照，确认原行情明细是否保存后再决定补算。"
            report.snapshot = iquant_core_db.snapshot(anchor, bond, day, query_database=report.query_database)
        else:
            report.snapshot = iquant_core_db.snapshot(anchor, None, None, query_database=report.query_database)
    elif "CannotCreateTransactionException" in anchor.body and "EntityManagerFactory is closed" in anchor.body:
        report.status = "observed"
        report.detail = "JPA 创建事务时 EntityManagerFactory 已关闭。"
        report.action = "按实例对齐消费者停止、在途消息处理与 JPA 工厂关闭时间。"
        report.fact("事务创建失败", "EntityManagerFactory is closed")
    elif rule == "mq_producer_fail":
        report.detail = "指标消息记录最终发送失败，送达和下游消费待查。"
        report.action = "按消息标识核对发送、ACK 与下游消费证据，再决定是否按幂等流程补做。"
    else:
        report.detail = "消费者在处理消息时失败，业务结果需按同一消息核实。"
        report.action = "按队列和消息标识读取同一投递的处理、重试及死信记录。"
    if not key:
        report.pending.append("日志未记录可用的消息标识。需原始投递记录的消息 ID、业务键或偏移。")


def _trade(report, window):
    anchor = report.anchor
    if port := re.fullmatch(r"http-nio-(\d+)-Acceptor", anchor["thread"] or ""):
        report.fact("应用监听端口", port[1])
    if "Duplicate accept detected" in anchor.body:
        report.status = "observed"
        report.detail = "Tomcat 接入线程报告 Duplicate accept，失败发生在接受连接的阶段。"
        report.fact("底层原因", "Duplicate accept detected")
    following = next((row for row in window if row.time > anchor.time and row["path"] == "/actuator/health"), None)
    if following:
        report.point("随后仍可见健康检查处理活动", following, "同进程 /actuator/health")
    report.action = "按监听端口和报错时间核对网关连接结果及受影响的原交易入口；如需补做先核对原交易状态。"
    report.pending = ["需网关或客户端的同次连接结果、原交易请求标识及业务响应。"]
    report.recovery = ["在授权的原业务入口确认可建立连接，并核对原交易状态与新请求响应。"]


def _swap(report, window):
    candidates = []
    for row in window:
        if row.time < report.anchor.time or (row.time - report.anchor.time).total_seconds() > 3:
            continue
        if match := _REGISTRY.search(row["message"]):
            candidates.append((row, match))
    if len(candidates) == 1:
        row, match = candidates[0]
        report.fact("执行器", match[2])
        try:
            executor = urlsplit(match[3])
            if not executor.username:
                report.fact("执行器注册地址", executor.netloc)
        except ValueError:
            pass
        report.point("同一注册线程的结果", row, match[1])
        if match[1] == "fail":
            report.status = "observed"
            report.detail = f"执行器 {match[2]} 注册超时后记录注册失败，互换业务任务结果待核对。"
    report.action = "按执行器名称查调度中心生效地址及注册状态，再核对故障时段的任务执行记录。"
    report.pending = ["需要调度中心的实际地址、执行器在线记录和该窗口内的任务实例。"]
    report.recovery = ["确认该执行器重新注册，并核对故障窗口任务的最终业务状态。"]


def _pool(report, window):
    match = iquant_log.POOL_VALIDATION.match(report.anchor["message"])
    if not match:
        return
    pool = match["pool"]
    report.fact("连接池", pool)
    report.fact("连接校验结果", match["reason"])
    failures = [row for row in window if (other := iquant_log.POOL_VALIDATION.match(row["message"]))
                and other["pool"] == pool]
    timed_out = next((row for row in window if (timeout := _POOL_TIMEOUT.search(row["message"]))
                      and timeout[1] == pool), None)
    report.fact("前后各 60 秒可见校验失败", len(failures))
    if timed_out:
        report.status = "observed"
        report.detail = "同一进程的同一连接池还出现申请连接超时，已确认影响获取连接。"
        report.point("同连接池申请超时", timed_out)
    else:
        report.detail = "已确认连接池发现失效连接。业务请求是否拿不到连接仍待核实。"
    report.action = f"按 {pool} 与日志进程核对数据源、申请超时和数据库会话，随后验证原业务响应。"
    report.pending = ["需核对该连接池的运行配置、数据库会话及原业务响应。"]


def _file_keys(value):
    if not (match := _FILE.search(value)):
        return "", "", ""
    path = match["path"]
    day = _FILE_DAY.search(path)
    return path, path.rsplit("/", 1)[-1], day[1] if day else ""


def _rdi(report, config, window, rule, *, file_entry=None):
    anchor = file_entry or report.anchor
    path, file, day = _file_keys(anchor.body)
    if not file and (match := _FAILED_FILE.search(anchor["message"])):
        file = match[1]
    if rule == "rdi_download_failure_summary":
        previous = [row for row in window if row.header.start() <= anchor.header.start()]
        batch_files = []
        for row in window:
            if _BATCH.search(row["message"]):
                if row.header.start() <= anchor.header.start():
                    batch_files = []
                    continue
                break
            if summary := _FAILED_FILE.search(row["message"]):
                batch_files.append(summary[1])
        if batch_files:
            report.fact("此批次列出的失败文件", "、".join(dict.fromkeys(batch_files)))
        for row in reversed(previous):
            if _BATCH.search(row["message"]):
                break
            candidate_path, name, business_day = _file_keys(row["message"])
            if row["level"] == "ERROR" and "No such file or directory" in row["message"] and name == file:
                path, day = candidate_path, business_day
                report.point("同批次且同名的远端错误", row, "FTP 路径不存在")
                report.status = "observed"
                report.detail = f"批次失败项 {file} 与同轮 FTP 路径不存在记录一致。"
                break
    elif rule == "rdi_ftp_remote_missing" and path:
        report.status = "observed"
        report.detail = "远端 FTP 下载阶段报告路径不存在。"
        attempt = [row for row in window if row.header.start() <= anchor.header.start()]
        for row in reversed(attempt):
            if _BATCH.search(row["message"]):
                break
            if "check download file:" in row["message"] and _file_keys(row["message"]) == (path, file, day):
                report.point("同轮文件检查", row, file)
                break
    report.fact("文件名", file)
    report.fact("业务日期", day)
    report.fact("已记录的文件路径", path)
    other_service = "rdi" if anchor["service"] == "bis" else "bis"
    related_count = 0
    if file and day:
        for log in archived_files(config, other_service, file):
            for related in log.entries(other_service):
                if (related["env"] != anchor["env"] or related["level"] != "ERROR"
                        or _file_keys(related.body)[1:] != (file, day)):
                    continue
                related_count += 1
                if related_count <= 3:
                    report.point("同业务日同文件的下游或上游错误", related, f"{other_service} · {file}")
    report.action = "按业务日和完整文件名核对生成、投递、下载和导入结果。"
    report.pending = ["需要原文件投递或下载回执，以及对应 BIS 导入任务的最终结果。"]
    report.recovery = ["核对业务日对应 ZIP 已成功下载，再验证 BIS 对应步骤和任务最终状态。"]
    if related_count:
        report.fact("同日同文件跨服务错误行数", str(related_count))
        report.pending.append("同日同名文件可能经历多次重试。需用执行批次和时间核对上下游是否属于同一次传输。")
    if rule == "bis_rdi_file_missing":
        report.action = "先查同批 RDI 下载完成记录。已下载则核对交接目录和 BIS 读取路径，未完成则查投递回执、远端路径和认证结果。"
    elif rule == "rdi_ftp_remote_missing":
        report.action = "对照计划截止时间、投递清单与远端目录。检查文件是否迟到、路径是否正确，再核对同批下载重试。"
    report.recovery.append("核对目标表的数据日期和应到记录，再从下游使用方验证读取结果。任务成功不能单独证明恢复。")


def _bond_caller(report, config):
    """只关联唯一一对包围当前 BIS 报错的 SDK 日志，不跨线程拼接重试。"""
    anchor = report.anchor
    trace = anchor["trace"]
    if not trace or not re.fullmatch(r"[\w-]{1,96}", trace, re.ASCII):
        return
    starts, ends = [], []
    for file in archived_files(config, "bond", trace):
        for row in file.entries("bond"):
            if (row["env"] != anchor["env"] or row["trace"] != trace
                    or row["path"] != "/v1/bond/report/order"
                    or abs((row.time - anchor.time).total_seconds()) > 5):
                continue
            if "BondSDKUtil " not in row["message"]:
                continue
            if "操作员ID(工号)" in row["message"]:
                starts.append(row)
            elif "查询到的交易员信息" in row["message"]:
                ends.append(row)
    if len(starts) != 1 or len(ends) != 1:
        return
    start, end = starts[0], ends[0]
    if (start.file is not end.file or start.header.start() >= end.header.start()
            or not start.time <= anchor.time <= end.time
            or any(start[k] != end[k] for k in ("pid", "thread"))):
        return
    if not re.search(r"操作员ID\(工号\)：null,\s*交易员ID：\s*$", start["message"]):
        return
    report.point("Bond 调用前", start, "operatorId 日志为 null，traderId 为空")
    report.fact("Bond 入参线索", "调用 BIS 前已记录 null 与空值；需核对参数的赋值来源。")
    if re.search(r"retCode=521900,.*data=null\)", end["message"]):
        report.point("Bond 同次返回", end, "521900，data=null")
        report.fact("Bond 返回", "521900，未获得交易员信息；外层请求结果未知。")


def _bis(report, config, rule, rule_id):
    anchor = report.anchor
    file_entry = None
    if rule == "bis_rdi_table_import_failed":
        openings = {}
        for row in reversed(list(local_window(anchor, 10))):
            if row.header.start() >= anchor.header.start():
                continue
            if ("RDI Data Import Failed" in row["message"] or "queryStepStatus entity=" in row["message"]
                    or " :enter rdi import run " in row["message"]):
                break
            if ("RDIParseHandler " in row["message"] and "java.io.FileNotFoundException:" in row.body
                    and "No such file or directory" in row.body):
                path, _, _ = _file_keys(row.body)
                if path:
                    openings[path] = row
        if len(openings) != 1:
            report.action = "按目标表和原导入任务核对同线程解析或写入异常，确认该步骤最终结果。"
            return
        file_entry = next(iter(openings.values()))
        report.point("同线程前序 ZIP 打开失败", file_entry)
    origin = file_entry or anchor
    lookup_rule = _BIS_FILE_RULE if file_entry else rule_id
    related = iquant_log.related_evidence(lookup_rule, origin.header, origin.file.headers)
    for item in related:
        fields = item["r"]["rows"]
        for label, value in fields:
            if label.endswith("原文"):
                start = anchor.file.text.find(value)
                if start >= 0:
                    report.points.append({"label": label.removesuffix("原文"), "source": anchor.file.location(start),
                                          "time": "", "detail": ""})
            else:
                report.fact(label, value)
    keys = related[0].get("query_keys") if related else None
    double_empty = keys and keys.get("operator") == keys.get("trader") == ""
    if (rule == "bis_trader_relation_multiple_rows" and not double_empty) or lookup_rule == _BIS_FILE_RULE:
        snapshot = bis_evidence.check(
            lookup_rule, related if origin.file.name != "提交文本" else [],
            environment=origin["env"], query_database=report.query_database,
        )
        report.snapshot = snapshot[0]["r"] if snapshot else None
    if rule == "bis_trader_relation_multiple_rows":
        if double_empty:
            report.status = "observed"
            report.detail = "同次 operatorId 与 traderId 均为空，源码中的两个筛选分支均不生效。"
            report.action = "按同次调用回查上游字段来源和入口校验，不复现无条件查询。"
            _bond_caller(report, config)
        else:
            report.action = "取得同次 operatorId、traderId 和实际 SQL，再按生效的查询键复核返回的记录。"
    else:
        _rdi(report, config, [], rule, file_entry=file_entry)
        if related:
            report.status = "observed"
            report.detail = "已关联导入步骤和任务。日志中的任务状态更新请求需要与最终落库结果核对。"
            report.action += " 按已提取的业务日、类别、任务和步骤核对最终状态与重试时间。"


def _context(report, window):
    anchor = report.anchor
    started = [row for row in window if row.header.start() < anchor.header.start()
               and re.search(r"JobHandler \d+ :.*(?:开始|start)", row["message"], re.IGNORECASE)]
    if not anchor["trace"] and started:
        last = started[-1]
        task = last["message"].split(" :", 1)[0]
        report.fact("同线程可见的任务入口", task)
        report.point("同线程任务入口", last)
        report.detail = "同线程在任务入口后发起下游请求时缺少用户上下文。"
        report.action = "核对该后台任务应使用的运行身份和同次下游响应，按原任务验证。"
    elif anchor["trace"] and anchor["path"]:
        report.fact("入口请求路径", anchor["path"])
        report.action = "按链路 ID 核对入口身份传播与下游响应，定位缺失在哪一跳。"
    else:
        report.action = "取得报错线程的原任务实例或入口请求标识，核对执行身份及下游结果。"


def _market_links(report, config):
    anchor = report.anchor
    keys = set(_MARKET_KEY.findall(anchor.body))
    if len(keys) != 1:
        return
    key, identifier = next(iter(keys))
    report.fact(f"链路业务键 {key}", identifier)
    for service in _MARKET_SERVICES:
        if service == anchor["service"]:
            continue
        for log in archived_files(config, service, identifier):
            match = next((row for row in log.entries(service)
                          if row["env"] == anchor["env"] and abs((row.time - anchor.time).total_seconds()) <= 120
                          and (key, identifier) in _MARKET_KEY.findall(row["message"])), None)
            if match:
                topic = _MARKET_TOPIC.search(match["message"])
                report.point(f"同业务键 {CORE_SERVICES[service]}", match, topic[1] if topic else "")
                break


def run(text, diagnostic, *, query_database=True):
    rule_id = (diagnostic.get("type") or {}).get("id", "")
    _, header, _ = iquant_log.split_event(text)
    if not supports(rule_id, header):
        return None
    config = _log_config()
    if not (anchor := find_anchor(text, header, config)):
        return None
    report = Investigation(anchor, diagnostic, query_database)
    rule = rule_id.removeprefix(_PREFIX)
    if rule in _SOCKET:
        _socket(report, list(local_window(anchor, 10)))
    elif rule in _CLEAR:
        _clear(report, list(local_window(anchor, 300)), rule, config)
    elif rule in _MQ:
        _mq(report, anchor, rule)
    elif rule in _BIS:
        _bis(report, config, rule, rule_id)
    elif rule in _RDI:
        _rdi(report, config, list(local_window(anchor, 120)), rule)
    elif rule == "tomcat_socket_accept_failed":
        _trade(report, list(local_window(anchor, 60, same_thread=False)))
    elif rule == "swap_xxl_registry_timeout":
        _swap(report, list(local_window(anchor, 10)))
    elif rule == "pool_validation_failed":
        _pool(report, list(local_window(anchor, 60, same_thread=False)))
    elif rule == "outbound_user_context_missing":
        _context(report, list(local_window(anchor, 120)))
    elif rule == "ftp_login_failure":
        for item in iquant_log.related_evidence(rule_id, anchor.header, anchor.file.headers):
            for label, value in item["r"]["rows"]:
                report.fact(label, value)
                report.detail = "登录失败前同线程出现 FTP 530，核对服务端认证审计。"
    elif rule in _CHAIN:
        report.detail = "已提取本次异常的字段或失败位置，原始业务记录仍需按同次请求核对。"
    for row, path, status in linked_requests(config, anchor):
        report.point(f"同链路 {CORE_SERVICES[row['service']]}", row, f"{path} · HTTP {status}" if status else path)
    if anchor["service"] in _MARKET_SERVICES and rule != "pool_validation_failed":
        _market_links(report, config)
    return report.output(related_history(config, anchor))
