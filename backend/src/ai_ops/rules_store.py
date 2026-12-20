# -*- coding: utf-8 -*-
"""规则包加载：包内基线 + 外挂发布目录（AIOPS_RULES_DIR）双层来源。

合并语义（必须保持确定性，支撑未来工作台"提交-审核-发布"）：
- runbook 正文 YAML：外挂同名文件整体覆盖包内基线；
- 类型注册表 errors.yaml：types 数组按 id 合并——外挂同 id 整条替换、
  新 id 追加到基线之后（只放外挂注册表不会丢基线类型）；
- noise_rules.yaml：noise_contains 数组去重追加；
- synonyms.yaml：synonyms 按类型 id 合并——外挂同 id 短语列表整体替换，新 id 追加；
- 外挂目录不存在时行为与纯包内基线完全一致。
"""
import os
import re
from importlib.resources import files

import yaml

_PKG_FILES = files("ai_ops.assets.rules")

# runbook queries 里的 SQL 必须严格只读：仅允许 SELECT，禁止任何写操作或子句注入。
_READONLY_SQL_RE = re.compile(r"^\s*SELECT\b", re.IGNORECASE)
_WRITE_SQL_RE = re.compile(
    r"\b(insert|update|delete|merge|create|drop|alter|truncate|grant|revoke|lock|comment)\b",
    re.IGNORECASE,
)
_INJECTION_RE = re.compile(r";|--|/\*", re.IGNORECASE)


def external_dir():
    """外挂规则目录；未设置或目录不存在时返回 None。"""
    path = os.environ.get("AIOPS_RULES_DIR", "")
    return path if path and os.path.isdir(path) else None


def _pkg_yaml(rel):
    with _PKG_FILES.joinpath(*rel.split("/")).open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _ext_yaml(rel):
    root = external_dir()
    if not root:
        return None
    path = os.path.join(root, *rel.split("/"))
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _merge_types(base, extra):
    """types 按 id 合并：同 id 替换（位置不变），新 id 追加。"""
    by_id = {t.get("id"): t for t in base}
    for t in extra:
        by_id[t.get("id")] = t
    return list(by_id.values())


def load_registries(*, include_iquant_logs=True):
    """返回 (types, noise_contains)，已合并外挂覆盖层。"""
    errors = _pkg_yaml("errors.yaml") or {}
    noise = _pkg_yaml("noise_rules.yaml") or {}
    types = list(errors.get("types", []))
    noise_kw = list(noise.get("noise_contains", []))

    # 包内 iQuant 事中风控专用类型（与基线 errors 合并，同 id 可被外挂覆盖）
    iquant = _pkg_yaml("iquant_errors.yaml") or {}
    if iquant.get("types"):
        types = _merge_types(types, iquant.get("types", []))

    # 包内 iQuant 运行日志技术报错类型
    iquant_log = (_pkg_yaml("iquant_log_errors.yaml") or {}) if include_iquant_logs else {}
    if iquant_log.get("types"):
        types = _merge_types(types, iquant_log.get("types", []))

    ext_errors = _ext_yaml("errors.yaml")
    if ext_errors:
        types = _merge_types(types, ext_errors.get("types", []))
    ext_iquant = _ext_yaml("iquant_errors.yaml")
    if ext_iquant:
        types = _merge_types(types, ext_iquant.get("types", []))
    ext_iquant_log = _ext_yaml("iquant_log_errors.yaml") if include_iquant_logs else None
    if ext_iquant_log:
        types = _merge_types(types, ext_iquant_log.get("types", []))
    ext_noise = _ext_yaml("noise_rules.yaml")
    if ext_noise:
        for kw in ext_noise.get("noise_contains", []):
            if kw not in noise_kw:
                noise_kw.append(kw)
    return types, noise_kw


def load_iquant_log_types():
    """技术日志规则单独加载，避免参与业务报错及事中风控的匹配。"""
    base = _pkg_yaml("iquant_log_errors.yaml") or {}
    override = _ext_yaml("iquant_log_errors.yaml") or {}
    return _merge_types(base.get("types", []), override.get("types", []))


def load_synonyms():
    """返回 {类型 id: [口语短语...]}；外挂同 id 列表整体覆盖，新 id 追加。"""
    data = _pkg_yaml("synonyms.yaml") or {}
    out = {k: list(v or []) for k, v in (data.get("synonyms") or {}).items()}
    ext = _ext_yaml("synonyms.yaml")
    if ext:
        for type_id, phrases in (ext.get("synonyms") or {}).items():
            out[type_id] = list(phrases or [])
    return out


def load_runbook(name):
    """加载 runbook 正文；外挂 runbooks/<name>.yaml 优先。"""
    rel = "runbooks/%s.yaml" % name
    data = _ext_yaml(rel)
    if data is None:
        data = _pkg_yaml(rel)
    _assert_queries_readonly(name, data)
    return data


def _assert_queries_readonly(name, data):
    """校验 runbook finding.queries 里的 SQL 严格只读，加载期即拦截写操作。"""
    queries = ((data or {}).get("finding") or {}).get("queries") or []
    for q in queries:
        sql = q.get("sql", "")
        if not sql:
            continue
        if not _READONLY_SQL_RE.match(sql):
            raise ValueError(f"runbook {name} SQL {q.get('id')}: 必须以 SELECT 开头（仅允许只读查询）")
        if _WRITE_SQL_RE.search(sql) or _INJECTION_RE.search(sql):
            raise ValueError(f"runbook {name} SQL {q.get('id')}: 含写操作或注入字符，仅允许纯 SELECT")
