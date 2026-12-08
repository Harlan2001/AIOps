# -*- coding: utf-8 -*-
"""诊断结果文本渲染（纯模板，零模型/零 IO）：混合管线报告 + 纯规则报告。"""
from ai_ops import evidence

W = 96


def _fmt_evidence(rule_res):
    out = []
    if not rule_res:
        return out
    for ev in rule_res.get("evidence", []):
        r = ev.get("r", {})
        if r.get("status") != "ok":
            out.append("  - %s：跳过（%s）" % (ev.get("title"), r.get("missing", "查询失败")))
            continue
        if not r["rows"]:
            out.append("  - %s：无记录（0 行）" % ev.get("title"))
            continue
        out.append("  - %s：%d 行" % (ev.get("title"), len(r["rows"])))
        for row in r["rows"][:2]:
            out.append("      " + " | ".join("%s=%s" % (c, v) for c, v in zip(r["cols"], row)))
    return out


def render_hybrid(res):
    """诊断管线 diagnose() 结果 -> CLI 文本报告。"""
    L = ["=" * W, "【智能诊断报告 · 规则分流 + 查库取证 + LLM 大脑】", "=" * W]
    L.append("报错时间 : %s" % res["ldate"])
    L.append("错误码   : %s" % res["errcode"])
    if res["loc"]:
        L.append("报错位置 : %s" % res["loc"])
    L.append("报错文本 : %s" % res["text"][:200])

    rule_res = res.get("rule_res")
    if rule_res and rule_res.get("class") in ("noise", "ora"):
        L.append("-" * W)
        L.append("【规则分流】判定=%s" % rule_res.get("class"))
        L.append("    %s" % rule_res.get("verdict"))

    ev = _fmt_evidence(rule_res)
    if ev:
        L.append("【只读 SQL 查库证据（规则引擎）】")
        L += ev

    sql_errs = (rule_res or {}).get("sql_errors") or []
    miss_errs = (rule_res or {}).get("missing_params") or []
    if sql_errs or miss_errs:
        L.append("【降级提示】%d 条取证 SQL 未成功执行，本条结论可能基于不完整证据，请谨慎采信："
                 % (len(sql_errs) + len(miss_errs)))
        for e in miss_errs:
            L.append("  - step %s：缺少参数 %s，未执行" %
                     (e.get("step"), "/".join(e.get("missing", []))))
        for e in sql_errs:
            L.append("  - step %s：%s" % (e.get("step"), e.get("error", "")))

    kb_card = res.get("kb_card")
    if kb_card:
        L.append("【领域知识卡（Dimple 知识库 · 机制/根因/处置）】")
        L += evidence.to_report_lines(kb_card)

    a = res["answer"] or {}
    L.append("-" * W)
    L.append("【最终诊断】来源：%s" % res["source"])
    L.append("  问题是什么：%s" % a.get("root", ""))
    if a.get("evidence_note"):
        L.append("  依据：%s" % a["evidence_note"])
    for s in a.get("secondary", []):
        L.append("  附带发现（%s）：%s" % (s.get("title"), s.get("root")))
    L.append("  怎么解决：")
    for i, act in enumerate(a.get("actions", []), 1):
        L.append("    %d. %s" % (i, act))
    if a.get("confidence") is not None:
        L.append("  诊断置信度：%.3f" % float(a.get("confidence", 0)))
    L.append("=" * W)
    return "\n".join(L)


def render_rule(res):
    """规则引擎 Engine.diagnose() 结果 -> 纯规则文本报告。"""
    L = []
    L.append("=" * 92)
    L.append("【业务报错智能诊断报告】")
    L.append("=" * 92)

    loc = res.get("loc") or {}
    if res.get("ldate"):
        L.append("报错时间 : %s" % res["ldate"])
    if res.get("errcode"):
        L.append("错误码   : %s" % res["errcode"])
    if loc.get("deep_pkg"):
        L.append("报错位置 : %s . %s : %s" % (
            loc.get("deep_pkg"), loc.get("deep_proc"), loc.get("deep_line")))
    L.append("报错文本 : %s" % res["text"])

    cls = res.get("class")
    if cls in ("noise", "ora") or not res.get("type"):
        L.append("-" * 92)
        L.append("判定     : %s" % res.get("verdict"))
        L.append("=" * 92)
        return "\n".join(L)

    t = res["type"]
    L.append("-" * 92)
    L.append("问题类型 : %s（%s）" % (t.get("title"), t.get("id")))
    p = res.get("params") or {}
    shown = {k: v for k, v in p.items() if v not in (None, "") and k != "trade_date"}
    if shown:
        L.append("报错参数 : " + "，".join("%s=%s" % (k, v) for k, v in shown.items()))
    L.append("诊断日期 : %s" % p.get("trade_date"))

    L.append("-" * 92)
    L.append("【排查证据】")
    for ev in res.get("evidence", []):
        r = ev["r"]
        if r.get("message"):
            L.append("  - %s：%s" % (ev["title"], r["message"]))
            if r["status"] != "ok":
                continue
        if r["status"] == "missing_params":
            L.append("  - %s：缺少参数 %s，跳过" % (ev["title"], ",".join(r["missing"])))
            continue
        if r["status"] == "error":
            L.append("  - %s：取证失败（%s）" % (ev["title"], r.get("error", "")))
            continue
        n = len(r["rows"])
        L.append("  - %s：%d 行" % (ev["title"], n))
        if r["rows"]:
            L.append("      列: %s" % " | ".join(r["cols"]))
            rows = r["rows"] if ev.get("kind") == "log" else r["rows"][:3]
            for row in rows:
                L.append("      %s" % " | ".join(str(x) for x in row))

    for e in res.get("sql_errors", []):
        L.append("  ⚠ 取证降级：step %s → %s" % (e.get("step"), e.get("error", "")))

    L.append("-" * 92)
    L.append("【问题是什么】")
    L.append("  " + res.get("root", ""))
    for s in res.get("secondary", []):
        L.append("  附带发现（%s）：%s" % (s.get("title"), s.get("root")))
    finding = res.get("finding") or {}
    if finding.get("fields"):
        L.append("【具体定位】")
        for item in finding["fields"]:
            L.append("  %s：%s" % (item["label"], item["value"]))
    if finding.get("pending"):
        L.append("【待查证】")
        L.extend("  - " + item for item in finding["pending"])
    L.append("【怎么解决】")
    for i, a in enumerate(res.get("action", []), 1):
        L.append("  %d. %s" % (i, a))
    for s in res.get("secondary", []):
        L.append("  —— 针对【%s】" % s.get("title"))
        for a in s.get("action", []):
            L.append("     · %s" % a)
    if finding.get("recovery"):
        L.append("【恢复验证】")
        L.extend("  - " + item for item in finding["recovery"])
    L.append("=" * 92)
    return "\n".join(L)
