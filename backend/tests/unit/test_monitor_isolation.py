"""通过真实 API 和仓储路径注入故障，不连接现场。"""
import sqlite3
from contextlib import nullcontext
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from ai_ops.api import app
from ai_ops.dimple import collector as dimple
from ai_ops.engine import db
from ai_ops.iquant import collector as iquant
from ai_ops.scheduler import runner
from ai_ops.store import diag_repo, persist


@pytest.mark.parametrize("failed", ["dimple", "iquant"])
def test_invalid_collector_config_does_not_stop_other_jobs(monkeypatch, caplog, failed):
    for name, module in (("dimple", dimple), ("iquant", iquant)):
        load = Mock(return_value={"enabled": True})
        if name == failed:
            load.side_effect = ValueError("sensitive-data")
        monkeypatch.setattr(module, "load_" + name + "_config", load)
    scheduler = runner.build_scheduler()
    assert {job.id for job in scheduler.get_jobs()} == {
        "iquant_realtime" if failed == "dimple" else "dimple_realtime"}
    assert failed + "_realtime" in caplog.text
    assert "sensitive-data" not in caplog.text


def _summary(client, line):
    return client.get("/v1/diagnoses/monitor-summary", params={
        "business_date": "20261219", "line": line})


def test_legacy_login_failure_and_shared_db_outage_are_different(monkeypatch):
    """登录失败时仍能读取，旧连接失败后两个条线同时受影响。"""
    with TestClient(app) as client:
        upstream = Mock()
        upstream.query_page.side_effect = dimple.DimpleError("login failed")
        monkeypatch.setattr(dimple, "load_dimple_config", lambda: {
            "enabled": True, "base_url": "https://example.invalid", "username": "test",
            "password": "test", "endpoints": [next(iter(dimple.ENDPOINTS))]})
        monkeypatch.setattr(dimple, "build_client", lambda cfg: upstream)
        result = dimple.run_realtime_collection(app.state.service)
        assert next(iter(result["endpoints"].values()))["fetch_errors"] == 1
        conn = Mock()
        conn.prepare.return_value.return_value = [("technical", "success", 2)]
        conn.prepare.return_value.column_names = ["category", "diag_status", "count"]
        open_db = Mock(return_value=conn)
        monkeypatch.setattr(db, "get_conn", open_db)
        assert _summary(client, "ficc").json()["total"] == 2
        open_db.side_effect = db.DatabaseUnavailable("private-details")
        for line in ("ficc", "metal"):
            response = _summary(client, line)
            assert response.status_code == 503 and "private-details" not in response.text
        assert upstream.query_page.call_count == 1
        monkeypatch.setattr(persist, "is_enabled", lambda: True)
        for source in ("iquant_log", "dimple_alarm"):
            assert persist.persist_diagnosis({"source": source}, {}, "scheduled") is False


def _configure(monkeypatch, platform):
    for key, value in dict(host=platform, port="5432", database="logs",
                           user="app", password="stub").items():
        monkeypatch.setenv(f"AIOPS_{platform.upper()}_STORE_{key.upper()}", value)


class _TestConnection:
    """以内存表执行实际查询和标注，模拟驱动接口，不用于生产。"""

    def __init__(self):
        self.database = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.database.execute(
            "CREATE TABLE aiops_diag_log (id INTEGER PRIMARY KEY, created_at, "
            "annot_status, correct_answer, annotator, annotated_at, "
            + ", ".join(diag_repo._INSERT_COLS) + ")")

    def prepare(self, sql):
        def run(*params):
            # 每个测试库仅新增一条定时记录，去重语法由仓储 SQL 专项测试覆盖。
            statement = sql.split(" ON DUPLICATE KEY UPDATE ")[0].replace("BEGIN READ ONLY", "BEGIN")
            cursor = self.database.execute(statement, {str(i): v for i, v in enumerate(params, 1)})
            run.column_names = [col[0] for col in cursor.description or []]
            return cursor
        return run

    def close(self):
        pass


@pytest.fixture
def stores(monkeypatch):
    stores = {name: _TestConnection() for name in ("iquant", "dimple")}
    for name in stores:
        _configure(monkeypatch, name)
    monkeypatch.setattr(db, "get_conn", lambda: pytest.fail("不应回退到旧连接"))
    monkeypatch.setattr(db, "open_gauss", lambda cfg: stores[cfg["host"]])
    monkeypatch.setattr(persist, "is_enabled", lambda: True)
    try:
        yield stores
    finally:
        for store in stores.values():
            store.database.close()


