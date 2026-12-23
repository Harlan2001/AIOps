# -*- coding: utf-8 -*-
"""iQuant 开盘前交易就绪检查单元测试（离线打桩，不连真实 HTTP/SSH）。

覆盖：actuator 判定 + bis 初始化任务（扁平结构/opDate/时段）+
交易通道（前置机实时心跳 collect_heartbeat + 会话级判定）+ 门禁聚合 + 主流程。
"""
import json
from datetime import datetime, timedelta

from ai_ops.iquant.preopen import checks, http_probe
from ai_ops.iquant.preopen.base_info import (
    BisInitError,
    evaluate_init_tasks,
    run_bis_init_check,
)
from ai_ops.iquant.preopen.channel import (
    CH_FAIL,
    CH_PASS,
    SESS_DEGRADED,
    SESS_DISCONNECTED,
    SESS_ESTABLISHED,
    SESS_UNAVAILABLE,
    collect_heartbeat,
    evaluate_channel,
    run_channel_check,
    tcp_probe,
)

TODAY = datetime.now().strftime("%Y%m%d")

# ---------------- 通用夹具 ----------------

def make_target(name="bis", host="h"):
    return {
        "name": name, "host": host,
        "http_base": "http://%s:9050" % host,
        "health_path": "/actuator/health",
    }


def make_cfg():
    return {
        "enabled": True,
        "http_timeout_seconds": 5,
        "critical_components": ["db", "consul", "clientConfigServer"],
        "bis_init": {"api": "http://10.242.184.51:9050/v1/base_init/list"},
    }


def make_required_tasks():
    return [
        {"task_id": "10", "name": "结转任务",       "required": True},
        {"task_id": "20", "name": "RDI文件导入任务",  "required": True},
        {"task_id": "30", "name": "重置序列号任务",   "required": True},
        {"task_id": "60", "name": "日终持仓统计",     "required": False},
        {"task_id": "70", "name": "日初持仓初始化",   "required": True},
        {"task_id": "80", "name": "债券成交利差计算",  "required": False},
    ]


def make_health(overall="UP", comps=None):
    comps = comps or {
        "db": {"status": "UP"}, "consul": {"status": "UP"},
        "clientConfigServer": {"status": "UP"}, "ping": {"status": "UP"},
    }
    return {"status": overall, "components": comps}


def _http_ok():
    return (checks.HEALTH_UP,
            {"db": "UP", "consul": "UP", "clientConfigServer": "UP"},
            {"db": "UP", "consul": "UP", "clientConfigServer": "UP",
             "ping": "UP"}, "")


def _http_fail(reason="请求超时"):
    return (None, {}, {}, reason)


def cal(session):
    return {"session": session, "datetime": "2026-12-03T08:50:00",
            "market": "interbank", "is_trading_day": True,
            "market_open": False}


# ---------------- 扁平 bis 行夹具 ----------------

def task_row(tid, status, today=TODAY, name="", error=""):
    return {"opDate": today, "taskId": tid, "stepId": "0",
            "taskStatus": status, "resMsg": name, "errorMsg": error}


def step_row(tid, sid, step_status, today=TODAY, name="", error=""):
    return {"opDate": today, "taskId": tid, "stepId": sid,
            "stepStatus": step_status, "resMsg": name, "errorMsg": error}


def bis_resp(rows):
    return {"data": {"taskList": rows}}


# ---------------- http_probe ----------------

class FakeResp:
    def __init__(self, raw):
        self._raw = raw

    def read(self):
        return self._raw.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_health_parses_json(monkeypatch):
    monkeypatch.setattr(
        http_probe.urllib.request, "urlopen",
        lambda req, timeout: FakeResp('{"status":"UP"}'))
    assert http_probe.fetch_health("http://h", "/actuator/health", 5)[
        "status"] == "UP"


def test_fetch_health_timeout_raises(monkeypatch):
    monkeypatch.setattr(
        http_probe.urllib.request, "urlopen",
        lambda req, timeout: (_ for _ in ()).throw(TimeoutError()))
    try:
        http_probe.fetch_health("http://h", "/actuator/health", 5)
    except http_probe.HttpProbeError:
        return
    raise AssertionError("expected HttpProbeError")


