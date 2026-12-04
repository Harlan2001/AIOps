# -*- coding: utf-8 -*-
"""开盘前健康检查编排：配置展开、两维判定、全局可交易门禁。

按主机复用 SSH 连接：HTTP 拉 actuator 健康（先行，快），SSH 读
xxl 任务结果（后补，可优雅降级）；每服务输出 health/init 两维，
结合交易日历给出全局结论。判定规则集中、可单测，不依赖 LLM。
"""
import logging
from datetime import datetime

from ...config import load_config
from ..probe import calendar as cal_mod
from ..probe import probes
from ..ssh_client import SshLogClient, SshLogError
from . import http_probe, init_check

logger = logging.getLogger(__name__)

# ---- health 枚举 ----
HEALTH_UP = "up"
HEALTH_DEGRADED = "degraded"
HEALTH_DOWN = "down"
HEALTH_UNKNOWN = "unknown"

# ---- init 枚举 ----
INIT_STOPPED = "stopped"
INIT_READY = "ready"
INIT_FAILED = "failed"
INIT_INITIALIZING = "initializing"
INIT_UNKNOWN = "unknown"

# ---- 全局结论枚举 ----
TRADE_TRADABLE = "tradable"
TRADE_OUTSIDE = "outside_hours"
TRADE_NOT_READY = "not_ready"

_DEFAULTS = {
    "enabled": False,
    "check_time": "08:50",
    "http_timeout_seconds": 5,
    "init_window_seconds": 120,
    "critical_components": ["db", "consul", "clientConfigServer"],
    "success_pattern": "job end",
    "failure_pattern": "任务异常|job error|任务失败|job failed|执行失败",
    "false_positive_markers": ["errorCode = 200000", "errorMsg = 成功"],
    "port": 22,
    "username": "admin",
    "password": "",
    "key_filename": "",
    "timeout": 8,
}
_INHERIT = ("port", "username", "password", "key_filename", "timeout")


# ---------------- 配置 ----------------

def load_preopen_config():
    out = dict(_DEFAULTS)
    out.update(load_config("iquant_preopen"))
    return out


def is_enabled(cfg=None):
    return bool((cfg or load_preopen_config()).get("enabled", False))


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
            "http_base": raw["http_base"],
            "health_path": raw.get("health_path", "/actuator/health"),
            "process_match": raw["process_match"],
            "expected_ports": list(raw.get("expected_ports") or []),
            "runtime_log": raw.get("runtime_log", ""),
            "xxl_log_dir": raw.get("xxl_log_dir", ""),
            "critical_jobs": list(raw.get("critical_jobs") or []),
        })
        result.append(target)
    return result


# ---------------- 单服务判定 ----------------

def evaluate_health_state(health_json, critical_components):
    """actuator 成功时判定 health，返回 (state, 关键组件, 全部组件)。"""
    overall = health_json.get("status", "UNKNOWN")
    critical = http_probe.critical_component_states(
        health_json, critical_components)
    all_components = http_probe.all_component_states(health_json)
    if overall == "UP" and all(s == "UP" for s in critical.values()):
        state = HEALTH_UP
    elif overall == "DOWN":
        state = HEALTH_DOWN
    else:
        state = HEALTH_DEGRADED
    return state, critical, all_components


def summarize_init(jobs):
    """任务级状态汇总为服务级 init：失败优先，其次就绪，否则 unknown。"""
    if any(j["state"] == init_check.JOB_FAILED for j in jobs):
        return INIT_FAILED
    if any(j["state"] == init_check.JOB_SUCCEEDED for j in jobs):
        return INIT_READY
    return INIT_UNKNOWN


def _fetch_http_health(target, cfg):
    """尝试 HTTP 拉取 actuator 健康，成功返回 (state, critical, all_components)，
    失败返回 (None, None, None, error_reason)。"""
    try:
        health_json = http_probe.fetch_health(
            target["http_base"], target["health_path"],
            cfg["http_timeout_seconds"])
        state, critical, all_components = evaluate_health_state(
            health_json, cfg["critical_components"])
        return state, critical, all_components, ""
    except http_probe.HttpProbeError as exc:
        return None, {}, {}, "actuator 不可达：%s" % exc


