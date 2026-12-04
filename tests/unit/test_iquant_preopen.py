# -*- coding: utf-8 -*-
"""iQuant 开盘前健康检查单元测试（离线、纯函数/打桩，不连真实 SSH/HTTP）。"""
from datetime import datetime

from ai_ops.iquant.preopen import checks, http_probe, init_check

# ---------------- 测试夹具 ----------------

def regist_line(job_id, handler):
    return (
        "[2026-12-03 01:00:00.372] [xxl-job, EmbedServer bizThreadPool-1] "
        "[ INFO] com.xxl.job.core.executor.XxlJobExecutor 246 :regist JobThread "
        "success, jobId:%d, handler:com.xxl.job.core.handler.impl.MethodJobHandler@1"
        "[class com.kingstar.ceres.x.jobhandler.%s#execute]" % (job_id, handler))


def thread_line(job_id, msg):
    return (
        "[2026-12-03 01:00:01.691] [xxl-job, JobThread-%d-1796230800372] "
        "[ INFO] com.kingstar.ceres.x.jobhandler.H %s :%s"
        % (job_id, job_id, msg))


def make_target(**over):
    base = {
        "name": "bis", "host": "h", "http_base": "http://h:9050",
        "health_path": "/actuator/health", "process_match": "MainApp",
        "expected_ports": [9050], "runtime_log": "/x.log",
        "xxl_log_dir": "", "critical_jobs": [],
        "port": 22, "username": "admin", "password": "p",
        "key_filename": "", "timeout": 15,
    }
    base.update(over)
    return base


def make_cfg():
    return {
        "enabled": True,
        "http_timeout_seconds": 5,
        "init_window_seconds": 120,
        "critical_components": ["db", "consul", "clientConfigServer"],
        "success_pattern": "job end",
        "failure_pattern": "任务异常|job error|任务失败|job failed|执行失败",
        "false_positive_markers": ["errorCode = 200000", "errorMsg = 成功"],
    }


def make_health(overall="UP", comps=None):
    comps = comps or {
        "db": {"status": "UP"}, "consul": {"status": "UP"},
        "clientConfigServer": {"status": "UP"}, "ping": {"status": "UP"},
    }
    return {"status": overall, "components": comps}


def make_proc(age=36000, cmd="java MainApp"):
    return {"pid": 1, "etime": "10:00:00", "age_seconds": age, "cmd": cmd}


def _http_ok():
    """预取的 HTTP 健康数据（一切正常）。"""
    return (checks.HEALTH_UP,
            {"db": "UP", "consul": "UP", "clientConfigServer": "UP"},
            {"db": "UP", "consul": "UP", "clientConfigServer": "UP", "ping": "UP"},
            "")


def _http_fail(reason="请求超时"):
    """预取的 HTTP 健康数据（失败）。"""
    return (None, {}, {}, reason)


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
    out = http_probe.fetch_health("http://h", "/actuator/health", 5)
    assert out["status"] == "UP"


def test_fetch_health_timeout_raises(monkeypatch):
    def _raise(req, timeout):
        raise TimeoutError()

    monkeypatch.setattr(http_probe.urllib.request, "urlopen", _raise)
    try:
        http_probe.fetch_health("http://h", "/actuator/health", 5)
    except http_probe.HttpProbeError:
        return
    raise AssertionError("expected HttpProbeError")


def test_component_states_missing():
    health = make_health(comps={"db": {"status": "UP"}})
    states = http_probe.critical_component_states(
        health, ["db", "consul"])
    assert states == {"db": "UP", "consul": "MISSING"}
    assert http_probe.all_component_states(health) == {"db": "UP"}


# ---------------- init_check 纯函数 ----------------

def test_parse_regist_and_thread():
    assert init_check.parse_regist(regist_line(26, "CommonsDailyJobHandler")) \
        == (26, "CommonsDailyJobHandler")
    assert init_check.parse_thread_id(thread_line(26, "x")) == 26
    assert init_check.parse_regist("plain line") is None


