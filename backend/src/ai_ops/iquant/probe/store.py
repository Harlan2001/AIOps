# -*- coding: utf-8 -*-
"""探测快照的内存最新态 + 本地 JSON 持久化。

第一阶段只保留"最新态"：调度每轮成功后覆盖写入，重启后下一轮探测即恢复；
本地文件位于 var/state（gitignore，不入库）。API 优先读内存，缺失时回退文件。
"""
import json
import logging

from ...paths import state_file
from .status import run_probe

logger = logging.getLogger(__name__)
_latest = None


def _path():
    return state_file("iquant_probe_status")


def save_snapshot(snapshot):
    """同时更新内存最新态与本地快照（原子替换）。"""
    global _latest
    _latest = snapshot
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2),
        encoding="utf-8")
    tmp.replace(path)


def load_snapshot():
    """读取最新态：内存优先，其次本地文件；均无则 None。"""
    global _latest
    if _latest is not None:
        return _latest
    path = _path()
    if path.exists():
        _latest = json.loads(path.read_text(encoding="utf-8"))
    return _latest


def run_probe_job():
    """调度入口：执行探测，成功则更新快照；disabled 时原样返回。"""
    snapshot = run_probe()
    if snapshot.get("status") == "ok":
        save_snapshot(snapshot)
        logger.info(
            "iQuant 状态探测完成：tradable=%s，服务数=%d",
            snapshot.get("tradable_state"),
            snapshot["summary"]["total"])
    return snapshot
