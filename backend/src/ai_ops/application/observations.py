"""现场采样独立于手工诊断与回放，仅将脱敏摘要写入 AIOps。"""

import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from threading import Lock

from ai_ops.application import Conflict
from ai_ops.application.archive import clean
from ai_ops.dimple import observations as dimple
from ai_ops.iquant import observations as iquant
from ai_ops.store import observations as repo

CN = timezone(timedelta(hours=8))
READERS = {"iquant": iquant, "dimple": dimple}
locks = {p: Lock() for p in READERS}


def now():
    return datetime.now(CN)


def digest(value):
    return hashlib.sha256(json.dumps(value, default=str).encode()).hexdigest()


def safe_summary(text):
    text = clean(str(text)).splitlines()[0] if str(text).strip() else "无说明"
    text = re.sub(
        r"(?i)(https?://\S+|(?:\d+\.){3}\d+|\b\d{7,}\b|(?:客户|账号|用户|account|user|client)\w*\s*[:=]\s*\S+)",
        "[隐藏]",
        text,
    )
    return text[:360]


def sample(platform, uid, scope):
    lock = locks[platform]
    if not lock.acquire(False):
        raise Conflict("该平台正在采样")
    try:
        stamp = now()
        items = []

        def emit(source, service, clock, text, key, group=None, trace=None):
            summary = safe_summary(text)
            match = re.search(r"(?<!\d)([0-2]\d):?([0-5]\d):?([0-5]\d)", str(clock))
            occurred = ":".join(match.groups()) if match and int(match[1]) < 24 else None
            group = group or digest([source, re.sub(r"\d+", "#", summary)])
            trace = (
                digest(trace)
                if trace and re.fullmatch("[a-zA-Z0-9-]{12,96}", trace) and trace.strip("0-")
                else None
            )
            items.append(
                (source, service[:128], digest([source, key]), group, trace, occurred, summary)
            )

        try:
            details = READERS[platform].collect(stamp.strftime("%Y%m%d"), emit)
        except Exception:
            details = [dict(name="采集连接", state="读取失败")]
        repo.append(uid, scope, stamp.date(), stamp.replace(tzinfo=None), items, details)
        return repo.overview(scope[1], stamp.date())
    finally:
        lock.release()
