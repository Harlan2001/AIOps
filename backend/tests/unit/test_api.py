# -*- coding: utf-8 -*-
"""API 契约测试（D1 方案 C）：固化统一 DiagnosisResult 契约与升级/熔断行为。

覆盖：/healthz、/v1/diagnose（默认零 token / 可选升级 / 409 / 降级）、
/v1/batch-diagnose、/v1/records、/v1/rules。
设计原则：不依赖外部库可达；升级用 mock LLM 注入，escalation_allowed 显式打桩，
保证本地与 CI 行为一致，不触发真实外网。
"""
import pytest
from fastapi.testclient import TestClient

from ai_ops.api import app
from ai_ops.iquant import iquant_log_archive
from ai_ops.store.diag_repo import build_entry


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def svc(client):
    return app.state.service


class FakeLLM:
    """可控 LLM：ok=True 返回兜底结论；ok=False 模拟未配置/不可用（返回 None）。"""

    def __init__(self, ok=True):
        self._ok = ok
        self.calls = 0

    def diagnose(self, ctx):
        self.calls += 1
        if not self._ok:
            return None
        return {"root": "LLM 兜底根因（mock）",
                "actions": ["LLM 兜底处置动作（mock）"],
                "confidence": 0.7, "secondary": []}

    def available(self):
        return self._ok


# 不匹配任何中文关键词、也非噪音的无意义文本，确保规则未识别
UNMATCHED_TEXT = "glorkx zworp vogon 7771"


def test_healthz(client, monkeypatch):
    # 打桩 GaussDB 探测，避免依赖真实网络（CI 无法路由内网地址）
    monkeypatch.setattr(
        app.state.service, "check_gauss",
        lambda *a, **k: {"ok": True, "msg": "mock 可达", "checked": "00:00:00"})
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["gauss"]["ok"] is True
    assert body["rules_count"] >= 15
    assert body["noise_keywords"] > 0
    assert "msg" in body["gauss"]
    assert "time" in body


def test_healthz_degraded_when_gauss_down(client, monkeypatch):
    # GaussDB 不可达：HTTP 仍 200，顶层 status=degraded（N4）
    monkeypatch.setattr(
        app.state.service, "check_gauss",
        lambda *a, **k: {"ok": False, "msg": "mock 不可达", "checked": "00:00:00"})
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "degraded"
    assert body["gauss"]["ok"] is False


def test_diagnose_default_rule_only_zero_token(client, svc):
    """默认 escalate=false：纯规则零 token，kb_card=null，返回统一契约形状。"""
    r = client.post("/v1/diagnose", json={
        "text": "[合约=>Au(T+D)]结算价不存在", "ldate": "20250305"})
    assert r.status_code == 200
    body = r.json()
    # 契约不变量
    assert body["escalated"] is False
    assert body["kb_card"] is None
    assert isinstance(body["loc"], str)
    assert isinstance(body["answer"]["actions"], list)
    assert body["rule_res"]["type"]["id"] == "settle_price_not_found"
    assert body["rule_res"]["verdict"] == "诊断完成"
    assert "零 token" in body["source"]


def test_diagnose_empty_text_422(client):
    r = client.post("/v1/diagnose", json={"text": ""})
    assert r.status_code == 422


RDI_LOG = (
    "[2026-12-02 08:00:00.840 +0800] [DEV] [bis] [ERROR] RDIParseHandler 111 :\n"
    "java.io.FileNotFoundException: /rdi/标准利率互换_20261202.xml.zip (No such file or directory)\n"
    "at com.kingstar.ceres.bis.handler.RDIParseHandler.parserHandler(RDIParseHandler.java:94)"
)


def test_diagnose_iquant_text_exposes_log_evidence(client, svc, monkeypatch):
    persisted = []

    def capture_persist(rec, out, ctx):
        persisted.append(build_entry(rec, out, "manual"))

    monkeypatch.setattr(svc, "_persist", capture_persist)
    response = client.post("/v1/diagnose", json={
        "text_source": "iquant_log", "text": RDI_LOG, "include_report": True})
    assert response.status_code == 200
    result = response.json()
    assert result["rule_res"]["runbook"] == "rb_iquant_log_bis_rdi_file_missing"
    assert result["answer"]["confidence"] == 1.0
    assert "/rdi/标准利率互换_20261202.xml.zip" in result["answer"]["root"]
    assert "排查证据" in result["report"]
    assert ["报错时间", "2026-12-02 08:00:00.840 +0800"] in result["rule_res"]["evidence"][0]["r"]["rows"]
    assert persisted[0]["source"] == "iquant_log"
    assert persisted[0]["input_mode"] == "text"


def test_diagnose_iquant_multiple_errors_422(client):
    response = client.post("/v1/diagnose", json={
        "text_source": "iquant_log", "text": f"{RDI_LOG}\n{RDI_LOG}"})
    assert response.status_code == 422
    assert "一条 iQuant ERROR" in response.json()["detail"]


