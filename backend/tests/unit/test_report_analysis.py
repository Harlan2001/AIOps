import pytest
from test_bis_call_investigation import BIS_LOG, _risk_log

from ai_ops.iquant import bis_call_analysis, report_analysis


def test_bis_submitted_context_and_effect(monkeypatch):
    from ai_ops.iquant import bis_call_investigation, iquant_log

    monkeypatch.setattr(bis_call_analysis, "load_config", lambda _: {})
    response = _risk_log("16:51:56.166", '87 :Response Args  : {"data":['
                         '{"resultId":"AAA","portfolioName":"portfolio-a","orderId":"A"},'
                         '{"resultId":"BBB","portfolioName":"portfolio-a","orderId":"A"}]}')
    request = _risk_log("16:51:56.010", "86 :Request Args   : [{}]")
    text = "\n".join([BIS_LOG, request, response])
    header = iquant_log.split_event(text)[1]
    case = bis_call_analysis.analyze(header, "提交文本", text)
    diagnostic = {"type": {"id": bis_call_analysis.BIS_MISSING_PARAMETER_RULE}, "call_analysis": case}
    summary = report_analysis.explain(diagnostic)
    assert [m["value"] for m in summary["metrics"]] == [2, 1, 1]
    assert not summary["localized"]
    assert "交易对手" in summary["impact"][-1]["text"]
    monkeypatch.setattr(bis_call_investigation, "load_config", lambda _: {"enabled": True, "environment": "DEV"})
    monkeypatch.setattr(bis_call_investigation, "query_readonly_snapshot",
                        lambda *_: pytest.fail("不能用粘贴回包的候选主键查库"))
    outcome = bis_call_investigation.run(case, database_action="all")
    assert outcome["risk_lookup"] is None and outcome["risk_query_template"]["missing"]
    assert "授权归档" in outcome["steps"][3]["detail"]
    assert not bis_call_analysis.analyze(header, "x", text.replace("[DEV] [risk]", "[OTHER] [risk]"))["candidates"]


@pytest.mark.parametrize(("matched", "empty", "expected"), [
    (0, 0, "未匹配候选"), (2, 0, "均有值"), (2, 1, "并存"), (2, 2, "均为空"), (1, 1, "另有 1 条"),
])
def test_snapshot_does_not_prove_history(matched, empty, expected):
    step = {"id": "risk_snapshot", "snapshot": {"status": "ok", "counts": {
        "matched": matched, "empty": empty, "not_found": 2 - matched}}}
    result = report_analysis.explain({"type": {"id": bis_call_analysis.BIS_MISSING_PARAMETER_RULE}},
                                     {"key": "bis-parameter", "steps": [step]})
    assert expected in step["interpretation"] and expected in result["next_action"]
    assert not result["localized"]


@pytest.mark.parametrize(("status", "expect"), [("-1", "当前失败"), ("2", "仍需核对"), ("1", "仍在执行")])
def test_import_status(status, expect):
    snap = {"status": "ok", "cols": ["step_id", "task_status"], "rows": [["0", status], ["1", None]]}
    assert expect in report_analysis._interpret(snap, "rdi-import")
    snap["rows"].append(["1", None])
    assert "未形成唯一" in report_analysis._interpret(snap, "rdi-import")


def test_denied_is_not_empty():
    assert "拒绝" in report_analysis._interpret({"status": "denied", "rows": []}, "clear-curve")


def test_related_download_retries_do_not_prove_missing_files():
    facts = [{"label": "文件名", "value": "demo.zip"}, {"label": "业务日期", "value": "20261202"},
             {"label": "同日同文件跨服务错误行数", "value": "2"}]
    result = report_analysis.explain({"type": {"id": "iquant_log_bis_rdi_file_missing"}},
                                     {"evidence": {"facts": facts}, "steps": []})
    assert "demo.zip" in result["impact"][1]["text"]
    assert "可能包含重试" in result["impact"][2]["text"]
    assert not result["localized"]


def test_generic_unknown_stays_unconfirmed():
    result = report_analysis.explain({"type": {"id": "iquant_log_unclassified"}})
    assert not result["localized"] and not result["metrics"]
    assert "尚无法确定" in result["impact"][-1]["text"]
