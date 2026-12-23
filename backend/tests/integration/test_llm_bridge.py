# -*- coding: utf-8 -*-
"""集成测试：本地起 OpenAI 兼容 mock 服务，注入 LLMClient 走完整混合管线，
验证"配好私有化 endpoint 即可调用"——JSON 解析、结论采用、报告渲染全链路。

离线安全：选用未建规则的业务报错，规则引擎在类型匹配阶段即返回，不连数据库。
（需要查库取证的端到端链路在内网环境用集成测试验证。）
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from ai_ops import pipeline, reporting
from ai_ops.llm.client import LLMClient

ANSWER = {"root": "（模拟LLM）登录用户名或密码错误，多为账号锁定/密码过期",
          "actions": ["引导用户重置密码", "检查账户锁定状态"],
          "confidence": 0.83}


class MockHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        self.rfile.read(n)
        body = json.dumps(
            {"choices": [{"message": {"role": "assistant",
                                      "content": json.dumps(ANSWER, ensure_ascii=False)}}]},
            ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def mock_llm():
    # 由系统分配端口，避免并行回放争抢固定端口或误用本机已有服务。
    with HTTPServer(("127.0.0.1", 0), MockHandler) as srv:
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            yield LLMClient({"enabled": True, "model": "mock", "api_key": "test",
                             "base_url": f"http://127.0.0.1:{srv.server_port}/v1"})
        finally:
            srv.shutdown()
            thread.join()


def test_llm_bridge(mock_llm):
    rec = {"text": "登录的时候提示用户名密码不对", "ldate": "2026-09-07 11:30:49",
           "errcode": 0, "lsection": "", "func_no": None}
    res = pipeline.diagnose(rec, force_llm=True, llm=mock_llm)
    assert res["source"].startswith("LLM"), res["source"]
    assert res["answer"]["root"] == ANSWER["root"]
    # 观测基线：force_llm 路径应记录为 llm 调用，兜底原因 force_llm
    assert res["telemetry"]["path"] == "llm"
    assert res["telemetry"]["llm_called"] is True
    assert res["telemetry"]["fallback_reason"] == "force_llm"
    report = reporting.render_hybrid(res)
    assert "【最终诊断】来源：LLM" in report
    assert ANSWER["root"] in report