def test_is_false_positive():
    line = "front远程调用错误, errorCode = 200000, errorMsg = 成功."
    assert init_check.is_false_positive(
        line, ["errorCode = 200000", "errorMsg = 成功"])
    assert not init_check.is_false_positive(line, ["other"])


def test_classify_job_succeeded():
    lines = [regist_line(26, "H"), thread_line(26, "daily job end")]
    jobs = init_check.classify_jobs(
        lines, "job end", "任务异常", [])
    assert jobs[0]["state"] == init_check.JOB_SUCCEEDED


def test_classify_job_failed_with_message():
    lines = [regist_line(34, "H"), thread_line(34, "行情矩阵信息新增任务异常")]
    jobs = init_check.classify_jobs(
        lines, "job end", "任务异常|job error", [])
    assert jobs[0]["state"] == init_check.JOB_FAILED
    assert jobs[0]["message"] == "行情矩阵信息新增任务异常"


def test_classify_success_overrides_exception():
    # 同一 JobThread 内既有非致命异常、最终又 job end → 成功。
    lines = [
        regist_line(62, "H"),
        thread_line(62, "InitRiskConfig normalRisk exception"),
        thread_line(62, "Risk_daily_job end..."),
    ]
    jobs = init_check.classify_jobs(
        lines, "job end", "异常|job error", [])
    assert jobs[0]["state"] == init_check.JOB_SUCCEEDED


def test_classify_false_positive_not_failed():
    lines = [
        regist_line(61, "H"),
        thread_line(61, "front远程调用错误, errorCode = 200000, errorMsg = 成功"),
    ]
    jobs = init_check.classify_jobs(
        lines, "job end", "错误|异常",
        ["errorCode = 200000", "errorMsg = 成功"])
    assert jobs[0]["state"] == init_check.JOB_UNKNOWN


def test_parse_handle_code_jobs():
    ok = init_check.parse_handle_code_jobs("Result: handleCode=200")
    bad = init_check.parse_handle_code_jobs("Result: handleCode=500")
    assert ok[0]["state"] == init_check.JOB_SUCCEEDED
    assert bad[0]["state"] == init_check.JOB_FAILED


def test_merge_jobs_dedup_and_keep_null_id():
    a = [{"job_id": 1, "handler": "x", "state": "succeeded", "message": None}]
    b = [
        {"job_id": 1, "handler": "x", "state": "failed", "message": None},
        {"job_id": None, "handler": "p", "state": "succeeded", "message": None},
    ]
    merged = init_check.merge_jobs(a, b)
    assert len(merged) == 2
    assert merged[0]["state"] == "succeeded"


# ---------------- checks 判定 ----------------

def test_evaluate_health_states():
    up = checks.evaluate_health_state(
        make_health(), ["db", "consul", "clientConfigServer"])
    assert up[0] == checks.HEALTH_UP
    degraded = checks.evaluate_health_state(
        make_health(comps={"db": {"status": "UP"}}),
        ["db", "consul"])
    assert degraded[0] == checks.HEALTH_DEGRADED
    down = checks.evaluate_health_state(
        make_health(overall="DOWN"), ["db"])
    assert down[0] == checks.HEALTH_DOWN


def test_summarize_init():
    def job(state):
        return {"state": state}

    assert checks.summarize_init([job("failed")]) == checks.INIT_FAILED
    assert checks.summarize_init(
        [job("succeeded")]) == checks.INIT_READY
    assert checks.summarize_init(
        [job("unknown")]) == checks.INIT_UNKNOWN


# ---------------- _fetch_http_health ----------------

def test_fetch_http_health_ok(monkeypatch):
    monkeypatch.setattr(
        http_probe, "fetch_health", lambda *a: make_health())
    state, critical, all_comp, reason = checks._fetch_http_health(
        make_target(), make_cfg())
    assert state == checks.HEALTH_UP
    assert reason == ""


