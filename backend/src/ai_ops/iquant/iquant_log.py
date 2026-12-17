"""解析 iQuant ERROR 和用于交叉核对的原始日志行。"""
import re

HEADER = re.compile(
    r"^\[(?P<time>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} [+-]\d{4})\]"
    r" \[(?P<env>[^\]\r\n]*)\] \[(?P<service>[\w-]+)\]"
    r"(?: \[(?P<pid>\d+)\] \[(?P<thread>[^\]\r\n]+)\] \[(?P<account>[^\]\r\n]*)\]"
    r" \[(?P<trace>[^\]\r\n]*)\] \[(?P<span>[^\]\r\n]*)\] \[(?P<path>[^\]\r\n]*)\])?"
    r" +\[ *(?P<level>TRACE|DEBUG|INFO|WARN|ERROR|FATAL)\] ?(?P<message>[^\r\n]*)",
    re.MULTILINE,
)
_SHORT_HEADER = re.compile(r"^\[(?P<service>[\w-]+)\] +\[ERROR\]")
_MISSING_SERVLET_PARAMETER = re.compile(
    r"^[ \t]*(?:Caused by: )?org\.springframework\.web\.bind\."
    r"MissingServletRequestParameterException\b",
    re.MULTILINE,
)
_LOGGER = re.compile(r"^(?P<logger>[\w.$]+) (?P<line>\d+|\?) :")
_EXCEPTION = re.compile(
    r"^[ \t]*(?P<cause>Caused by: )?(?P<name>[\w.$]*(?:Exception|Error))(?::|[ \t]*\r?$)",
    re.MULTILINE,
)
_APP_FRAME = re.compile(
    r"^[ \t]*at[ \t]+((?:com\.kingstar\.|ks\.fintech\.)[\w.$]+\([^\r\n)]+\))",
    re.MULTILINE,
)
_CURVE_BOND = re.compile(
    r"com\.kingstar\.ceres\.clear\.service\.impl\.DailyDVServiceImpl \d+"
    r" :开始计算bondCode=([\w.-]+)的债券每日指标"
)
_CURVE_DATE = re.compile(
    r"com\.kingstar\.ceres\.clear\.service\.impl\.DailyDVServiceImpl \d+"
    r" :开始生成日期=(\d{8})的dailyDv01数据"
)
_SOCKET_TARGET = re.compile(
    r"com\.kingstar\.front\.client\.KsSocketClient \d+"
    r" :begin connect tcp server,config:KsSocketClientConfig\{"
    r"name='([^'\r\n]+)', host='([^'\r\n]+)', port=(\d+),"
)
POOL_VALIDATION = re.compile(
    r"com\.zaxxer\.hikari\.pool\.PoolBase \d+ :(?P<pool>[\w.-]+) - Failed to validate connection "
    r"org\.postgresql\.jdbc\.PgConnection@[\da-fA-F]+ \((?P<reason>[^()\r\n]{1,120})\)"
)
_TRADER_ARGS = re.compile(
    r"com\.kingstar\.ceres\.bis\.facade\.impl\.CfetsTraderRelationFacadeImpl \d+"
    r" : enter queryTraderAndOperator:查询operatorId=(.*?),traderId=(.*?)映射的本方交易员机构信息$"
)
_STEP_RECORD = r"InitTaskEntity\(id=(\d+), opDate=(\d{8}), categoryCode=(\d+), taskId=(\d+), stepId=(\d+), "
_WORKER_STEP = re.compile(
    r"com\.kingstar\.ceres\.bis\.facade\.impl\.InitTaskFacedeImpl \d+"
    r" :exit queryStepStatus entity=" + _STEP_RECORD
)
_WORKER_START = re.compile(
    r"com\.kingstar\.ceres\.bis\.handler\.RDIImportThread \d+ :enter rdi import run "
)
_STEP_RESULT = re.compile(
    r"com\.kingstar\.ceres\.bis\.helper\.InitTimerBaseHelper \d+"
    r" :推送步骤执行状态变化开始,entity=" + _STEP_RECORD
    + r"resMsg=[^,]*, errorMsg=(执行失败), taskStatus=null, stepStatus=(\d+),"
)
_TASK_UPDATE = re.compile(
    r"com\.kingstar\.ceres\.bis\.facade\.impl\.InitTaskFacedeImpl \d+"
    r" :入库数据：date=(\d{8}),taskId=(\d+),taskStatus=(-?\d+),type=(\d+) *$"
)


