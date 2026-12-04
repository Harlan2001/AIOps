# -*- coding: utf-8 -*-
"""三态判定与探测编排：初始化状态 / health / 可交易状态。

配置为 defaults + targets（config/iquant_probe.yaml）；主流程按主机复用
SSH 连接，每台主机两条命令（ps、ss）+ 各 target 日志尾部，离线计算三态。
判定为推断模式（无标准健康端点），规则集中、可单测，不依赖 LLM。
"""
from datetime import datetime

from ...config import load_config
from ..ssh_client import SshLogClient, SshLogError
from . import calendar as cal_mod
from . import probes

# ---- 初始化状态枚举 ----
INIT_STOPPED = "stopped"
INIT_INITIALIZING = "initializing"
INIT_READY = "ready"
INIT_FAILED = "failed"

# ---- health 枚举 ----
HEALTH_UP = "up"
HEALTH_DEGRADED = "degraded"
HEALTH_DOWN = "down"
HEALTH_UNKNOWN = "unknown"

# ---- 可交易状态枚举 ----
TRADE_TRADABLE = "tradable"
TRADE_OUTSIDE = "outside_hours"
TRADE_NOT_READY = "not_ready"

_DEFAULTS = {
    "enabled": False,
    "interval_minutes": 1,
    "port": 22,
    "username": "admin",
    "password": "",
    "key_filename": "",
    "timeout": 15,
    "init_window_seconds": 120,
    "log_tail_bytes": 65536,
    "ready_markers": ["Started Application"],
    "failure_markers": ["APPLICATION FAILED TO START"],
}

# target 可从 defaults 继承、并可被覆盖的字段。
_INHERIT = (
    "port", "username", "password", "key_filename", "timeout",
    "init_window_seconds", "log_tail_bytes", "ready_markers",
    "failure_markers",
)


# ---------------- 配置 ----------------

def load_probe_config():
    """读取 iquant_probe 配置并补默认值（环境变量覆盖在 load_config 内完成）。"""
    out = dict(_DEFAULTS)
    out.update(load_config("iquant_probe"))
    return out


def is_enabled(cfg=None):
    return bool((cfg or load_probe_config()).get("enabled", False))


def normalize_targets(cfg):
    """展开 defaults + targets 为含完整参数的 target 列表。"""
    defaults = cfg.get("defaults") or {}
    result = []
    for raw in cfg.get("targets") or []:
        target = {k: defaults[k] for k in _INHERIT if k in defaults}
        target.update({k: raw[k] for k in _INHERIT if k in raw})
        target.update({
            "name": raw["name"],
            "host": raw["host"],
            "group": raw.get("group", ""),
            "process_match": raw["process_match"],
            "expected_ports": list(raw.get("expected_ports") or []),
            "log_file": raw.get("log_file", ""),
            "trade_critical": bool(raw.get("trade_critical", False)),
        })
        result.append(target)
    return result


# ---------------- 单服务评估 ----------------

