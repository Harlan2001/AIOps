# -*- coding: utf-8 -*-
"""iQuant 技术报错日志采集主流程（SSH 无 agent，拉模式，多机多格式）。

与接口采集器（collector.py）同构，差异在数据来源：本模块通过 SFTP 读取
各服务器上的运行日志增量，而不是调用业务查询接口。

配置支持「defaults + targets」：每个 target 描述一台主机上的一个被监控服务
（含 files、format、service_name），连接参数由 defaults 继承、target 可覆盖。
旧的扁平单主机配置（顶层 host/files，无 targets）仍兼容，自动包装为单 target。

端到端流程：
  1. 按 target 取得/复用 SSH 连接（同 host 只建一条），SFTP stat 每个日志文件，
     按 inode/大小判断轮转，确定读取区间；
  2. read_range 按实际读取字节数拼接未完成片段，完整事件交给对应格式适配器；
  3. 按文件及批次内原始事件位置跳过已成功的重试项，未见过的报错渲染为标准记录，委托 DiagnosticService
     诊断并 best-effort 落库（复用规则引擎 / LLM / 统一实时页）；
  4. 成功后推进文件 offset 与已见指纹；任一条诊断/落库失败则该文件本轮
     回到本批事件起点，下轮重读时按指纹跳过已确认条目。

单文件/单 target 异常隔离，不影响调度器与其他任务。
"""

import hashlib
import json
import logging
from datetime import datetime

from ..config import load_config
from ..paths import state_file
from ..service import DiagnosticService
from ..store.file_lock import InterProcessLock
from .formats import (
    DEFAULT_FORMAT,
    classify,
    get_adapter,
    is_ignored,
    make_fingerprint,
    render_text,
)
from .formats.common import UNCLASSIFIED_CN as UNCLASSIFIED_CN
from .logs import chunks
from .ssh_client import SshLogClient, SshLogError

logger = logging.getLogger(__name__)

_DEFAULTS = {
    "enabled": False,
    "host": "",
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
    "format": "var_log",
    # 首次发现文件时的起点：beginning=从头读（可回填历史）；end=定位到当前末尾，
    # 只采启动后的新增报错（实时监控常用，避免回扫大文件、翻历史旧账）。
    "start_position": "beginning",
}

# target 内可由 defaults 继承、并可被 target 覆盖的键（host/name/files 不继承）。
_TARGET_INHERIT_KEYS = (
    "port",
    "username",
    "password",
    "key_filename",
    "timeout",
    "include_levels",
    "max_bytes_per_run",
    "format",
    "ignore_patterns",
    "start_position",
)


def load_log_config():
    """读取 iquant_log 配置并补默认值（环境变量覆盖在 config.load_config 内完成）。"""
    out = dict(_DEFAULTS)
    out.update(load_config("iquant_log"))
    return out


def is_enabled(cfg=None):
    cfg = cfg or load_log_config()
    return bool(cfg.get("enabled", False))


def build_ssh_client(cfg, host=None):
    """按 target/连接参数构造单台主机的 SFTP 客户端（尚未连接，首次读写时懒连）。"""
    host = host or cfg["host"]
    return SshLogClient(
        host=host,
        port=cfg.get("port", 22),
        username=cfg.get("username", "admin"),
        password=cfg.get("password") or None,
        key_filename=cfg.get("key_filename") or None,
        timeout=cfg.get("timeout", 10),
    )


# ---------------- 配置展开 ----------------


def _build_target(defaults, raw):
    t = {k: defaults[k] for k in _TARGET_INHERIT_KEYS if k in defaults}
    t.update({k: raw[k] for k in _TARGET_INHERIT_KEYS if k in raw})
    t["host"] = raw["host"]
    t["name"] = raw.get("name") or raw.get("service_name") or "iquant"
    t["service_name"] = raw.get("service_name") or t["name"]
    t["files"] = list(raw.get("files") or [])
    t.setdefault("format", DEFAULT_FORMAT)
    return t


