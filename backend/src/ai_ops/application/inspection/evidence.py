"""离线巡检取证。只接受同平台、同指标、同采集时刻的模拟日志统计，不返回原文。"""

import json
import re
from datetime import datetime

from ai_ops import paths

_FIELDS = {
    "board_missing": ("expected", "generated", "published"),
    "volume": ("reported", "distinct"),
    "clearing": ("waiting_minutes", "processing_minutes"),
}


# 同一份模拟日志可以包含多个请求。每个统计量只从约定的服务获取。
_SERVICES = {
    "board_missing": ("plan", "generator", "publisher"),
    "volume": ("gateway", "ledger"),
    "clearing": ("scheduler", "settlement"),
}


_SERVICE_NAMES = {
    "plan": "计划清单",
    "generator": "看板生成",
    "publisher": "看板发布",
    "gateway": "交易上报",
    "ledger": "成交去重",
    "scheduler": "调度等待",
    "settlement": "清算处理",
}


def possible_impact(service) -> list[dict]:
    """按模拟统计的业务顺序提示排查范围，不推断真实调用关系或故障根因。"""
    impacts = []
    for metric, chain in _SERVICES.items():
        if service not in chain:
            continue
        index = chain.index(service)
        impacts.append(
            {
                "metric": metric,
                "origin": _SERVICE_NAMES[service],
                "upstream": [_SERVICE_NAMES[key] for key in chain[:index]],
                "downstream": [_SERVICE_NAMES[key] for key in chain[index + 1 :]],
            }
        )
    return impacts


def _counts(log, metric: str, stamp) -> list:
    fields = _FIELDS[metric]
    if "records" not in log:
        return [log[k] for k in fields]
    trace = log["trace_id"]
    records = log["records"]
    if not isinstance(trace, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", trace):
        raise ValueError
    if not isinstance(records, list) or not 1 <= len(records) <= 100:
        raise ValueError
    services = _SERVICES[metric]
    values = {}
    for row in records:
        if not isinstance(row, dict):
            raise ValueError
        if row.get("trace_id") != trace or row.get("service") not in services:
            continue
        if (
            row.get("platform") != log["platform"]
            or datetime.fromisoformat(row["checked_at"]) != stamp
        ):
            raise ValueError
        service = row["service"]
        count = row["count"]
        # 相同记录重发只算一次，冲突时不能擅自取最后一条。
        if type(count) is not int or (service in values and values[service] != count):
            raise ValueError
        values[service] = count
    counts = [values[service] for service in services]
    if any(k in log and (type(log[k]) is not int or log[k] != n) for k, n in zip(fields, counts)):
        raise ValueError
    return counts


def _compare(metric: str, counts, value, limit) -> dict:
    if metric == "board_missing":
        expected, generated, published = counts
        if not expected >= generated >= published:
            raise ValueError
        measured = expected - published
        detail = f"预期 {expected} 项，生成 {generated} 项，发布 {published} 项。"
        pattern = (
            "combined"
            if expected > generated > published
            else "generation"
            if expected > generated
            else "publication"
        )
        finding = f"未生成 {expected - generated} 项，已生成但未发布 {generated - published} 项。"
        next_step = "按输出清单逐项核对生成任务与发布回执。"
    elif metric == "volume":
        reported, distinct = counts
        if distinct > reported:
            raise ValueError
        measured = reported
        detail = f"上报 {reported} 笔，按成交编号去重后 {distinct} 笔。"
        finding = f"重复编号多计 {reported - distinct} 笔。"
        pattern = "still_high" if distinct > limit else "duplicates"
        if distinct > limit:
            finding += f"去重后仍超限 {distinct - limit:g} 笔。"
            next_step = "继续核对交易集中时段及业务品种。"
        else:
            finding += "去重后未超过上限。"
            next_step = "核对重传记录及成交编号唯一性，暂不能认定为重复成交。"
    else:
        waiting, processing = counts
        measured = waiting + processing
        detail = f"等待 {waiting} 分钟，处理 {processing} 分钟。"
        finding = f"两阶段合计 {measured} 分钟。"
        pattern = "waiting" if waiting >= processing else "processing"
        next_step = (
            "核对前置批次完成时间。"
            if waiting >= processing
            else "核对耗时最长的处理步骤及重试记录。"
        )

    if measured != value:
        return {
            "status": "conflict",
            "summary": detail + f"日志推算值 {measured} 与快照值 {value} 不同。",
            "next_step": "先核对统计范围和采集时点，暂不判断原因。",
        }
    return {
        "status": "matched",
        "summary": detail + finding,
        "next_step": next_step,
        "case_key": f"{metric}.v1.{pattern}",
    }


def inspect_log(platform: str, metric: str, stamp, point) -> dict:
    """文件名由已确认的事件决定。缺失、损坏和范围不符均不提供诊断结论。"""
    try:
        path = paths.state_file(f"{platform}_{metric}_mock_log")
        with path.open("rb") as stream:
            raw = stream.read(16385)
        if len(raw) > 16384:
            raise ValueError
        log = json.loads(raw)
        if (
            not isinstance(log, dict)
            or log.get("source") != "mock"
            or log.get("platform") != platform
            or log.get("metric") != metric
            or datetime.fromisoformat(log["checked_at"]) != stamp
        ):
            raise ValueError
        counts = _counts(log, metric, stamp)
        if any(type(n) is not int or n < 0 or n > 10**12 for n in counts):
            raise ValueError
        result = _compare(metric, counts, point["value"], point["limit"])
        if "records" in log:
            result["services"] = list(_SERVICES[metric])
            result["summary"] = (
                "同一请求已关联 " + "、".join(result["services"]) + "。" + result["summary"]
            )
    except FileNotFoundError:
        result = {
            "status": "missing",
            "summary": "未找到对应的模拟日志汇总。",
            "next_step": "补充同一采集时点的日志统计，原因待核实。",
        }
    except (ValueError, KeyError, TypeError, OSError, OverflowError, RecursionError):
        result = {
            "status": "invalid",
            "summary": "模拟日志不可用或与当前事件不匹配。",
            "next_step": "检查平台、指标、时间和计数格式，原因待核实。",
        }
    return {"source": "mock_log", **result}
