# -*- coding: utf-8 -*-
"""LLM 提示词按来源分流的单测（不连真实模型）。"""
from ai_ops.llm import prompts
from ai_ops.llm.prompts import (
    SYSTEM,
    SYSTEM_IQUANT,
    _fmt_params,
    build_messages,
)

IQUANT_CTX = {
    "source": "iquant_log_npe",
    "biz_type": "应用空指针异常",
    "ldate": "20261124",
    "location": "c.k.x.Svc",
    "text": "技术报错：应用空指针异常，服务 fiims-risk，异常 java.lang.NullPointerException",
    "error_params": {
        "exception": "java.lang.NullPointerException",
        "level": "ERROR",
        "thread": "http-nio-8080-exec-1",
        "frames": 3,
        "caused_by": ["java.lang.IllegalStateException"],
    },
    "rule_res": {},
}

DIMPLE_CTX = {
    "source": "ftr_err",
    "biz_type": "登录密码错误",
    "ldate": "20260907",
    "errcode": 0,
    "location": "",
    "text": "登录的时候提示用户名密码不对",
    "params": {},
    "kb_block": "（无）",
    "rule_res": None,
}


def test_iquant_uses_technical_system():
    msgs = build_messages(IQUANT_CTX)
    assert [m["role"] for m in msgs] == ["system", "user"]
    sys_content, user_content = msgs[0]["content"], msgs[1]["content"]
    assert sys_content == SYSTEM_IQUANT
    assert "iQuant" in sys_content and "Caused by" in sys_content
    assert "DIMPLE" not in sys_content
    # user 展示日志确定性证据，不引导查库
    assert "java.lang.NullPointerException" in user_content
    assert "http-nio-8080-exec-1" in user_content
    assert "java.lang.IllegalStateException" in user_content
    assert "只读 SQL" not in user_content


def test_dimple_uses_business_system():
    msgs = build_messages(DIMPLE_CTX)
    sys_content, user_content = msgs[0]["content"], msgs[1]["content"]
    assert sys_content == SYSTEM
    assert "DIMPLE" in sys_content
    assert "iQuant 固收" not in sys_content
    assert "只读 SQL" in user_content


def test_missing_source_defaults_to_dimple():
    ctx = dict(DIMPLE_CTX)
    ctx.pop("source")
    msgs = build_messages(ctx)
    assert msgs[0]["content"] == SYSTEM


def test_fmt_params_handles_list_and_empty():
    text = _fmt_params(IQUANT_CTX["error_params"])
    assert "异常类：java.lang.NullPointerException" in text
    assert "Caused by 链：java.lang.IllegalStateException" in text
    assert _fmt_params(None) == "（无）"
    assert _fmt_params({}) == "（无）"
