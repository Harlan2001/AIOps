# -*- coding: utf-8 -*-
"""iQuant 技术报错日志采集器单元测试（离线打桩，不连真实 SSH 与 GaussDB）。"""
import pytest

from ai_ops.iquant import log_collector as LC

NPE_BYTES = (
    '[2026-11-24 10:23:11.456 +0800] [DEV] [risk] [74910] [t1] [admin] '
    '[tr] [sp] [/u] [ERROR] c.k.x.Svc 12 :处理失败\n'
    'java.lang.NullPointerException: null\n'
    '    at c.k.x.Svc.handle(Svc.java:123)\n').encode("utf-8")

MYSTERY_BYTES = (
    '[2026-11-24 11:00:00.000 +0800] [DEV] [risk] [74910] [t2] [] [] [] [] '
    '[ERROR] c.k.x.W 5 :未知问题\n'
    'com.corp.MysteryFailure: boom\n'
    '    at c.k.x.W.go(W.java:5)\n').encode("utf-8")


def _enabled_cfg(**over):
    cfg = dict(LC._DEFAULTS)
    cfg.update({"enabled": True, "files": ["/x/runtime.log"],
                "include_levels": ["ERROR"], "max_bytes_per_run": 1_000_000})
    cfg.update(over)
    return cfg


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
    assert cursor.file_state("/x/runtime.log")["offset"] == len(NPE_BYTES)
    rec = svc.calls[0][0][0]
    assert rec["source"] == "iquant_log_npe"
    assert rec["ldate"] == "20261124"


def test_second_run_skips_seen(monkeypatch, tmp_path):
    monkeypatch.setattr(LC, "load_log_config", lambda: _enabled_cfg())
    path = tmp_path / "c.json"
    args = dict(svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES}))
    s1 = LC.run_log_collection(cursor=LC.LogCursorStore(path=path), **args)
    assert s1["diagnosed"] == 1
    s2 = LC.run_log_collection(cursor=LC.LogCursorStore(path=path), **args)
    assert s2["diagnosed"] == 0
    assert s2["skipped_seen"] == 1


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
    assert cursor.file_state("/x/runtime.log")["offset"] == 0


def test_truncation_reports_and_keeps_breakpoint(monkeypatch, tmp_path):
    monkeypatch.setattr(
        LC, "load_log_config",
        lambda: _enabled_cfg(max_bytes_per_run=20))
    cursor = LC.LogCursorStore(path=tmp_path / "c.json")
    s = LC.run_log_collection(
        svc=FakeSvc(), client=FakeSsh({"/x/runtime.log": NPE_BYTES}),
        cursor=cursor)
    assert s["truncated"] is True
    assert cursor.file_state("/x/runtime.log")["offset"] == 20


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
