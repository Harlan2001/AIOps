"""从已配置的 BIS 日志归档补齐同一次请求的缺参异常。"""
import re
from pathlib import Path

from yaml import YAMLError

from ai_ops.config import load_config
from ai_ops.iquant.iquant_log import HEADER

_CORRELATION_KEYS = ("time", "env", "service", "pid", "thread", "trace", "path")
_MAX_ARCHIVE_BYTES = 8 * 1024 * 1024
MISSING_PARAMETER_MESSAGE = re.compile(
    r"^[ \t]*(?:Caused by: )?org\.springframework\.web\.bind\."
    r"MissingServletRequestParameterException: Required request parameter '(?P<field>[^'\r\n]+)'"
    r" for method parameter type [^\r\n]+ is not present[ \t]*\r?$",
    re.MULTILINE,
)


class ArchiveTooLarge(ValueError):
    """归档超出单次只读查证的文件大小上限。"""


def read_archive(configured):
    path = Path(configured)
    if not path.is_absolute() or not path.is_file():
        raise OSError("归档路径必须是可读文件的绝对路径。")
    with path.open("rb") as archive:
        content = archive.read(_MAX_ARCHIVE_BYTES + 1)
    if len(content) > _MAX_ARCHIVE_BYTES:
        raise ArchiveTooLarge("历史日志超过 8 MiB，请使用同一时段的日志分片。")
    return path.name, content.decode("utf-8-sig")


def read_live_log(configured):
    """最多读取滚动文件的末尾 8 MiB，保留可复查的字节偏移。"""
    path = Path(configured)
    if not path.is_absolute() or not path.is_file():
        raise OSError("日志路径必须是可读文件的绝对路径。")
    with path.open("rb") as stream:
        end = stream.seek(0, 2)
        offset = max(0, end - _MAX_ARCHIVE_BYTES)
        stream.seek(offset)
        content = stream.read(min(end, _MAX_ARCHIVE_BYTES))
    if offset:
        newline = content.find(b"\n")
        skipped = newline + 1 if newline >= 0 else len(content)
        content, offset = content[skipped:], offset + skipped
    return path.name, content.decode("utf-8-sig" if not offset else "utf-8"), offset


def log_sources(config, archive_key, live_key):
    for key in (live_key, archive_key):
        if not (path := config.get(key)):
            continue
        try:
            if key == live_key:
                yield read_live_log(path)
            else:
                name, content = read_archive(path)
                yield name, content, 0
        except (OSError, TypeError, ValueError):
            continue


def log_location(name, content, position, byte_offset):
    if byte_offset:
        return f"{name}@字节{byte_offset + len(content[:position].encode('utf-8'))}"
    return f"{name}:{content.count(chr(10), 0, position) + 1}"


def lookup_missing_parameter(header):
    ev = {"id": "archive_log", "title": "同一请求的归档日志",
          "kind": "log", "primary": False}

    def unavailable(status, message):
        ev["r"] = {"status": status, "message": message}
        return None, ev

    key = header.groupdict() if header else {}
    if not key.get("trace") or not key.get("path"):
        return unavailable("not_run", "缺少链路标识或请求路径，无法对齐原始请求。")
    try:
        config = load_config("iquant_log")
    except (OSError, TypeError, ValueError, YAMLError):
        return unavailable("error", "无法读取 BIS 日志取证配置。")
    if not any(config.get(name) for name in ("archive_file", "bis_live_file")):
        return unavailable("not_configured", "当前部署未配置可查证的 BIS 日志文件。")
    matched = {}
    for file_name, text, offset in log_sources(config, "archive_file", "bis_live_file"):
        headers = list(HEADER.finditer(text))
        for index, row in enumerate(headers):
            if row["level"] != "ERROR" or not all(row[k] == key[k] for k in _CORRELATION_KEYS):
                continue
            end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
            event = text[row.start():end]
            signature = event.replace("\r\n", "\n").strip()
            matched.setdefault(signature, (event, file_name, text, offset, row.start()))
    if len(matched) != 1:
        return unavailable("not_run", "可读日志中未能唯一匹配同一请求的 ERROR，缺失字段仍待确认。")
    event, file_name, text, offset, start = next(iter(matched.values()))
    if not (message := MISSING_PARAMETER_MESSAGE.search(event)):
        return unavailable("not_run", "找到了同一请求的 ERROR，仍缺少带参数名的异常正文。")

    ev["primary"] = True
    ev["r"] = {"status": "ok", "cols": ["字段", "日志内容"], "rows": [
        ["归档来源", log_location(file_name, text, start + message.start(), offset)],
        ["异常原文", message[0].strip()],
    ]}
    return event, ev