def test_component_states_missing():
    health = make_health(comps={"db": {"status": "UP"}})
    assert http_probe.critical_component_states(
        health, ["db", "consul"]) == {"db": "UP", "consul": "MISSING"}
    assert http_probe.all_component_states(health) == {"db": "UP"}


# ---------------- checks 健康判定 ----------------

def test_evaluate_health_states():
    assert checks.evaluate_health_state(
        make_health(), ["db", "consul", "clientConfigServer"])[0] == HEALTH_UP()
    assert checks.evaluate_health_state(
        make_health(comps={"db": {"status": "UP"}}),
        ["db", "consul"])[0] == checks.HEALTH_DEGRADED
    assert checks.evaluate_health_state(
        make_health(overall="DOWN"), ["db"])[0] == checks.HEALTH_DOWN


def HEALTH_UP():
    return checks.HEALTH_UP


def test_fetch_http_health_ok(monkeypatch):
    monkeypatch.setattr(http_probe, "fetch_health", lambda *a: make_health())
    state, _c, _a, reason = checks._fetch_http_health(make_target(), make_cfg())
    assert state == checks.HEALTH_UP and reason == ""


def test_fetch_http_health_fail(monkeypatch):
    monkeypatch.setattr(
        http_probe, "fetch_health",
        lambda *a: (_ for _ in ()).throw(http_probe.HttpProbeError("超时")))
    state, _c, _a, reason = checks._fetch_http_health(make_target(), make_cfg())
    assert state is None and "超时" in reason


def test_normalize_targets():
    cfg = {"targets": [{
        "name": "a", "host": "h", "http_base": "http://h",
        "health_path": "/actuator/health"}]}
    out = checks.normalize_targets(cfg)[0]
    assert out["name"] == "a" and out["health_path"] == "/actuator/health"


# ---------------- 维度一：bis 初始化（扁平 + 时段） ----------------

def test_bis_preopen_all_success():
    rows = [task_row("10", "2"), task_row("20", "2"),
            task_row("30", "2"), task_row("70", "2")]
    state, detail, blockers = evaluate_init_tasks(
        bis_resp(rows), make_required_tasks(), TODAY, "pre_open")
    assert state == "pass" and blockers == []
    assert detail["10"]["status"] == "2"


def test_bis_preopen_required_failed():
    rows = [task_row("10", "-1", error="数据库连接失败"),
            task_row("20", "2"), task_row("30", "2"), task_row("70", "2")]
    state, _d, blockers = evaluate_init_tasks(
        bis_resp(rows), make_required_tasks(), TODAY, "pre_open")
    assert state == "fail"
    assert any("结转任务" in b["object"] and "数据库连接失败" in b["reason"]
               for b in blockers)


def test_bis_preopen_pending_and_running():
    rows = [task_row("10", "2"), task_row("20", "2"),
            task_row("30", "0"), task_row("70", "1")]
    state, _d, blockers = evaluate_init_tasks(
        bis_resp(rows), make_required_tasks(), TODAY, "pre_open")
    assert state == "fail" and len(blockers) == 2


def test_bis_preopen_missing_required():
    rows = [task_row("10", "2"), task_row("20", "2")]  # 30/70 缺失
    state, _d, blockers = evaluate_init_tasks(
        bis_resp(rows), make_required_tasks(), TODAY, "pre_open")
    assert state == "fail" and len(blockers) == 2


def test_bis_trading_missing_task_not_block():
    """交易时段：当日未展示的任务（如结转 10）不阻断。"""
    rows = [task_row("20", "2"), task_row("30", "2"), task_row("70", "2")]
    state, _d, blockers = evaluate_init_tasks(
        bis_resp(rows), make_required_tasks(), TODAY, "trading")
    assert state == "pass" and blockers == []


def test_bis_trading_explicit_failure_blocks():
    rows = [task_row("20", "-1", error="导入失败"),
            task_row("30", "2"), task_row("70", "2")]
    state, _d, blockers = evaluate_init_tasks(
        bis_resp(rows), make_required_tasks(), TODAY, "trading")
    assert state == "fail" and any("导入失败" in b["reason"] for b in blockers)


