"""以本地内存表执行关注查询，工作台会话和审计使用测试替身。"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient

from ai_ops import api_workspace
from ai_ops.api import app
from ai_ops.application import observations as obs
from ai_ops.store import observations as repo

PATH = "/v1/operations/watchlist?platform=iquant"
GROUP = "a" * 64
SERVICE = dict(service="mds", active=True)


@pytest.fixture
def client(monkeypatch):
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.row_factory = lambda cur, row: dict(zip([d[0] for d in cur.description], row))
    db.executescript("""
        CREATE TABLE aiops_monitor_watch(owner,env,service,group_key,example_id,
            PRIMARY KEY(owner,env,service,group_key));
        CREATE TABLE aiops_sample(id,env,day,checked,details,added);
        CREATE TABLE aiops_observation(id,env,day,service,group_key,occurred,summary,collected,trace);
    """)
    for i, (env, service, key) in enumerate(
        [(10, "mds", GROUP), (10, "mds", "b" * 64), (20, "mds", GROUP), (10, "bis", GROUP)]
    ):
        db.execute(
            "INSERT INTO aiops_observation VALUES(?,?,'2026-12-24',?,?,'09:10','sample','09:11',NULL)",
            (i, env, service, key),
        )
    details = [
        {"name": "mds", "count": 2},
        {"name": "zero", "count": 0},
        {"name": "mixed", "count": 0},
        {"name": "mixed", "state": "读取失败"},
    ]
    db.execute(
        "INSERT INTO aiops_sample VALUES(1,10,'2026-12-24','09:12',?,3)", (json.dumps(details),)
    )

    class Cursor:
        def execute(self, sql, args):
            # 只转换参数占位符和 MySQL 的重复键写法。
            sql = sql.replace("ON DUPLICATE KEY UPDATE", "ON CONFLICT DO UPDATE SET")
            values = tuple(arg.isoformat() if isinstance(arg, date) else arg for arg in args)
            self.results = db.execute(sql.replace("%s", "?"), values)

        def fetchone(self):
            return self.results.fetchone()

        def fetchall(self):
            return self.results.fetchall()

    @contextmanager
    def transaction():
        with db:
            yield Cursor()

    def lookup(token):
        if token in ("alice", "bob"):
            scopes = {"iquant": (1, 10)}
            if token == "alice":
                scopes["dimple"] = (2, 20)
            return dict(
                id=1 if token == "alice" else 2, name=token, scopes=scopes, must_change=False
            )

    monkeypatch.setattr(obs, "now", lambda: datetime(2026, 12, 24, 10))
    monkeypatch.setattr(repo, "transaction", transaction)
    monkeypatch.setattr(repo, "audit", lambda *args: None)
    monkeypatch.setattr(api_workspace, "record_request", lambda *args: None)
    monkeypatch.setattr(api_workspace.access, "enabled", lambda: True)
    monkeypatch.setattr(api_workspace.access, "lookup", lookup)
    api = TestClient(app, base_url="http://localhost", client=("127.0.0.1", 1234))
    api.cookies.set(api_workspace.COOKIE, "alice")
    yield api
    api.close()
    db.close()


def test_user_and_environment_isolation(client):
    other = PATH.replace("iquant", "dimple")
    for url in [PATH, PATH, other]:
        assert client.post(url, json=SERVICE).status_code == 200
    assert len(client.get(PATH).json()["items"]) == 1
    client.cookies.set(api_workspace.COOKIE, "bob")
    assert client.get(PATH).json()["items"] == []
    assert client.post(PATH, json=SERVICE).status_code == 200
    assert client.post(PATH, json=dict(SERVICE, active=False)).status_code == 200
    assert client.get(PATH).json()["items"] == []
    client.cookies.set(api_workspace.COOKIE, "alice")
    assert client.get(PATH).json()["items"][0]["total"] == 2
    assert client.post(PATH, json=dict(SERVICE, active=False)).status_code == 200
    assert client.get(other).json()["items"][0]["total"] == 1


def test_watchlist_and_overview_hourly_buckets(client):
    assert client.post(PATH, json=SERVICE).status_code == 200
    watch_data = client.get(PATH).json()
    assert watch_data["hourly"] == [{"service": "mds", "hour": "09", "total": 2}]
    sample_data = client.get(PATH.replace("watchlist", "sample")).json()
    assert sample_data["hourly"] == [
        {"service": "bis", "hour": "09", "total": 1},
        {"service": "mds", "hour": "09", "total": 2},
    ]


def test_group_and_service_are_separate(client, monkeypatch):
    assert client.post(PATH, json=dict(SERVICE, group_key="f" * 64)).status_code == 404
    for body in (SERVICE, dict(SERVICE, group_key=GROUP)):
        assert client.post(PATH, json=body).status_code == 200
    rows = client.get(PATH).json()["items"]
    assert {row["group_key"]: row["total"] for row in rows} == {"": 2, GROUP: 1}
    events = PATH.replace("watchlist", "events")
    assert client.get(events).status_code == 422
    assert len(client.get(events + "&service=mds").json()) == 2
    assert len(client.get(events + "&service=mds&group=" + GROUP).json()) == 1
    assert len(client.get(events + "&group=" + GROUP).json()) == 2
    monkeypatch.setattr(obs, "now", lambda: datetime(2026, 12, 25, 10))
    rows = client.get(PATH).json()["items"]
    assert all(row["total"] is None for row in rows)
    assert next(row for row in rows if row["group_key"])["example"] == "sample"
    assert client.post(PATH, json=dict(SERVICE, group_key=GROUP, active=False)).status_code == 200


def test_unavailable_is_not_zero(client):
    for service in ("zero", "mixed", "unknown"):
        assert client.post(PATH, json=dict(SERVICE, service=service)).status_code == 200
    assert {r["service"]: r["total"] for r in client.get(PATH).json()["items"]} == {
        "zero": 0,
        "mixed": None,
        "unknown": None,
    }


def test_session_is_authoritative(client):
    for extra in ({"owner": 2}, {"env": 20}, {"group_key": "invalid"}, {"service": " "}):
        assert client.post(PATH, json={**SERVICE, **extra}).status_code == 422
    client.cookies.set(api_workspace.COOKIE, "bob")
    assert client.get(PATH, headers={"X-Workspace-User": "alice"}).status_code == 401
    assert client.post(PATH.replace("iquant", "dimple"), json=SERVICE).status_code == 403
    client.cookies.clear()
    assert client.get(PATH).status_code == 401
