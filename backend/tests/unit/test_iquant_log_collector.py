# -*- coding: utf-8 -*-
"""iQuant 技术报错日志采集器单元测试（离线打桩，不连真实 SSH 与 GaussDB）。"""

from ai_ops.iquant import log_collector as LC

NPE_BYTES = (
    '[2026-11-24 10:23:11.456 +0800] [DEV] [risk] [74910] [t1] [admin] '
    '[tr] [sp] [/u] [ERROR] c.k.x.Svc 12 :处理失败\n'
    'java.lang.NullPointerException: null\n'
    '    at c.k.x.Svc.handle(Svc.java:123)\n').encode("utf-8")

# 与 NPE_BYTES 同指纹（时间戳不同、消息骨架与异常相同），用于验证增量指纹去重。
NPE_BYTES2 = (
    '[2026-11-24 11:00:00.000 +0800] [DEV] [risk] [74910] [t1] [admin] '
    '[tr] [sp] [/u] [ERROR] c.k.x.Svc 12 :处理失败\n'
    'java.lang.NullPointerException: null\n'
    '    at c.k.x.Svc.handle(Svc.java:123)\n').encode("utf-8")

MYSTERY_BYTES = (
    '[2026-11-24 11:00:00.000 +0800] [DEV] [risk] [74910] [t2] [] [] [] [] '
    '[ERROR] c.k.x.W 5 :未知问题\n'
    'com.corp.MysteryFailure: boom\n'
    '    at c.k.x.W.go(W.java:5)\n').encode("utf-8")

# 噪声 ERROR：var_log 纯消息（无异常堆栈），命中 ignore_patterns。
NOISE_BYTES = (
    '[2026-11-24 10:00:00.000 +0800] [DEV] [risk] [74910] [t1] [admin] '
    '[tr] [sp] [/u] [ERROR] c.k.x.Svc 1 :No current user in the context!\n'
).encode("utf-8")


def _enabled_cfg(**over):
    cfg = dict(LC._DEFAULTS)
    cfg.update({"enabled": True, "files": ["/x/runtime.log"],
                "include_levels": ["ERROR"], "max_bytes_per_run": 1_000_000})
    cfg.update(over)
    return cfg


def _fkey(path, host=None):
    return LC.LogCursorStore.make_file_key(host or LC._DEFAULTS["host"], path)


class FakeSsh:
    def __init__(self, files, inode=100):
        self.files = files
        self.inode = inode

    def stat_file(self, path):
        return len(self.files[path]), self.inode

    def read_range(self, path, offset, length):
        return self.files[path][offset:offset + length]

    def close(self):
        pass


class FakeSvc:
    def __init__(self):
        self.calls = []

    def diagnose_many_isolated(self, recs, escalate_flags=None, _ctx=None):
        self.calls.append((recs, _ctx))
        return [(r, {"rule_res": {}, "answer": {}}) for r in recs]

    def close(self):
        pass


class ErrorSvc:
    def diagnose_many_isolated(self, recs, escalate_flags=None, _ctx=None):
        return [(r, {"_diagnose_error": "boom"}) for r in recs]

    def close(self):
        pass


def test_disabled_returns_disabled(monkeypatch):
    monkeypatch.setattr(LC, "load_log_config",
                        lambda: dict(LC._DEFAULTS, enabled=False))
    assert LC.run_log_collection()["status"] == "disabled"


def test_full_run_diagnoses_and_advances(monkeypatch, tmp_path):
    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg())
    svc = FakeSvc()
    cursor = LC.LogCursorStore(path=tmp_path / "c.json")
    s = LC.run_log_collection(
        svc=svc, client=FakeSsh({"/x/runtime.log": NPE_BYTES}), cursor=cursor)
    assert s["status"] == "ok"
    assert s["diagnosed"] == 1
    assert s["bytes_read"] == len(NPE_BYTES)
    # offset 推进到文件末尾；记录来源为 npe 且以 iquant_ 开头
    assert cursor.file_state(_fkey("/x/runtime.log"))["offset"] == len(NPE_BYTES)
    rec = svc.calls[0][0][0]
    assert rec["source"] == "iquant_log_npe"
    assert rec["ldate"] == "20261124"


