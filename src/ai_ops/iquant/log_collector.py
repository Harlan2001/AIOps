# -*- coding: utf-8 -*-
"""iQuant 技术报错日志采集主流程（SSH 无 agent，拉模式）。

与接口采集器（collector.py）同构，差异在数据来源：本模块通过 SFTP 读取
服务器上的运行日志增量，而不是调用业务查询接口。

端到端流程：
  1. SFTP stat 每个日志文件，按 inode/大小判断轮转，确定读取区间；
  2. read_range 拉取字节增量，decode 后交给 log_parser 切分、归类；
  3. 稳定指纹去重，未见过的报错渲染为标准记录，委托 DiagnosticService
     诊断并 best-effort 落库（复用规则引擎 / LLM / 统一实时页）；
  4. 成功后推进文件 offset 与已见指纹；任一条诊断/落库失败则该文件本轮
     不推进 offset，下轮整段重读，已成功条目靠指纹跳过，保证不漏。

单文件/单端点异常隔离，不影响调度器与其他任务。
"""
import json
import logging
from datetime import datetime

from ..config import load_config
from ..paths import state_file
from ..service import DiagnosticService
from . import log_parser as LP
from .collector import _InterProcessLock
from .ssh_client import SshLogClient, SshLogError

logger = logging.getLogger(__name__)

# 复用解析器的未识别措辞常量（测试、规则引擎与采集层共用同一口径）。
UNCLASSIFIED_CN = LP.UNCLASSIFIED_CN

_DEFAULTS = {
    "enabled": False,
    "host": "10.242.184.49",
    "port": 22,
    "username": "admin",
    "password": "",
    "key_filename": "",
    "timeout": 10,
    "interval_minutes": 5,
    "service_name": "fiims-risk",
    "files": [
        "/home/admin/app/ceres_fiims_risk/logs/risk/runtime.log",
        "/home/admin/app/ceres_fiims_risk/logs/application.log",
    ],
    "include_levels": ["ERROR"],
    "max_bytes_per_run": 2_000_000,
}


def load_log_config():
    """读取 iquant_log 配置并补默认值（环境变量覆盖在 config.load_config 内完成）。"""
    out = dict(_DEFAULTS)
    out.update(load_config("iquant_log"))
    return out


def is_enabled(cfg=None):
    cfg = cfg or load_log_config()
    return bool(cfg.get("enabled", False))


def build_ssh_client(cfg):
    return SshLogClient(
        host=cfg["host"], port=cfg.get("port", 22),
        username=cfg.get("username", "admin"),
        password=cfg.get("password") or None,
        key_filename=cfg.get("key_filename") or None,
        timeout=cfg.get("timeout", 10))


# ---------------- 标准记录 ----------------

def _business_date(parsed):
    ts = parsed.get("timestamp") or ""
    return ts[:10].replace("-", "") if ts else ""


def build_record(parsed, service_name):
    """把解析出的技术报错渲染为诊断内核标准记录（与接口采集输出结构一致）。"""
    type_id, _cn = LP.classify(parsed)
    return {
        "text": LP.render_text(parsed, service_name),
        "ldate": _business_date(parsed),
        "errcode": 0,
        "lsection": "",
        # source 以 iquant_ 开头（前 7 字符），自动纳入统一实时页与固收条线。
        "source": type_id or "iquant_log_unclassified",
        "source_label": "iQuant技术报错",
        "key": {"fingerprint": LP.make_fingerprint(parsed, service_name),
                "exception": parsed.get("exception") or ""},
        "params": {
            "exception": parsed.get("exception"),
            "level": parsed.get("level"),
            "thread": parsed.get("thread"),
            "frames": parsed.get("frames"),
            "caused_by": parsed.get("caused_by"),
        },
    }


# ---------------- 增量状态 ----------------

class LogCursorStore:
    """日志采集本地状态：文件 offset/inode/size + 已见指纹，重启不丢。"""

    def __init__(self, path=None):
        self.path = path or state_file("iquant_log_cursor")
        self.files = {}
        self._seen = {}
        self._load()

    def reload(self):
        """获得跨进程锁后重读，避免使用拿锁前的过期状态。"""
        self.files = {}
        self._seen = {}
        self._load()

    def _load(self):
        if not self.path.exists():
            return
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("files"), dict):
            raise ValueError("状态结构必须为 {'files': {...}, 'seen': {...}}")
        for p, st in payload["files"].items():
            if isinstance(st, dict):
                self.files[str(p)] = {
                    "offset": int(st.get("offset") or 0),
                    "inode": int(st.get("inode") or 0),
                    "size": int(st.get("size") or 0)}
        for fp, ts in (payload.get("seen") or {}).items():
            if isinstance(ts, (int, float)) and not isinstance(ts, bool):
                self._seen[str(fp)] = float(ts)

    def file_state(self, path):
        return self.files.get(path) or {"offset": 0, "inode": 0, "size": 0}

    def update_file(self, path, offset, inode, size):
        self.files[path] = {"offset": int(offset), "inode": int(inode),
                            "size": int(size)}

    @staticmethod
    def _seen_key(inode, fingerprint):
        """指纹按 inode 分代：logrotate 换新文件后，同内容事件也应重新诊断。"""
        return "%d:%s" % (int(inode), fingerprint)

    def seen(self, inode, fingerprint):
        return self._seen_key(inode, fingerprint) in self._seen

    def mark(self, inode, fingerprint):
        self._seen[self._seen_key(inode, fingerprint)] = datetime.now().timestamp()

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(
            {"files": self.files, "seen": self._seen},
            ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)