def split_event(text):
    """规则只匹配 ERROR 首行和紧随其后的栈，INFO 仅用于关联取证。"""
    headers = list(HEADER.finditer(text))
    errors = [i for i, row in enumerate(headers) if row["level"] == "ERROR"]
    if not headers:
        return text, _SHORT_HEADER.match(text), []
    if not errors:
        errors = [i for i, row in enumerate(headers) if row["level"] == "WARN" and POOL_VALIDATION.match(row["message"])]
    if len(errors) != 1:
        return "", None, []
    index = errors[0]
    end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
    error = headers[index]
    return text[error.start():end].rstrip(), error, headers


def event_fields(header):
    fields = header.groupdict() if header else {}
    return [[label, fields[name]] for name, label in (
        ("service", "服务"), ("time", "报错时间"), ("path", "请求路径"), ("trace", "链路标识"),
    ) if fields.get(name)]


def is_bis_missing_parameter_event(text):
    event, header, _ = split_event(text.strip())
    return bool(header and header["service"] == "bis" and _MISSING_SERVLET_PARAMETER.search(event))


def is_structured_event(text):
    """Match the full iQuant log header without assuming every exception is an iQuant event."""
    return any(row["pid"] and (
        row["level"] == "ERROR" or (row["level"] == "WARN" and POOL_VALIDATION.match(row["message"]))
    ) for row in HEADER.finditer(text))


def finding(rule, runbook, params, event_text, header, evidence):
    """把日志所见与待核对项放入独立契约，供工作台和文本报告使用。"""
    config = runbook.get("finding") or {}
    logged_fields = dict(event_fields(header))
    fields = {cfg["evidence_label"]: params[name]
              for name, cfg in (runbook.get("extra_params") or {}).items()
              if cfg.get("evidence_label") and params.get(name)}
    for item in evidence:
        if item["id"] == "related_log":
            fields.update((label, value) for label, value in item["r"]["rows"]
                          if not label.endswith("原文"))
        if item["id"] == "archive_log":
            archive = item["r"]
            if archive["status"] == "ok":
                fields["归档来源"] = dict(archive["rows"])["归档来源"]
            else:
                fields["归档查证"] = archive["message"]
        if item["id"] == "bis_snapshot":
            fields[item["title"]] = item["r"].get("message") or item["r"]["error"]

    signatures = list(_EXCEPTION.finditer(event_text))
    if signatures:
        exception, *causes = signatures
        fields.setdefault("异常类型", exception["name"])
        if causes and causes[-1]["cause"] and causes[-1]["name"] != exception["name"]:
            fields.setdefault("最内层异常", causes[-1]["name"])
    if frame := _APP_FRAME.search(event_text):
        fields.setdefault("应用栈位置", frame[1])
    if header and (logger := _LOGGER.match(header.groupdict().get("message", ""))):
        line = logger["line"]
        fields.setdefault("日志位置", f"{logger['logger']}:{line}" if line != "?" else logger["logger"])

    required = config.get("requires", [])
    observed = bool(rule.get("self_evidence")) and all(params.get(name) for name in required)
    pending = config.get("pending", [])
    if not pending and not observed:
        pending = ["补充同一事件的完整异常链、请求或任务上下文，核对具体失败对象。"]
    result = {
        "status": "observed" if observed else "partial",
        "fields": [{"label": label, "value": value} for label, value in (fields | logged_fields).items()],
        "pending": pending,
        "recovery": config.get("recovery", []),
        **({"source_refs": config["source_refs"]} if config.get("source_refs") else {}),
    }
    # 透传 runbook 里人工排查固化的条件分支与只读排查 SQL（见 cause_branches / queries）
    if config.get("cause_branches"):
        result["cause_branches"] = config["cause_branches"]
    if config.get("queries"):
        result["queries"] = config["queries"]
    if config.get("impact"):
        result["impact"] = config["impact"]
    return result


def related_evidence(rule_id, error, headers):
    if not headers or not error["pid"]:
        return []
    if rule_id == "iquant_log_bis_missing_request_parameter":
        rows = _missing_parameter_evidence(error, headers)
        title = "同一链路的请求记录"
        return _related_log(title, rows)
    same_process = [row for row in headers if row["level"] == "INFO" and all(
        row[key] == error[key] for key in ("env", "service", "pid")
    ) and row["time"][:10] == error["time"][:10]]
    if rule_id == "iquant_log_bis_trader_relation_multiple_rows":
        rows, keys = _trader_evidence(error, same_process)
        return _related_log("同一请求的交易员查询参数", rows, keys)
    elif rule_id == "iquant_log_bis_rdi_file_missing":
        rows = _rdi_evidence(error, same_process)
        if not rows:
            return []
        fields = dict(rows)
        keys = {"day": fields["业务日期"], "category": fields["categoryCode"],
                "task": fields["taskId"], "step": fields["stepId"]}
        return _related_log("关联的 RDI 步骤和任务日志", rows, keys)
    elif rule_id == "iquant_log_clear_curve_missing":
        rows = _curve_evidence(error, same_process)
        title = "同一线程的债券计算上下文"
    elif rule_id == "iquant_log_socket_reconnect_refused":
        rows = _socket_evidence(error, same_process)
        title = "同一线程的 TCP 连接目标"
    else:
        return []
    return _related_log(title, rows)


