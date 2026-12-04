import pytest

from ai_ops.engine.rule_engine import Engine
from ai_ops.iquant.log_collector import build_record
from ai_ops.iquant.log_parser import parse_log_text


@pytest.fixture(scope="module")
def engine():
    return Engine()


def test_iquant_log_rules_do_not_match_business_inputs(engine):
    event = ("DailyDVServiceImpl 178 :债券指标计算调用kslib出错-e\n"
             "com.kingstar.ceres.exception.AppException: 曲线不存在，请先构建曲线")
    result = engine.diagnose({"source": "manual", "text": event})
    assert not result.get("runbook", "").startswith("rb_iquant_log_")


@pytest.mark.parametrize(("exception", "runbook"), [
    ("NullPointerException", "rb_iquant_log_null_pointer"),
    ("OutOfMemoryError", "rb_iquant_log_oom"),
])
def test_collected_event_uses_raw_stack_and_keeps_generic_fallback(engine, exception, runbook):
    event = (
        "[2026-12-02 16:51:56.148 +0800] [DEV] [front] [5] [worker] [] [] [] [] [ERROR] Service 19 :\n"
        f"java.lang.{exception}\n"
        "\tat com.kingstar.ceres.front.PriceService.getPrice(PriceService.java:24)"
    )
    record = build_record(parse_log_text(event)[0], "front")
    result = engine.diagnose(record)
    assert result["runbook"] == runbook
    fields = {item["label"]: item["value"] for item in result["finding"]["fields"]}
    assert fields["应用栈位置"].endswith("PriceService.java:24)")


def test_null_pointer_with_only_stack_does_not_claim_field(engine):
    event = (
        "[front] [ERROR] pricing failed\n"
        "java.lang.NullPointerException\n"
        "\tat com.kingstar.ceres.front.PriceService.getPrice(PriceService.java:24)"
    )
    result = engine.diagnose({"source": "iquant_log", "text": event})
    assert result["finding"]["status"] == "partial"
    fields = {item["label"]: item["value"] for item in result["finding"]["fields"]}
    assert "空引用表达式" not in " ".join(fields)
    assert fields["应用栈位置"].endswith("PriceService.java:24)")
    assert not result["primary_evidence_ok"]
