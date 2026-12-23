import json

import pytest

from ai_ops import paths
from ai_ops.application import Unavailable
from ai_ops.application.inspections import business_checks


def test_isolated_snapshots(tmp_path, monkeypatch):
    monkeypatch.setenv("AIOPS_STATE_DIR", str(tmp_path))
    assert business_checks("iquant")["phases"] == {}
    path = paths.state_file("iquant_business_checks")
    doc = {"platform": "iquant", "live": {"checked_at": "2026-12-19T10:00:00+08:00",
           "volume": {"value": 101, "average": 80, "limit": 100, "private": "do not return"},
           "other": {"value": 10}}}
    path.write_text(json.dumps(doc))
    result = business_checks("iquant")
    assert result["phases"]["live"]["metrics"] == {
        "volume": {"value": 101, "average": 80, "limit": 100}}
    assert business_checks("dimple")["phases"] == {}
    doc["platform"] = "dimple"
    path.write_text(json.dumps(doc))
    with pytest.raises(Unavailable):
        business_checks("iquant")


@pytest.mark.parametrize("value", [-1, True, None, "10", float("nan")])
def test_invalid_measurement_does_not_look_normal(tmp_path, monkeypatch, value):
    monkeypatch.setenv("AIOPS_STATE_DIR", str(tmp_path))
    paths.state_file("dimple_business_checks").write_text(json.dumps({
        "platform": "dimple", "pre": {"checked_at": "2026-12-19T08:00:00+08:00",
                                     "board_missing": {"value": value}}}))
    with pytest.raises(Unavailable):
        business_checks("dimple")


@pytest.fixture
def offline(tmp_path, monkeypatch):
    from datetime import datetime

    from fastapi.testclient import TestClient

    from ai_ops.api import app
    from ai_ops.application import inspections

    monkeypatch.setenv("AIOPS_STATE_DIR", str(tmp_path))
    monkeypatch.setattr(inspections.state, "current", inspections.state.InspectionState())
    stamp = datetime.now(inspections.SHANGHAI).isoformat()

    def write(platform="iquant", **updates):
        doc = {"platform": platform, "source": "mock",
               "pre": {"checked_at": stamp, "board_missing": {"value": 2, "limit": 0}},
               "live": {"checked_at": stamp, "volume": {"value": 125, "limit": 120}},
               "post": {"checked_at": stamp, "clearing": {"value": 42, "limit": 35}}}
        doc.update(updates)
        paths.state_file(platform + "_business_checks").write_text(json.dumps(doc))

    # 不使用上下文管理器，避免进入应用 lifespan。
    return TestClient(app), write, stamp


def test_http_lifecycle(offline):
    client, write, stamp = offline

    def read(platform="iquant"):
        data = client.get("/v1/inspections", params={"platform": platform}).json()
        assert len(data["checks"]) == 10
        return data["checks"]

    assert read()["volume"]["status"] == "missing"
    write()
    first = read()
    for key, delta in zip(("board_missing", "volume", "clearing"), (2, 5, 7)):
        assert first[key]["delta"] == delta and first[key]["opened"] and first[key]["report"]
    old = first["volume"]["event_id"]
    assert not read()["volume"]["opened"]
    write("dimple")
    assert read("dimple")["volume"]["event_id"] != old
    write(live={"checked_at": stamp, "volume": {"value": 1}})
    assert read()["volume"]["status"] == "unconfigured"
    write(live={"checked_at": "2001-01-01T10:00:00", "volume": {"value": 1, "limit": 1}})
    assert read()["volume"]["status"] == "stale"
    write(live={"checked_at": stamp, "volume": {"value": 120, "limit": 120}})
    assert read()["volume"]["recovered_id"] == old
    assert read()["volume"]["status"] == "normal"
    write()
    assert read()["volume"]["event_id"] != old
    write(live={"checked_at": stamp, "volume": {"value": 0, "limit": False}})
    assert client.get("/v1/inspections?platform=iquant").status_code == 503


def test_review(offline, monkeypatch):
    from ai_ops.application import inspections
    client, write, stamp = offline
    write()
    data = client.get("/v1/inspections?platform=iquant").json()
    assert data["source"] == "mock" and data["phases"]["live"]["checked_at"] == stamp

    def decide(key, decision="confirm", platform="iquant"):
        return client.post("/v1/inspections/review", json={
            "platform": platform, "token": data["checks"][key]["token"], "decision": decision})

    assert decide("volume", platform="dimple").status_code == 409
    assert decide("volume").json()["value"] == 125
    assert decide("volume").status_code == 409
    write(post={ "checked_at": stamp, "clearing": {"value": 1, "limit": 35}})
    assert decide("clearing").status_code == 409
    monkeypatch.setattr(inspections, "_read", lambda _: pytest.fail("拒绝不能读文件"))
    assert decide("board_missing", "reject").json()["status"] == "rejected"
    assert decide("board_missing").status_code == 409


