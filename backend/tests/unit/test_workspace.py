"""使用脱敏账号替身验证 HTTP 边界，无外部连接。"""

from fastapi.testclient import TestClient

from ai_ops.api import app
from ai_ops.application import access, archive, patrol


def test_workspace(monkeypatch):
    monkeypatch.setenv("AIOPS_WORKSPACE_ENABLED", "true")
    actor = dict(id=1, name="operator", is_admin=False, must_change=True, scopes={"dimple": (1, 1)})
    monkeypatch.setattr(access, "lookup", lambda _: actor)
    monkeypatch.setattr(archive, "recent", lambda uid, scope: [uid, *scope])
    client = TestClient(app, client=("127.0.0.1", 1234), base_url="http://localhost")
    url = "/v1/workspace/threads?platform="
    assert client.get(url + "dimple").status_code == 403
    actor["must_change"] = False
    assert client.get(url + "dimple").json() == [1, 1, 1]
    assert client.get(url + "iquant").status_code == 403
    monkeypatch.setattr(patrol, "notices", lambda env: {"environment": env})
    assert client.get("/v1/operations/notices?platform=iquant").status_code == 403
    result = client.get("/v1/operations/notices?platform=dimple&env=99")
    assert result.json() == {"platform": "dimple", "environment": 1}
    assert client.get("/v1/diagnoses?line=ficc&platform=dimple").status_code == 403
    assert client.get("/v1/iquant/status?platform=dimple").status_code == 403
    assert client.get(url + "dimple", headers={"origin": "http://example.org"}).status_code == 403
    assert client.get(url + "dimple", headers={"x-workspace-user": "old"}).status_code == 401
    assert (
        client.post("/v1/diagnose?platform=dimple", json={"platform": "iquant"}).status_code == 403
    )


def test_archive():
    assert archive.clean({"token": "x", "draft": {}, "result": "password=example"}) == {
        "result": "[敏感字段已隐藏]"
    }
    h = access.encode("example")
    assert access.matches("example", h) and not access.matches("other", h)
