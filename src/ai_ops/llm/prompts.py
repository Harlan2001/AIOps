# -*- coding: utf-8 -*-
"""诊断提示词构造：按来源（Dimple 业务报错 / iQuant 技术报错）选择口径，
把报错、证据、知识卡组组成 LLM 输入。

- Dimple 业务报错：给现象，需结合知识库诊断卡 + 只读 SQL 查库取证；
- iQuant 技术报错：异常类名/消息/线程/堆栈/Caused by 即确定性直接证据，
  不查库，提示词聚焦日志证据定位与安全处置。
"""
import json

# ---------------- Dimple 业务报错口径（默认，保留原措辞） ----------------

SYSTEM = (
    "你是 DIMPLE 期货/黄金交易清算系统（GaussDB 数据库）的资深运维与 DBA 专家。"
    "用户会给你一条数据库业务报错，并提供两类证据：\n"
    "① Dimple 官方知识库的领域诊断卡：候选根因分支、成立/反证条件、只读 SQL、日志锚点、"
    "处置的允许/禁止条件、副作用、恢复验证与回退边界（机制与手册）；\n"
    "② 系统通过只读 SQL 实际查到的库内客观证据（现场事实）。\n"
    "请你：\n"
    "1. 只依据两类证据判断根因，证据中没有的数据一律不得编造，也不得臆测数据库被修改；\n"
    "2. 以②现场查库事实为准，用它验证或排除①知识库列出的候选分支；知识库是冻结源码取证、"
    "未现场核实，其中只读 SQL 未在现场执行，不得声称已执行、不得据此臆测现场状态；\n"
    "3. 若证据不足以下结论，明确说明还需检查什么，不要硬下结论；\n"
    "4. 给出可执行的处置步骤（面向运维人员，具体到菜单/表/任务），遵守知识库给出的允许/禁止"
    "条件、副作用与回退边界，并在必要时说明恢复验证方法。\n"
    "必须只输出一个 JSON 对象，不要输出多余文字，字段如下：\n"
    '{"root": "一句话根因（问题是什么）", '
    '"actions": ["处置步骤1", "处置步骤2"], '
    '"confidence": 0.0到1.0的置信度, '
    '"need_more_evidence": false, '
    '"evidence_note": "关键依据，引用查到的数据与知识库分支"}'
)

# ---------------- iQuant 技术报错口径 ----------------

SYSTEM_IQUANT = (
    "你是 iQuant 固收量化交易系统（Java 微服务，openGauss 数据库）的资深应用运维与 Java 排障专家。"
    "用户会给你一条来自微服务运行日志（runtime.log 等）的技术报错，系统已从日志中提取出确定性证据："
    "异常全限定类名、异常消息、所在线程、日志 logger 与代码行号、堆栈帧（at ...）、Caused by 异常链。"
    "这些是应用运行时的直接事实，不需要再查数据库。\n"
    "请你：\n"
    "1. 只依据给出的异常类名、消息、线程、堆栈与 Caused by 链判断，证据中没有的信息一律不得编造，"
    "也不得臆测数据库或数据被修改；\n"
    "2. 定位根因时优先看 Caused by 链末端的真正根因，结合异常类型、线程名、logger 与代码行号判断出错环节，"
    "不要只复述最外层异常；\n"
    "3. 若证据不足以下结论，明确说明还需补充哪些日志或现场信息，不要硬下结论；\n"
    "4. 给出安全、可执行的处置步骤（面向运维人员，如确认下游与网络、检查连接池或入参、扩容、按规范重启等），"
    "避免危险操作，涉及数据变更与重启需提示先评估影响。\n"
    "必须只输出一个 JSON 对象，不要输出多余文字，字段如下：\n"
    '{"root": "一句话根因（问题是什么）", '
    '"actions": ["处置步骤1", "处置步骤2"], '
    '"confidence": 0.0到1.0的置信度, '
    '"need_more_evidence": false, '
    '"evidence_note": "关键依据，引用异常类名、Caused by 与代码行号"}'
)


def _is_iquant(ctx):
    """iQuant 技术报错的 source 以 iquant_ 开头。"""
    return str((ctx or {}).get("source") or "").startswith("iquant")