def test_bis_optional_failure_no_block():
    rows = [task_row("10", "2"), task_row("20", "2"), task_row("30", "2"),
            task_row("60", "-1", error="超时"), task_row("70", "2")]
    state, detail, blockers = evaluate_init_tasks(
        bis_resp(rows), make_required_tasks(), TODAY, "pre_open")
    assert state == "pass" and detail["60"]["status"] == "-1"


def test_bis_flat_step_failure():
    rows = [task_row("10", "2"), task_row("20", "2"), task_row("30", "2"),
            task_row("70", "2"),
            step_row("20", "56", "0", name="结算假日表导入", error="表不存在")]
    state, _d, blockers = evaluate_init_tasks(
        bis_resp(rows), make_required_tasks(), TODAY, "pre_open")
    assert state == "fail"
    assert any("结算假日表导入" in b["object"] for b in blockers)


def test_bis_history_date_ignored():
    """历史 opDate 的失败行不得计入当日（今日 required 任务齐全）。"""
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
    rows = [task_row("10", "2"), task_row("20", "2"),
            task_row("30", "2"), task_row("70", "2"),
            # 昨日的失败行：应被忽略
            task_row("10", "-1", today=yesterday, error="昨日故障")]
    state, _d, blockers = evaluate_init_tasks(
        bis_resp(rows), make_required_tasks(), TODAY, "pre_open")
    assert state == "pass" and blockers == []


def test_bis_result_wrapper_supported():
    rows = [task_row("10", "2"), task_row("20", "2"),
            task_row("30", "2"), task_row("70", "2")]
    wrapped = {"retCode": "000000", "result": {"taskList": rows}}
    state, _d, blockers = evaluate_init_tasks(
        wrapped, make_required_tasks(), TODAY, "pre_open")
    assert state == "pass"


def test_run_bis_api_unreachable(monkeypatch):
    monkeypatch.setattr(
        "ai_ops.iquant.preopen.base_info.fetch_init_list",
        lambda url, timeout: (_ for _ in ()).throw(BisInitError("网络错误")))
    result = run_bis_init_check(make_cfg(), "pre_open")
    assert result["state"] == "fail"
    assert any("不可达" in b["reason"] for b in result["blockers"])


def test_run_bis_no_api():
    result = run_bis_init_check(
        {"bis_init": {}, "http_timeout_seconds": 5}, "pre_open")
    assert result["state"] == "fail"


# ---------------- 门禁聚合 ----------------

def dim_pass():
    return {"state": "pass", "blockers": []}


def dim_fail(objects=None):
    blockers = [{"dimension": "test", "object": o, "reason": r}
                for o, r in (objects or [("x", "err")])]
    return {"state": "fail", "blockers": blockers}


def dim_skip():
    return {"state": "skip", "blockers": []}


def test_gate_outside_hours():
    state, blockers = checks.evaluate_gate(
        {"bis_init": dim_fail([("结转", "失败")])}, cal("closed"))
    assert state == checks.TRADE_OUTSIDE and blockers == []


def test_gate_all_pass():
    state, blockers = checks.evaluate_gate(
        {"bis_init": dim_pass(), "core_services": dim_pass(),
         "trade_channels": dim_skip()}, cal("pre_open"))
    assert state == checks.TRADE_TRADABLE and blockers == []


def test_gate_one_dim_fail():
    state, blockers = checks.evaluate_gate(
        {"bis_init": dim_fail([("结转任务", "执行失败")]),
         "core_services": dim_pass(), "trade_channels": dim_skip()},
        cal("trading"))
    assert state == checks.TRADE_NOT_READY and len(blockers) == 1
    assert blockers[0]["object"] == "结转任务"


def test_gate_skip_not_block():
    state, _b = checks.evaluate_gate(
        {"bis_init": dim_pass(), "core_services": dim_pass(),
         "trade_channels": dim_skip()}, cal("trading"))
    assert state == checks.TRADE_TRADABLE


# ---------------- 主流程 ----------------

