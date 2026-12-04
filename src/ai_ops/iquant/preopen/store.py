# -*- coding: utf-8 -*-
"""开盘前检查快照的内存最新态 + 本地 JSON 持久化。

只保留最新态：调度/手动检查成功后覆盖写入，重启后下一轮即恢复；
本地文件位于 var/state（gitignore，不入库）。API 优先读内存，缺失回退文件。
"""
import json
import logging

from ...paths import state_file
from .checks import run_preopen

logger = logging.getLogger(__name__)
_latest = None


def _path():
    return state_file("iquant_preopen_status")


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


def run_preopen_job():
    """调度/手动入口：执行检查，成功则更新快照；disabled 时原样返回。"""
    snapshot = run_preopen()
    if snapshot.get("status") == "ok":
        save_snapshot(snapshot)
        logger.info(
            "iQuant 开盘前检查完成：preopen=%s，服务数=%d",
            snapshot.get("preopen_state"),
            snapshot["summary"]["total"])
    return snapshot


def run_preopen_scheduled_job():
    """定时入口：非交易日跳过（不更新快照），交易日执行检查。"""
    from datetime import datetime

    from ..probe import calendar as cal_mod

    now = datetime.now()
    if not cal_mod.is_trading_day(now):
        logger.info("非交易日，跳过开盘前检查")
        return None
    return run_preopen_job()