def test_second_run_skips_when_caught_up(monkeypatch, tmp_path):
    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg())
    path = tmp_path / "c.json"
    args = dict(svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES}))
    s1 = LC.run_log_collection(cursor=LC.LogCursorStore(path=path), **args)
    assert s1["diagnosed"] == 1
    # 已追平无新数据：不重读，零字节，也不重复诊断
    s2 = LC.run_log_collection(cursor=LC.LogCursorStore(path=path), **args)
    assert s2["diagnosed"] == 0
    assert s2["bytes_read"] == 0
    assert s2["skipped_seen"] == 0


def test_increment_keeps_new_event_with_same_template(monkeypatch, tmp_path):
    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg())
    path = tmp_path / "c.json"
    LC.run_log_collection(
        svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES}),
        cursor=LC.LogCursorStore(path=path))
    # 文件追加一个同指纹事件（时间戳不同、消息骨架相同），必须保留新事件
    s2 = LC.run_log_collection(
        svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES + NPE_BYTES2}),
        cursor=LC.LogCursorStore(path=path))
    assert s2["diagnosed"] == 1
    assert s2["skipped_seen"] == 0
    assert s2["bytes_read"] == len(NPE_BYTES2)


def test_noise_event_suppressed(monkeypatch, tmp_path):
    monkeypatch.setattr(
        LC, "load_log_config",
        lambda: _enabled_cfg(
            ignore_patterns=["No current user in the context!"]))
    svc = FakeSvc()
    cursor = LC.LogCursorStore(path=tmp_path / "c.json")
    s = LC.run_log_collection(
        svc=svc, client=FakeSsh({"/x/runtime.log": NOISE_BYTES}), cursor=cursor)
    assert s["suppressed"] == 1
    assert s["diagnosed"] == 0
    assert s["errors"] == 0
    # 噪声不触发任何诊断调用
    assert svc.calls == []
    # 噪声不是错误，offset 正常推进到文件尾
    assert cursor.file_state(_fkey("/x/runtime.log"))["offset"] == len(NOISE_BYTES)


def test_mixed_noise_and_real_event(monkeypatch, tmp_path):
    monkeypatch.setattr(
        LC, "load_log_config",
        lambda: _enabled_cfg(
            ignore_patterns=["No current user in the context!"]))
    svc = FakeSvc()
    combined = NOISE_BYTES + NPE_BYTES
    s = LC.run_log_collection(
        svc=svc, client=FakeSsh({"/x/runtime.log": combined}),
        cursor=LC.LogCursorStore(path=tmp_path / "c.json"))
    assert s["suppressed"] == 1
    assert s["diagnosed"] == 1
    # 只有真实事件进入诊断，噪声被剔除
    assert len(svc.calls[0][0]) == 1


def test_no_patterns_keeps_noise_as_event(monkeypatch, tmp_path):
    # 未配置 ignore_patterns 时，噪声型消息仍作为普通事件诊断（不静默丢弃）。
    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg())
    s = LC.run_log_collection(
        svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NOISE_BYTES}),
        cursor=LC.LogCursorStore(path=tmp_path / "c.json"))
    assert s["suppressed"] == 0
    assert s["diagnosed"] == 1


def test_rotation_inode_change_resets_offset(monkeypatch, tmp_path):
    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg())
    path = tmp_path / "c.json"
    LC.run_log_collection(
        svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES}, inode=100),
        cursor=LC.LogCursorStore(path=path))
    # 新文件 inode 变化（logrotate），offset 应重置并重新诊断，而非当作已见。
    s = LC.run_log_collection(
        svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES}, inode=200),
        cursor=LC.LogCursorStore(path=path))
    assert s["diagnosed"] == 1
    assert s["skipped_seen"] == 0