def evaluate_target(target, host_procs, listening, client):
    """依据进程/端口/日志尾部计算单个服务的初始化状态与 health。"""
    matched = probes.match_process(host_procs, target["process_match"])
    result = {
        "name": target["name"], "host": target["host"],
        "group": target["group"], "trade_critical": target["trade_critical"],
        "expected_ports": target["expected_ports"],
        "process": None, "listening_ports": [], "log_marker": None,
        "init_state": INIT_STOPPED, "health": HEALTH_DOWN,
    }
    if not matched:
        return result

    proc = matched[0]
    result["process"] = {
        "pid": proc["pid"], "etime": proc["etime"],
        "age_seconds": proc["age_seconds"]}
    result["listening_ports"] = [
        p for p in target["expected_ports"] if p in listening]

    tail = ""
    if target["log_file"]:
        try:
            tail = probes.read_log_tail(
                client, target["log_file"], target["log_tail_bytes"])
        except Exception:
            # 日志仅作辅助证据，SFTP/路径异常不应阻断进程/端口主判定。
            tail = ""
    failed = probes.has_marker(tail, target["failure_markers"])
    ready = probes.has_marker(tail, target["ready_markers"])
    result["log_marker"] = "failure" if failed else ("ready" if ready else None)

    # 初始化状态：失败标志优先，其次就绪标志，再结合启动时长推断。
    if failed:
        result["init_state"] = INIT_FAILED
    elif ready:
        result["init_state"] = INIT_READY
    elif (proc["age_seconds"] or 0) <= int(target["init_window_seconds"]):
        result["init_state"] = INIT_INITIALIZING
    else:
        # 无近期启动标志（可能已被日志轮转）但稳定运行超过初始化窗口，推定就绪。
        result["init_state"] = INIT_READY

    # health：无端口配置时退化为进程级弱判定；否则按期望端口命中比例。
    expected = target["expected_ports"]
    up_ports = result["listening_ports"]
    if not expected:
        result["health"] = HEALTH_UP
    elif len(up_ports) == len(expected):
        result["health"] = HEALTH_UP
    elif not up_ports:
        result["health"] = HEALTH_DOWN
    else:
        result["health"] = HEALTH_DEGRADED
    return result


def _unknown(target, msg):
    """主机不可达时的占位结果（health=unknown，不影响其他主机）。"""
    return {
        "name": target["name"], "host": target["host"],
        "group": target["group"], "trade_critical": target["trade_critical"],
        "expected_ports": target["expected_ports"],
        "process": None, "listening_ports": [], "log_marker": None,
        "init_state": INIT_STOPPED, "health": HEALTH_UNKNOWN, "error": msg,
    }


# ---------------- 可交易（全局） ----------------

def evaluate_tradable(services, calendar_snapshot):
    """交易时段外返回 outside_hours；时段内按关键服务健康度判定。"""
    if not calendar_snapshot["market_open"]:
        return TRADE_OUTSIDE, []
    blockers = [
        s["name"] for s in services
        if s["trade_critical"] and s["health"] != HEALTH_UP]
    return (TRADE_NOT_READY if blockers else TRADE_TRADABLE), blockers


def _count(items, key):
    counts = {}
    for item in items:
        counts[item[key]] = counts.get(item[key], 0) + 1
    return counts


# ---------------- 主流程 ----------------

def run_probe(now=None):
    """探测全部 target，返回含三态与汇总的快照 dict。"""
    cfg = load_probe_config()
    if not is_enabled(cfg):
        return {"status": "disabled", "source": "iquant_probe"}

    targets = normalize_targets(cfg)
    by_host = {}
    for target in targets:
        by_host.setdefault(target["host"], []).append(target)

    services = []
    for host, host_targets in by_host.items():
        base = host_targets[0]
        client = SshLogClient(
            host, port=base["port"], username=base["username"],
            password=base["password"] or None,
            key_filename=base["key_filename"] or None,
            timeout=base["timeout"])
        try:
            client.connect()
            host_procs, listening = probes.collect_host_raw(client)
            for target in host_targets:
                services.append(
                    evaluate_target(target, host_procs, listening, client))
        except SshLogError as exc:
            services.extend(_unknown(t, str(exc)) for t in host_targets)
        finally:
            client.close()

    now = now or datetime.now()
    calendar_snapshot = cal_mod.describe(now)
    tradable, blockers = evaluate_tradable(services, calendar_snapshot)
    return {
        "status": "ok", "source": "iquant_probe",
        "checked_at": now.replace(microsecond=0).isoformat(),
        "calendar": calendar_snapshot,
        "tradable_state": tradable,
        "tradable_blockers": blockers,
        "services": services,
        "summary": {
            "total": len(services),
            "init_state": _count(services, "init_state"),
            "health": _count(services, "health"),
        },
    }
