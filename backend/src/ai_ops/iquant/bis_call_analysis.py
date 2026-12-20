"""关联 BIS 缺参事件和风控查询的历史日志。只保留诊断所需字段。"""
import json
import re
from datetime import datetime
from itertools import chain
from urllib.parse import parse_qs, urlsplit

from yaml import YAMLError

from ai_ops.config import load_config
from ai_ops.iquant.iquant_log import HEADER
from ai_ops.iquant.iquant_log_archive import log_location, log_sources

BIS_PATH = "/v1/inst/bank_party_info/query"
BIS_MISSING_PARAMETER_RULE = "iquant_log_bis_missing_request_parameter"
_RISK_PATH = "/risk/riskResult/queryRiskResult"
_GATEWAY_PATH = "/fiims-risk" + _RISK_PATH
_GATEWAY_REQUEST = re.compile(r'\bPOST "POST ' + _GATEWAY_PATH + r' HTTP/[\d.]+" (\d{3})\b')
_RISK_LOGGER = "com.kingstar.ceres.risk.config.WebLogAspect "
BUSINESS_ID = re.compile(r"[\w-]{1,80}", re.ASCII)
_FEIGN_GET = re.compile(r"\[IUserInfoRestful#queryBankPartyInfoVOByInstId\([^)]*\)\]\s+---> GET (\S+)")
_RISK_FILTERS = ("financialTool", "orderId", "portfolioName", "riskType", "tradeDate")


def _timestamp(row):
    return datetime.strptime(row["time"], "%Y-%m-%d %H:%M:%S.%f %z")


def _matching_lines(config, name, incident, submitted=""):
    rows = []
    files = []
    seen = set()
    sources = log_sources(config, f"{name}_archive_file", f"{name}_live_file")
    if submitted:
        sources = chain(sources, [("提交文本", submitted, 0)])
    for source, content, offset in sources:
        if source != "提交文本":
            files.append(source)
        local_seen = set()
        for row in HEADER.finditer(content):
            text = row[0].rstrip()
            if text in seen or incident["trace"] not in text or row["env"] != incident["env"]:
                continue
            try:
                _timestamp(row)
            except ValueError:
                continue
            rows.append((row, log_location(source, content, row.start(), offset)))
            local_seen.add(text)
        seen.update(local_seen)
    return rows, " · ".join(files)


def _json_payload(message, kind):
    _, delimiter, value = message.partition(kind)
    if not delimiter:
        return None
    try:
        return json.loads(value.strip())
    except (ValueError, TypeError):
        return None


def _risk_request(rows, incident):
    trace = incident["trace"]
    candidates = [(row, source) for row, source in rows
                  if row["service"] == "risk" and row["path"] == _RISK_PATH
                  and row["trace"] == trace and row["account"] == incident["account"]
                  and row["message"].startswith(_RISK_LOGGER)]
    incident_time = _timestamp(incident)
    starts = [(row, source) for row, source in candidates
              if _timestamp(row) <= incident_time and ":Request Args   :" in row["message"]]
    if len(starts) != 1:
        return None
    start, start_source = starts[0]
    ends = [(row, source) for row, source in candidates
            if _timestamp(row) >= incident_time and row["pid"] == start["pid"]
            and row["thread"] == start["thread"] and ":Response Args  :" in row["message"]]
    if len(ends) != 1:
        return None
    end, end_source = ends[0]
    req = _json_payload(start["message"], ":Request Args   :")
    res = _json_payload(end["message"], ":Response Args  :")
    return start, start_source, end, end_source, req, res


def _gateway_request(rows, incident):
    trace_token = re.compile(r"(?<!\S)" + re.escape(incident["trace"]) + r"(?!\S)")
    matched = []
    for row, source in rows:
        if row["service"] != "ks-gateway" or _timestamp(row) < _timestamp(incident):
            continue
        if match := _GATEWAY_REQUEST.search(row["message"]):
            if trace_token.search(row["message"]):
                matched.append({
                    "service": "ks-gateway", "request": f"POST {_GATEWAY_PATH}",
                    "time": row["time"], "source": source, "detail": f"外层响应 HTTP {match[1]}",
                    "http_status": match[1],
                })
    return matched[0] if len(matched) == 1 else None