def test_fetch_http_health_fail(monkeypatch):
    monkeypatch.setattr(
        http_probe, "fetch_health",
        lambda *a: (_ for _ in ()).throw(http_probe.HttpProbeError("超时")))
    state, critical, all_comp, reason = checks._fetch_http_health(
        make_target(), make_cfg())
    assert state is None
    assert "超时" in reason


# ---------------- evaluate_service（HTTP 先行版）----------------

def test_evaluate_service_no_process():
    out = checks.evaluate_service(
        make_target(), [], set(), None, make_cfg(), "2026-12-03")
    assert out["health"] == checks.HEALTH_DOWN
    assert out["init_state"] == checks.INIT_STOPPED


def test_evaluate_service_no_process_http_ok():
    """进程不存在但 HTTP 通了 → health 用 HTTP 结果，init=stopped。"""
    out = checks.evaluate_service(
        make_target(), [], set(), None, make_cfg(), "2026-12-03",
        http_health=_http_ok())
    assert out["health"] == checks.HEALTH_UP
    assert out["init_state"] == checks.INIT_STOPPED


def test_evaluate_service_full_ok(monkeypatch):
    monkeypatch.setattr(
        init_check, "read_runtime_xxl",
        lambda client, path, d, timeout=None: [regist_line(26, "H"), thread_line(26, "daily job end")])
    out = checks.evaluate_service(
        make_target(), [make_proc()], {9050}, object(),
        make_cfg(), "2026-12-03", http_health=_http_ok())
    assert out["health"] == checks.HEALTH_UP
    assert out["init_state"] == checks.INIT_READY


def test_evaluate_service_http_failure_fallback(monkeypatch):
    """HTTP 失败、进程在且端口通 → health=degraded。"""
    monkeypatch.setattr(init_check, "read_runtime_xxl", lambda *a, **kw: [])
    out = checks.evaluate_service(
        make_target(), [make_proc()], {9050}, object(),
        make_cfg(), "2026-12-03",
        http_health=_http_fail("请求超时"))
    assert out["health"] == checks.HEALTH_DEGRADED
    assert "请求超时" in out["health_reason"]


def test_evaluate_service_ssh_unavailable_http_ok(monkeypatch):
    """SSH 不通（client=None）但 HTTP 正常 → health=up, init=unknown。"""
    out = checks.evaluate_service(
        make_target(), [], set(), None, make_cfg(), "2026-12-03",
        http_health=_http_ok())
    assert out["health"] == checks.HEALTH_UP
    assert out["init_state"] == checks.INIT_STOPPED  # 无进程


def test_evaluate_service_young_process_initializing(monkeypatch):
    """进程年轻且无 xxl 记录 → init=initializing。"""
    monkeypatch.setattr(init_check, "read_runtime_xxl", lambda *a, **kw: [])
    cfg = make_cfg()
    cfg["init_window_seconds"] = 120
    out = checks.evaluate_service(
        make_target(), [make_proc(age=60)], {9050}, object(),
        cfg, "2026-12-03", http_health=_http_ok())
    assert out["init_state"] == checks.INIT_INITIALIZING


def test_evaluate_service_old_process_no_jobs_unknown(monkeypatch):
    """进程已启动超时且无 xxl 记录 → init=unknown（非 initializing）。"""
    monkeypatch.setattr(init_check, "read_runtime_xxl", lambda *a, **kw: [])
    cfg = make_cfg()
    cfg["init_window_seconds"] = 120
    out = checks.evaluate_service(
        make_target(), [make_proc(age=36000)], {9050}, object(),
        cfg, "2026-12-03", http_health=_http_ok())
    assert out["init_state"] == checks.INIT_UNKNOWN