def test_review_timeout_and_read_failure(offline, monkeypatch):
    from datetime import timedelta

    from ai_ops.application import inspections

    client, write, _ = offline
    write()
    checks = business_checks("iquant")["checks"]
    event = inspections.state.current.events["iquant", "mock", "volume"]
    event["expires"] -= timedelta(minutes=6)
    assert "token" not in business_checks("iquant")["checks"]["volume"]

    def confirm(key):
        return client.post("/v1/inspections/review", json={
            "platform": "iquant", "token": checks[key]["token"], "decision": "confirm"})

    assert confirm("volume").status_code == 409
    write(source="snapshot")
    assert "token" not in business_checks("iquant")["checks"]["volume"]
    assert confirm("board_missing").status_code == 409
    paths.state_file("iquant_business_checks").write_text("{")
    assert confirm("clearing").status_code == 503
    assert confirm("clearing").status_code == 409


@pytest.mark.parametrize("counts,status,detail", [
    ({"reported": 125, "distinct": 119}, "matched", "去重后未超过上限"),
    ({"reported": 125, "distinct": 123}, "matched", "仍超限 3 笔"),
    ({"reported": 121, "distinct": 121}, "conflict", "暂不判断原因"),
    ({"reported": 125, "distinct": 126}, "invalid", "原因待核实"),
    ({"reported": 125, "distinct": True}, "invalid", "原因待核实"),
    ({"platform": "dimple", "reported": 125, "distinct": 119}, "invalid", "原因待核实"),
    ({"source": "snapshot", "reported": 125, "distinct": 119}, "invalid", "原因待核实"),
    ({"metric": "clearing", "reported": 125, "distinct": 119}, "invalid", "原因待核实"),
    ({"checked_at": "2000-01-01T00:00:00+08:00", "reported": 125, "distinct": 119}, "invalid", "原因待核实"),
    (None, "missing", "原因待核实"),
])
def test_mock_log_scope_and_evidence(offline, counts, status, detail):
    client, write, stamp = offline
    write()
    token = business_checks("iquant")["checks"]["volume"]["token"]
    if counts is not None:
        log = {"platform": "iquant", "source": "mock", "metric": "volume", "checked_at": stamp,
               "raw": "do-not-echo", **counts}
        paths.state_file("iquant_volume_mock_log").write_text(json.dumps(log))
    body = {"platform": "iquant", "token": token, "decision": "confirm", "include_log": True}
    response = client.post("/v1/inspections/review", json=body)
    assert response.status_code == 200
    evidence = response.json()["evidence"]
    assert evidence["source"] == "mock_log" and evidence["status"] == status
    assert detail in evidence["summary"] + evidence["next_step"]
    assert ("experience" in response.json()) == (status == "matched")
    if status == "matched":
        case = response.json()["experience"]
        assert "volume / v1" in case["source"]
        assert case["caseKey"] == ("volume.v1.duplicates" if counts["distinct"] <= 120 else "volume.v1.still_high")
        assert case["expiresAt"] > stamp
    assert "do-not-echo" not in response.text
    assert client.post("/v1/inspections/review", json=body).status_code == 409


def test_no_log_read_before_explicit_confirmation(offline, monkeypatch):
    from ai_ops.application import inspections

    client, write, _ = offline
    write()
    monkeypatch.setattr(inspections, "inspect_log", lambda *_: pytest.fail("未经授权读取日志"))
    checks = business_checks("iquant")["checks"]
    url = "/v1/inspections/review"
    body = {"platform": "iquant", "token": checks["volume"]["token"], "decision": "confirm"}
    assert client.post(url, json={**body, "include_log": "true"}).status_code == 422
    assert "evidence" not in client.post(url, json=body).json()
    body.update(token=checks["clearing"]["token"], decision="reject", include_log=True)
    assert client.post(url, json=body).json() == {"status": "rejected"}


def test_questions_follow_evidence_without_executing_tools(offline, monkeypatch):
    from ai_ops.application import inspections

    client, write, stamp = offline
    write()
    check = business_checks("iquant")["checks"]["volume"]

    def ask(question, platform="iquant"):
        return client.post("/v1/inspections/ask", json={
            "platform": platform, "context_id": check["context_id"], "question": question})

    with monkeypatch.context() as patch:
        patch.setattr(inspections, "_read", lambda _: pytest.fail("追问不取数"))
        assert ask("为什么告警", "dimple").status_code == 409
        assert ask(" ").status_code == 422
        assert ask("执行SQL").json()["intent"] == "boundary"
        assert "超出 5 笔" in ask("为什么告警").json()["reply"]
        assert ask("规则依据").json()["intent"] == "rule"
        assert ask("影响范围").json()["intent"] == "impact"
        assert ask("恢复了吗").json()["intent"] == "recovery"
        assert ask("其他").json()["intent"] == "clarify"
        assert ask("下一步").json()["stage"] == "pending"
    assert inspections.review("iquant", check["token"], "reject")["status"] == "rejected"
    assert ask("进度").json()["stage"] == "rejected"
    write(live={"checked_at": stamp, "volume": {"value": 126, "limit": 120}})
    changed = business_checks("iquant")["checks"]["volume"]
    assert changed["event_id"] == check["event_id"]
    assert ask("进度").status_code == 409
    check = changed
    inspections.review("iquant", check["token"], "confirm", include_log=True)
    assert ask("下一步").json()["stage"] == "missing"
    assert "补充" in ask("下一步").json()["reply"]
    write(live={"checked_at": stamp, "volume": {"value": 120, "limit": 120}})
    business_checks("iquant")
    assert ask("为什么").status_code == 409