def read_query_parameter(url):
    if not isinstance(url, str):
        return {"state": "unknown", "value": None}
    try:
        parts = urlsplit(url)
        if parts.path != BIS_PATH:
            return {"state": "unknown", "value": None}
        values = parse_qs(parts.query, keep_blank_values=True).get("instId", [])
    except ValueError:
        return {"state": "unknown", "value": None}
    if not values:
        return {"state": "missing", "value": None}
    if len(values) > 1:
        return {"state": "ambiguous", "value": None}
    return {"state": "value" if values[0].strip() else "empty", "value": values[0][:160]}


def _feign_outbound(rows, incident):
    if not incident["span"]:
        return None
    matched = []
    for row, source in rows:
        if (row["service"] == "risk" and row["trace"] == incident["trace"]
                and row["span"] == incident["span"] and _timestamp(row) <= _timestamp(incident)
                and (request := _FEIGN_GET.search(row["message"]))):
            value = read_query_parameter(request[1])
            if value["state"] != "unknown":
                matched.append({**value, "source": source, "time": row["time"]})
    return matched[0] if len(matched) == 1 else None


def _summarize_risk_response(res):
    rows = res.get("data") if isinstance(res, dict) else None
    if not isinstance(rows, list) or len(rows) > 100 or not all(isinstance(row, dict) for row in rows):
        return None, []
    candidates = {}
    for row in rows:
        result_id = row.get("resultId")
        order_id = row.get("orderId")
        trade_id = row.get("tradeId")
        if isinstance(result_id, str) and BUSINESS_ID.fullmatch(result_id):
            candidates[result_id] = {
                "result_id": result_id,
                "order_id": order_id if isinstance(order_id, str) and BUSINESS_ID.fullmatch(order_id) else "",
                "trade_id": trade_id if isinstance(trade_id, str) and BUSINESS_ID.fullmatch(trade_id) else "",
            }
            portfolio = row.get("portfolioName")
            if isinstance(portfolio, str) and portfolio.strip() and len(portfolio) <= 100:
                candidates[result_id]["portfolio"] = portfolio.strip()
    return {"count": len(rows), "omitted": sum("tradePart" not in row for row in rows)}, list(candidates.values())


def _retest_query(paging, source):
    data = paging.get("data")
    filters = {}
    if isinstance(data, dict):
        for key in _RISK_FILTERS:
            if key not in data:
                continue
            value = data[key]
            if value is None:
                filters[key] = ""
            elif isinstance(value, str) and len(value) <= 160:
                filters[key] = value.strip()
            elif type(value) is int:
                filters[key] = str(value)
    page, size = paging.get("pageNo"), paging.get("pageSize")
    if not (type(page) is int and page > 0 and type(size) is int and size > 0):
        return None
    return {"page": page, "page_size": size, "filters": filters, "source": source}


