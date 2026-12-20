"""从运维侧日志或审计导出中对齐同一次 BIS 调用的参数证据。"""
import json
import re
from datetime import datetime

from ai_ops.iquant.bis_call_analysis import BIS_PATH, read_query_parameter
from ai_ops.iquant.iquant_log_archive import log_location, read_live_log

_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
_CODES = {"party_id": re.compile(r"[A-Za-z0-9]{6}"), "inst_id": re.compile(r"[A-Za-z0-9]{21}")}
_STAGES = {
    "risk_before_call": ("fiims-risk", "调用方取值"),
    "risk_outbound": ("fiims-risk", "调用方出站"),
    "bis_inbound": ("bis", "BIS 收到的参数"),
}


def _identifier(value):
    return value if isinstance(value, str) and _ID.fullmatch(value) else None

def _same_time(left, right):
    if not isinstance(left, str) or not isinstance(right, str):
        return False
    try:
        first = datetime.fromisoformat(left.replace(" +", "+").replace(" -", "-"))
        second = datetime.fromisoformat(right.replace(" +", "+").replace(" -", "-"))
        return first.utcoffset() is not None and first == second
    except ValueError:
        return False


def _rows(path, case):
    name, content, offset = read_live_log(path)
    rows = []
    position = 0
    for line in content.splitlines(keepends=True):
        start, position = position, position + len(line)
        if case["trace"] not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if (isinstance(row, dict) and row.get("trace_id") == case["trace"]
                and row.get("env") == case["environment"] and row.get("path") == BIS_PATH):
            rows.append((row, log_location(name, content, start, offset)))
    return rows


def _unique(rows, stage, service=None):
    matches = [(row, source) for row, source in rows
               if row.get("stage") == stage and (service is None or row.get("service") == service)]
    distinct = {json.dumps(row, sort_keys=True): (row, source) for row, source in matches}
    if len(distinct) == 1:
        row, source = next(iter(distinct.values()))
        return row, source, False
    sources = [source for _, source in distinct.values()]
    return {}, " · ".join(sources[:3]), bool(distinct)


def _field(row, name):
    if name not in row:
        return {"state": "unknown", "value": None}
    value = row[name]
    if value is None:
        return {"state": "null", "value": None}
    if not isinstance(value, str):
        return {"state": "unknown", "value": None}
    if not value.strip():
        return {"state": "empty", "value": ""}
    return {"state": "value", "value": value[:160]}


def _finding(status, title, detail, team, action):
    return {"status": status, "title": title, "detail": detail, "team": team, "action": action}