@pytest.mark.parametrize("text_source", ["iquant_log", None])
def test_diagnose_bis_missing_request_parameter(client, svc, monkeypatch, text_source):
    monkeypatch.setattr(svc, "_persist", lambda *_: None)
    resolver = ("org.springframework.web.method.annotation.RequestParamMethodArgumentResolver."
                "handleMissingValueInternal(RequestParamMethodArgumentResolver.java:218)")
    exception = "org.springframework.web.bind.MissingServletRequestParameterException"
    event = (
        "[2026-12-02 16:51:56.148 +0800] [DEV] [bis] [101] [http-exec-8] [] [trace1] [] "
        "[/v1/inst/bank_party_info/query] [ERROR] com.kingstar.ceres.bis.config.GlobalExceptionHandler 19 :\n"
        f"{exception}: Required request parameter 'instId' for method parameter type String "
        f"is not present\n\tat {resolver}"
    )
    response = client.post("/v1/diagnose", json={
        "text_source": text_source, "text": event, "include_report": True})
    assert response.status_code == 200
    result = response.json()
    assert result["rule_res"]["runbook"] == "rb_iquant_log_bis_missing_request_parameter"
    assert not result["escalated"]
    assert "instId" in result["answer"]["root"]
    rows = dict(result["rule_res"]["evidence"][0]["r"]["rows"])
    assert rows["缺失参数"] == "instId"
    assert rows["异常类型"] == exception
    assert rows["失败位置"] == resolver
    assert rows["请求路径"] == "/v1/inst/bank_party_info/query"
    assert "待核对调用方" in result["report"]
    assert resolver in result["report"]
    finding = result["rule_res"]["finding"]
    assert finding["status"] == "observed"
    assert {"label": "缺失参数", "value": "instId"} in finding["fields"]
    assert finding["pending"]
    assert "instId" in finding["recovery"][0]
    assert result["rule_res"]["call_analysis"]["trace"] == "trace1"


@pytest.mark.parametrize("scenario", ["matching_archive", "different_trace", "no_archive", "message_only"])
def test_bis_missing_parameter_from_partial_log(client, svc, monkeypatch, tmp_path, scenario):
    monkeypatch.setattr(svc, "_persist", lambda *_: None)
    header = (
        "[2026-12-02 16:51:56.148 +0800] [DEV] [bis] [101] [http-exec-8] [] [trace1] [] "
        "[/v1/inst/bank_party_info/query] [ERROR] com.kingstar.ceres.bis.config.GlobalExceptionHandler 19 :"
    )
    name = "org.springframework.web.bind.MissingServletRequestParameterException"
    detail = f"{name}: Required request parameter 'instId' for method parameter type String is not present"
    archived_header = header.replace("[trace1]", "[trace2]") if scenario == "different_trace" else header
    archived = tmp_path / "bis.log"
    archived.write_text(f"{archived_header}\n{detail}\n", encoding="utf-8")
    archive_cfg = {} if scenario in {"no_archive", "message_only"} else {"archive_file": str(archived)}
    monkeypatch.setattr(iquant_log_archive, "load_config", lambda _: archive_cfg)
    suffix = "”" if scenario == "matching_archive" else ""
    text = f"{header}\n{detail if scenario == 'message_only' else name + suffix}"

    response = client.post("/v1/diagnose", json={
        "text_source": "iquant_log", "text": text, "include_report": True})
    assert response.status_code == 200
    data = response.json()
    assert data["text"] == text
    finding = data["rule_res"]["finding"]
    fields = {field["label"]: field["value"] for field in finding["fields"]}
    if scenario in {"matching_archive", "message_only"}:
        assert finding["status"] == "observed"
        assert fields["缺失参数"] == "instId"
        assert "instId" in data["answer"]["root"]
        if scenario == "matching_archive":
            assert fields["归档来源"] == "bis.log:2"
            assert detail in data["report"]
        else:
            assert "归档来源" not in fields
    else:
        assert finding["status"] == "partial"
        assert "缺失参数" not in fields
        assert "待确认" in data["answer"]["root"] or "无法确认" in data["answer"]["root"]
        assert data["rule_res"]["evidence"][0]["r"]["status"] == (
            "not_run" if scenario == "different_trace" else "not_configured")


def test_iquant_llm_unavailable_preserves_partial_finding(client, svc, monkeypatch):
    monkeypatch.setattr(svc, "_persist", lambda *_: None)
    monkeypatch.setattr(svc, "llm", FakeLLM(ok=False))
    monkeypatch.setattr(svc, "escalation_allowed", lambda: True)
    event = ("[front] [ERROR] pricing failed\njava.lang.NullPointerException\n"
             "\tat com.kingstar.ceres.front.PriceService.getPrice(PriceService.java:24)")
    response = client.post("/v1/diagnose", json={
        "text_source": "iquant_log", "text": event, "escalate": True})
    assert response.status_code == 200
    result = response.json()
    assert not result["escalated"]
    assert "保留日志规则结果" in result["source"]
    assert "空引用" in result["answer"]["root"]
    assert result["rule_res"]["finding"]["status"] == "partial"