def normalize_targets(cfg):
    """展开为 target 列表，每个 target 含完整连接/解析参数。

    新结构（defaults + targets）：target 逐字段覆盖 defaults；
    旧结构（顶层 host/files，无 targets）：包装为单 target，行为与历史一致。
    """
    defaults = dict(cfg.get("defaults") or {})
    raw_targets = cfg.get("targets")
    if raw_targets:
        return [_build_target(defaults, raw) for raw in raw_targets]

    if cfg.get("files"):
        raw = {k: cfg.get(k) for k in _TARGET_INHERIT_KEYS}
        raw["host"] = cfg.get("host")
        raw["service_name"] = cfg.get("service_name")
        raw["files"] = list(cfg.get("files") or [])
        raw.setdefault("format", cfg.get("format") or DEFAULT_FORMAT)
        return [_build_target({}, raw)]
    return []


# ---------------- 标准记录 ----------------


def _business_date(parsed):
    ts = parsed.get("timestamp") or ""
    return ts[:10].replace("-", "") if ts else ""


def build_record(parsed, service_name):
    """把解析出的技术报错渲染为诊断内核标准记录（与接口采集输出结构一致）。"""
    type_id, _cn = classify(parsed)
    return {
        "text": render_text(parsed, service_name),
        "log_event": "\n".join(part for key in ("header", "body") if (part := parsed.get(key))),
        "ldate": _business_date(parsed),
        "errcode": 0,
        "lsection": "",
        # source 以 iquant_ 开头（前 7 字符），自动纳入统一实时页与固收条线。
        "source": type_id or "iquant_log_unclassified",
        "source_label": "iQuant技术报错",
        "key": {
            "fingerprint": make_fingerprint(parsed, service_name),
            "exception": parsed.get("exception") or "",
        },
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

    @staticmethod
    def make_file_key(host, path):
        """文件主键：主机 + 路径，避免不同主机同名路径互相覆盖。"""
        return "%s|%s" % (host, path)

    def _load(self):
        if not self.path.exists():
            return
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("files"), dict):
            raise ValueError("状态结构必须为 {'files': {...}, 'seen': {...}}")
        for key, st in payload["files"].items():
            if isinstance(st, dict):
                self.files[str(key)] = {
                    "offset": int(st.get("offset") or 0),
                    "inode": int(st.get("inode") or 0),
                    "size": int(st.get("size") or 0),
                    "pending": int(st.get("pending") or 0),
                }
                if not 0 <= self.files[str(key)]["pending"] <= self.files[str(key)]["offset"]:
                    raise ValueError("日志游标的待重读长度超出已读取范围")
        for fp, ts in (payload.get("seen") or {}).items():
            if isinstance(ts, (int, float)) and not isinstance(ts, bool):
                self._seen[str(fp)] = float(ts)

    def file_state(self, key):
        return self.files.get(key) or {"offset": 0, "inode": 0, "size": 0}

    def update_file(self, key, offset, inode, size, *, pending=0):
        self.files[key] = {
            "offset": int(offset),
            "inode": int(inode),
            "size": int(size),
            "pending": pending,
        }

    @staticmethod
    def _seen_key(inode, fingerprint):
        """指纹按 inode 分代：logrotate 换新文件后，同内容事件也应重新诊断。"""
        return "%d:%s" % (int(inode), fingerprint)

    def seen(self, inode, fingerprint):
        return self._seen_key(inode, fingerprint) in self._seen

    def mark(self, inode, fingerprint):
        self._seen[self._seen_key(inode, fingerprint)] = datetime.now().timestamp()

    def forget_batch(self, inode, batch):
        prefix = self._seen_key(inode, batch + ":")
        self._seen = {k: v for k, v in self._seen.items() if not k.startswith(prefix)}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"files": self.files, "seen": self._seen}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(self.path)


# ---------------- 单文件处理 ----------------