def _localize(original, argument, outbound, inbound, *, conflicting_ids=False):
    original_state, argument_state, outbound_state, inbound_state = (
        row["state"] for row in (original, argument, outbound, inbound)
    )
    missing = {"null", "empty", "missing"}
    if conflicting_ids or "ambiguous" in (original_state, argument_state, outbound_state, inbound_state):
        return _finding("pending", "子调用证据存在冲突", "同一阶段出现不同业务标识或参数值。",
                        "调用链日志维护人员", "先用同一次子调用的请求标识和时间核实原始记录。")
    if inbound_state == "value":
        return _finding("pending", "BIS 入站记录已有值", "同次 BIS 入站记录含 instId，Spring MVC 仍报告缺参。",
                        "BIS 运维", "核对同次参数绑定记录和入站日志的采集位置。")
    if outbound_state == "value" and inbound_state in missing:
        return _finding("localized", "参数在两端之间丢失", "调用方出站有 instId，BIS 入站已缺参。",
                        "调用链转发侧运维", "按同一子调用核对转发前后的查询参数。")
    if argument_state == "value" and outbound_state in missing:
        return _finding("localized", "参数在请求构造时丢失", "调用前 instId 有值，出站 URL 缺参。",
                        "风控调用方运维", "核对部署版本的 Feign 参数序列化和请求构造。")
    if original_state == "value" and argument_state in missing and outbound_state != "value":
        return _finding("localized", "调用前的参数映射为空", "原始 TRADE_PART 有值，传给调用方的 instId 已为空。",
                        "风控调用方运维", "核对该条风控记录到 Feign 入参之间的映射。")
    if original_state in missing and outbound_state in missing:
        return _finding("localized", "调用方取到的原始值为空", "报错当时的 TRADE_PART 为空，出站 URL 也缺参。",
                        "风控业务数据运维", "回查原订单或成交，确认该业务是否应有交易对手。")
    if outbound_state in missing:
        return _finding("partial", "已经确认风控出站缺参", "调用方发出的 URL 缺少可用 instId。",
                        "风控调用方运维", "补同一子调用的 resultId、调用前 TRADE_PART 和 Feign 入参。")
    if outbound_state == "value":
        return _finding("partial", "风控出站已带 instId", "BIS 入站值仍待核对。",
                        "BIS 运维", "按相同子调用标识补 BIS 入站请求的 instId。")
    if original_state in missing:
        return _finding("partial", "报错当时的原始值为空", "还未取得同次出站请求。",
                        "风控调用方运维", "查同次 Feign 出站记录，并确认原单据是否应有交易对手。")
    return _finding("pending", "触发记录和丢失环节待查",
                    "需要用同次调用的业务主键和参数串起风控出站与 BIS 报错。",
                    "风控调用方运维", "查同一链路的 Feign 出站或调用前日志，取得子调用标识、resultId 和 instId。")


def _with_native(native, status, detail, *, conflicting=False):
    unknown = {**_field({}, "instId"), "source": ""}
    evidence = [
        {"label": "当次原始 TRADE_PART", **unknown},
        {"label": "调用前 instId", **unknown},
        {"label": "调用方出站 instId", **(native or unknown)},
        {"label": "BIS 入站 instId", **unknown},
    ]
    finding = _localize(unknown, unknown, native or unknown, unknown, conflicting_ids=conflicting)
    if conflicting:
        finding["conflict"] = True
    if native:
        return {"status": "ok", "caller": "fiims-risk", "evidence": evidence,
                "detail": finding["detail"] + " " + detail, "finding": finding}
    return {"status": status, "detail": detail, "evidence": evidence, "finding": finding}