# ---------------- 主流程 ----------------

def run_log_collection(svc=None, client=None, *, cursor=None):
    """拉取全部日志文件的增量技术报错并诊断落库，返回汇总 dict。"""
    cfg = load_log_config()
    if not is_enabled(cfg):
        return {"status": "disabled", "source": "iquant_log"}

    cursor_path = cursor.path if cursor is not None else state_file("iquant_log_cursor")
    lock = _InterProcessLock(cursor_path.with_name(cursor_path.name + ".lock"))
    if not lock.acquire():
        logger.info("iQuant 日志采集已由另一进程执行，本轮跳过")
        return {"status": "locked", "source": "iquant_log"}
    try:
        if cursor is None:
            cursor = LogCursorStore(path=cursor_path)
        else:
            cursor.reload()

        summary = {
            "status": "ok", "source": "iquant_log",
            "batch_id": datetime.now().strftime("%Y%m%d%H%M%S%f")[:-3],
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "files": 0, "bytes_read": 0, "parsed": 0,
            "skipped_seen": 0, "diagnosed": 0, "errors": 0,
            "truncated": False, "by_file": {},
        }
        include_levels = cfg.get("include_levels") or ["ERROR"]
        max_bytes = int(cfg.get("max_bytes_per_run", 2_000_000))
        service_name = cfg.get("service_name", "fiims-risk")

        try:
            client = client or build_ssh_client(cfg)
            svc = svc or DiagnosticService()
            for path in cfg.get("files") or []:
                fstat = {"events": 0, "diagnosed": 0, "errors": 0}
                summary["by_file"][path] = fstat
                summary["files"] += 1
                try:
                    size, inode = client.stat_file(path)
                except SshLogError as e:
                    logger.error("日志 stat 失败 %s：%s", path, e)
                    summary["errors"] += 1
                    continue

                st = cursor.file_state(path)
                prev_inode = st["inode"]
                prev_offset = st["offset"]
                # 轮转：inode 变化（logrotate 换新文件）；截断：size 回退。
                rotated = bool(prev_inode) and prev_inode != inode
                truncated = size < prev_offset
                if rotated or truncated:
                    # 从头读；轮转时 seen 靠 inode 分代天然失效，同内容也会重新诊断。
                    start = 0
                elif prev_offset < size:
                    start = prev_offset  # 上轮受 max_bytes 限流没读完，从断点续读。
                else:
                    start = 0           # 已追平文件：整段重读，靠指纹去重，不漏新事件。
                read_len = min(size - start, max_bytes)
                if read_len <= 0:
                    cursor.update_file(path, start, inode, size)
                    continue

                try:
                    raw = client.read_range(path, start, read_len)
                except SshLogError as e:
                    logger.error("日志读取失败 %s：%s", path, e)
                    summary["errors"] += 1
                    continue
                summary["bytes_read"] += read_len
                text = raw.decode("utf-8", errors="replace")
                parsed_list = LP.parse_log_text(text, service_name, include_levels)
                summary["parsed"] += len(parsed_list)
                fstat["events"] = len(parsed_list)

                pending = []
                for parsed in parsed_list:
                    fp = LP.make_fingerprint(parsed, service_name)
                    if cursor.seen(inode, fp):
                        summary["skipped_seen"] += 1
                        continue
                    pending.append((build_record(parsed, service_name), fp))

                file_had_error = False
                if pending:
                    ctx = {"trigger_type": "scheduled", "batch_id": summary["batch_id"]}
                    recs = [rec for rec, _ in pending]
                    try:
                        diagnosed = svc.diagnose_many_isolated(recs, _ctx=ctx)
                    except Exception as e:
                        logger.error("日志 %s 整批诊断失败：%s", path, e)
                        diagnosed = [(rec, {"_diagnose_error": str(e)})
                                     for rec in recs]
                    for (rec, fp), (_r, result) in zip(pending, diagnosed):
                        if isinstance(result, dict) and (
                                result.get("_diagnose_error")
                                or result.get("_persist_error")):
                            file_had_error = True
                            summary["errors"] += 1
                            fstat["errors"] += 1
                            continue
                        cursor.mark(inode, fp)
                        summary["diagnosed"] += 1
                        fstat["diagnosed"] += 1

                new_offset = start if file_had_error else start + read_len
                cursor.update_file(path, new_offset, inode, size)
                if size - new_offset > 0:
                    # 本轮受 max_bytes 限制未读完，下轮从 new_offset 继续。
                    summary["truncated"] = True
        finally:
            close = getattr(svc, "close", None)
            if callable(close):
                close()
            client_close = getattr(client, "close", None)
            if callable(client_close):
                client_close()
        cursor.save()
    finally:
        lock.release()

    summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
    return summary
