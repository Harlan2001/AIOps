# -*- coding: utf-8 -*-
"""后端配置入口。非空进程变量优先于项目 .env，再回退到原 YAML 和模块默认值。"""
import os
from functools import lru_cache

import yaml
from dotenv import dotenv_values

from . import paths
from .windows_secrets import read_dpapi_secret

_ENV_PREFIX = {
    "db": "AIOPS_DB_",
    "mysql": "AIOPS_MYSQL_",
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
    "iquant_bond_db": "AIOPS_IQUANT_BOND_DB_",
    "iquant_core_db": "AIOPS_IQUANT_CORE_DB_",
}

_IQUANT_READ_DB = {"enabled": "ENABLED", "user": "USER", "password": "PASSWORD",
                   "password_dpapi_file": "PASSWORD_DPAPI_FILE", "host": "HOST",
                   "port": "PORT", "database": "DATABASE", "environment": "ENVIRONMENT"}

# 允许被环境变量覆盖的字段（值为环境变量后缀，统一大写下划线）
_OVERRIDES = {
    "db": {"user": "USER", "password": "PASSWORD", "host": "HOST",
           "port": "PORT", "database": "DATABASE"},
    "mysql": {"user": "USER", "password": "PASSWORD", "host": "HOST",
              "port": "PORT", "database": "DATABASE",
              "password_dpapi_file": "PASSWORD_DPAPI_FILE"},
    "llm": {"enabled": "ENABLED", "base_url": "BASE_URL", "api_key": "API_KEY",
            "model": "MODEL", "timeout": "TIMEOUT",
            "allow_escalation": "ALLOW_ESCALATION"},
    "kb": {"enabled": "ENABLED", "kb_root": "ROOT", "audience": "AUDIENCE",
           "baseline": "BASELINE", "top": "TOP", "execute_kb_sql": "EXECUTE_SQL"},
    "store": {"enabled": "ENABLED", "table": "TABLE", "read_only": "READ_ONLY"},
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
    "iquant_risk_db": _IQUANT_READ_DB,
    "iquant_bond_db": _IQUANT_READ_DB,
    "iquant_core_db": {},
}

_BOOL = {"enabled", "read_only", "execute_kb_sql", "allow_escalation", "handle_closed"}
_INT = {"timeout", "top", "port", "interval_minutes",
        "lookback_days", "batch_size", "page_size",
        "max_pages", "recent_keep", "max_bytes_per_run",
        "init_window_seconds", "log_tail_bytes", "http_timeout_seconds",
        "session_log_window_minutes"}


@lru_cache(maxsize=1)
def _env_file(root):
    """每个进程首次使用时读取一次，避免轮询时重复读盘或修改进程环境。"""
    return dotenv_values(root / ".env", encoding="utf-8-sig", interpolate=False)


def _setting(name):
    value = os.environ.get(name)
    # 独立配置目录常用于离线测试和隔离部署，不能混入开发机的真实凭据。
    if not value and paths.REPO_ROOT and not os.environ.get("AIOPS_CONFIG_DIR"):
        value = _env_file(paths.REPO_ROOT).get(name)
    return value


def diagnostic_settings(platform):
    """仅用于既有诊断表。独立连接必须整组提供，不能从业务库拼接账号或地址。"""
    if platform not in ("iquant", "dimple"):
        raise ValueError("未知诊断平台")
    prefix = f"AIOPS_{platform.upper()}_STORE_"
    return {key: _setting(prefix + key.upper()) for key in _OVERRIDES["db"]}


def diagnostic_db(platform):
    """全部留空才沿用部署原有连接。显式配置错误时只让该平台失败。"""
    cfg = diagnostic_settings(platform)
    if not any(cfg.values()):
        return None
    if not all(str(value or "").strip() for value in cfg.values()):
        raise ValueError(f"{platform} 诊断库连接配置不完整")
    cfg["port"] = int(cfg["port"])
    if not 1 <= cfg["port"] <= 65535:
        raise ValueError(f"{platform} 诊断库端口无效")
    return cfg


def _coerce(key, value, env_key):
    if key in _BOOL:
        flag = value.strip().lower()
        if flag in ("1", "true", "yes", "on"):
            return True
        if flag in ("0", "false", "no", "off"):
            return False
        raise ValueError(f"{env_key} 需要布尔值 true 或 false")
    if key in _INT:
        try:
            return int(value)
        except ValueError:
            raise ValueError(f"{env_key} 需要整数") from None
    return value