@pytest.mark.parametrize("case", ["valid", "missing", "mismatch", "wrong_time", "wrong_platform", "summary"])
def test_trace_alignment(offline, case):
    client, write, stamp = offline
    write()
    check = business_checks("iquant")["checks"]["volume"]
    common = {"platform": "iquant", "checked_at": stamp, "trace_id": "private-sample"}
    gateway = {**common, "service": "gateway", "count": 125}
    ledger = {**common, "service": "ledger", "count": 120}
    records = [gateway, gateway, {**ledger, "trace_id": "other", "count": 80}]
    log = {**common, "source": "mock", "metric": "volume", "records": records}
    if case != "missing":
        records.append(ledger)
    if case == "mismatch":
        records.append({**ledger, "count": 121})
    if case == "wrong_time":
        ledger["checked_at"] = "2000-01-01T00:00:00+08:00"
    if case == "wrong_platform":
        ledger["platform"] = "dimple"
    if case == "summary":
        log["reported"] = 100
    paths.state_file("iquant_volume_mock_log").write_text(json.dumps(log))
    response = client.post("/v1/inspections/review", json={
        "platform": "iquant", "token": check["token"], "decision": "confirm", "include_log": True})
    evidence = response.json()["evidence"]
    assert "private-sample" not in response.text
    if case == "valid":
        assert evidence["status"] == "matched"
        assert evidence["services"] == ["gateway", "ledger"]
        assert "多计 5 笔" in evidence["summary"]
    else:
        assert evidence["status"] == "invalid"
        assert "多计" not in evidence["summary"]


@pytest.mark.parametrize("platform", ["iquant", "dimple"])
@pytest.mark.parametrize("metric,counts,expected,advice", [
    ("board_missing", {"expected": 6, "generated": 4, "published": 4}, "matched", "生成任务"),
    ("board_missing", {"expected": 6, "generated": 5, "published": 5}, "conflict", "统计范围"),
    ("board_missing", {"expected": 6, "generated": 3, "published": 4}, "invalid", "计数格式"),
    ("volume", {"reported": 125, "distinct": 120}, "matched", "重传记录"),
    ("volume", {"reported": 125, "distinct": 121}, "matched", "集中时段"),
    ("volume", {"reported": 120, "distinct": 120}, "conflict", "统计范围"),
    ("clearing", {"waiting_minutes": 40, "processing_minutes": 2}, "matched", "前置批次"),
    ("clearing", {"waiting_minutes": 5, "processing_minutes": 37}, "matched", "处理步骤"),
    ("clearing", {"waiting_minutes": 5, "processing_minutes": 30}, "conflict", "统计范围"),
    ("clearing", None, "missing", "补充"),
])
def test_diagnosis_replay(offline, platform, metric, counts, expected, advice):
    """固定脱敏案例检验结论、建议、引用条件和追问的一致性，不代表生产准确率。"""
    client, write, stamp = offline
    write(platform)
    check = business_checks(platform)["checks"][metric]
    if counts is not None:
        doc = {"platform": platform, "source": "mock", "metric": metric, "checked_at": stamp, **counts}
        paths.state_file(f"{platform}_{metric}_mock_log").write_text(json.dumps(doc))

    review = client.post("/v1/inspections/review", json={
        "platform": platform, "token": check["token"], "decision": "confirm", "include_log": True}).json()
    assert review["evidence"]["status"] == expected
    assert ("experience" in review) == (expected == "matched")
    for question, phrase in (("下一步查什么", advice), ("为什么告警", "不能据此确认根因"),
                             ("影响范围", "不能确认"), ("规则依据", metric + " / v1")):
        answer = client.post("/v1/inspections/ask", json={
            "platform": platform, "context_id": check["context_id"], "question": question}).json()
        assert (answer["stage"], answer["metric"], answer["checked_at"]) == (expected, metric, stamp)
        assert phrase in answer["reply"]


def test_alert_actions_and_sampling(offline):
    from datetime import datetime, timedelta

    from ai_ops.application import inspections

    client, write, stamp = offline
    now = datetime.fromisoformat(stamp)
    first = (now - timedelta(seconds=1)).isoformat() if now.second else stamp
    write(live={"checked_at": first, "volume": {"value": 130, "limit": 120}})
    current = business_checks("iquant")["checks"]["volume"]
    url = "/v1/inspections/action"
    body = {"platform": "iquant", "event_id": current["event_id"]}
    assert client.post(url, json={**body, "platform": "dimple", "action": "ack"}).status_code == 409
    assert client.post(url, json={**body, "action": "close"}).status_code == 422
    assert client.post(url, json={**body, "action": "ack"}).json()["acknowledged"]
    muted = client.post(url, json={**body, "action": "mute"}).json()
    assert muted["samples"] == 1 and muted["muted_until"]
    assert not inspections._evaluate("iquant", now + timedelta(minutes=16))["checks"]["volume"].get("incident", {}).get("muted_until")
    assert client.post(url, json={**body, "action": "resume"}).json()["muted_until"] is None
    assert client.post(url, json={**body, "action": "escalate"}).json()["priority"] == "high"
    assert business_checks("iquant")["checks"]["volume"]["token"] == current["token"]
    write()
    incident = business_checks("iquant")["checks"]["volume"]["incident"]
    assert incident["peak"] == 130 and incident["samples"] == (2 if first != stamp else 1)
    write(live={"checked_at": stamp, "volume": {"value": 10, "limit": 120}})
    assert client.post(url, json={**body, "action": "ack"}).status_code == 409
    write()
    assert not business_checks("iquant")["checks"]["volume"]["incident"]["acknowledged"]