def test_run_preopen_disabled(monkeypatch):
    monkeypatch.setattr(
        checks, "load_preopen_config", lambda: {"enabled": False})
    assert checks.run_preopen()["status"] == "disabled"


def test_run_preopen_outside_short_circuit(monkeypatch):
    monkeypatch.setattr(checks, "load_preopen_config", lambda: make_cfg())
    out = checks.run_preopen(now=datetime(2026, 12, 5, 8, 50))  # Saturday
    assert out["preopen_state"] == checks.TRADE_OUTSIDE
    assert out["dimensions"] == {}


def test_run_preopen_trading_day(monkeypatch):
    monkeypatch.setattr(checks, "load_preopen_config", lambda: make_cfg())
    monkeypatch.setattr(
        checks, "normalize_targets", lambda cfg: [make_target()])
    monkeypatch.setattr(
        checks, "run_bis_init_check",
        lambda cfg, session: {"state": "pass", "blockers": []})
    monkeypatch.setattr(
        checks, "_fetch_http_health", lambda target, cfg: _http_ok())
    out = checks.run_preopen(now=datetime(2026, 12, 3, 8, 50))
    assert out["preopen_state"] == checks.TRADE_TRADABLE
    assert len(out["services"]) == 1


def test_run_preopen_bis_fail(monkeypatch):
    monkeypatch.setattr(checks, "load_preopen_config", lambda: make_cfg())
    monkeypatch.setattr(
        checks, "normalize_targets", lambda cfg: [make_target()])
    monkeypatch.setattr(
        checks, "run_bis_init_check",
        lambda cfg, session: {
            "state": "fail",
            "blockers": [{"dimension": "bis_init", "object": "结转任务",
                          "reason": "执行失败"}]})
    monkeypatch.setattr(
        checks, "_fetch_http_health", lambda target, cfg: _http_ok())
    out = checks.run_preopen(now=datetime(2026, 12, 3, 8, 50))
    assert out["preopen_state"] == checks.TRADE_NOT_READY
    assert out["blockers"][0]["dimension"] == "bis_init"


def test_run_preopen_dim_exception_isolated(monkeypatch):
    monkeypatch.setattr(checks, "load_preopen_config", lambda: make_cfg())
    monkeypatch.setattr(
        checks, "normalize_targets", lambda cfg: [make_target()])
    monkeypatch.setattr(
        checks, "run_bis_init_check",
        lambda cfg, session: (_ for _ in ()).throw(RuntimeError("模拟崩溃")))
    monkeypatch.setattr(
        checks, "_fetch_http_health", lambda target, cfg: _http_ok())
    out = checks.run_preopen(now=datetime(2026, 12, 3, 8, 50))
    assert out["dimensions"]["bis_init"]["state"] == "fail"
    assert out["dimensions"]["core_services"]["state"] == "pass"


def test_run_preopen_degraded_when_unverified(monkeypatch):
    """交易时段心跳采集失败（evidence_unavailable）：无阻断但整体降级待确认。"""
    monkeypatch.setattr(checks, "load_preopen_config", lambda: make_cfg())
    monkeypatch.setattr(
        checks, "normalize_targets", lambda c: [make_target()])
    monkeypatch.setattr(
        checks, "run_bis_init_check",
        lambda c, s: {"state": "pass", "blockers": []})
    monkeypatch.setattr(
        checks, "_fetch_http_health", lambda t, c: _http_ok())
    monkeypatch.setattr(
        checks, "_run_channel_check",
        lambda c, s: {"state": "pass", "blockers": [],
                      "channels": [{"session_status": "evidence_unavailable"}]})
    out = checks.run_preopen(now=datetime(2026, 12, 3, 9, 30))
    assert out["preopen_state"] == checks.TRADE_DEGRADED
    assert out["blockers"] == []