def _read_block(client, cursor, adapter, target, path, file_key, size, inode, summary, fstat):
    """返回可解析内容、未完成尾部及两端字节偏移。读取失败时不提交新游标。"""
    max_bytes = int(target.get("max_bytes_per_run", 2_000_000))
    st = cursor.file_state(file_key)
    prev_inode = st["inode"]
    prev_offset = st["offset"]
    # 轮转：inode 变化（logrotate 换新文件）；截断：size 回退。
    rotated = bool(prev_inode) and prev_inode != inode
    truncated = size < prev_offset
    # 首次发现：无 inode 记录且 offset 为 0。
    first_seen = (not prev_inode) and prev_offset == 0
    if rotated or truncated:
        # 从头读；轮转时 seen 靠 inode 分代天然失效，同内容也会重新诊断。
        start = 0
    elif first_seen and target.get("start_position") == "end" and size > 0:
        # 只追新：首次直接定位到当前末尾，跳过历史，不产生历史告警。
        start = size
    elif prev_offset < size:
        start = prev_offset  # 上轮受 max_bytes 限流没读完，从断点续读。
    else:
        # 已追平且无新数据：不读取，避免每轮固定 SFTP 全量重读；
        # 文件末尾的半行尚未写完，后续轮询仍需标识未读完。
        if st.get("pending"):
            summary["truncated"] = True
        return
    cache_key = (str(cursor.path), file_key, inode, start)
    prefix = chunks.take_tail(cache_key)
    pending_length = st.get("pending", 0) if not (rotated or truncated) else 0
    if len(prefix) != pending_length:
        prefix = b""
        start = max(0, start - pending_length)
    read_len = min(size - start, max_bytes)
    if read_len <= 0:
        cursor.update_file(file_key, start, inode, size)
        return

    try:
        raw = client.read_range(path, start, read_len)
    except SshLogError as e:
        logger.error("日志读取失败 %s：%s", file_key, e)
        summary["errors"] += 1
        return
    if not raw:
        summary["errors"] += 1
        fstat["errors"] += 1
        summary["truncated"] = True
        return
    summary["bytes_read"] += len(raw)
    end = start + len(raw)
    start -= len(prefix)
    raw, tail = chunks.split_chunk(prefix + raw, adapter, end == size)
    if len(tail) > chunks.MAX_TAIL:
        # 超长单条事件不能直接截断后当作成功。保留原断点，等待人工处理。
        summary["errors"] += 1
        fstat["errors"] += 1
        summary["truncated"] = True
        logger.warning("日志单条事件超过缓存上限，未推进断点")
        return
    return raw, tail, start, end


def _diagnose_batch(svc, pending, cursor, inode, file_key, summary, fstat) -> bool:
    """只标记已确认的记录。任一失败都会让下一轮从本批起点重试。"""
    file_had_error = False
    if pending:
        ctx = {"trigger_type": "scheduled", "batch_id": summary["batch_id"]}
        recs = [rec for rec, _ in pending]
        try:
            diagnosed = svc.diagnose_many_isolated(recs, _ctx=ctx)
        except Exception as e:
            logger.error("日志 %s 整批诊断失败：%s", file_key, e)
            diagnosed = [(rec, {"_diagnose_error": str(e)}) for rec in recs]
        for (rec, fp), (_r, result) in zip(pending, diagnosed):
            if isinstance(result, dict) and (
                result.get("_diagnose_error") or result.get("_persist_error")
            ):
                file_had_error = True
                summary["errors"] += 1
                fstat["errors"] += 1
                continue
            cursor.mark(inode, fp)
            summary["diagnosed"] += 1
            fstat["diagnosed"] += 1

    return file_had_error


