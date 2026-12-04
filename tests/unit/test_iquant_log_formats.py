# -*- coding: utf-8 -*-
"""多格式日志适配器单测（离线样本）+ 统一 parsed schema 契约测试。"""
import pytest

from ai_ops.iquant.formats import (
    PARSED_FIELDS,
    available_formats,
    get_adapter,
)
from ai_ops.iquant.formats.common import UNCLASSIFIED_CN, classify, empty_parsed, is_ignored
from ai_ops.iquant.formats.qtp import QtpAdapter
from ai_ops.iquant.formats.quotation import QuotationAdapter
from ai_ops.iquant.formats.spring_boot import SpringBootAdapter

# ---------------- 各格式样本（按对应 logback pattern 构造） ----------------

QTP_SAMPLE = """[ERROR] 2026-11-24 10:23:11.456 +0800 c.k.x.BacktestService:[123] - 计算失败
java.lang.NullPointerException: null
    at c.k.x.BacktestService.run(BacktestService.java:123)
Caused by: java.lang.IllegalStateException: missing
    at c.k.x.Inner.go(Inner.java:9)

[ERROR] 2026-11-24 10:30:00.000 +0800 c.k.x.Weird:[5] - 未知问题
com.corp.MysteryFailure: boom
    at c.k.x.Weird.go(Weird.java:5)
"""

QUOTATION_SAMPLE = """[ERROR] 2026-11-24 10:23:11.456 [http-nio-8080-exec-1] c.k.x.QuotationService - 推送失败
java.net.SocketTimeoutException: Read timed out
    at c.k.x.QuotationService.push(QuotationService.java:88)

[ERROR] 2026-11-24 10:31:00.000 [proc-2] c.k.x.Other - 参数问题
java.lang.IllegalArgumentException: bad arg
    at c.k.x.Other.f(Other.java:7)
"""

SPRING_BOOT_SAMPLE = """2026-11-24 10:23:11.456 [http-nio-8080-exec-1] ERROR c.k.x.PricingService - 定价异常
java.lang.ArithmeticException: / by zero
    at c.k.x.PricingService.price(PricingService.java:55)

2026-11-24 10:32:00.000 [worker-1] WARN  c.k.x.PricingService - 一个警告
"""


# ---------------- QTP ----------------

def test_qtp_split_and_fields():
    adapter = QtpAdapter()
    events = adapter.split_events(QTP_SAMPLE)
    assert len(events) == 2
    parsed = adapter.parse_log_text(QTP_SAMPLE, service_name="quant-support")
    assert len(parsed) == 2
    first = parsed[0]
    assert first["level"] == "ERROR"
    assert first["thread"] == ""           # QTP 无线程
    assert first["logger"] == "c.k.x.BacktestService"
    assert first["line_no"] == "123"
    assert first["message"] == "计算失败"
    assert first["exception"] == "java.lang.NullPointerException"
    assert "java.lang.IllegalStateException" in first["caused_by"]
    assert first["frames"] >= 1
    # 复用同一套归类：QTP 里的 NPE 仍命中现有 runbook 类型。
    type_id, cn = classify(first)
    assert type_id == "iquant_log_npe"


def test_qtp_unclassified():
    second = QtpAdapter().parse_log_text(QTP_SAMPLE)[1]
    type_id, cn = classify(second)
    assert type_id is None and cn == UNCLASSIFIED_CN


# ---------------- 行情 ----------------

def test_quotation_split_and_classify():
    adapter = QuotationAdapter()
    parsed = adapter.parse_log_text(QUOTATION_SAMPLE, service_name="quotation-cmds")
    assert len(parsed) == 2
    first, second = parsed
    assert first["level"] == "ERROR"
    assert first["thread"] == "http-nio-8080-exec-1"
    assert first["logger"] == "c.k.x.QuotationService"
    assert first["exception"] == "java.net.SocketTimeoutException"
    assert classify(first)[0] == "iquant_log_timeout"
    assert classify(second)[0] == "iquant_log_illegal_arg"


# ---------------- Spring Boot ----------------

def test_spring_boot_level_filter_and_fields():
    adapter = SpringBootAdapter()
    assert len(adapter.split_events(SPRING_BOOT_SAMPLE)) == 2
    parsed = adapter.parse_log_text(SPRING_BOOT_SAMPLE, service_name="fiims-pricer")
    assert len(parsed) == 1                 # WARN 被默认 ERROR 过滤
    only = parsed[0]
    assert only["level"] == "ERROR"
    assert only["thread"] == "http-nio-8080-exec-1"
    assert only["logger"] == "c.k.x.PricingService"
    assert only["message"] == "定价异常"
    assert only["exception"] == "java.lang.ArithmeticException"
    assert classify(only) == (None, UNCLASSIFIED_CN)  # 算术异常未在 9 类内


# ---------------- 注册表 ----------------

def test_registry_lookup_and_default():
    assert set(available_formats()) == {"var_log", "qtp", "quotation", "spring_boot"}
    assert get_adapter().format_id == "var_log"
    assert get_adapter("qtp").format_id == "qtp"
    with pytest.raises(KeyError):
        get_adapter("not_exist")


# ---------------- 统一 parsed schema 契约 ----------------

@pytest.mark.parametrize("adapter,sample", [
    (QtpAdapter(), QTP_SAMPLE),
    (QuotationAdapter(), QUOTATION_SAMPLE),
    (SpringBootAdapter(), SPRING_BOOT_SAMPLE),
])
def test_parsed_contract_fields(adapter, sample):
    for parsed in adapter.parse_log_text(sample):
        assert set(parsed.keys()) == set(PARSED_FIELDS)
        assert isinstance(parsed["caused_by"], list)
        assert isinstance(parsed["frames"], int)
        assert isinstance(parsed["timestamp"], str)


# ---------------- 噪声过滤 is_ignored ----------------

def test_is_ignored_substring_case_insensitive():
    parsed = empty_parsed(message="ERROR: No current user in the context! trace")
    assert is_ignored(parsed, ["no current user in the context!"]) is True


def test_is_ignored_no_match_returns_false():
    parsed = empty_parsed(message="java.lang.NullPointerException: null")
    assert is_ignored(parsed, ["no current user in the context!"]) is False


def test_is_ignored_empty_patterns():
    parsed = empty_parsed(message="anything")
    assert is_ignored(parsed, None) is False
    assert is_ignored(parsed, []) is False
    # 空白模式被跳过，不误伤
    assert is_ignored(parsed, ["  "]) is False


def test_is_ignored_blank_message():
    parsed = empty_parsed(message="")
    assert is_ignored(parsed, ["x"]) is False


# ---------------- protobuf 反序列化归类 ----------------

def test_classify_protobuf_by_message():
    # 外层是泛化 RuntimeException，按异常类名识别不到，需靠消息内容。
    parsed = empty_parsed(
        exception="java.lang.RuntimeException",
        message=("com.kingstar.ceres.ksxbus.ProtoBufUtil ? :protobuf反序列化失败. "
                 "subType=0, flowId=123, clazz=XswapMarketData"))
    type_id, cn = classify(parsed)
    assert type_id == "iquant_log_protobuf"
    assert cn == "协议反序列化失败"


def test_render_text_contains_protobuf_keywords():
    from ai_ops.iquant.formats.common import render_text
    parsed = empty_parsed(
        exception="java.lang.RuntimeException",
        message="...protobuf反序列化失败...")
    text = render_text(parsed, "api-54")
    # 规则引擎关键词（开头中文 + 消息体）都能在渲染文本中命中。
    assert "协议反序列化失败" in text
    assert "protobuf反序列化失败" in text