def test_reapply_does_not_execute(offline):
    client, write, _ = offline
    write()
    check = business_checks("iquant")["checks"]["volume"]
    body = {"platform": "iquant", "decision": "confirm", "include_log": True, "token": check["token"]}
    assert client.post("/v1/inspections/review", json=body).json()["workflow"]["can_retry"]
    retry = {"platform": "iquant", "event_id": check["event_id"], "action": "retry"}
    assert client.post("/v1/inspections/action", json=retry).status_code == 409
    retry["context_id"] = check["context_id"]
    pending = client.post("/v1/inspections/action", json=retry).json()
    assert pending["workflow"]["stage"] == "pending" and pending["token"] != check["token"]
    assert client.post("/v1/inspections/review", json=body).status_code == 409
    body["token"] = pending["token"]
    assert not client.post("/v1/inspections/review", json=body).json()["workflow"]["can_retry"]
    assert client.post("/v1/inspections/action", json=retry).status_code == 409


@pytest.mark.parametrize("value,history,direction", [
    (121, [100]*5, "up"), (79, [100]*5, "down"), (120, [100]*5, "inside"),
    (80, [100]*5, "inside"), (10, [0]*5, "insufficient"), (1, [1], "insufficient"),
    (15, [True]*5, "invalid"), (15, [1]*61, "invalid"),
])
def test_baseline_is_advisory(offline, value, history, direction):
    _, write, stamp = offline
    point = {"value": value, "baseline": history, "band_pct": 20}
    write(live={"checked_at": stamp, "volume": point})
    check = business_checks("iquant")["checks"]["volume"]
    assert check["status"] == "unconfigured" and check["baseline"]["direction"] == direction
    assert "event_id" not in check


def test_summary_reconciles_after_gap(offline):
    _, write, stamp = offline
    assert "summary" not in business_checks("iquant")
    write()
    assert business_checks("iquant")["summary"]["total"] == 3
    write(live={"checked_at": stamp})
    summary = business_checks("iquant")["summary"]
    assert summary["unknown"] == 1 and summary["open"] == 3 and summary["samples"] == 3
    write(live={"checked_at": stamp, "volume": {"value": 1, "limit": 1}})
    summary = business_checks("iquant")["summary"]
    assert summary["recovered"] == 1 and summary["mean_recovery_seconds"] == 0
    write()
    summary = business_checks("iquant")["summary"]
    assert summary["total"] == summary["open"] + summary["recovered"] == sum(summary["hours"].values()) == 4
    assert summary["recurrent"] == 1
    write(source="snapshot")
    assert business_checks("iquant")["summary"]["recurrent"] == 0


def test_report_scope_and_recovery(offline):
    client, write, stamp = offline
    url = "/v1/inspections/report?platform=iquant&source=mock"
    assert client.get(url).status_code == 409
    write()
    first = business_checks("iquant")["checks"]["volume"]
    write(live={"checked_at": stamp, "volume": {"value": 1, "limit": 120}})
    report = client.get(url).json()["text"]
    for key in ("token", "context_id", "event_id"):
        assert first[key] not in report
    assert "恢复于" in report and "已恢复 1 起" in report and "缺测" in report
    assert "模拟快照" in report and "峰值 125" in report
    assert client.get(url.replace("iquant", "dimple")).status_code == 409
    assert client.get(url.replace("mock", "snapshot")).status_code == 409


def test_snapshot_self_check(offline):
    from ai_ops.application.inspections import METRICS
    _, write, stamp = offline
    assert business_checks("iquant")["self_check"]["state"] == "missing"
    write()
    result = business_checks("iquant")["self_check"]
    assert result["state"] == "partial" and len(result["issues"]) == 7
    phases = {phase: {"checked_at": stamp, **{key: {"value": 1, "limit": 1} for key in keys}}
              for phase, keys in METRICS.items()}
    write(**phases)
    assert business_checks("iquant")["self_check"]["state"] == "ready"
    phases["live"]["volume"].update(baseline=[1], band_pct=20)
    write(**phases)
    assert "样本不足" in business_checks("iquant")["self_check"]["issues"][0]


def test_offline_detection_scorecard(offline):
    """用独立标注的边界例计算误报和漏报，未判定样本另计，不能算作正常。"""
    _, write, stamp = offline
    fixtures = [
        ("pre", "board_missing", 0, 0, "normal"),
        ("pre", "board_missing", 1, 0, "alert"),
        ("live", "volume", 120, 120, "normal"),
        ("live", "volume", 121, 120, "alert"),
        ("live", "volume", 0, None, "unconfigured"),
        ("post", "clearing", 34.9, 35, "normal"),
        ("post", "clearing", 35.1, 35, "alert"),
        ("post", "clearing", None, None, "missing"),
    ]
    results = []
    for platform in ("dimple", "iquant"):
        for phase, metric, value, limit, label in fixtures:
            raw = {"checked_at": stamp}
            if value is not None:
                raw[metric] = {"value": value, "limit": limit}
            write(platform, **{phase: raw})
            predicted = business_checks(platform)["checks"][metric]["status"]
            results.append((label, predicted))
    positives = [p for y, p in results if y == "alert"]
    negatives = [p for y, p in results if y == "normal"]
    unknown = [(y, p) for y, p in results if y not in ("normal", "alert")]
    fp = negatives.count("alert")
    fn = positives.count("normal")
    print(f"offline fixtures={len(results)} FP={fp}/{len(negatives)} FN={fn}/{len(positives)} "
          f"unknown_correct={sum(y == p for y, p in unknown)}/{len(unknown)}")
    assert all(y == p for y, p in results)


