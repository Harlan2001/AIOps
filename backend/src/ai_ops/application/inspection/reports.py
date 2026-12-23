"""离线自检、巡检日报和交接班清单。只输出允许展示的摘要。"""

_NAMES = {
    "initialization": "未完成初始化",
    "board_missing": "看板缺项",
    "channel_missing": "通道未就绪",
    "volume": "累计交易量",
    "frequency": "交易频次",
    "novel": "首次出现的交易特征",
    "failures": "交易失败",
    "daily_volume": "全天交易量",
    "clearing": "清算耗时",
    "unmatched": "对账差异",
}
_QUALITY = {
    "missing": "缺测",
    "unconfigured": "上限未定",
    "stale": "历史或倒序",
    "invalid": "时间无效",
}


def self_check(data, guides) -> dict:
    """本地结构自检，不探测数据库、采集器、模型或现场工具。"""
    issues = []
    for key, check in data["checks"].items():
        status = check["status"]
        if status in _QUALITY:
            issues.append(f"{_NAMES[key]} · {_QUALITY[status]}")
        if check.get("baseline", {}).get("direction") in {"invalid", "insufficient"}:
            issues.append(f"{_NAMES[key]} · {check['baseline']['text']}")
    if data.get("log_replay", {}).get("invalid"):
        issues.append("模拟日志批次格式、来源编号或发生时间异常")
    expected = {"volume", "board_missing", "clearing"}
    rules_ok = expected <= guides.keys() and expected <= data["checks"].keys()
    if not rules_ok:
        issues.append("专项规则或对应指标不完整")
    return {
        "state": "missing" if data["source"] == "missing" else "partial" if issues else "ready",
        "rules_ok": rules_ok,
        "issues": issues,
        "scope": "仅检查快照、时间、上限、同期样本与专项规则，不代表现场服务健康。",
    }


def daily_report(data, stages) -> str:
    """只使用当前汇总白名单字段，报告不含令牌、请求编号和原始日志。"""
    summary = data["summary"]
    source = "模拟快照" if data["source"] == "mock" else "业务快照"
    lines = [
        f"{summary['day']} 业务巡检日报 · {data['platform']} · {source}",
        "仅本进程当日观察记录，每指标最多保留最近 50 次恢复。无法据此判断现场根因。",
        f"可判断 {summary['usable']} / {len(data['checks'])} 项。事件 {summary['total']} 起，"
        f"未恢复 {summary['open']} 起（含待核实 {summary['unknown']} 起），"
        f"已恢复 {summary['recovered']} 起，复发 {summary['recurrent']} 起。",
        "",
        "指标与缺口",
    ]
    for key, check in data["checks"].items():
        status = check["status"]
        detail = _QUALITY.get(status)
        if detail is None:
            phase = data["phases"][check["phase"]]
            point = phase["metrics"][key]
            label = "超限" if status == "alert" else "未超限"
            detail = (
                f"{label} · 实际 {point['value']}，上限 {point['limit']} · {phase['checked_at']}"
            )
        band = check.get("baseline")
        lines.append(f"{_NAMES[key]} · {detail}" + (" · " + band["text"] if band else ""))
    lines.extend(["", "离线自检", data["self_check"]["scope"]])
    lines.extend(data["self_check"]["issues"] or ["当前输入完整。"])
    lines.extend(["", f"风险跟进 · {len(summary['risks'])} 起（同一事件只计一次）"])
    for risk in summary["risks"]:
        lines.append(
            f"{_NAMES[risk['metric']]} · 首次 {risk['first_at']} · " + "、".join(risk["reasons"])
        )
    lines.extend(["", "事件复盘"])
    if not summary["total"]:
        lines.append("本进程尚未观察到告警，缺测项仍需核实。")
    for row in summary["incidents"]:
        state = {"active": "异常", "unknown": "待核实", "recovered": "已恢复"}[row["state"]]
        lines.append(
            f"{_NAMES[row['metric']]} · {state} · 首次 {row['first_at']} · 最近 {row['last_at']} · "
            f"异常采样 {row['samples']} 次，峰值 {row['peak']}，末次上限 {row['last_limit']}。"
        )
        if row.get("recovered_at"):
            lines.append(f"恢复于 {row['recovered_at']}，首次异常到恢复 {row['seconds']} 秒。")
        lines.append(
            ("已确认告警。" if row["acknowledged"] else "告警未确认。")
            + stages.get(row.get("stage"), "无专项取证记录。")
        )
        if row.get("advice"):
            lines.append("当时的核对建议 · " + row["advice"])
    return "\n".join(lines)


def shift_handover(data) -> str:
    """按现有事件生成本班待办，不把确认、静默或缺测当成恢复。"""
    summary = data["summary"]
    source = "模拟快照" if data["source"] == "mock" else "业务快照"
    pending = []
    recovered = {}
    for row in summary["incidents"]:
        if row["state"] == "recovered":
            key = row["metric"]
            recovered[key] = recovered.get(key, 0) + 1
        else:
            pending.append(row)
    pending.sort(key=lambda row: (row["priority"] != "high", row["acknowledged"], row["first_at"]))
    lines = [
        f"{summary['day']} 交接班清单 · {data['platform']} · {source}",
        "仅本进程当日记录，每指标最多保留最近 50 次恢复。跨日和重启前的遗留事项需另行核对。",
        f"未恢复 {len(pending)} 项，含高优先级 {summary['high']} 项、待核实 {summary['unknown']} 项。"
        f"当日已恢复 {summary['recovered']} 起。",
        "",
        "下班次跟进",
    ]
    if not pending:
        lines.append("本进程暂无未恢复事件，请继续核对采集覆盖范围。")
    for index, row in enumerate(pending, 1):
        key = row["metric"]
        tags = [
            "高优先级" if row["priority"] == "high" else "普通优先级",
            "已确认" if row["acknowledged"] else "待确认",
        ]
        if key in recovered:
            tags.append(f"复发（当日已恢复 {recovered[key]} 次）")
        if row["muted_until"]:
            tags.append("静默至 " + row["muted_until"])
        if row["state"] == "unknown":
            tags.append("待核实")
            action = "先核对采集和上限配置，取得新快照后再判断是否恢复。"
        else:
            point = data["phases"][row["phase"]]["metrics"][key]
            tags.append(f"实际 {point['value']}，上限 {point['limit']}")
            action = row["advice"] or "核对异常原因，复查下一次有效采样。"
        lines.extend(
            [
                f"{index}. {_NAMES[key]} · " + " · ".join(tags),
                f"首次 {row['first_at']} · 最近异常 {row['last_at']} · 采样 {row['samples']} 次",
                "下一步 · " + action,
            ]
        )
    follow = _handling_followup(summary["incidents"])
    if follow:
        lines.extend(["", "处置跟进", *follow])
    lines.extend(["", "数据缺口", *(data["self_check"]["issues"] or ["当前输入完整。"])])
    return "\n".join(lines)


def _handling_followup(incidents: list[dict]) -> list[str]:
    # 不把人工填写的内容复制到交接清单。
    follow = []
    for row in incidents:
        handling = row.get("handling")
        if handling and handling["state"] != "resolved":
            status = "待复核" if handling["state"] == "pending" else "复核失败，继续排查"
            follow.append(f"{_NAMES[row['metric']]} · 首次 {row['first_at']} · {status}")
    return follow