def _process_one_file(target, path, client, adapter, cursor, summary, svc):
    """采集并诊断单个日志文件，直接更新 summary/cursor；异常在本文件内隔离。"""
    host = target["host"]
    service_name = target["service_name"]
    include_levels = target.get("include_levels") or ["ERROR"]
    file_key = cursor.make_file_key(host, path)

    fstat = {"events": 0, "diagnosed": 0, "errors": 0, "suppressed": 0}
    summary["by_file"][file_key] = fstat
    summary["files"] += 1
    try:
        size, inode = client.stat_file(path)
    except SshLogError as e:
        logger.error("日志 stat 失败 %s：%s", file_key, e)
        summary["errors"] += 1
        return

    block = _read_block(
        client, cursor, adapter, target, path, file_key, size, inode, summary, fstat
    )
    if block is None:
        return
    raw, tail, start, end = block
    text = raw.decode("utf-8", errors="replace")
    parsed_list = adapter.parse_log_text(text, service_name, include_levels)
    summary["parsed"] += len(parsed_list)
    fstat["events"] = len(parsed_list)

    pending = []
    ignore_patterns = target.get("ignore_patterns")
    # 消息模板只用于相似性归类。仅在重读同一失败批次时跳过已确认的事件。
    batch = hashlib.sha256(f"{file_key}|{inode}|{start}|".encode()).hexdigest()
    for index, parsed in enumerate(parsed_list):
        if is_ignored(parsed, ignore_patterns):
            # 噪声 ERROR：不诊断、不落库，仅计数，避免刷屏淹没真实报错。
            summary["suppressed"] += 1
            fstat["suppressed"] += 1
            continue
        raw_event = f"{index}|{parsed.get('header')}|{parsed.get('body')}"
        fp = batch + ":" + hashlib.sha256(raw_event.encode()).hexdigest()
        if cursor.seen(inode, fp):
            summary["skipped_seen"] += 1
            continue
        pending.append((build_record(parsed, service_name), fp))

    file_had_error = _diagnose_batch(svc, pending, cursor, inode, file_key, summary, fstat)
    if not file_had_error:
        cursor.forget_batch(inode, batch)
    new_offset = start if file_had_error else end
    if file_had_error:
        tail = b""
    chunks.remember_tail((str(cursor.path), file_key, inode, new_offset), tail)
    cursor.update_file(file_key, new_offset, inode, size, pending=len(tail))
    if tail or size - new_offset > 0:
        # 本轮受 max_bytes 限制未读完，下轮从 new_offset 继续。
        summary["truncated"] = True


# ---------------- 主流程 ----------------


def run_log_collection(svc=None, client=None, *, cursor=None):
    """拉取全部 target 的增量技术报错并诊断落库，返回汇总 dict。"""
    cfg = load_log_config()
    if not is_enabled(cfg):
        return {"status": "disabled", "source": "iquant_log"}

    targets = normalize_targets(cfg)
    cursor_path = cursor.path if cursor is not None else state_file("iquant_log_cursor")
    lock = InterProcessLock(cursor_path.with_name(cursor_path.name + ".lock"))
    if not lock.acquire():
        logger.info("iQuant 日志采集已由另一进程执行，本轮跳过")
        return {"status": "locked", "source": "iquant_log"}

    # 自己创建的连接按 (host, port, user) 缓存，同主机多 target 复用一条。
    owned_clients = {}
    try:
        if cursor is None:
            cursor = LogCursorStore(path=cursor_path)
        else:
            cursor.reload()

        summary = {
            "status": "ok",
            "source": "iquant_log",
            "batch_id": datetime.now().strftime("%Y%m%d%H%M%S%f")[:-3],
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "targets": len(targets),
            "files": 0,
            "bytes_read": 0,
            "parsed": 0,
            "skipped_seen": 0,
            "diagnosed": 0,
            "errors": 0,
            "suppressed": 0,
            "truncated": False,
            "by_file": {},
        }

        try:
            svc = svc or DiagnosticService()
            for target in targets:
                adapter = get_adapter(target.get("format"))
                tgt_client = _target_client(target, client, owned_clients)
                for path in target.get("files") or []:
                    _process_one_file(target, path, tgt_client, adapter, cursor, summary, svc)
        finally:
            close = getattr(svc, "close", None)
            if callable(close):
                close()
            if client is not None:
                client_close = getattr(client, "close", None)
                if callable(client_close):
                    client_close()
            for owned in owned_clients.values():
                owned.close()
        cursor.save()
    finally:
        lock.release()

    summary["finished_at"] = datetime.now().isoformat(timespec="seconds")
    return summary


def _target_client(target, client, owned_clients):
    """注入的客户端优先。自动创建的连接只在本轮相同主机、端口和账号间复用。"""
    if client is not None:
        return client
    key = (target["host"], target.get("port", 22), target.get("username", "admin"))
    if key not in owned_clients:
        owned_clients[key] = build_ssh_client(target, target["host"])
    return owned_clients[key]