def test_log_replay_uses_source_identity_and_occurrence_minute(offline):
    from datetime import datetime, timedelta

    from ai_ops.application import inspections

    _, write, stamp = offline
    now = datetime.fromisoformat(stamp).replace(hour=12, minute=30)
    first = now - timedelta(minutes=2)
    base = {"service": "mock-risk", "pattern": "missing", "scope": "A", "occurred_at": first.isoformat()}
    rows = [{**base, "source_id": str(i)} for i in range(1000)]
    rows.extend([rows[0], rows[0]])
    write(mock_events=rows)

    def replay():
        return inspections._evaluate("iquant", now)["log_replay"]

    original = replay()
    assert original["unique"] == 1000 and original["replays"] == 2
    assert len(original["tasks"]) == 1 and original["tasks"][0]["minutes"] == {"12:28": 1000}
    assert original == replay()
    rows.insert(0, {**base, "source_id": "new", "occurred_at": now.isoformat()})
    rows.append({**base, "source_id": "unrelated", "scope": "B"})
    write(mock_events=rows)
    second = replay()
    assert len(second["tasks"]) == 2 and second["tasks"][0]["minutes"] == {"12:28": 1000, "12:30": 1}
    assert "mock-risk" not in json.dumps(second)
    write(mock_events=[rows[0], {**rows[0], "scope": "B"}])
    assert replay() == {"invalid": True}
    write(source="snapshot", mock_events=rows)
    assert "log_replay" not in business_checks("iquant")