def test_diagnose_error_keeps_offset(monkeypatch, tmp_path):
    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg())
    cursor = LC.LogCursorStore(path=tmp_path / "c.json")
    s = LC.run_log_collection(
        svc=ErrorSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES}),
        cursor=cursor)
    assert s["errors"] == 1
    # 失败不推进 offset，下轮整段重读
    assert cursor.file_state(_fkey("/x/runtime.log"))["offset"] == 0


def test_truncation_reports_and_keeps_breakpoint(monkeypatch, tmp_path):
    monkeypatch.setattr(
        LC, "load_log_config",
        lambda: _enabled_cfg(max_bytes_per_run=20))
    cursor = LC.LogCursorStore(path=tmp_path / "c.json")
    s = LC.run_log_collection(
        svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES}),
        cursor=cursor)
    assert s["truncated"] is True
    assert cursor.file_state(_fkey("/x/runtime.log"))["offset"] == 20


def test_unclassified_record_source(monkeypatch, tmp_path):
    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg())
    svc = FakeSvc()
    LC.run_log_collection(
        svc=svc, client=FakeSsh({"/x/runtime.log": MYSTERY_BYTES}),
        cursor=LC.LogCursorStore(path=tmp_path / "c.json"))
    rec = svc.calls[0][0][0]
    assert rec["source"] == "iquant_log_unclassified"
    assert LC.UNCLASSIFIED_CN  # 文本含未识别措辞，规则不命中、保留低置信度


def test_scheduler_registers_log_job(monkeypatch):
    from ai_ops.scheduler import runner
    monkeypatch.setattr(LC, "load_log_config",
                        lambda: _enabled_cfg(interval_minutes=3))
    sched = runner.build_scheduler()
    job = sched.get_job("iquant_log_realtime")
    assert job is not None
    assert job.max_instances == 1


# ---------------- 多 target / 多格式 / 连接复用 ----------------

QTP_BYTES = (
    '[ERROR] 2026-11-24 10:23:11.456 +0800 c.k.x.BacktestService:[123] - 计算失败\n'
    'java.lang.NullPointerException: null\n'
    '    at c.k.x.BacktestService.run(BacktestService.java:123)\n').encode("utf-8")


class FakeSshMulti:
    """按 host 区分的打桩客户端，并记录每个 host 的创建次数。"""
    created = []

    def __init__(self, host, tree, inode):
        self.host = host
        self.tree = tree
        self.inode = inode
        self.closed = False
        FakeSshMulti.created.append(host)

    def stat_file(self, path):
        return len(self.tree[path]), self.inode

    def read_range(self, path, offset, length):
        return self.tree[path][offset:offset + length]

    def close(self):
        self.closed = True


def test_normalize_targets_new_structure():
    cfg = {
        "defaults": {"port": 22, "username": "admin", "format": "var_log",
                     "include_levels": ["ERROR"], "max_bytes_per_run": 1000},
        "targets": [
            {"name": "a", "host": "h1", "files": ["/f1"]},
            {"name": "b", "host": "h2", "format": "qtp",
             "service_name": "real-b", "files": ["/f2", "/f3"]},
        ],
    }
    ts = LC.normalize_targets(cfg)
    assert len(ts) == 2
    assert ts[0]["host"] == "h1"
    assert ts[0]["service_name"] == "a"          # 缺省用 name
    assert ts[0]["format"] == "var_log"          # 继承 defaults
    assert ts[1]["format"] == "qtp"              # target 覆盖
    assert ts[1]["service_name"] == "real-b"
    assert ts[1]["max_bytes_per_run"] == 1000    # 继承


def test_normalize_targets_legacy_flat():
    ts = LC.normalize_targets(_enabled_cfg())
    assert len(ts) == 1
    assert ts[0]["host"] == LC._DEFAULTS["host"]
    assert ts[0]["service_name"] == "fiims-risk"
    assert ts[0]["format"] == "var_log"
    assert ts[0]["files"] == ["/x/runtime.log"]


