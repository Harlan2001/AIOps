"""离线比对 HTTP 契约。普通测试只读，避免将意外破坏写成新的基线。"""

import json
from pathlib import Path

from ai_ops.api import app

SNAPSHOT = Path(__file__).resolve().parents[1] / "snapshots" / "openapi.json"


def test_openapi_contract():
    # 只生成 OpenAPI，不进入 lifespan，不启动定时采集。
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert app.openapi() == expected, "接口定义已变化，请核对前端兼容性及 HTTP 接口参考后再更新快照"


def test_inspection_success_schemas_are_explicit():
    routes = app.openapi()["paths"]
    schemas = [route["responses"]["200"]["content"]["application/json"]["schema"]
               for path, methods in routes.items() if path.startswith("/v1/inspections")
               for route in methods.values()]
    assert len(schemas) >= 11
    assert all("$ref" in schema or "anyOf" in schema for schema in schemas)