def test_graph_claim_once_and_drop_obsolete_result(offline, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from ai_ops.application import Conflict, inspections

    _, write, stamp = offline
    write()
    check = business_checks("iquant")["checks"]["volume"]
    assert check["workflow"]["nodes"] == ["match", "plan"]
    token = check["token"]
    started, release = Event(), Event()
    calls = []

    def blocked(*args):
        calls.append(1)
        started.set()
        assert release.wait(10)
        return {"source": "mock_log", "status": "missing"}

    monkeypatch.setattr(inspections, "inspect_log", blocked)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(inspections.review, "iquant", token, "confirm", include_log=True)
        try:
            assert started.wait(10)
            with pytest.raises(Conflict):
                inspections.review("iquant", token, "confirm", include_log=True)
            write(live={"checked_at": stamp, "volume": {"value": 150, "limit": 120}})
            changed = business_checks("iquant")["checks"]["volume"]
        finally:
            release.set()
        with pytest.raises(Conflict):
            future.result()
    assert calls == [1] and changed["token"] != token
    assert changed["workflow"]["stage"] == "pending"


def test_handover_prioritizes_unresolved_and_keeps_missing(offline):
    client, write, stamp = offline
    write()
    checks = business_checks("iquant")["checks"]
    for metric, action in [("volume", "escalate"), ("clearing", "mute"), ("clearing", "ack")]:
        result = client.post("/v1/inspections/action", json={
            "platform": "iquant", "action": action, "event_id": checks[metric]["event_id"]})
        assert result.status_code == 200
    write(pre={"checked_at": stamp, "board_missing": {"value": 0, "limit": 0}},
          post={"checked_at": stamp})
    url = "/v1/inspections/report?platform=iquant&source=mock"
    handover = client.get(url).json()["handover"]
    assert "未恢复 2 项" in handover and "1. 累计交易量 · 高优先级" in handover
    assert "静默至" in handover and "待核实" in handover and "已确认" in handover
    assert "看板缺项" not in handover
    assert checks["volume"]["token"] not in handover
    write()
    assert "看板缺项" in client.get(url).json()["handover"]
    assert "复发（当日已恢复 1 次）" in client.get(url).json()["handover"]
    assert client.get(url.replace("iquant", "dimple")).status_code == 409


def test_manual_handling_requires_verification(offline):
    client, write, stamp = offline
    write()
    write("dimple")
    event_id = business_checks("iquant")["checks"]["volume"]["event_id"]
    url = "/v1/inspections/report?platform=iquant&source=mock"

    def submit(operation, revision, **updates):
        body = {"platform": "iquant", "event_id": event_id, "operation": operation,
                "operator": "模拟甲", "detail": "人工核对成交明细", "revision": revision}
        return client.post("/v1/inspections/handling", json={**body, **updates})

    assert submit("handle", 0, detail="  ").status_code == 422
    assert submit("handle", 0, platform="dimple").status_code == 409
    assert submit("pass", 0).status_code == 409
    assert submit("handle", 0).json()["state"] == "pending"
    assert submit("handle", 0).status_code == 409
    assert submit("pass", 1).status_code == 409
    write(live={"checked_at": stamp})
    assert submit("pass", 1).status_code == 409
    assert submit("fail", 1).json()["state"] == "investigating"
    assert "复核失败" in client.get(url).json()["handover"]
    assert submit("handle", 2).status_code == 200
    write(live={"checked_at": stamp, "volume": {"value": 110, "limit": 120}})
    report = client.get(url).json()["handover"]
    assert "待复核" in report and "成交明细" not in report
    write(source="snapshot")
    assert submit("pass", 3).status_code == 409
    write(live={"checked_at": stamp, "volume": {"value": 110, "limit": 120}})
    result = submit("pass", 3, operator="模拟乙").json()
    assert result["state"] == "resolved" and len(result["entries"]) == 4
    assert result["entries"][-1]["operator"] == "模拟乙"
    assert submit("handle", 4).status_code == 409
    assert "处置跟进" not in client.get(url).json()["handover"]
    write()
    current = business_checks("iquant")["checks"]["volume"]
    assert current["event_id"] != event_id and not current["incident"]["handling"]


def test_real_conflict_never_recovers_without_new_sample(offline):
    from datetime import datetime, timedelta

    _, write, stamp = offline
    write(source="snapshot")
    first = business_checks("iquant")["checks"]["volume"]
    write(source="snapshot", live={"checked_at": stamp, "volume": {"value": 0, "limit": 120}})
    assert business_checks("iquant")["checks"]["volume"]["status"] == "invalid"
    fresh = (datetime.fromisoformat(stamp) + timedelta(microseconds=1)).isoformat()
    write(source="snapshot", live={"checked_at": fresh, "volume": {"value": 0, "limit": 120}})
    assert business_checks("iquant")["checks"]["volume"]["recovered_id"] == first["event_id"]


def test_frequency_window_and_plan_sampling(offline):
    from datetime import datetime, timedelta

    from ai_ops.application import inspections
    from ai_ops.application.inspection import tasks

    _, write, _ = offline
    now = datetime(2026, 12, 23, 14, 30, tzinfo=inspections.SHANGHAI)
    point = {"value": 1, "limit": 2}
    for age, status in [(299, "normal"), (300, "stale")]:
        stamp = now - timedelta(seconds=age)
        assert inspections.judge(point, stamp, now, key="frequency")["status"] == status
    write(live={"checked_at": stamp.isoformat(), "volume": point})
    tasks.schedule("iquant", "live", "14:30", ("volume",), now)
    tasks.run("iquant", "live", now.isoformat(), now, inspections._evaluate)
    plan = tasks.overview("iquant", now)
    assert plan["totals"]["unknown"] == 1
    assert plan["plans"][0]["runs"][0]["items"]["volume"]["status"] == "stale"
    assert not inspections.state.current.events


def test_futures_separate_from_totals_and_mock(offline, monkeypatch):
    from ai_ops.dimple import futures

    client, write, stamp = offline
    monkeypatch.setenv("AIOPS_DIMPLE_FUTURES_ENABLED", "true")
    monkeypatch.setattr(futures, "summary", lambda: {"status": "available", "count": 5,
                                                     "checked_at": stamp})
    result = client.get("/v1/inspections?platform=dimple").json()
    assert result["futures"]["count"] == 5
    assert result["checks"]["volume"]["status"] == "missing"
    assert "futures" not in business_checks("iquant")
    write(platform="dimple")
    assert "futures" not in business_checks("dimple")


def test_futures_data_quality(monkeypatch):
    from datetime import datetime

    from ai_ops.dimple import futures

    monkeypatch.setattr(futures, "load_config", lambda *a, **k: {})
    now = datetime(2026, 12, 23, 10)
    for day, count, expected in [("20261222", 5, "day_mismatch"), ("20261223", 0, "missing"),
                                 ("20261223", 5, "available")]:
        rows = [(day, "20261221", count, 7)]
        monkeypatch.setattr(futures, "query_readonly_snapshot", lambda *a: ([], rows))
        result = futures._read(now)
        assert result["status"] == expected and result["previous_count"] == 7
        assert ("count" in result) == (expected == "available")


def test_bond_counts_scope_and_quality(offline, monkeypatch):
    from ai_ops.iquant import bond_deals

    client, write, _ = offline
    monkeypatch.setenv("AIOPS_IQUANT_BOND_DB_ENABLED", "true")
    monkeypatch.setattr(bond_deals, "summary", lambda: {
        "status": "missing", "checked_at": "2026-12-23T10:00:00+08:00",
        "previous_day": "2026-12-21", "previous_count": 4})
    data = client.get("/v1/inspections?platform=iquant").json()
    assert data["bond"]["previous_count"] == 4 and "count" not in data["bond"]
    assert data["checks"]["volume"]["status"] == "missing"
    assert "bond" not in business_checks("dimple")
    write()
    assert "bond" not in business_checks("iquant")


@pytest.mark.parametrize("counts,expected", [
    ((3, 3, 3), "available"), ((3, 2, 3), "review"), ((3, 2, 2), "review")])
def test_bond_counts_do_not_assume_corrections_or_duplicates(monkeypatch, counts, expected):
    from datetime import datetime

    from ai_ops.iquant import bond_deals

    def query(sql, params, cfg):
        assert "bond.t_bond_deals" in sql and "bond.t_his_bond_deals" in sql
        assert params == {"today": "20261223"} and cfg["enabled"]
        return [], [("20261223", *counts), ("20261222", 2, 1, 1)]

    monkeypatch.setenv("AIOPS_IQUANT_BOND_DB_ENABLED", "true")
    monkeypatch.setattr(bond_deals, "query_readonly_snapshot", query)
    data = bond_deals._read(datetime(2026, 12, 23, 10))
    assert data["status"] == expected
    assert ("count" in data) == (expected == "available")
    assert "previous_count" not in data and data["previous_review"]


def test_iquant_preopen_requires_complete_evidence(offline, monkeypatch):
    from ai_ops.iquant.preopen import metrics

    client, _, stamp = offline
    cfg = {"enabled": True, "channels": [{"id": "ch"}],
           "bis_init": {"required_tasks": [{"task_id": "t"}]}}
    monkeypatch.setattr(metrics, "load_config", lambda _: cfg)
    dims = {"bis_init": {"tasks": {"t": {"status": "1"}}, "state": "fail"},
            "trade_channels": {"state": "fail", "channels": [
                {"id": "ch", "state": "fail", "session_status": "disconnected"}]}}
    path = paths.state_file("iquant_preopen_status")
    raw = {"source": "iquant_preopen", "status": "ok", "checked_at": stamp,
           "calendar": {"session": "pre_open"}, "dimensions": dims}
    path.write_text(json.dumps(raw))
    result = client.get("/v1/inspections?platform=iquant").json()
    assert result["phases"]["pre"]["origin"] == "iquant_preopen"
    assert result["checks"]["initialization"]["delta"] == 1
    assert result["checks"]["channel_missing"]["status"] == "alert"
    assert result["checks"]["board_missing"]["status"] == "missing"
    dims["bis_init"]["tasks"] = {}
    dims["trade_channels"]["channels"][0]["session_status"] = "evidence_unavailable"
    path.write_text(json.dumps(raw))
    assert business_checks("iquant")["source"] == "missing"


def test_manual_plans_count_latest_attempt_only(offline):
    client, write, stamp = offline
    url = "/v1/inspections/plans"
    body = dict(platform="iquant", phase="live", day=stamp[:10], at="00:00")

    def submit(operation, **changes):
        return client.post(url, json={**body, "operation": operation, **changes})

    assert submit("schedule").status_code == 409
    write()
    assert submit("schedule", at="24:00").status_code == 422
    assert submit("schedule", day="2001-01-01").status_code == 409
    assert submit("schedule").json()["totals"]["overdue"] == 4
    assert submit("schedule").status_code == 409
    assert submit("run", platform="dimple").status_code == 409
    assert client.get(url + "?platform=dimple").json()["totals"] is None
    business_checks("iquant")
    assert client.get(url + "?platform=iquant").json()["totals"]["overdue"] == 4
    result = submit("run").json()
    assert result["totals"] == dict(due=4, overdue=0, normal=0, alert=1, unknown=3, failed=0)
    assert result["plans"][0]["runs"][0]["items"]["volume"]["value"] == 125
    write(live={})
    assert submit("run").json()["totals"]["failed"] == 4
    write(source="snapshot")
    assert submit("run").status_code == 409
    write(live={"checked_at": stamp, "volume": {"value": 100, "limit": 120}})
    result = submit("run").json()
    assert len(result["plans"][0]["runs"]) == 3
    assert result["totals"] == dict(due=4, overdue=0, normal=1, alert=0, unknown=3, failed=0)


def test_plan_due_boundary_and_retention(monkeypatch):
    from datetime import datetime, timedelta

    from ai_ops.application.inspection import tasks
    from ai_ops.application.inspections import SHANGHAI

    monkeypatch.setattr(tasks.state, "current", tasks.state.InspectionState())
    now = datetime(2026, 12, 22, 9, 0, tzinfo=SHANGHAI)
    tasks.schedule("iquant", "live", "09:01", ("volume",), now)
    assert tasks.overview("iquant", now)["totals"]["due"] == 0
    due = now + timedelta(minutes=1)
    assert tasks.overview("iquant", due)["totals"]["overdue"] == 1

    def fail(*args, **kwargs):
        raise Unavailable("模拟输入异常")

    for _ in range(12):
        tasks.run("iquant", "live", due.isoformat(), due, fail)
    assert len(tasks.overview("iquant", due)["plans"][0]["runs"]) == 10
    assert tasks.overview("iquant", due + timedelta(days=1))["totals"] is None


def test_threshold_preview_never_recovers_or_creates_incidents(offline):
    client, write, stamp = offline
    write()
    write("dimple")
    event_id = business_checks("iquant")["checks"]["volume"]["event_id"]

    def save(limit, **changes):
        body = dict(platform="iquant", metric="volume", limit=limit, checked_at=stamp, revision=0)
        return client.post("/v1/inspections/threshold", json={**body, **changes})

    for invalid in (-1, True, "140"):
        assert save(invalid).status_code == 422
    assert save(140, metric="nonexistent").status_code == 409
    assert save(140, checked_at="old").status_code == 409
    assert save(125).json() == dict(revision=1, limit=125, status="normal", delta=0)
    assert save(140).status_code == 409
    live = business_checks("iquant")["checks"]["volume"]
    assert live["event_id"] == event_id and live["status"] == "alert" and live["delta"] == 5
    assert business_checks("dimple")["checks"]["volume"]["draft"]["limit"] is None
    write(live={"checked_at": stamp, "volume": {"value": 126}})
    current = business_checks("iquant")["checks"]["volume"]
    assert current["status"] == "unconfigured" and current["draft"]["delta"] == 1
    assert save(None, revision=1).json() == dict(revision=2, limit=None)
    write(source="snapshot")
    assert save(130, revision=2).status_code == 409


def test_unknown_review_is_bound_to_current_samples(offline):
    client, write, stamp = offline
    a = dict(source_id="private-a", service="private-service", scope="private-scope",
             pattern="unknown", occurred_at=stamp)
    b = {**a, "source_id": "private-b"}
    write(mock_events=[a, a, b])
    write("dimple", mock_events=[a, b])

    def task():
        return business_checks("iquant")["log_replay"]["tasks"][0]

    group = task()
    assert "private" not in json.dumps(group)
    assert group["state"] == "pending" and group["count"] == 2

    def submit(operation, revision, platform="iquant"):
        return client.post("/v1/inspections/unknown", json=dict(
            platform=platform, group_id=group["group_id"], operation=operation, revision=revision))

    assert submit("read", 0, "dimple").status_code == 409
    assert submit("approve", 0).status_code == 422
    assert submit("read", 0).json()["state"] == "read"
    assert submit("defer", 0).status_code == 409
    assert submit("defer", 1).json()["state"] == "deferred"
    write(mock_events=[b, a])
    assert task()["state"] == "deferred"
    assert submit("resume", 2).json()["state"] == "pending"
    assert submit("defer", 3).status_code == 200
    write(mock_events=[a, {**b, "source_id": "new"}])
    assert task()["state"] == "pending" and submit("resume", 4).status_code == 409
    write(mock_events=[{**a, "pattern": "other"}])
    assert "group_id" not in task()
    write(mock_events=[a, b], source="snapshot")
    assert submit("read", 0).status_code == 409


@pytest.mark.parametrize(("service", "metric", "upstream", "downstream"), [
    ("generator", "board_missing", ["计划清单"], ["看板发布"]),
    ("ledger", "volume", ["交易上报"], []),
    ("scheduler", "clearing", [], ["清算处理"]),
])
def test_replay_business_dependencies_do_not_change_checks(offline, service, metric, upstream, downstream):
    _, write, stamp = offline
    row = dict(source_id="private-id", service=service, scope="private-scope",
               pattern="unknown", occurred_at=stamp)
    write(mock_events=[row, {**row, "service": "private-unmapped"}],
          pre={"checked_at": stamp}, live={"checked_at": stamp}, post={"checked_at": stamp})
    data = business_checks("iquant")
    mapped, unmapped = data["log_replay"]["tasks"]
    impact, = mapped["impacts"]
    assert (impact["metric"], impact["upstream"], impact["downstream"]) == (metric, upstream, downstream)
    assert unmapped["impacts"] == [] and "private" not in json.dumps(data)
    assert data["checks"][metric]["status"] == "missing" and not data["summary"]["total"]


def test_report_feedback_tracks_corrections_separately_from_resolution(offline):
    client, write, stamp = offline
    write()
    check = business_checks("iquant")["checks"]["volume"]
    paths.state_file("iquant_volume_mock_log").write_text(json.dumps(dict(
        platform="iquant", source="mock", metric="volume", checked_at=stamp, reported=125, distinct=119)))
    report = client.post("/v1/inspections/review", json=dict(
        platform="iquant", token=check["token"], decision="confirm", include_log=True)).json()

    def rate(**changes):
        body = dict(platform="iquant", report_id=report["report_id"], revision=0, verdict="unknown",
                    adopted="unknown", effect="unknown")
        return client.post("/v1/inspections/feedback", json={**body, **changes})

    assert rate(platform="dimple").status_code == 409
    assert rate(adopted="no", effect="yes").status_code == 409
    assert rate().status_code == 200
    assert rate().status_code == 409
    before = business_checks("iquant")["feedback"]
    assert before["rated"] == 1 and before["verified"] == 0
    assert rate(revision=1, verdict="partial", adopted="yes", effect="yes").json()["corrects"] == 1
    data = business_checks("iquant")
    assert data["feedback"] == dict(total=1, rated=1, verified=1, partial=1, correct=0,
                                    adopted=1, assessed=1, effective=1)
    assert data["checks"]["volume"]["event_id"] == check["event_id"]
    assert not data["checks"]["volume"]["incident"]["handling"]


def test_risks_group_reasons_and_drop_on_recovery(offline):
    client, write, stamp = offline
    write()
    event = business_checks("iquant")["checks"]["volume"]["event_id"]
    action = {"platform": "iquant", "event_id": event, "action": "escalate"}
    assert client.post("/v1/inspections/action", json=action).status_code == 200
    write(live={"checked_at": stamp})
    risk, = business_checks("iquant")["summary"]["risks"]
    assert risk["event_id"] == event and risk["reasons"] == ["高优先级未确认", "异常后缺少有效采样或上限"]
    report = client.get("/v1/inspections/report?platform=iquant&source=mock").json()["text"]
    assert "风险跟进 · 1 起" in report and event not in report
    write(live={"checked_at": stamp, "volume": {"value": 120, "limit": 120}})
    assert not business_checks("iquant")["summary"]["risks"]
    write()
    new, = business_checks("iquant")["summary"]["risks"]
    assert new["event_id"] != event and new["reasons"] == ["当日复发"]