def test_multi_target_multi_format(monkeypatch, tmp_path):
    trees = {
        "192.0.2.12": ({"/a/runtime.log": NPE_BYTES}, 101),
        "192.0.2.13": ({"/b/error.log": QTP_BYTES}, 202),
    }
    FakeSshMulti.created = []
    monkeypatch.setattr(
        LC, "build_ssh_client",
        lambda cfg, host=None: FakeSshMulti(host, trees[host][0], trees[host][1]))
    cfg = {
        "enabled": True, "interval_minutes": 5,
        "defaults": {"port": 22, "username": "admin",
                     "include_levels": ["ERROR"],
                     "max_bytes_per_run": 1000000, "format": "var_log"},
        "targets": [
            {"name": "svc-a", "host": "192.0.2.12",
             "files": ["/a/runtime.log"]},
            {"name": "svc-b", "host": "192.0.2.13", "format": "qtp",
             "files": ["/b/error.log"]},
        ],
    }
    monkeypatch.setattr(LC, "load_log_config", lambda: cfg)
    svc = FakeSvc()
    cursor = LC.LogCursorStore(path=tmp_path / "c.json")
    s = LC.run_log_collection(svc=svc, cursor=cursor)
    assert s["status"] == "ok"
    assert (s["targets"], s["files"], s["diagnosed"]) == (2, 2, 2)
    # 每个 host 各创建一个连接。
    assert sorted(FakeSshMulti.created) == ["192.0.2.12", "192.0.2.13"]
    # 状态按 host|file 主键隔离，两个 key 都存在且 offset 已推进。
    assert cursor.file_state(cursor.make_file_key("192.0.2.12", "/a/runtime.log"))["offset"] == len(NPE_BYTES)
    assert cursor.file_state(cursor.make_file_key("192.0.2.13", "/b/error.log"))["offset"] == len(QTP_BYTES)
    # var_log 与 qtp 里的 NPE 都正确归类到同一 runbook 类型。
    assert all(r["source"] == "iquant_log_npe"
               for recs, _ in svc.calls for r in recs)


def test_same_host_connection_reused(monkeypatch, tmp_path):
    tree = {"/b1/error.log": QTP_BYTES, "/b2/error.log": QTP_BYTES}
    FakeSshMulti.created = []
    monkeypatch.setattr(
        LC, "build_ssh_client",
        lambda cfg, host=None: FakeSshMulti(host, tree, 202))
    cfg = {
        "enabled": True,
        "defaults": {"include_levels": ["ERROR"], "max_bytes_per_run": 1000000,
                     "format": "qtp"},
        "targets": [
            {"name": "t1", "host": "192.0.2.13", "files": ["/b1/error.log"]},
            {"name": "t2", "host": "192.0.2.13", "files": ["/b2/error.log"]},
        ],
    }
    monkeypatch.setattr(LC, "load_log_config", lambda: cfg)
    s = LC.run_log_collection(
        svc=FakeSvc(), cursor=LC.LogCursorStore(path=tmp_path / "c.json"))
    # 同 host 两个 target 只建一条连接，两个文件都正常诊断。
    assert FakeSshMulti.created == ["192.0.2.13"]
    assert (s["files"], s["diagnosed"]) == (2, 2)


# ---------------- 首次采集位置（start_position） ----------------

def test_start_position_end_skips_history(monkeypatch, tmp_path):
    monkeypatch.setattr(
        LC, "load_log_config",
        lambda: _enabled_cfg(start_position="end"))
    cursor = LC.LogCursorStore(path=tmp_path / "c.json")
    s = LC.run_log_collection(
        svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES}), cursor=cursor)
    # 首次只追新：跳过历史、不诊断、零读取，offset 直接定位到当前末尾。
    assert s["diagnosed"] == 0
    assert s["bytes_read"] == 0
    assert cursor.file_state(_fkey("/x/runtime.log"))["offset"] == len(NPE_BYTES)


