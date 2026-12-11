# -*- coding: utf-8 -*-
"""开盘前交易就绪检查编排：三个业务维度并发 + 全局可交易门禁。

三个维度：
  1. bis 基础信息就绪 —— bis 服务健康 + 每日初始化任务全部成功
  2. 核心服务就绪     —— commons / front / risk actuator 健康
  3. 交易通道连通     —— CFETS / SGE / SHFE 通道 session 证据（待调研后实现）

三维度线程池并发，单维度/单子项超时独立隔离，任一维度有阻断即门禁 not_ready。
整轮耗时上限 ≈ 最慢的单个维度，目标 ≤ 10s。
"""
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from ...config import load_config
from ..probe import calendar as cal_mod
from . import http_probe
from .base_info import run_bis_init_check
from .channel import run_channel_check

logger = logging.getLogger(__name__)

# ---- health 枚举（维度二沿用） ----
HEALTH_UP = "up"
HEALTH_DEGRADED = "degraded"
HEALTH_DOWN = "down"

# ---- 全局结论枚举 ----
TRADE_TRADABLE = "tradable"
TRADE_OUTSIDE = "outside_hours"
TRADE_NOT_READY = "not_ready"
TRADE_DEGRADED = "degraded"  # 无故障但有通道无法验证，需人工确认

# 通道中表示"无法确认"的会话状态：仅心跳采集/解析失败时出现
UNVERIFIED_SESSION_STATES = ("evidence_unavailable",)

# ---- 维度状态枚举 ----
DIM_PASS = "pass"
DIM_FAIL = "fail"
DIM_SKIP = "skip"  # 维度未启用/暂不支持时跳过，不参与门禁判定

_DEFAULTS = {
    "enabled": False,
    "check_time": "08:50",
    "http_timeout_seconds": 5,
    "critical_components": ["db", "consul", "clientConfigServer"],
}


# ---------------- 配置 ----------------

def load_preopen_config():
    out = dict(_DEFAULTS)
    out.update(load_config("iquant_preopen"))
    return out


def is_enabled(cfg=None):
    return bool((cfg or load_preopen_config()).get("enabled", False))


def normalize_targets(cfg):
    """展开 targets 为仅含 actuator 探测所需字段的列表。"""
    result = []
    for raw in cfg.get("targets") or []:
        result.append({
            "name": raw["name"],
            "host": raw["host"],
            "http_base": raw["http_base"],
            "health_path": raw.get("health_path", "/actuator/health"),
        })
    return result


# ---------------- 单服务判定（维度二） ----------------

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


def _fetch_http_health(target, cfg):
    """尝试 HTTP 拉取 actuator 健康，成功返回 (state, critical, all, "")，
    失败返回 (None, {}, {}, error_reason)。"""
    try:
        health_json = http_probe.fetch_health(
            target["http_base"], target["health_path"],
            cfg["http_timeout_seconds"])
        state, critical, all_components = evaluate_health_state(
            health_json, cfg["critical_components"])
        return state, critical, all_components, ""
    except http_probe.HttpProbeError as exc:
        return None, {}, {}, "actuator 不可达：%s" % exc


# ---------------- 维度二：核心服务就绪 ----------------

def _run_core_services_check(cfg, session=None):
    """并发探测全部 actuator 健康端点，返回维度结果 dict。

    session 仅为统一维度函数签名，actuator 健康判定不区分时段。
    """
    targets = normalize_targets(cfg)
    logger.info("维度二 核心服务：%d 个目标 actuator 并发探测", len(targets))

    def _probe_safe(target):
        try:
            return _fetch_http_health(target, cfg)
        except Exception as exc:
            logger.warning("  %s 探测异常: %s", target["name"], exc)
            return None, {}, {}, "actuator 探测异常：%s" % exc

    services = []
    with ThreadPoolExecutor(max_workers=max(1, len(targets))) as pool:
        for target, result in zip(targets, pool.map(_probe_safe, targets)):
            h_state, h_critical, h_all, h_reason = result
            services.append({
                "name": target["name"],
                "host": target["host"],
                "http_base": target["http_base"],
                "health": h_state or HEALTH_DOWN,
                "components": h_critical,
                "all_components": h_all,
                "health_reason": h_reason,
            })
            logger.info("  %s → %s", target["name"], services[-1]["health"])

    blocker_services = [s for s in services if s["health"] != HEALTH_UP]
    blockers = [{
        "dimension": "core_services",
        "object": s["name"],
        "reason": s["health_reason"] or "health=%s" % s["health"],
    } for s in blocker_services]

    state = DIM_FAIL if blockers else DIM_PASS
    return {
        "state": state,
        "services": services,
        "blockers": blockers,
    }


_run_channel_check = run_channel_check


# ---------------- 维度编排 ----------------