def test_run_preopen_tradable_when_established(monkeypatch):
    """通道有明确 established 证据：整体可交易。"""
    monkeypatch.setattr(checks, "load_preopen_config", lambda: make_cfg())
    monkeypatch.setattr(
        checks, "normalize_targets", lambda c: [make_target()])
    monkeypatch.setattr(
        checks, "run_bis_init_check",
        lambda c, s: {"state": "pass", "blockers": []})
    monkeypatch.setattr(
        checks, "_fetch_http_health", lambda t, c: _http_ok())
    monkeypatch.setattr(
        checks, "_run_channel_check",
        lambda c, s: {"state": "pass", "blockers": [],
                      "channels": [{"session_status": "established"}]})
    out = checks.run_preopen(now=datetime(2026, 12, 3, 9, 30))
    assert out["preopen_state"] == checks.TRADE_TRADABLE


def test_has_unverified_channel_helper():
    assert checks._has_unverified_channel(
        {"trade_channels": {"channels": [
            {"session_status": "evidence_unavailable"}]}}) is True
    assert checks._has_unverified_channel(
        {"trade_channels": {"channels": [
            {"session_status": "established"}]}}) is False


# ---------------- 维度三：TCP ----------------

def test_tcp_probe_reachable(monkeypatch):
    class _S:
        def close(self):
            pass
    monkeypatch.setattr("socket.create_connection", lambda *a, **kw: _S())
    reachable, err = tcp_probe("10.0.0.1", 8080, 2)
    assert reachable is True and err == ""