def test_diagnose_unknown_source_404(client):
    r = client.post("/v1/diagnose", json={"record": {"source": "nope", "key": {}}})
    assert r.status_code == 404
    assert "未知错误来源" in r.json()["detail"]


def test_diagnose_escalate_llm_fallback_success(client, svc, monkeypatch):
    """escalate=true 且规则未覆盖：走到 mock LLM 兜底，200 且 escalated=true。"""
    fake = FakeLLM(ok=True)
    monkeypatch.setattr(svc, "llm", fake)
    monkeypatch.setattr(svc, "escalation_allowed", lambda: True)

    r = client.post("/v1/diagnose", json={"text": UNMATCHED_TEXT, "escalate": True})
    assert r.status_code == 200
    body = r.json()
    assert body["escalated"] is True
    assert fake.calls == 1
    assert "LLM" in body["source"]
    assert body["answer"]["root"] == "LLM 兜底根因（mock）"
    assert body["answer"]["actions"] == ["LLM 兜底处置动作（mock）"]


def test_diagnose_escalate_llm_unavailable_graceful_200(client, svc, monkeypatch):
    """escalate=true 但 LLM 未配置/不可用：200 优雅降级，source 标注兜底来源。"""
    fake = FakeLLM(ok=False)
    monkeypatch.setattr(svc, "llm", fake)
    monkeypatch.setattr(svc, "escalation_allowed", lambda: True)

    r = client.post("/v1/diagnose", json={"text": UNMATCHED_TEXT, "escalate": True})
    assert r.status_code == 200
    body = r.json()
    # LLM 不可用走规则兜底，未产生 LLM 结论，escalated 按实际路径为 False
    assert body["escalated"] is False
    assert "兜底" in body["source"]
    assert body["answer"] is not None
    assert body["answer"]["root"]


def test_ephemeral_escalation_never_persists(svc, monkeypatch):
    expected = {"text": "x", "answer": {"root": "LLM"}, "escalated": True}
    monkeypatch.setattr(svc, "_escalated_core", lambda rec: expected)

    def forbidden_persist(*args):
        raise AssertionError("临时升级预览不得落库")

    monkeypatch.setattr(svc, "_persist", forbidden_persist)
    assert svc.diagnose_escalated_ephemeral({"text": "x"}) is expected


def test_diagnose_escalate_disabled_409(client, svc, monkeypatch):
    """部署未允许升级：escalate=true 直接 409，可审计、不静默。"""
    monkeypatch.setattr(svc, "escalation_allowed", lambda: False)

    r = client.post("/v1/diagnose", json={"text": UNMATCHED_TEXT, "escalate": True})
    assert r.status_code == 409
    assert "未启用 LLM 升级" in r.json()["detail"]


def test_batch_diagnose_contract_shape(client):
    """批量默认纯规则：逐条为统一契约，噪音/业务均可识别。"""
    r = client.post("/v1/batch-diagnose", json={"items": [
        {"text": "处理成功"},
        {"text": "平仓错误,[会员=>016811][客户=>0000000168][合约=>Au(T+N1)][买]持仓不足,尚缺<3>",
         "ldate": "20250304"},
    ]})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 2
    first = body["results"][0]["result"]
    second = body["results"][1]["result"]
    assert first["escalated"] is False and first["kb_card"] is None
    assert second["rule_res"]["type"]["id"] == "position_not_enough"
    assert isinstance(second["answer"]["actions"], list)


def test_batch_diagnose_escalate_disabled_409(client, svc, monkeypatch):
    """批量条目要求升级而部署不允许：整体 409。"""
    monkeypatch.setattr(svc, "escalation_allowed", lambda: False)
    r = client.post("/v1/batch-diagnose", json={"items": [
        {"text": UNMATCHED_TEXT, "escalate": True}]})
    assert r.status_code == 409


def test_batch_diagnose_requires_input_422(client):
    r = client.post("/v1/batch-diagnose", json={})
    assert r.status_code == 422


def test_rules_list(client):
    r = client.get("/v1/rules")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] >= 15
    assert "noise_keywords" in body
    assert body["rules"][0]["id"] and body["rules"][0]["runbook"]
    assert all(isinstance(rule["guidance"], list) for rule in body["rules"])
    quote = client.get("/v1/rules?platform=iquant").json()["rules"]
    rule = next(row for row in quote if row["id"] == "iquant_quote_market_deviation")
    assert "偏离方向" in rule["guidance"][0]
    assert all(isinstance(step, str) for row in quote for step in row["guidance"])