def inspect(path, case):
    native = case.get("native_outbound")
    if not path:
        return _with_native(native, "not_run", "未配置逐阶段参数取证日志，请补充已有入站或审计导出。")
    try:
        rows = _rows(path, case)
    except (OSError, TypeError, ValueError):
        return _with_native(native, "error", "参数取证日志无法读取，请核对路径、权限和 UTF-8 格式。")

    bindings = {row["call_id"] for row, _ in rows
                if row.get("stage") == "bis_error" and row.get("service") == "bis"
                and _same_time(row.get("time"), case.get("error_time")) and _identifier(row.get("call_id"))}
    if not bindings and (span := _identifier(case.get("span"))) and any(
        row.get("call_id") == span and row.get("stage") in _STAGES for row, _ in rows
    ):
        bindings.add(span)
    if len(bindings) != 1:
        return _with_native(native, "not_run", "逐阶段日志未能把该 ERROR 唯一对齐到子调用。",
                            conflicting=len(bindings) > 1)
    call_id = next(iter(bindings))
    call_rows = [(row, source) for row, source in rows if row.get("call_id") == call_id]
    stages = {stage: _unique(call_rows, stage, service)
              for stage, (service, _) in _STAGES.items()}
    before, before_source, before_conflict = stages["risk_before_call"]
    outbound, outbound_source, outbound_conflict = stages["risk_outbound"]
    inbound, inbound_source, inbound_conflict = stages["bis_inbound"]
    result_ids = {value for row in (before, outbound) if (value := _identifier(row.get("result_id")))}
    order_ids = {value for row in (before, outbound) if (value := _identifier(row.get("order_id")))}
    trade_ids = {value for row in (before, outbound) if (value := _identifier(row.get("trade_id")))}
    if len(result_ids) == 1:
        order_ids.update(row["order_id"] for row in case.get("candidates", [])
                         if row["result_id"] in result_ids and row["order_id"])
        trade_ids.update(row["trade_id"] for row in case.get("candidates", [])
                         if row["result_id"] in result_ids and row.get("trade_id"))
    record = ({"result_id": next(iter(result_ids)), "order_id": next(iter(order_ids), ""),
               "trade_id": next(iter(trade_ids), ""),
               "source": before_source if _identifier(before.get("result_id")) else outbound_source}
              if len(result_ids) == 1 and len(order_ids) <= 1 and len(trade_ids) <= 1 else None)
    origin, origin_source, _ = _unique(call_rows, "order_counterparty")
    identity = None
    no_counterparty = False
    business_keys = ("order_id", "trade_id")
    if (record and origin.get("result_id") == record["result_id"]
            and any(record[key] and origin.get(key) == record[key] for key in business_keys)
            and all(not (record[key] and origin.get(key)) or origin[key] == record[key] for key in business_keys)):
        kind, code = origin.get("id_kind"), origin.get("institution_id")
        if isinstance(kind, str) and kind in _CODES and isinstance(code, str) and _CODES[kind].fullmatch(code):
            identity = {"kind": kind, "code": code, "source": origin_source}
        no_counterparty = origin.get("counterparty_required") is False and code is None

    original, argument = _field(before, "trade_part"), _field(before, "inst_id")
    # A provisioned, point-in-time audit export can provide the stored value.
    # It does not show what the caller actually read or sent.
    historical_value = None
    if record:
        history_rows = [(row, source) for row, source in call_rows
                        if row.get("result_id") == record["result_id"]
                        and _same_time(row.get("as_of"), case.get("error_time"))
                        and "trade_part" in row]
        history, source, conflict = _unique(history_rows, "risk_snapshot_at_error", "fiims-risk")
        observed = _field(history, "trade_part")
        if conflict or observed["state"] != "unknown":
            historical_value = {
                "label": "故障时在库 TRADE_PART",
                "state": "ambiguous" if conflict else observed["state"],
                "value": observed["value"],
                "source": source,
            }
    outbound_value = read_query_parameter(outbound.get("request_url"))
    inbound_value = read_query_parameter(inbound.get("request_url"))
    if native and not outbound_conflict and outbound_value["state"] == "unknown":
        outbound_value = {key: native[key] for key in ("state", "value")}
        outbound_source = native["source"]
    elif native and not outbound_conflict and any(outbound_value[key] != native[key] for key in ("state", "value")):
        outbound_value = {"state": "ambiguous", "value": None}
        outbound_source = f"{outbound_source} · {native['source']}"
    if before_conflict:
        original = argument = {"state": "ambiguous", "value": None}
    if outbound_conflict:
        outbound_value = {"state": "ambiguous", "value": None}
    if inbound_conflict:
        inbound_value = {"state": "ambiguous", "value": None}
    evidence = [
        {"label": "当次原始 TRADE_PART", **original, "source": before_source},
        {"label": "调用前 instId", **argument, "source": before_source},
        {"label": "调用方出站 instId", **outbound_value, "source": outbound_source},
        {"label": "BIS 入站 instId", **inbound_value, "source": inbound_source},
    ]
    finding = _localize(original, argument, outbound_value, inbound_value,
                        conflicting_ids=max(len(result_ids), len(order_ids), len(trade_ids)) > 1)
    if max(len(result_ids), len(order_ids), len(trade_ids)) > 1:
        finding["conflict"] = True
    return {"status": "ok" if any(row["state"] != "unknown" for row in evidence) else "not_run",
            "detail": finding["detail"], "finding": finding, "call_id": call_id, "record": record,
            "caller": "fiims-risk" if outbound or native else None, "evidence": evidence,
            "identity": identity, "no_counterparty": no_counterparty,
            "historical_value": historical_value, "order_source": origin_source if no_counterparty else ""}