def _dimension_worker(dim_key, fn, cfg, session):
    """单个维度的安全包装：异常/超时均为该维度失败，不冒泡。"""
    try:
        result = fn(cfg, session)
    except Exception as exc:
        logger.warning("维度 %s 异常：%s", dim_key, exc)
        result = {
            "state": DIM_FAIL,
            "blockers": [{
                "dimension": dim_key,
                "object": dim_key,
                "reason": "维度执行异常：%s" % exc,
            }],
        }
    return dim_key, result


# ---------------- 全局门禁 ----------------

def evaluate_gate(dimensions, calendar_snapshot):
    """三维度门禁聚合：非交易时段返回 outside_hours；否则全 pass/skip 即 tradable。

    只有 state=="fail" 的维度才产生阻断；state=="skip" 的维度（如未实现的
    通道检查）不参与判定，即不因"未检查"而阻断交易。
    """
    if calendar_snapshot["session"] not in (cal_mod.PRE_OPEN, cal_mod.TRADING):
        return TRADE_OUTSIDE, []

    all_blockers = []
    for dim_key, dim_result in dimensions.items():
        if dim_result.get("state") == DIM_FAIL:
            all_blockers.extend(dim_result.get("blockers") or [])

    return (TRADE_NOT_READY if all_blockers else TRADE_TRADABLE), all_blockers


def _has_unverified_channel(dimensions):
    """交易时段是否存在'无法确认'的通道（无负面证据但缺有效 session 证据）。"""
    ch_dim = dimensions.get("trade_channels")
    if not isinstance(ch_dim, dict):
        return False
    for ch in ch_dim.get("channels") or []:
        if ch.get("session_status") in UNVERIFIED_SESSION_STATES:
            return True
    return False


def _count(items, key):
    counts = {}
    for item in items:
        counts[item[key]] = counts.get(item[key], 0) + 1
    return counts


# ---------------- 主流程 ----------------


def _build_dimensions():
    """构建维度列表（每次调用时查找最新函数引用，支持测试 monkeypatch）。"""
    return [
        ("bis_init",       "bis 基础信息就绪", run_bis_init_check),
        ("core_services",  "核心服务就绪",     _run_core_services_check),
        ("trade_channels", "交易通道连通",     _run_channel_check),
    ]


def run_preopen(now=None):
    """三维度线程池并发检查 → 门禁聚合，返回快照 dict。

    所有维度在同一线程池并发，单维度异常/超时只影响自身结果，
    整轮耗时上限约等于最慢的单个维度，而非各维度耗时之和。
    """
    cfg = load_preopen_config()
    if not is_enabled(cfg):
        return {"status": "disabled", "source": "iquant_preopen"}

    now = now or datetime.now()
    calendar_snapshot = cal_mod.describe(now)

    # 非交易时段：不执行检查，直接返回 outside_hours
    if calendar_snapshot["session"] not in (cal_mod.PRE_OPEN, cal_mod.TRADING):
        return {
            "status": "ok", "source": "iquant_preopen",
            "checked_at": now.replace(microsecond=0).isoformat(),
            "calendar": calendar_snapshot,
            "preopen_state": TRADE_OUTSIDE,
            "dimensions": {},
            "blockers": [],
            "services": [],
            "summary": {"total": 0, "health": {}},
        }

    dimensions_list = _build_dimensions()
    logger.info("开盘前交易就绪检查开始：%d 个维度并发", len(dimensions_list))

    dimensions = {}
    with ThreadPoolExecutor(max_workers=len(dimensions_list)) as pool:
        current_session = calendar_snapshot["session"]
        futures = {
            pool.submit(_dimension_worker, dim_key, fn, cfg, current_session): dim_key
            for dim_key, _display, fn in dimensions_list
        }
        for future in as_completed(futures):
            dim_key, result = future.result()
            dimensions[dim_key] = result
            logger.info("  维度 %s → %s", dim_key, result.get("state"))

    state, blockers = evaluate_gate(dimensions, calendar_snapshot)

    # 无阻断但有通道无法验证：降级为"待确认"，不把不确定当通过
    if state == TRADE_TRADABLE and _has_unverified_channel(dimensions):
        state = TRADE_DEGRADED

    # 向后兼容：从维度二提取 services 列表
    services = []
    cs = dimensions.get("core_services", {})
    if isinstance(cs, dict):
        services = cs.get("services") or []

    logger.info("开盘前交易就绪检查完成：preopen=%s, blockers=%d",
                state, len(blockers))
    return {
        "status": "ok", "source": "iquant_preopen",
        "checked_at": now.replace(microsecond=0).isoformat(),
        "calendar": calendar_snapshot,
        "preopen_state": state,
        "dimensions": dimensions,
        "blockers": blockers,
        "services": services,
        "summary": {
            "total": len(services),
            "health": _count(services, "health"),
        },
    }