def test_start_position_end_then_growth(monkeypatch, tmp_path):
    monkeypatch.setattr(
        LC, "load_log_config",
        lambda: _enabled_cfg(start_position="end"))
    path = tmp_path / "c.json"
    # 首次定位到当前末尾。
    LC.run_log_collection(
        svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES}),
        cursor=LC.LogCursorStore(path=path))
    # 文件追加一个不同指纹的新报错，第二轮只诊断新增部分。
    grown = NPE_BYTES + MYSTERY_BYTES
    s = LC.run_log_collection(
        svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": grown}),
        cursor=LC.LogCursorStore(path=path))
    assert s["diagnosed"] == 1
    assert s["bytes_read"] == len(MYSTERY_BYTES)


def test_events_survive_split_headers_stack_and_short_reads(monkeypatch, tmp_path):
    class ShortRead(FakeSsh):
        def read_range(self, path, offset, length):
            return super().read_range(path, offset, min(17, length))

    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg(max_bytes_per_run=50))
    path = "/x/runtime.log"
    raw = NPE_BYTES + MYSTERY_BYTES
    svc = FakeSvc()
    ssh = ShortRead({path: raw})
    size = 0
    for _ in range(40):
        cursor = LC.LogCursorStore(tmp_path / "cursor.json")
        result = LC.run_log_collection(svc=svc, client=ssh, cursor=cursor)
        size += result["bytes_read"]
        if not result["truncated"]:
            break
    assert size == len(raw)
    assert cursor.file_state(_fkey(path))["offset"] == len(raw)
    records = [row["log_event"] for rows, _ in svc.calls for row in rows]
    assert len(records) == 2
    assert "NullPointerException" in records[0]
    assert "MysteryFailure" in records[1]
    assert "NullPointerException" not in (tmp_path / "cursor.json").read_text()


def test_missing_tail_after_restart_rewinds_to_event_boundary(monkeypatch, tmp_path):
    path = "/x/runtime.log"
    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg(max_bytes_per_run=55))
    svc = FakeSvc()
    ssh = FakeSsh({path: NPE_BYTES})
    monkeypatch.setattr(LC.chunks, "_TAILS", LC.chunks.OrderedDict())
    for attempt in range(10):
        if attempt == 1:
            LC.chunks._TAILS.clear()
        result = LC.run_log_collection(svc=svc, client=ssh, cursor=LC.LogCursorStore(tmp_path / "c.json"))
        if not result["truncated"]:
            break
    assert not result["truncated"]
    assert len(svc.calls) == 1
    assert "Svc.java:123" in svc.calls[0][0][0]["log_event"]


def test_invalid_pending_length_cannot_skip_log_bytes(tmp_path):
    import pytest

    path = tmp_path / "log.json"
    path.write_text('{"files": {"test": {"offset": 5, "pending": -1}}}', encoding="utf-8")
    with pytest.raises(ValueError, match="待重读"):
        LC.LogCursorStore(path=path)


def test_unfinished_last_line_waits_for_append(monkeypatch, tmp_path):
    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg())
    path = "/x/runtime.log"
    svc = FakeSvc()
    cursor = LC.LogCursorStore(tmp_path / "cursor.json")
    partial = MYSTERY_BYTES.rstrip(b"\r\n")
    ssh = FakeSsh({path: partial})
    assert LC.run_log_collection(svc=svc, client=ssh, cursor=cursor)["truncated"]
    idle = LC.run_log_collection(svc=svc, client=ssh, cursor=cursor)
    assert idle["truncated"] and not idle["bytes_read"] and not svc.calls
    result = LC.run_log_collection(svc=svc, client=FakeSsh({path: partial + b"\n"}), cursor=cursor)
    assert not result["truncated"] and result["diagnosed"] == 1