def _save(source, trigger="scheduled"):
    return persist.persist_diagnosis(
        {"source": source, "ldate": "20261219", "text": "test"},
        {"rule_res": {"class": "biz"}}, trigger)


@pytest.mark.parametrize("failed", ["dimple", "iquant"])
def test_split_store_crud_and_outage(stores, monkeypatch, failed):
    routes = {"dimple": ("metal", "dimple_alarm"), "iquant": ("ficc", "iquant_log")}
    healthy = "iquant" if failed == "dimple" else "dimple"
    line, source = routes[healthy]
    for _, origin in routes.values():
        assert _save(origin) is True
    with TestClient(app) as client:
        path = "/v1/diagnoses/1"
        for name, (_, origin) in routes.items():
            assert client.get(path, params={"platform": name}).json()["source"] == origin
        assert client.get(path).status_code == 422
        assert client.get("/v1/diagnoses").status_code == 422
        assert client.post(path + "/annotation", params={"platform": healthy},
                           json={"annotator": "tester", "annot_status": "correct"}).status_code == 200
        assert client.get(path, params={"platform": failed}).json()["annot_status"] is None

        def connect(cfg):
            if cfg["host"] == failed:
                raise db.DatabaseUnavailable("sensitive")
            return stores[cfg["host"]]

        monkeypatch.setattr(db, "open_gauss", connect)
        assert _summary(client, routes[failed][0]).status_code == 503
        assert _summary(client, line).json()["total"] == 1
        assert _save(routes[failed][1]) is False
        assert _save("iquant_manual" if healthy == "iquant" else "manual_dimple", "manual")
        items = client.get("/v1/diagnoses", params={"line": line, "realtime_only": True}).json()
        assert items["total"] == 1 and items["items"][0]["source"] == source
        assert items["items"][0]["annot_status"] == "correct"
        assert client.get("/v1/diagnoses/stats", params={"line": line}).json()["total"] == 2
        assert client.get(path, params={"platform": healthy}).json()["source"] == source
        assert client.get(path, params={"platform": failed}).status_code == 503


def test_partial_config_fails_closed_on_one_side(monkeypatch, stores):
    monkeypatch.delenv("AIOPS_IQUANT_STORE_PASSWORD")
    with TestClient(app) as client:
        assert _summary(client, "ficc").status_code == 503
        assert _save("iquant_log") is False
        assert _save("ftr_err") is True
        assert _summary(client, "metal").status_code == 200


def test_health_follows_platform_without_reusing_other_cache(monkeypatch, stores):
    from ai_ops.service import DiagnosticService

    monkeypatch.setattr(DiagnosticService, "_GAUSS_CACHE", {})

    def probe(address, timeout):
        if address[0] == "dimple":
            raise TimeoutError("sensitive")
        return nullcontext()

    monkeypatch.setattr("ai_ops.service.create_connection", probe)
    with TestClient(app) as client:
        for name, expected in (("dimple", "degraded"), ("iquant", "ok"), ("dimple", "degraded")):
            response = client.get("/healthz", params={"platform": name})
            assert response.json()["status"] == expected
            assert "sensitive" not in response.text


def test_iquant_only_override_does_not_load_unavailable_legacy_db(monkeypatch):
    _configure(monkeypatch, "iquant")
    store = _TestConnection()
    legacy = Mock(side_effect=db.DatabaseUnavailable("offline"))
    monkeypatch.setattr(db, "get_conn", legacy)
    monkeypatch.setattr(db, "open_gauss", lambda cfg: store)
    monkeypatch.setattr(persist, "is_enabled", lambda: True)
    try:
        assert _save("iquant_day_abnormal_event") is True
        assert diag_repo.list_logs(line="ficc", realtime_only=True)["total"] == 1
        assert diag_repo.stats(line="ficc")["total"] == 1
        legacy.assert_not_called()
        assert _save("dimple_alarm") is False
        with pytest.raises(db.DatabaseUnavailable):
            diag_repo.list_logs(line="metal")
        assert legacy.call_count == 2
        # 模拟旧表里带有另一平台的数据，读写都要受来源约束。
        store.database.execute("UPDATE aiops_diag_log SET source = 'ftr_err'")
        assert diag_repo.get_log(1, platform="iquant") is None
        assert diag_repo.update_annotation(1, "correct", "", "test", platform="iquant") == 0
    finally:
        store.database.close()