def test_tcp_probe_timeout(monkeypatch):
    monkeypatch.setattr(
        "socket.create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(TimeoutError()))
    reachable, err = tcp_probe("10.0.0.1", 8080, 2)
    assert reachable is False and "超时" in err


def test_tcp_probe_refused(monkeypatch):
    monkeypatch.setattr(
        "socket.create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(ConnectionRefusedError()))
    reachable, err = tcp_probe("10.0.0.1", 8080, 2)
    assert reachable is False and "被拒绝" in err


def test_tcp_probe_hostname_fail(monkeypatch):
    import socket as _sock
    monkeypatch.setattr(
        "socket.create_connection",
        lambda *a, **kw: (_ for _ in ()).throw(_sock.gaierror()))
    reachable, err = tcp_probe("bad.host", 8080, 2)
    assert reachable is False and "解析失败" in err


# ---------------- 维度三：collect_heartbeat ----------------

def _hb_line(connections, node_status=True):
    """构造一条符合真实格式的前置机心跳日志行。"""
    conns = []
    for service_id, address, status in connections:
        conns.append({
            "address": address,
            "info": json.dumps({"serviceID": service_id}),
            "status": status,
        })
    body = json.dumps({"connections": conns, "status": node_status})
    return (datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " [INFO] 发送心跳: KsSocketMessage{body='"
            + body + "'}")


class FakeSshClient:
    """模拟 SshLogClient：返回预置的心跳行。"""

    def __init__(self, heartbeat_line=""):
        self._hb = heartbeat_line

    def exec_shell(self, command, timeout=None):
        return 0, self._hb, ""

    def close(self):
        pass


def test_heartbeat_requires_fresh_timestamp_and_real_boolean():
    line = _hb_line([("test", "unused", True)])
    old = (datetime.now() - timedelta(minutes=3)).strftime("%Y-%m-%d %H:%M:%S") + line[19:]
    assert collect_heartbeat(FakeSshClient(old), "test")["error"]
    assert not collect_heartbeat(FakeSshClient(old), "test", 5)["error"]
    for invalid in (line[19:], _hb_line([]), _hb_line([("test", "unused", "false")])):
        assert collect_heartbeat(FakeSshClient(invalid), "test")["error"]


def test_hb_parses_connections():
    line = _hb_line([
        ("CFETS-MKT-INFI-1", "10.253.3.95:17800", False),
        ("CFETS-IPD-INFI-1", "10.253.3.95:17685", True),
    ])
    hb = collect_heartbeat(FakeSshClient(line), "/tmp/x.log")
    assert hb["error"] == ""
    by_id = {c["service_id"]: c for c in hb["connections"]}
    assert by_id["CFETS-MKT-INFI-1"]["status"] is False
    assert by_id["CFETS-IPD-INFI-1"]["status"] is True


def test_hb_no_line():
    hb = collect_heartbeat(FakeSshClient("   "), "/tmp/x.log")
    assert hb["error"] != "" and hb["connections"] == []


def test_hb_bad_format():
    hb = collect_heartbeat(FakeSshClient("some random log line"), "/tmp/x.log")
    assert hb["error"] != ""


def test_hb_exec_error():
    from ai_ops.iquant.ssh_client import SshLogError

    class Bad:
        def exec_shell(self, command, timeout=None):
            raise SshLogError("认证失败")

        def close(self):
            pass
    assert collect_heartbeat(Bad(), "/tmp/x.log")["error"] != ""


# ---------------- 维度三：evaluate_channel（会话级） ----------------

_DEFAULT_SESSIONS = [
    {"service_id": "CFETS-IPD-INFI-1", "role": "交易(IPD)", "required": True},
    {"service_id": "CFETS-MKT-INFI-1", "role": "行情(MKT)", "required": False},
]


def make_ch_cfg(**kw):
    defaults = {
        "id": "CFETS", "market": "CFETS",
        "gateway_host": "10.242.184.54", "gateway_port": 8094,
        "ssh_host": "10.242.184.54",
        "log_path": "/home/admin/logs/front_cmdm/runtime.log",
        "sessions": _DEFAULT_SESSIONS}
    defaults.update(kw)
    return defaults


def make_ssh_defaults():
    return {"port": 22, "username": "admin", "password": "test",
            "key_filename": "", "timeout": 10}


def make_full_cfg(channels=None):
    return {
        "ssh_defaults": make_ssh_defaults(),
        "timeouts": {"tcp": 2, "http": 5, "sftp": 10},
        "channels": channels if channels is not None else [make_ch_cfg()]}


def _patch_tcp_ok(monkeypatch):
    monkeypatch.setattr(
        "ai_ops.iquant.preopen.channel.tcp_probe",
        lambda h, p, t: (True, ""))


def _patch_client(monkeypatch, line):
    monkeypatch.setattr(
        "ai_ops.iquant.preopen.channel.SshLogClient",
        lambda **kw: FakeSshClient(line))


def test_eval_no_host():
    r = evaluate_channel(make_ch_cfg(gateway_host=""),
                         make_ssh_defaults(), make_full_cfg(), "pre_open")
    assert r["state"] == CH_FAIL and "未配置网关地址" in r["reason"]


def test_eval_tcp_unreachable(monkeypatch):
    monkeypatch.setattr(
        "ai_ops.iquant.preopen.channel.tcp_probe",
        lambda h, p, t: (False, "模拟网络不通"))
    r = evaluate_channel(make_ch_cfg(), make_ssh_defaults(),
                         make_full_cfg(), "pre_open")
    assert r["state"] == CH_FAIL and r["network"] == "unreachable"


def test_eval_all_established_pass(monkeypatch):
    _patch_tcp_ok(monkeypatch)
    line = _hb_line([
        ("CFETS-IPD-INFI-1", "10.253.3.95:17685", True),
        ("CFETS-MKT-INFI-1", "10.253.3.95:17800", True)])
    _patch_client(monkeypatch, line)
    r = evaluate_channel(make_ch_cfg(), make_ssh_defaults(),
                         make_full_cfg(), "pre_open")
    assert r["state"] == CH_PASS and r["session_status"] == SESS_ESTABLISHED
    assert len(r["sessions"]) == 2


def test_eval_required_down_fail(monkeypatch):
    _patch_tcp_ok(monkeypatch)
    line = _hb_line([
        ("CFETS-IPD-INFI-1", "10.253.3.95:17685", False),
        ("CFETS-MKT-INFI-1", "10.253.3.95:17800", True)])
    _patch_client(monkeypatch, line)
    r = evaluate_channel(make_ch_cfg(), make_ssh_defaults(),
                         make_full_cfg(), "trading")
    assert r["state"] == CH_FAIL and r["session_status"] == SESS_DISCONNECTED
    assert "交易(IPD)" in r["reason"]


def test_eval_optional_down_degraded_pass(monkeypatch):
    """IPD 通、仅 MKT 不通：通道通过但标记 degraded，不阻断交易。"""
    _patch_tcp_ok(monkeypatch)
    line = _hb_line([
        ("CFETS-IPD-INFI-1", "10.253.3.95:17685", True),
        ("CFETS-MKT-INFI-1", "10.253.3.95:17800", False)])
    _patch_client(monkeypatch, line)
    r = evaluate_channel(make_ch_cfg(), make_ssh_defaults(),
                         make_full_cfg(), "trading")
    assert r["state"] == CH_PASS and r["session_status"] == SESS_DEGRADED
    assert "行情(MKT)" in r["reason"]


def test_eval_missing_required_service_fail(monkeypatch):
    """心跳里缺少配置的必需会话：视为不通。"""
    _patch_tcp_ok(monkeypatch)
    line = _hb_line([("CFETS-MKT-INFI-1", "10.253.3.95:17800", True)])
    _patch_client(monkeypatch, line)
    r = evaluate_channel(make_ch_cfg(), make_ssh_defaults(),
                         make_full_cfg(), "trading")
    assert r["state"] == CH_FAIL and r["session_status"] == SESS_DISCONNECTED


def test_eval_no_sessions_default_fail(monkeypatch):
    """未配 sessions：退化为对心跳全部连接整体判断，任一 down 即失败。"""
    _patch_tcp_ok(monkeypatch)
    line = _hb_line([
        ("CFETS-IPD-INFI-1", "10.253.3.95:17685", True),
        ("CFETS-MKT-INFI-1", "10.253.3.95:17800", False)])
    _patch_client(monkeypatch, line)
    r = evaluate_channel(make_ch_cfg(sessions=[]), make_ssh_defaults(),
                         make_full_cfg(), "trading")
    assert r["state"] == CH_FAIL


def test_eval_heartbeat_error(monkeypatch):
    _patch_tcp_ok(monkeypatch)
    _patch_client(monkeypatch, "   ")
    r = evaluate_channel(make_ch_cfg(), make_ssh_defaults(),
                         make_full_cfg(), "pre_open")
    assert r["state"] == CH_FAIL and r["session_status"] == SESS_UNAVAILABLE


def test_eval_no_log_path_fail(monkeypatch):
    # 固定前置 TCP 检查成功，避免真实探测失败掩盖本用例要验证的缺路径分支。
    _patch_tcp_ok(monkeypatch)
    r = evaluate_channel(make_ch_cfg(log_path=""), make_ssh_defaults(),
                         make_full_cfg(), "trading")
    assert r["state"] == CH_FAIL
    assert "log_path" in r["reason"]


# ---------------- 维度三：run_channel_check ----------------

def test_run_channel_skip():
    assert run_channel_check(
        make_full_cfg(channels=[]), "trading")["state"] == "skip"


def test_run_channel_all_pass(monkeypatch):
    monkeypatch.setattr(
        "ai_ops.iquant.preopen.channel.tcp_probe",
        lambda h, p, t: (True, ""))
    line = _hb_line([
        ("CFETS-IPD-INFI-1", "10.253.3.95:17685", True),
        ("CFETS-MKT-INFI-1", "10.253.3.95:17800", True)])
    monkeypatch.setattr(
        "ai_ops.iquant.preopen.channel.SshLogClient",
        lambda **kw: FakeSshClient(line))
    r = run_channel_check(make_full_cfg(), "pre_open")
    assert r["state"] == "pass" and r["blockers"] == []


def test_run_channel_one_fail(monkeypatch):
    monkeypatch.setattr(
        "ai_ops.iquant.preopen.channel.tcp_probe",
        lambda h, p, t: (False, "超时"))
    r = run_channel_check(make_full_cfg(), "pre_open")
    assert r["state"] == "fail" and len(r["blockers"]) == 1


def test_run_channel_exception_isolated(monkeypatch):
    monkeypatch.setattr(
        "ai_ops.iquant.preopen.channel.evaluate_channel",
        lambda ch, s, cfg, session: (_ for _ in ()).throw(
            RuntimeError("模拟崩溃")))
    r = run_channel_check(make_full_cfg(), "trading")
    assert r["state"] == "fail"
    assert "模拟崩溃" in r["channels"][0]["reason"]
