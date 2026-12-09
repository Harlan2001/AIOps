# -*- coding: utf-8 -*-
"""规则包双层来源与合并语义：包内基线 + AIOPS_RULES_DIR 外挂覆盖。"""
import pathlib

import yaml

from ai_ops import rules_store

# 基线类型 ID 以包内 errors.yaml 为准（20 类型，随文件演进），
# 测试不再硬编码旧 3 类型，避免类型扩展时误报回归。
_PKG = pathlib.Path(rules_store.__file__).parent / "assets" / "rules"
# 基线类型 = 通用 errors.yaml + iQuant 事中风控 iquant_errors.yaml
# + iQuant 日志技术报错 iquant_log_errors.yaml，与 load_registries 合并顺序一致
BASE_TYPE_IDS = [
    t["id"]
    for _name in ("errors.yaml", "iquant_errors.yaml", "iquant_log_errors.yaml")
    for t in yaml.safe_load((_PKG / _name).read_text(encoding="utf-8"))["types"]]


def test_baseline_registries():
    types, noise = rules_store.load_registries()
    assert [t["id"] for t in types] == BASE_TYPE_IDS
    assert noise and all(isinstance(k, str) for k in noise)
    rb = rules_store.load_runbook("rb_position")
    assert isinstance(rb, dict) and rb.get("steps")


def test_external_dir_default_empty(monkeypatch):
    monkeypatch.delenv("AIOPS_RULES_DIR", raising=False)
    assert rules_store.external_dir() is None


def test_overlay_types_same_id_replace_keeps_position_new_appends(tmp_path, monkeypatch):
    (tmp_path / "runbooks").mkdir()
    (tmp_path / "errors.yaml").write_text(
        "types:\n"
        "  - id: settle_price_not_found\n"
        "    title: 被外挂替换的标题\n"
        "    keywords: [\"结算价不存在\"]\n"
        "    runbook: rb_settle_price\n"
        "  - id: brand_new_type\n"
        "    title: 外挂新增类型\n"
        "    keywords: [\"不存在的新症状\"]\n"
        "    runbook: rb_settle_price\n",
        encoding="utf-8")
    monkeypatch.setenv("AIOPS_RULES_DIR", str(tmp_path))

    types, _ = rules_store.load_registries()
    by_id = {t["id"]: t for t in types}
    # 同 id 替换且位置不变；基线其余类型不丢；新 id 追加在最后
    assert [t["id"] for t in types] == BASE_TYPE_IDS + ["brand_new_type"]
    assert by_id["settle_price_not_found"]["title"] == "被外挂替换的标题"


def test_overlay_noise_dedup_append(tmp_path, monkeypatch):
    base_types, base_noise = rules_store.load_registries()
    (tmp_path / "noise_rules.yaml").write_text(
        "noise_contains:\n  - %r\n  - \"__全新噪音关键词__\"\n" % base_noise[0],
        encoding="utf-8")
    monkeypatch.setenv("AIOPS_RULES_DIR", str(tmp_path))

    _, noise = rules_store.load_registries()
    assert "__全新噪音关键词__" in noise
    assert len(noise) == len(base_noise) + 1  # 基线词去重不重复追加


def test_overlay_synonyms_same_id_replace_new_appends(tmp_path, monkeypatch):
    base = rules_store.load_synonyms()
    type_id = next(iter(base))
    (tmp_path / "synonyms.yaml").write_text(
        "synonyms:\n"
        "  %s: [\"外挂替换说法\"]\n"
        "  brand_new_type: [\"外挂新增说法\"]\n" % type_id,
        encoding="utf-8")
    monkeypatch.setenv("AIOPS_RULES_DIR", str(tmp_path))

    merged = rules_store.load_synonyms()
    assert merged[type_id] == ["外挂替换说法"]
    assert merged["brand_new_type"] == ["外挂新增说法"]


def test_overlay_runbook_file_overrides_package(tmp_path, monkeypatch):
    rb_dir = tmp_path / "runbooks"
    rb_dir.mkdir()
    (rb_dir / "rb_settle_price.yaml").write_text(
        "id: rb_settle_price\noverlay_marker: true\nsteps: []\n", encoding="utf-8")
    monkeypatch.setenv("AIOPS_RULES_DIR", str(tmp_path))

    rb = rules_store.load_runbook("rb_settle_price")
    assert rb.get("overlay_marker") is True and rb["steps"] == []


def test_overlay_dir_missing_equals_baseline(tmp_path, monkeypatch):
    monkeypatch.delenv("AIOPS_RULES_DIR", raising=False)
    base_types, base_noise = rules_store.load_registries()
    monkeypatch.setenv("AIOPS_RULES_DIR", str(tmp_path / "not-exist"))
    types, noise = rules_store.load_registries()
    assert [t["id"] for t in types] == [t["id"] for t in base_types]
    assert noise == base_noise