def _fmt_params(params):
    """把日志异常参数（含 list）渲染为可读文本。"""
    if not params:
        return "（无）"
    if not isinstance(params, dict):
        return str(params)
    labels = {"exception": "异常类", "level": "级别", "thread": "线程",
              "frames": "堆栈帧数", "caused_by": "Caused by 链"}
    parts = []
    for k, v in params.items():
        if v in (None, "", [], 0):
            continue
        if isinstance(v, (list, tuple)):
            v = "；".join(str(x) for x in v)
        parts.append("%s：%s" % (labels.get(k, k), v))
    return "\n".join(parts) if parts else "（无）"


def _fmt_evidence(rule_res):
    if not rule_res:
        return "（系统未匹配到确定性查库规则，需你主要依据报错语义与知识库判断）"
    lines = []
    for ev in rule_res.get("evidence", []):
        r = ev.get("r", {})
        if r.get("status") != "ok":
            lines.append("- %s：查询失败 %s" % (ev.get("title"), r.get("error", "")))
            continue
        if not r["rows"]:
            lines.append("- %s：无记录（0 行）" % ev.get("title"))
            continue
        cols = r["cols"]
        lines.append("- %s：%d 行" % (ev.get("title"), len(r["rows"])))
        for row in r["rows"][:3]:
            lines.append("    " + " | ".join(
                "%s=%s" % (c, row[k]) for k, c in enumerate(cols)))
    if rule_res.get("root"):
        lines.append("规则引擎的初步判断（供参考，请用证据校验）：%s" % rule_res["root"])
    return "\n".join(lines)


# ---------------- user 模板 ----------------

def _build_user_dimple(ctx):
    p = ctx.get("params", {}) or {}
    param_text = "，".join("%s=%s" % (k, v) for k, v in p.items()) or "（无）"
    return (
        "【报错信息】\n"
        "时间：%s\n错误码：%s\n定位：%s\n"
        "报错文本：%s\n规则识别类型：%s\n抽取参数：%s\n\n"
        "【Dimple 官方知识库·领域诊断卡（机制与处置手册，未现场核实）】\n%s\n\n"
        "【系统只读 SQL 查库证据（现场事实，以此为准）】\n%s\n\n"
        "请综合以上两类证据，用现场查库事实验证或排除知识库候选分支，输出根因与处置 JSON。"
        % (
            ctx.get("ldate", ""),
            ctx.get("errcode", ""),
            ctx.get("location", ""),
            ctx.get("text", ""),
            ctx.get("biz_type", "未知"),
            param_text,
            ctx.get("kb_block") or "（无）",
            _fmt_evidence(ctx.get("rule_res")),
        )
    )


def _build_user_iquant(ctx):
    return (
        "【技术报错信息】\n"
        "来源类型：%s\n规则识别类型：%s\n时间：%s\n定位：%s\n报错文本：%s\n\n"
        "【日志确定性证据（异常类/线程/堆栈，无需查库）】\n%s\n\n"
        "请依据以上日志证据定位根因，优先 Caused by 链末端的真正根因，输出根因与处置 JSON。"
        % (
            ctx.get("source", ""),
            ctx.get("biz_type", "未知"),
            ctx.get("ldate", ""),
            ctx.get("location", ""),
            ctx.get("text", ""),
            _fmt_params(ctx.get("error_params")),
        )
    )


def build_messages(ctx):
    """按来源分流，返回 OpenAI 兼容的 system + user 两条消息。"""
    if _is_iquant(ctx):
        return [
            {"role": "system", "content": SYSTEM_IQUANT},
            {"role": "user", "content": _build_user_iquant(ctx)},
        ]
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": _build_user_dimple(ctx)},
    ]


def safe_parse_json(text):
    """从 LLM 输出中稳健提取 JSON（兼容 ```json 包裹）。"""
    if not text:
        return None
    t = text.strip()
    if "```" in t:
        # 取第一个代码块
        parts = t.split("```")
        for seg in parts:
            seg = seg.strip()
            if seg.startswith("json"):
                seg = seg[4:].strip()
            if seg.startswith("{"):
                t = seg
                break
    s, e = t.find("{"), t.rfind("}")
    if s >= 0 and e > s:
        try:
            return json.loads(t[s:e + 1])
        except Exception:
            return None
    return None
