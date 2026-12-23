"""检查源码的显式导入，不执行应用入口或依赖现场配置。"""

import ast
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "src" / "ai_ops"
HTTP_MODULES = {"api", "api_workspace", "api_operations", "api_models", "inspection_responses"}


def _imports(path):
    package = ".".join(path.parent.relative_to(ROOT.parent).parts)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
        if isinstance(node, ast.Import):
            for name in node.names:
                yield node.lineno, name.name
        elif isinstance(node, ast.ImportFrom):
            parent = resolve_name("." * node.level + (node.module or ""), package)
            for name in node.names:
                yield node.lineno, f"{parent}.{name.name}"


def test_dependency_direction():
    violations = []
    for path in ROOT.rglob("*.py"):
        relative = path.relative_to(ROOT)
        layer = relative.with_suffix("").parts[0]
        if layer in HTTP_MODULES:
            continue
        forbidden = HTTP_MODULES.copy()
        if layer in {"engine", "store", "iquant", "dimple", "kb", "llm"}:
            forbidden.add("application")
        if layer == "iquant":
            # 平台只读快照现在由 store.readonly 提供。
            forbidden.update({"engine", "dimple"})
        if layer == "dimple":
            forbidden.add("iquant")
        for line, target in _imports(path):
            parts = target.split(".")
            if len(parts) >= 2 and parts[0] == "ai_ops" and parts[1] in forbidden:
                violations.append(f"{relative}:{line} -> {target}")
    assert not violations, "\\n".join(violations)


def test_dimple_filters_share_registered_sources():
    from ai_ops.dimple import collector
    from ai_ops.store import diag_repo

    assert collector.BUSINESS_ENDPOINTS == diag_repo.BUSINESS_SOURCES
    assert collector.BUSINESS_ENDPOINTS <= collector.ENDPOINTS.keys()
    for key in collector.BUSINESS_ENDPOINTS:
        assert not collector.is_anomaly(key, {})
    for value in diag_repo.QUOTA_OVER_TOKENS:
        assert collector.is_anomaly("dimple_quota_and_limit", {"ifOver": value})
    assert not collector.is_anomaly("dimple_quota_and_limit", {"ifOver": False})
