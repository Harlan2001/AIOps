# -*- coding: utf-8 -*-
"""iQuant 技术报错日志解析器单元测试（离线，纯字符串样本）。"""
from ai_ops.engine import parser as P
from ai_ops.iquant import log_parser as LP

SAMPLE = """[2026-11-24 10:23:11.456 +0800] [DEV] [risk] [74910] [http-nio-9610-exec-5] [admin] [trace123] [span456] [/risk/query] [ERROR] c.k.x.RiskService 123 :处理风控事件失败
java.lang.NullPointerException: Cannot invoke "com.foo.Bar.getId()" because "bar" is null
    at c.k.x.RiskService.handle(RiskService.java:123)
    at c.k.x.Controller.query(Controller.java:45)
Caused by: java.lang.IllegalStateException: state missing
    at c.k.x.Inner.run(Inner.java:9)

[2026-11-24 10:24:00.000 +0800] [DEV] [risk] [74910] [sched-1] [] [] [] [] [INFO] c.k.x.Job 10 :定时任务完成

[2026-11-24 10:25:02.100 +0800] [DEV] [risk] [74910] [pool-2] [admin] [t1] [s1] [/x] [ERROR] c.k.x.Client 88 :调用下游超时
java.net.SocketTimeoutException: Read timed out
    at c.k.x.Client.call(Client.java:88)

[2026-11-24 10:26:00.000 +0800] [DEV] [risk] [74910] [t] [] [] [] [] [ERROR] c.k.x.Weird 5 :未知问题
com.corp.MysteryFailure: boom
    at c.k.x.Weird.go(Weird.java:5)
"""


def _events():
    return LP.split_events(SAMPLE)


def test_split_events_count():
    assert len(_events()) == 4


def test_default_only_keeps_error_level():
    parsed = LP.parse_log_text(SAMPLE)
    assert len(parsed) == 3  # INFO 被过滤
    assert all(e["level"] == "ERROR" for e in parsed)


def test_npe_event_fields_and_classification():
    first = LP.parse_log_text(SAMPLE)[0]
    assert first["level"] == "ERROR"
    assert first["thread"] == "http-nio-9610-exec-5"
    assert first["message"] == "处理风控事件失败"
    assert first["exception"] == "java.lang.NullPointerException"
    assert "java.lang.IllegalStateException" in first["caused_by"]
    assert first["frames"] >= 2
    type_id, cn = LP.classify(first)
    assert type_id == "iquant_log_npe"
    assert cn == "应用空指针异常"


def test_timeout_classification():
    timeout = LP.parse_log_text(SAMPLE)[1]
    type_id, cn = LP.classify(timeout)
    assert type_id == "iquant_log_timeout"
    assert cn == "服务调用超时"


def test_unclassified_keeps_low_confidence_path():
    weird = LP.parse_log_text(SAMPLE)[2]
    type_id, cn = LP.classify(weird)
    assert type_id is None
    assert cn == LP.UNCLASSIFIED_CN


def test_render_is_chinese_and_not_tech_error():
    first = LP.parse_log_text(SAMPLE)[0]
    text = LP.render_text(first)
    assert "应用空指针异常" in text
    assert P.is_chinese(text) is True
    # 不能以 ERROR: 开头，否则会被规则引擎误判为 ora 技术错误而跳过诊断。
    assert P.is_tech_error(text) is False
    weird_text = LP.render_text(LP.parse_log_text(SAMPLE)[2])
    assert LP.UNCLASSIFIED_CN in weird_text


def test_fingerprint_stable_and_distinct():
    events = LP.parse_log_text(SAMPLE)
    npe, timeout, weird = events[0], events[1], events[2]
    fp1 = LP.make_fingerprint(npe)
    assert LP.make_fingerprint(npe) == fp1          # 同类稳定
    assert LP.make_fingerprint(timeout) != fp1      # 不同类型不同
    assert LP.make_fingerprint(weird) != fp1