def _mysql_settings(cfg, required):
    """应用库不复用 GaussDB，也不从旧 YAML 推测连接目标。此处不建立连接。"""
    if not cfg and not required:
        return {}
    cfg.setdefault("port", 3306)
    cfg.setdefault("database", "error_kb")
    if cfg["database"] != "error_kb":
        raise ValueError("AIOPS_MYSQL_DATABASE 仅允许 error_kb")
    if not 1 <= cfg["port"] <= 65535:
        raise ValueError("AIOPS_MYSQL_PORT 必须在 1 至 65535 之间")
    # 只把解密后的标准连接参数传给驱动，不传本地文件路径。
    secret_file = cfg.pop("password_dpapi_file", None)
    if secret_file and not cfg.get("password") and cfg.get("host") and cfg.get("user"):
        try:
            cfg["password"] = read_dpapi_secret(secret_file)
        except (OSError, ValueError, TypeError):
            if required:
                raise ValueError("无法解锁 AIOPS_MYSQL_PASSWORD_DPAPI_FILE") from None
            return {}
    missing = [f"AIOPS_MYSQL_{key.upper()}" for key in ("host", "user", "password")
               if not cfg.get(key, "").strip()]
    if missing:
        if required:
            raise ValueError("应用库缺少配置：" + "、".join(missing))
        return {}
    return cfg


def futures_inspection_enabled():
    """未明确授权读取期货明细时，巡检页面不主动连接业务库。"""
    key = "AIOPS_DIMPLE_FUTURES_ENABLED"
    return _coerce("enabled", _setting(key) or "false", key)


def bond_inspection_enabled():
    """没有显式开启时，普通巡检请求不访问现券库。"""
    key = "AIOPS_IQUANT_BOND_DB_ENABLED"
    return _coerce("enabled", _setting(key) or "false", key)


# 只允许已登记的成对凭据，禁止配置文件任意指定进程环境变量名。
_SSH_CREDENTIALS = {"IQUANT_TEST_SSH": "AIOPS_IQUANT_TEST_SSH_"}


def _resolve_ssh(settings):
    """显式选择共享账号时必须整组可用，避免混搭新账号和旧密码。"""
    ref = settings.pop("credential_ref")
    if not isinstance(ref, str) or ref not in _SSH_CREDENTIALS:
        raise ValueError("未登记的 SSH credential_ref")
    if any(settings.get(k) for k in ("username", "password", "key_filename")):
        raise ValueError("credential_ref 不能和同一层的 SSH 账号、密码或私钥混用")
    prefix = _SSH_CREDENTIALS[ref]
    user, password = _setting(prefix + "USER"), _setting(prefix + "PASSWORD")
    if not user or not password:
        raise ValueError(f"共享 SSH 凭据需要 {prefix}USER 和 {prefix}PASSWORD")
    settings.update(username=user, password=password)


def _ssh_defaults(name, cfg):
    """只有明确引用的 SSH 配置使用共享凭据；不同账号不能继承共享密码。"""
    if name == "iquant_preopen":
        defaults, targets = cfg.get("ssh_defaults"), cfg.get("channels")
        keys = ("ssh_username", "ssh_password", "ssh_key")
    elif name in ("iquant_probe", "iquant_log"):
        targets = cfg.get("targets")
        defaults = cfg if name == "iquant_log" and not targets else cfg.get("defaults")
        keys = ("username", "password", "key_filename")
    else:
        return
    if not defaults or "credential_ref" not in defaults:
        return
    # 部分采集器会用显式空值覆盖默认值，因此空字段也应移除。
    if any(key in target for target in targets or [] for key in (*keys, "credential_ref")):
        raise ValueError("共享 SSH 凭据不能与单独的目标凭据混用，请按账号分组")
    _resolve_ssh(defaults)


def _load_yaml(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}


def load_config(name, *, required=False):
    """仅加载调用者所需的配置域，避免未使用的可选服务影响纯规则诊断。"""
    prefix = _ENV_PREFIX[name]
    cfg = {} if name in ("mysql", "iquant_bond_db") else _load_yaml(paths.config_file(name))
    # 显式选择本地密文时丢弃 YAML 的旧口令，非空环境变量密码仍优先。
    if name == "iquant_risk_db" and _setting(prefix + "PASSWORD_DPAPI_FILE"):
        cfg.pop("password", None)
    for key, suffix in _OVERRIDES[name].items():
        env_key = prefix + suffix
        if value := _setting(env_key):
            cfg[key] = _coerce(key, value, env_key)
    if name == "mysql":
        return _mysql_settings(cfg, required)
    _ssh_defaults(name, cfg)
    if required and not cfg:
        path = paths.config_file(name)
        raise FileNotFoundError(
            f"缺少配置 {path}，请复制 {path.name}.example 或设置 {prefix}*")
    if (name in ("iquant_risk_db", "iquant_bond_db") and cfg.get("enabled") is True
            and not cfg.get("password") and cfg.get("password_dpapi_file")):
        try:
            cfg["password"] = read_dpapi_secret(cfg["password_dpapi_file"])
        except (OSError, ValueError, TypeError):
            cfg["password"] = ""
    return cfg
