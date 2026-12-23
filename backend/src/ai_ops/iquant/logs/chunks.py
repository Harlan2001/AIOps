"""跨读取批次保留未完成的日志事件，游标只记录待重读字节数。"""

from collections import OrderedDict

# 原文不落游标。只缓存尚未读完的尾部，缓存失效后从上个完整事件边界重读。
_TAILS: OrderedDict[tuple, bytes] = OrderedDict()
MAX_TAIL = 8 * 1024 * 1024


def remember_tail(key: tuple, tail: bytes) -> None:
    if not tail:
        return
    _TAILS[key] = tail
    while len(_TAILS) > 64 or sum(map(len, _TAILS.values())) > 32 * 1024 * 1024:
        _TAILS.popitem(last=False)


def split_chunk(raw: bytes, adapter, at_end: bool) -> tuple[bytes, bytes]:
    """分块时等下一条完整日志头出现再提交上一条，保留跨块堆栈及 UTF-8 字节。"""
    if at_end and raw.endswith(b"\n"):
        return raw, b""
    boundary = None
    offset = 0
    for line in raw.splitlines(keepends=True):
        if not line.endswith(b"\n"):
            break
        if adapter.is_event_start(line.decode("utf-8", errors="replace").rstrip("\r\n")):
            boundary = offset
        offset += len(line)
    cut = offset if boundary is None else boundary
    return raw[:cut], raw[cut:]


def take_tail(key: tuple) -> bytes:
    return _TAILS.pop(key, b"")
