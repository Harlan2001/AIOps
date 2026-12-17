# -*- coding: utf-8 -*-
"""B0 分支状态框架回归：四维度独立计算 + 分支结论 + 证据索引 + 影响范围 + 恢复状态。

验收要求（交接书 §4 B0）：
- 现象、原因、影响、恢复四维度独立计算，不按列表第一项强行择一。
- 分支状态：已支持 / 已排除 / 待核实 / 有冲突 / 不适用。
- null 表示未取得受影响订单数，不能显示成 0。
- 多个支持分支可同时成立。
"""
import pytest

from ai_ops.engine.rule_engine import Engine
from ai_ops.iquant import report_analysis


@pytest.fixture(scope="module")
def engine():
    return Engine()


def test_b0_explain_emits_branches_and_dimensions(engine):
    """技术日志诊断的 analysis 必须包含 branches/evidence_index/dimensions/impact_scope/recovery_state。"""
    event = (
        "[2026-12-02 08:00:19.100 +0800] [DEV] [clear] [9] [worker] [] [] [] [] [ERROR] "
        "DailyDVServiceImpl 178 :债券指标计算调用kslib出错-e\n"
        "com.kingstar.ceres.exception.AppException: 曲线不存在，请先构建曲线")
    result = engine.diagnose({"source": "iquant_log", "text": event})
    analysis = report_analysis.explain(result)
    # B0 新增字段必须存在
    assert "branches" in analysis
    assert "evidence_index" in analysis
    assert "dimensions" in analysis
    assert "impact_scope" in analysis
    assert "recovery_state" in analysis
    # 四维度独立计算
    dims = analysis["dimensions"]
    assert set(dims) == {"phenomenon", "cause", "impact", "recovery"}
    # 现象已确认（finding.status=observed），原因待核实（无 localized），影响待核实，恢复未验证
    assert dims["phenomenon"]["state"] == "confirmed"
    assert dims["cause"]["state"] == "pending"
    assert dims["impact"]["state"] == "pending"
    assert dims["recovery"]["state"] == "unverified"
    # impact_scope 的 confirmed_failed_orders 必须是 None（不能显示成 0）
    assert analysis["impact_scope"]["confirmed_failed_orders"] is None


def test_b0_null_means_unknown_not_zero(engine):
    """null 表示未取得受影响订单数，不能显示成 0。"""
    event = (
        "[mds] [ERROR] IndicatorMessageSender 32 :mds.indicator.send.finalError messageId=M-1")
    result = engine.diagnose({"source": "iquant_log", "text": event})
    analysis = report_analysis.explain(result)
    # 无候选记录时 candidate_orders 可为 None 或 0，但 confirmed_failed_orders 必须为 None
    assert analysis["impact_scope"]["confirmed_failed_orders"] is None


def test_b0_branches_default_to_pending_without_evidence():
    """无证据时分支一律待核实，不能靠关键词命中当根因。"""
    finding = {"status": "observed", "fields": [],
               "cause_branches": [{"id": "A", "name": "测试分支", "entry_evidence": "测试"}]}
    branches, index = report_analysis._branches(finding, {})
    assert branches[0]["state"] == "pending"
    assert branches[0]["state_cn"] == "待核实"


def test_b0_conflict_detected_from_ambiguous_evidence():
    """同一事实出现不同值（ambiguous）时分支应有冲突。"""
    finding = {"status": "observed", "fields": [],
               "cause_branches": [{"id": "A", "name": "测试", "entry_evidence": "测试"}]}
    evidence = {"cause": {"status": "pending"},
                "parameter_evidence": [{"label": "调用方出站 instId", "state": "ambiguous", "value": None, "source": "x"}]}
    branches, index = report_analysis._branches(finding, evidence, "bis_missing_request_parameter")
    assert branches[0]["state"] == "conflict"


def test_bis_localized_requires_branch_evidence():
    finding = {"cause_branches": [{"id": k, "name": k} for k in "ABC"]}
    evidence = {"cause": {"status": "localized"}}
    rule = "bis_missing_request_parameter"
    branches, _ = report_analysis._branches(finding, evidence, rule)
    assert all(b["state"] == "pending" for b in branches)
    evidence["parameter_evidence"] = [
        {"label": "调用方出站 instId", "state": "value", "value": "I1", "source": "out"},
        {"label": "BIS 入站 instId", "state": "missing", "value": None, "source": "in"},
    ]
    branches, index = report_analysis._branches(finding, evidence, rule)
    assert [b["state"] for b in branches] == ["excluded", "supported", "pending"]
    assert len(branches[1]["evidence_ids"]) == 2
    assert set(branches[1]["evidence_ids"]) <= index.keys()


def test_distinct_orders_and_unrelated_receipt():
    diagnostic = {"type": {"id": "iquant_log_test"},
                  "call_analysis": {"candidates": [{"order_id": "A"}, {"order_id": "A"}, {}]}}
    evidence = {"object_key": "A", "business_receipt": {
        "object_key": "B", "source": "order", "verified": True, "checked_at": "2026-12-02",
        "recovered": True, "impacted": True}}
    analysis = report_analysis.explain(diagnostic, {"evidence": evidence})
    assert analysis["impact_scope"] == {"candidate_orders": 1, "confirmed_failed_orders": None}
    assert analysis["dimensions"]["impact"]["state"] == "candidate"
    assert analysis["recovery_state"] == "unverified"


def test_b0_dimensions_independent_not_force_first():
    """四维度独立计算，不按列表第一项强行择一。"""
    finding = {"status": "observed", "fields": [],
               "cause_branches": [{"id": "A", "name": "分支A"}, {"id": "B", "name": "分支B"}]}
    evidence = {"cause": {"status": "pending"}}
    branches, index = report_analysis._branches(finding, evidence)
    dims = report_analysis._dimensions(
        {"type": {"id": "iquant_log_test"}, "root": "测试"}, finding, evidence, branches)
    # 现象已确认但原因待核实——四维度独立
    assert dims["phenomenon"]["state"] == "confirmed"
    assert dims["cause"]["state"] == "pending"
    assert dims["impact"]["state"] == "pending"
    assert dims["recovery"]["state"] == "unverified"


def test_b0_evidence_index_has_required_fields():
    """证据索引每条需有 ID、来源、字段、状态、值、范围。"""
    finding = {"fields": [{"label": "债券代码", "value": "111905159"}]}
    index = report_analysis._evidence_index(finding, {})
    assert len(index) >= 1
    zero = report_analysis._evidence_index({"fields": [{"label": "行数", "value": 0}]}, {})
    assert zero["E1"]["state"] == "value" and zero["E1"]["value"] == "0"
    for eid, ev in index.items():
        assert eid.startswith("E")
        assert "source" in ev and "field" in ev and "state" in ev
        assert "value" in ev and "scope" in ev


def test_b0_truncated_snapshot_does_not_treat_limit_as_total():
    """B0：截断时显示已核对范围，不把上限当成总量，不外推整批。"""
    snap = {"status": "ok", "counts": {"matched": 20, "empty": 0, "not_found": 0}, "truncated": True}
    result = report_analysis._interpret(snap, "bis-parameter")
    assert "截断" in result
    assert "不能当作总量" in result


def test_b0_truncated_multirow_shows_range():
    """B0：多行截断时也显示已核对范围。"""
    snap = {"status": "ok", "matched": 20, "truncated": True}
    result = report_analysis._interpret(snap, "log-evidence")
    assert "截断" in result
    assert "不能当作总量" in result