def _related_log(title, rows, keys=None):
    if not rows:
        return []
    return [{"id": "related_log", "title": title, "kind": "log", "primary": False,
             "query_keys": keys,
             "r": {"status": "ok", "cols": ["字段", "日志内容"], "rows": rows}}]


def _missing_parameter_evidence(error, headers):
    if not error["trace"] or error["path"] != "/v1/inst/bank_party_info/query":
        return []
    for row in reversed(headers):
        if (row.start() < error.start() and row["service"] == "risk"
                and row["env"] == error["env"] and row["trace"] == error["trace"]
                and row["time"][:10] == error["time"][:10] and row["time"] <= error["time"]
                and row["path"] == "/risk/riskResult/queryRiskResult"
                and row["message"].startswith("com.kingstar.ceres.risk.config.WebLogAspect ")):
            return [["同链路请求", f"{row['service']} {row['path']}"],
                    ["同链路请求时间", row["time"]]]
    return []


def _curve_evidence(error, headers):
    rows = []
    for row in reversed(headers):
        if row.start() >= error.start() or row["thread"] != error["thread"] or row["time"] > error["time"]:
            continue
        if date := _CURVE_DATE.fullmatch(row["message"]):
            return rows + [["计算日期", date[1]]] if rows else []
        if not rows and (bond := _CURVE_BOND.fullmatch(row["message"])):
            rows = [["债券代码", bond[1]], ["单券计算原文", row.group(0)]]
    return rows


def _socket_evidence(error, headers):
    for row in reversed(headers):
        if row.start() >= error.start() or row["thread"] != error["thread"] or row["time"] > error["time"]:
            continue
        if target := _SOCKET_TARGET.match(row["message"]):
            return [["TCP 客户端", target[1]], ["TCP 目标", f"{target[2]}:{target[3]}"],
                    ["连接初始化原文", row.group(0)]]
    return []


def _trader_evidence(error, headers):
    if not error["trace"] or error["path"] != "/v1/inst/info/get":
        return [], {}
    for row in reversed(headers):
        if row.start() >= error.start() or row["time"] > error["time"] or any(
            row[key] != error[key] for key in ("trace", "path", "thread")
        ):
            continue
        args = _TRADER_ARGS.fullmatch(row["message"])
        if args:
            operator, trader = args.groups()
            rows = [["operatorId", operator or "（空）"], ["traderId", trader or "（空）"],
                    ["参数原文", row.group(0)]]
            return rows, {"operator": operator, "trader": trader}
    return [], {}


def _rdi_evidence(error, headers):
    # 工作线程先查步骤记录。协调线程以同一记录 ID 推送步骤结果，再请求写入父任务状态。
    for row in headers:
        if (row["thread"] != error["thread"] or row["time"] > error["time"]):
            continue
        if _WORKER_START.match(row["message"]):
            return []
        worker = _WORKER_STEP.match(row["message"])
        if worker:
            break
    else:
        return []
    record_id, day, category, task, step = worker.groups()
    rows = [["业务日期", day], ["categoryCode", category], ["taskId", task],
            ["stepId", step], ["步骤记录 ID", record_id], ["工作线程原文", row.group(0)]]
    for row in headers:
        if row["time"] < error["time"]:
            continue
        result = _STEP_RESULT.match(row["message"])
        if result and result.groups()[:5] == worker.groups():
            rows.extend([["步骤结果", f"{result[6]}（stepStatus={result[7]}）"],
                         ["步骤结果原文", row.group(0)]])
            break
    else:
        return rows
    for update in headers:
        if (update["thread"] != row["thread"] or update["time"] < row["time"]):
            continue
        if update["message"].endswith(" :Rdi 导入执行结束"):
            break
        match = _TASK_UPDATE.fullmatch(update["message"])
        if match and (match[1], match[4], match[2]) == (day, category, task):
            rows.extend([["任务状态更新请求", f"taskStatus={match[3]}（待查落库结果）"],
                         ["任务更新原文", update.group(0)]])
            break
    return rows