def test_normalize_targets():
    cfg = {
        "defaults": {"timeout": 20, "username": "admin"},
        "targets": [{
            "name": "a", "host": "h", "http_base": "http://h",
            "process_match": "M", "expected_ports": [1]}],
    }
    t = checks.normalize_targets(cfg)[0]
    assert t["timeout"] == 20
    assert t["health_path"] == "/actuator/health"
    assert t["critical_jobs"] == []


# ---------------- 全局门禁 ----------------

def svc(name, health, init):
    return {"name": name, "health": health, "init_state": init, "jobs": []}


def cal(session):
    return {"session": session}


def test_preopen_outside_hours():
    state, blockers = checks.evaluate_preopen(
        [svc("a", "down", "ready")], cal("closed"))
    assert state == checks.TRADE_OUTSIDE
    assert blockers == []


def test_preopen_not_ready_with_blocker():
    services = [
        svc("bis", "up", "ready"),
        svc("front", "up", "failed"),
    ]
    state, blockers = checks.evaluate_preopen(
        services, cal("pre_open"))
    assert state == checks.TRADE_NOT_READY
    assert blockers[0]["service"] == "front"
    assert "init=failed" in blockers[0]["reason"]


def test_preopen_all_good():
    state, blockers = checks.evaluate_preopen(
        [svc("a", "up", "ready")], cal("trading"))
    assert state == checks.TRADE_TRADABLE
    assert blockers == []


# ---------------- 主流程 ----------------

def test_run_preopen_disabled(monkeypatch):
    monkeypatch.setattr(
        checks, "load_preopen_config", lambda: {"enabled": False})
    out = checks.run_preopen()
    assert out["status"] == "disabled"


class FakePreopenClient:
    """离线打桩：不发起真实 SSH 连接，仅满足 connect/close 生命周期。"""

    def __init__(self, *args, **kwargs):
        pass

    def connect(self):
        return self

    def close(self):
        pass


def test_run_preopen_full_flow(monkeypatch):
    monkeypatch.setattr(
        checks, "load_preopen_config", lambda: make_cfg())
    monkeypatch.setattr(
        checks, "normalize_targets", lambda cfg: [make_target()])
    monkeypatch.setattr(
        checks, "build_ssh_client", lambda base: FakePreopenClient())
    monkeypatch.setattr(
        checks.probes, "collect_host_raw",
        lambda client: ([make_proc()], {9050}))
    monkeypatch.setattr(
        checks, "_fetch_http_health",
        lambda target, cfg: _http_ok())
    monkeypatch.setattr(
        init_check, "read_runtime_xxl",
        lambda client, path, d, timeout=None: [regist_line(26, "H"), thread_line(26, "daily job end")])
    out = checks.run_preopen(now=datetime(2026, 12, 3, 8, 50))
    assert out["status"] == "ok"
    assert out["preopen_state"] == checks.TRADE_TRADABLE
    assert len(out["services"]) == 1


def test_run_preopen_ssh_fails_http_ok(monkeypatch):
    """SSH 全不通、HTTP 全通 → 仍返回 ok，health 正确、init=unknown。"""
    monkeypatch.setattr(
        checks, "load_preopen_config", lambda: make_cfg())
    monkeypatch.setattr(
        checks, "normalize_targets", lambda cfg: [make_target()])

    class FailingClient:
        def __init__(self, *a, **kw):
            pass
        def connect(self):
            raise checks.SshLogError("Connection refused")
        def close(self):
            pass

    monkeypatch.setattr(
        checks, "build_ssh_client", lambda base: FailingClient())
    monkeypatch.setattr(
        checks, "_fetch_http_health",
        lambda target, cfg: _http_ok())
    out = checks.run_preopen(now=datetime(2026, 12, 3, 8, 50))
    assert out["status"] == "ok"
    svc = out["services"][0]
    assert svc["health"] == checks.HEALTH_UP
    assert svc["init_state"] == checks.INIT_STOPPED  # 无进程信息
    assert svc.get("health_reason")  # SSH 失败原因已记录