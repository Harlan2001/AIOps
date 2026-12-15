# -*- coding: utf-8 -*-
"""三份 YAML 配置的统一加载入口。

约定：
- 仓库只跟踪 config/*.example，真实 yaml 不入库，由挂载或环境变量注入；
- 字段级环境变量覆盖（AIOPS_<域>_<字段>），供 Docker Compose 注入密钥；
- llm / kb 配置缺失时返回 {}（静默降级语义由调用方保持）；
- db 配置只在真正连库时才要求存在，缺失给出明确的复制指引。
"""
import os

import yaml

from . import paths
from .windows_secrets import read_dpapi_secret

_ENV_PREFIX = {
    "db": "AIOPS_DB_",
    "llm": "AIOPS_LLM_",
    "kb": "AIOPS_KB_",
    "store": "AIOPS_STORE_",
    "schedule": "AIOPS_SCHEDULE_",
    "dimple": "AIOPS_DIMPLE_",
    "iquant": "AIOPS_IQUANT_",
    "iquant_log": "AIOPS_IQUANT_LOG_",
    "iquant_probe": "AIOPS_IQUANT_PROBE_",
    "iquant_preopen": "AIOPS_IQUANT_PREOPEN_",
    "iquant_bis_db": "AIOPS_IQUANT_BIS_DB_",
    "iquant_risk_db": "AIOPS_IQUANT_RISK_DB_",
    "iquant_core_db": "AIOPS_IQUANT_CORE_DB_",
}

# 允许被环境变量覆盖的字段（值为环境变量后缀，统一大写下划线）
_OVERRIDES = {
    "db": {"user": "USER", "password": "PASSWORD", "host": "HOST",
           "port": "PORT", "database": "DATABASE"},
    "llm": {"enabled": "ENABLED", "base_url": "BASE_URL", "api_key": "API_KEY",
            "model": "MODEL", "timeout": "TIMEOUT",
            "allow_escalation": "ALLOW_ESCALATION"},
    "kb": {"enabled": "ENABLED", "kb_root": "ROOT", "audience": "AUDIENCE",
           "baseline": "BASELINE", "top": "TOP", "execute_kb_sql": "EXECUTE_SQL"},
    "store": {"enabled": "ENABLED", "table": "TABLE"},
    "schedule": {"enabled": "ENABLED", "cron": "CRON",
                 "interval_minutes": "INTERVAL_MINUTES",
                 "lookback_days": "LOOKBACK_DAYS", "batch_size": "BATCH_SIZE"},
    "dimple": {"enabled": "ENABLED", "base_url": "BASE_URL",
               "username": "USERNAME", "password": "PASSWORD",
               "client_id": "CLIENT_ID", "client_secret": "CLIENT_SECRET",
               "timeout": "TIMEOUT", "interval_minutes": "INTERVAL_MINUTES",
               "page_size": "PAGE_SIZE", "max_pages": "MAX_PAGES",
               "recent_keep": "RECENT_KEEP"},
    "iquant": {"enabled": "ENABLED", "base_url": "BASE_URL",
               "username": "USERNAME", "password": "PASSWORD",
               "client_id": "CLIENT_ID", "client_secret": "CLIENT_SECRET",
               "timeout": "TIMEOUT", "interval_minutes": "INTERVAL_MINUTES",
               "page_size": "PAGE_SIZE", "max_pages": "MAX_PAGES",
               "handle_closed": "HANDLE_CLOSED"},
    # files/include_levels 为列表，通过 YAML 配置，不做环境变量覆盖；
    # 敏感口令建议走环境变量 AIOPS_IQUANT_LOG_PASSWORD。
    "iquant_log": {"enabled": "ENABLED", "host": "HOST", "port": "PORT",
                   "username": "USERNAME", "password": "PASSWORD",
                   "key_filename": "KEY_FILENAME", "timeout": "TIMEOUT",
                   "interval_minutes": "INTERVAL_MINUTES",
                   "service_name": "SERVICE_NAME",
                   "max_bytes_per_run": "MAX_BYTES_PER_RUN",
                   "archive_file": "ARCHIVE_FILE", "risk_archive_file": "RISK_ARCHIVE_FILE",
                   "gateway_archive_file": "GATEWAY_ARCHIVE_FILE", "bis_live_file": "BIS_LIVE_FILE",
                   "risk_live_file": "RISK_LIVE_FILE", "gateway_live_file": "GATEWAY_LIVE_FILE",
                   "parameter_evidence_file": "PARAMETER_EVIDENCE_FILE",
                   "clear_curve_evidence_file": "CLEAR_CURVE_EVIDENCE_FILE"},
    # 主动探测：targets/ready_markers 等列表与结构走 YAML，口令走环境变量。
    "iquant_probe": {"enabled": "ENABLED", "interval_minutes": "INTERVAL_MINUTES",
                     "timeout": "TIMEOUT", "init_window_seconds": "INIT_WINDOW_SECONDS",
                     "log_tail_bytes": "LOG_TAIL_BYTES"},
    # 开盘前检查：targets/critical_components/required_tasks 走 YAML，check_time 为字符串。
    "iquant_preopen": {"enabled": "ENABLED", "check_time": "CHECK_TIME",
                       "http_timeout_seconds": "HTTP_TIMEOUT_SECONDS",
                       "session_log_window_minutes": "SESSION_LOG_WINDOW_MINUTES"},
    "iquant_bis_db": {"enabled": "ENABLED", "user": "USER", "password": "PASSWORD",
                      "host": "HOST", "port": "PORT", "database": "DATABASE",
                      "environment": "ENVIRONMENT", "schema": "SCHEMA"},
    "iquant_risk_db": {"enabled": "ENABLED", "user": "USER", "password": "PASSWORD",
                       "host": "HOST", "port": "PORT", "database": "DATABASE", "environment": "ENVIRONMENT"},
    "iquant_core_db": {},
}

_BOOL = {"enabled", "execute_kb_sql", "allow_escalation", "handle_closed"}
_INT = {"timeout", "top", "port", "interval_minutes",
        "lookback_days", "batch_size", "page_size",
        "max_pages", "recent_keep", "max_bytes_per_run",
        "init_window_seconds", "log_tail_bytes", "http_timeout_seconds",
        "session_log_window_minutes"}


def _coerce(key, value):
    if key in _BOOL:
        return str(value).strip().lower() in ("1", "true", "yes", "on")
    if key in _INT:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    return value


def _load_yaml(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}


def load_config(name, *, required=False):
    """加载 config/<name>.yaml 并叠加环境变量覆盖。"""
    cfg = _load_yaml(paths.config_file(name))
    prefix = _ENV_PREFIX[name]
    for key, suffix in _OVERRIDES[name].items():
        env_key = prefix + suffix
        if os.environ.get(env_key):
            value = _coerce(key, os.environ[env_key])
            if value is not None:
                cfg[key] = value
    if required and not cfg:
        example = paths.config_file(name + ".example")
        raise FileNotFoundError(
            "缺少配置 %s；请复制模板：%s -> %s（或用 %s* 环境变量注入）"
            % (paths.config_file(name), example.name,
               paths.config_file(name).name, prefix))
    if (name == "iquant_risk_db" and cfg.get("enabled") is True
            and not cfg.get("password") and cfg.get("password_dpapi_file")):
        try:
            cfg["password"] = read_dpapi_secret(cfg["password_dpapi_file"])
        except (OSError, ValueError, TypeError):
            cfg["password"] = ""
    return cfg
