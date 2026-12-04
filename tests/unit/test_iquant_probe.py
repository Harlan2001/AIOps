# -*- coding: utf-8 -*-
"""iQuant 主动探测单元测试（离线、纯函数/打桩，不连真实 SSH）。"""
from datetime import datetime

from ai_ops.iquant.probe import calendar, probes, status


# ---------------- calendar ----------------

def test_trading_day_weekday_and_weekend():
    assert calendar.is_trading_day(datetime(2026, 12, 3, 10, 0)) is True   # 周四
    assert calendar.is_trading_day(datetime(2026, 12, 5, 10, 0)) is False  # 周六


def test_holiday_not_trading_day():
    assert calendar.is_trading_day(datetime(2026, 10, 1, 10, 0)) is False  # 国庆


def test_interbank_session_states():
    d = datetime(2026, 12, 3)
    assert calendar.session_state(d.replace(hour=10)) == calendar.TRADING
    assert calendar.session_state(d.replace(hour=8)) == calendar.PRE_OPEN
    assert calendar.session_state(d.replace(hour=12, minute=30)) == calendar.LUNCH
    assert calendar.session_state(d.replace(hour=17)) == calendar.CLOSED


def test_is_market_open():
    d = datetime(2026, 12, 3)
    assert calendar.is_market_open(d.replace(hour=10)) is True
    assert calendar.is_market_open(d.replace(hour=12, minute=30)) is False
    assert calendar.is_market_open(datetime(2026, 12, 5, 10)) is False


# ---------------- probes 解析 ----------------

def test_parse_etime_formats():
    assert probes.parse_etime("21-23:24:42") == 21 * 86400 + 23 * 3600 + 24 * 60 + 42
    assert probes.parse_etime("05:50:33") == 5 * 3600 + 50 * 60 + 33
    assert probes.parse_etime("45:10") == 45 * 60 + 10
    assert probes.parse_etime("bad") is None


def test_parse_ps_and_match():
    text = ("  PID ELAPSED CMD\n"
            " 100 10:00:00 java MainApp\n"
            " 200 01:00 java Another\n")
    parsed = probes.parse_ps(text)
    assert [p["pid"] for p in parsed] == [100, 200]
    assert parsed[1]["age_seconds"] == 60
    assert len(probes.match_process(parsed, "MainApp")) == 1


def test_parse_ss_ports():
    text = ("State Recv-Q Send-Q Local Address:Port Peer Address:Port\n"
            "LISTEN 0 128 0.0.0.0:9000 0.0.0.0:*\n"
            "LISTEN 0 128 [::]:9001 [::]:*\n")
    assert probes.parse_ss(text) == {9000, 9001}


def test_has_marker_case_insensitive():
    assert probes.has_marker("xx Started Application yy", ["started application"])
    assert not probes.has_marker("nothing", ["absent"])


# ---------------- status 三态判定 ----------------

def make_target(**over):
    base = {
        "name": "svc", "host": "h", "group": "G",
        "process_match": "MainApp", "expected_ports": [9000],
        "log_file": "/x.log", "trade_critical": False,
        "port": 22, "username": "admin", "password": "p",
        "key_filename": "", "timeout": 15,
        "init_window_seconds": 120, "log_tail_bytes": 1024,
        "ready_markers": ["Started Application"],
        "failure_markers": ["FAILED TO START"],
    }
    base.update(over)
    return base


def make_proc(age=36000, cmd="java MainApp"):
    return {"pid": 1, "etime": "10:00:00", "age_seconds": age, "cmd": cmd}


def test_evaluate_no_process():
    out = status.evaluate_target(make_target(), [], set(), None)
    assert out["init_state"] == status.INIT_STOPPED
    assert out["health"] == status.HEALTH_DOWN


def test_evaluate_ready_and_up():
    out = status.evaluate_target(
        make_target(), [make_proc()], {9000}, None)
    assert out["init_state"] == status.INIT_READY
    assert out["health"] == status.HEALTH_UP


def test_evaluate_initializing_when_young():
    out = status.evaluate_target(
        make_target(), [make_proc(age=30)], set(), None)
    assert out["init_state"] == status.INIT_INITIALIZING
    assert out["health"] == status.HEALTH_DOWN


def test_evaluate_degraded_partial_ports():
    out = status.evaluate_target(
        make_target(expected_ports=[9000, 9001]),
        [make_proc()], {9000}, None)
    assert out["health"] == status.HEALTH_DEGRADED


def test_evaluate_no_ports_weak_up():
    out = status.evaluate_target(
        make_target(expected_ports=[]), [make_proc()], set(), None)
    assert out["health"] == status.HEALTH_UP


def test_evaluate_failure_marker(monkeypatch):
    monkeypatch.setattr(
        probes, "read_log_tail",
        lambda client, path, n: "xx FAILED TO START yy")
    out = status.evaluate_target(
        make_target(), [make_proc()], {9000}, object())
    assert out["init_state"] == status.INIT_FAILED
    assert out["log_marker"] == "failure"


def test_normalize_targets_inherits_defaults():
    cfg = {
        "defaults": {"timeout": 15, "ready_markers": ["Started Application"]},
        "targets": [{"name": "a", "host": "h", "process_match": "M",
                     "expected_ports": [1]}],
    }
    targets = status.normalize_targets(cfg)
    assert targets[0]["name"] == "a"
    assert targets[0]["timeout"] == 15
    assert targets[0]["trade_critical"] is False


# ---------------- 可交易（全局） ----------------

def service(name, health, critical=True):
    return {"name": name, "health": health, "trade_critical": critical}


def test_tradable_outside_hours():
    state, blockers = status.evaluate_tradable(
        [service("a", "down")], {"market_open": False})
    assert state == status.TRADE_OUTSIDE
    assert blockers == []


def test_tradable_not_ready_with_blocker():
    state, blockers = status.evaluate_tradable(
        [service("a", "up"), service("b", "down")],
        {"market_open": True})
    assert state == status.TRADE_NOT_READY
    assert blockers == ["b"]


def test_tradable_all_up():
    state, blockers = status.evaluate_tradable(
        [service("a", "up"), service("b", "up")],
        {"market_open": True})
    assert state == status.TRADE_TRADABLE
    assert blockers == []