def _empty_service(target):
    """构建服务结果的骨架 dict。"""
    return {
        "name": target["name"], "host": target["host"],
        "http_base": target["http_base"],
        "expected_ports": target["expected_ports"],
        "process": None, "listening_ports": [],
        "health": HEALTH_UNKNOWN, "components": {}, "all_components": {},
        "health_reason": "",
        "init_state": INIT_UNKNOWN, "jobs": [],
    }


def evaluate_service(target, host_procs, listening, client, cfg, date_str,
                     http_health=None):
    """单服务两维状态：进程 + 预取的 actuator 健康 + xxl 初始化。

    http_health：可选，由主流程 HTTP 先行阶段预取的三元组
    (health_state, critical_components, all_components, reason)。
    client 为 None 时跳过 SSH 初始化检查（init 保持 unknown）。
    """
    result = _empty_service(target)

    # 应用 HTTP 先行结果。
    if http_health is not None:
        h_state, h_critical, h_all, h_reason = http_health
        if h_state is not None:
            result["health"] = h_state
            result["components"] = h_critical
            result["all_components"] = h_all
        else:
            result["health_reason"] = h_reason
            # 无 SSH 进程信息时，health 留 HTTP 判定为 unknown；
            # 有 SSH 进程信息时，由下方端口兜底覆盖。

    matched = probes.match_process(host_procs, target["process_match"])
    if not matched:
        # 进程不存在：init 直接 stopped，health 若 HTTP 未取到则 down。
        if http_health is None or http_health[0] is None:
            result["health"] = HEALTH_DOWN
        result["init_state"] = INIT_STOPPED
        result["health_reason"] = result["health_reason"] or "进程不存在"
        return result

    proc = matched[0]
    result["process"] = {
        "pid": proc["pid"], "etime": proc["etime"],
        "age_seconds": proc["age_seconds"]}
    result["listening_ports"] = [
        p for p in target["expected_ports"] if p in listening]

    # 健康：HTTP 已覆盖时不覆盖；HTTP 失败时用监听端口兜底。
    if http_health is None or http_health[0] is None:
        # HTTP 未预取或失败 → 端口兜底。
        if result["listening_ports"]:
            result["health"] = HEALTH_DEGRADED
        else:
            result["health"] = HEALTH_DOWN

    # 初始化：仅当 SSH client 可用时读取 xxl 任务结果。
    if client is not None:
        shell_timeout = max(5, int(cfg.get("timeout", 15)) // 2)
        job_lists = []
        if target["xxl_log_dir"]:
            text = init_check.read_xxl_dir(
                client, target["xxl_log_dir"], date_str,
                timeout=shell_timeout)
            job_lists.append(init_check.parse_handle_code_jobs(text))
        lines = init_check.read_runtime_xxl(
            client, target["runtime_log"], date_str,
            timeout=shell_timeout)
        job_lists.append(init_check.classify_jobs(
            lines, cfg["success_pattern"], cfg["failure_pattern"],
            cfg["false_positive_markers"]))
        result["jobs"] = init_check.merge_jobs(*job_lists)
        result["init_state"] = summarize_init(result["jobs"])
        # 进程在但无任务记录、且启动时长未超初始化窗口 → 仍为 initializing。
        if result["init_state"] == INIT_UNKNOWN and result["process"]:
            age = result["process"].get("age_seconds") or 0
            if age < cfg.get("init_window_seconds", 120):
                result["init_state"] = INIT_INITIALIZING
    return result


def build_ssh_client(base):
    """按 target 连接参数构造单台主机的 SSH 客户端（便于离线打桩）。"""
    return SshLogClient(
        base["host"], port=base["port"], username=base["username"],
        password=base["password"] or None,
        key_filename=base["key_filename"] or None,
        timeout=base["timeout"])


# ---------------- 全局门禁 ----------------

def _blocker(service):
    parts = []
    if service["health"] != HEALTH_UP:
        parts.append("health=%s" % service["health"])
    if service["init_state"] != INIT_READY:
        parts.append("init=%s" % service["init_state"])
    failed = [j["handler"] for j in service["jobs"]
              if j["state"] == init_check.JOB_FAILED]
    if failed:
        parts.append("失败任务=%s" % "、".join(failed))
    return {"service": service["name"], "reason": "；".join(parts)}


def evaluate_preopen(services, calendar_snapshot):
    """非交易日/非开盘前后返回 outside_hours；否则按两维状态判定门禁。"""
    if calendar_snapshot["session"] not in (cal_mod.PRE_OPEN, cal_mod.TRADING):
        return TRADE_OUTSIDE, []
    blockers = [_blocker(s) for s in services
                if s["health"] != HEALTH_UP or s["init_state"] != INIT_READY]
    return (TRADE_NOT_READY if blockers else TRADE_TRADABLE), blockers


def _count(items, key):
    counts = {}
    for item in items:
        counts[item[key]] = counts.get(item[key], 0) + 1
    return counts


# ---------------- 主流程：HTTP 先行、SSH 后补 ----------------

def run_preopen(now=None):
    """执行开盘前检查，HTTP 先行（快）、SSH 后补（可优雅降级）。

    Phase 1: 对所有 target 尝试 actuator 健康端点（5s 超时），
             确保即使 SSH 全不通也能给出 health 维度结果。
    Phase 2: 按主机复用 SSH，补充进程/端口/xxl 初始化结果；
             主机不可达时 init=unknown，不阻断 HTTP 已取得的 health。
    """
    cfg = load_preopen_config()
    if not is_enabled(cfg):
        return {"status": "disabled", "source": "iquant_preopen"}

    now = now or datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    targets = normalize_targets(cfg)
    logger.info("开盘前检查开始：%d 个目标，HTTP 先行阶段", len(targets))

    # ---- Phase 1: HTTP 先行（独立于 SSH，每个 target 最长 5s）----
    http_cache = {}
    for target in targets:
        http_cache[target["name"]] = _fetch_http_health(target, cfg)
        h_state = http_cache[target["name"]][0]
        logger.info("  HTTP %s → %s", target["name"],
                    h_state or "失败")

    # ---- Phase 2: SSH 按主机后补 ----
    by_host = {}
    for target in targets:
        by_host.setdefault(target["host"], []).append(target)

    services = []
    for host, host_targets in by_host.items():
        base = host_targets[0]
        client = build_ssh_client(base)
        host_procs, listening = [], set()
        ssh_ok = False
        ssh_error = ""
        try:
            logger.info("  SSH 连接 %s ...", host)
            client.connect()
            host_procs, listening = probes.collect_host_raw(client)
            ssh_ok = True
            logger.info("  SSH %s 成功, %d 进程", host, len(host_procs))
        except SshLogError as exc:
            ssh_error = "SSH(%s)：%s" % (host, exc)
            logger.warning("  SSH %s 失败: %s", host, exc)
        except Exception as exc:
            ssh_error = "SSH(%s)：%s" % (host, exc)
            logger.warning("  SSH %s 异常: %s", host, exc)

        try:
            for target in host_targets:
                http_health = http_cache.get(target["name"])
                if ssh_ok:
                    svc = evaluate_service(
                        target, host_procs, listening, client,
                        cfg, date_str, http_health=http_health)
                else:
                    # SSH 不可达：HTTP 先行结果保留，进程/init 标记
                    svc = evaluate_service(
                        target, [], set(), None,
                        cfg, date_str, http_health=http_health)
                    if svc["init_state"] == INIT_UNKNOWN:
                        svc["health_reason"] = (
                            svc["health_reason"] or ssh_error)
                services.append(svc)
        finally:
            if ssh_ok:
                client.close()

    calendar_snapshot = cal_mod.describe(now)
    state, blockers = evaluate_preopen(services, calendar_snapshot)
    logger.info("开盘前检查完成：preopen=%s, health=%s, init=%s",
                state,
                _count(services, "health"),
                _count(services, "init_state"))
    return {
        "status": "ok", "source": "iquant_preopen",
        "checked_at": now.replace(microsecond=0).isoformat(),
        "calendar": calendar_snapshot,
        "preopen_state": state,
        "blockers": blockers,
        "services": services,
        "summary": {
            "total": len(services),
            "health": _count(services, "health"),
            "init_state": _count(services, "init_state"),
        },
    }