def analyze(incident, confirmed_source, submitted=""):
    """基于同一链路确认业务入口，保持出站请求和历史字段值待查证。"""
    if not incident or incident["path"] != BIS_PATH or not incident["trace"]:
        return None
    try:
        _timestamp(incident)
    except ValueError:
        return None
    try:
        config = load_config("iquant_log")
    except (OSError, ValueError, YAMLError):
        config = {}
    risk_rows, risk_file = _matching_lines(config, "risk", incident, submitted)
    gateway_rows, gateway_file = _matching_lines(config, "gateway", incident, submitted)
    gateway = _gateway_request(gateway_rows, incident)
    risk = _risk_request(risk_rows, incident)

    calls = [gateway] if gateway else []
    timeline = [{**gateway, "phase": "网关外层响应"}] if gateway else []
    findings = []
    summary, candidates = None, []
    risk_response_source = ""
    retest_query = None
    outbound = _feign_outbound(risk_rows, incident)
    if risk:
        begin, start_ref, end, end_ref, req, res = risk
        paging = req[0] if isinstance(req, list) and req and isinstance(req[0], dict) else {}
        retest_query = _retest_query(paging, start_ref)
        detail = (f"第 {retest_query['page']} 页，每页 {retest_query['page_size']} 条"
                  if retest_query else "风控结果列表查询")
        calls.append({"service": "fiims-risk", "request": f"POST {_RISK_PATH}",
                      "time": begin["time"], "source": start_ref, "detail": detail})
        summary, candidates = _summarize_risk_response(res)
        timeline.extend([
            {**calls[-1], "phase": "风控收到列表请求"},
            {"service": "fiims-risk", "request": f"POST {_RISK_PATH}",
             "time": end["time"], "source": end_ref, "phase": "风控记录列表回包",
             "detail": f"回包包含 {summary['count']} 条记录" if summary else "已找到回包日志"},
        ])
        if summary:
            risk_response_source = end_ref
            findings.append({
                "status": "observed", "title": "找到了同链路的历史风控回包",
                "detail": f"回包 {summary['count']} 条，{summary['omitted']} 条未输出 tradePart。"
                          f"提取了 {len(candidates)} 个候选 resultId；这些是回包中的候选记录。",
                "source": end_ref,
            })
    calls.append({"service": "bis", "request": f"GET {BIS_PATH}", "time": incident["time"],
                  "source": confirmed_source, "detail": "Spring MVC 绑定请求参数时报告缺少 instId"})
    timeline.append({**calls[-1], "phase": "BIS 拒绝机构查询"})
    if risk:
        findings.append({
            "status": "inferred", "title": "优先排查风控列表补机构简称的调用",
            "detail": "同链路请求时间包住 BIS 报错。源码从 RISK_RESULT.TRADE_PART 取 tradePart，"
                      "直接传入 BIS 的 instId，调用前未检查空值。BIS 将 instId 作为必填参数。"
                      "调用方出站日志仍需核对。",
            "source": "RiskResultServiceImpl.java:78–91 · RiskResult.java:73–74 · UserInfoController.java:265–267",
        })
    else:
        findings.append({
            "status": "pending", "title": "直接调用方待查",
            "detail": "已确认 BIS 请求缺参，可读日志中尚未唯一关联到包住该报错时间的风控请求与响应。",
            "source": risk_file,
        })
    if outbound:
        timeline.append({"service": "fiims-risk", "request": f"GET {BIS_PATH}", "time": outbound["time"],
                         "source": outbound["source"], "phase": "风控发送 BIS 子调用",
                         "detail": "已匹配同一子调用的 Feign 出站日志"})
        findings.append({
            "status": "observed", "title": "找到同一子调用的 Feign 出站日志",
            "detail": "已找到 fiims-risk 调用 BIS 的出站记录，可执行取证核对实际的 instId 参数。",
            "source": outbound["source"],
        })
    findings.append({
        "status": "pending", "title": "具体记录和可用机构码仍待查证",
        "detail": "回包是展示层数据。需要按候选 resultId 核对原始风控记录、同次出站参数及订单或成交记录，"
                  "确认是源字段为空、请求漏传，还是转发中丢失。",
        "source": "调用方出站日志 · 风控 RISK_RESULT · 原始交易记录",
    })
    return {
        "trace": incident["trace"], "account": incident["account"], "environment": incident["env"],
        "error_time": incident["time"], "span": incident["span"],
        "impact": (f"外层风控请求返回 HTTP {gateway['http_status']}，内层 BIS 机构查询失败。页面影响待核实。"
                   if gateway else "BIS 机构查询失败，外层业务入口和影响范围待核实。"),
        "calls": calls, "timeline": sorted(timeline, key=_timestamp),
        "findings": findings, "candidates": candidates, "risk_response": summary,
        "native_outbound": outbound, "retest_query": retest_query, "risk_response_source": risk_response_source,
        "submitted_risk_pair": bool(risk and any(ref.startswith("提交文本:") for ref in (start_ref, end_ref))),
        "risk_archive": risk_file, "gateway_archive": gateway_file,
        "actions": [
            {"title": "先锁定历史记录", "detail": "运行只读取证，提取本次历史回包的 resultId。"
                                                   "授权后按这些主键核对 RISK_RESULT，保留同一时段的出站日志或数据快照。"},
            {"title": "按交易对手的业务语义处置", "detail": "若该类交易允许没有对手方，保留空值并向调用方运维或研发移交取证。"
                                                         "若必须有对手方，按原订单或成交确认机构，再到 BIS 主数据核对唯一的 21 位 INST_ID。"
                                                         "源记录有值时，优先核对出站及转发参数。"},
            {"title": "从原风控页面验收", "detail": "有授权且值已确认时可先验证 BIS 机构查询。之后复测原风控列表，"
                                                   "同时核对机构简称和本次链路是否再出现缺参。"},
        ],
    }
