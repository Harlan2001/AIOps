# -*- coding: utf-8 -*-
"""VAR_LOG_PATTERN 适配器（基准 10 段方括号格式）。

对应平台 logback_common.xml 的 FILE appender，行形如：
    [2026-11-24 10:23:11.456 +0800] [DEV] [risk] [74910] [thread] [user]
    [traceId] [spanId] [/uri] [ERROR] c.k.x.Class 123 :首行消息
"""
import re

from .common import LEVELS, BaseAdapter, empty_parsed

# 事件起始：行首方括号内的 yyyy-MM-dd HH:mm:ss.SSS（可带时区）。
EVENT_START_RE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})(?: [+-]\d{4})?\]")

# 级别段之后形如 "%logger %L :%msg"，logger 为无空格全限定名，%L 为行号数字。
_LOGGER_MSG_RE = re.compile(r"^.*?\s(\d+)\s*:\s?(.*)$", re.S)


def _leading_brackets(line):
    """提取行首连续的方括号段，返回 (段内容列表, 剩余文本)。"""
    brackets = []
    pos = 0
    n = len(line)
    while pos < n:
        while pos < n and line[pos] == " ":
            pos += 1
        if pos >= n or line[pos] != "[":
            break
        depth = 1
        j = pos + 1
        buf = []
        while j < n and depth > 0:
            ch = line[j]
            if ch == "[":
                depth += 1
                buf.append(ch)
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    break  # j 停在闭合括号，pos=j+1 正好跳过它
                buf.append(ch)
            else:
                buf.append(ch)
            j += 1
        if depth != 0:  # 方括号不闭合，停止按 header 解析。
            break
        brackets.append("".join(buf))
        pos = j + 1
    return brackets, line[pos:].strip()


def _split_logger_message(rest):
    """从 "%logger %L :msg" 中取出首行消息；无法识别行号时整段视为消息。"""
    m = _LOGGER_MSG_RE.match(rest)
    if m:
        return m.group(2).strip()
    return rest.strip()


class VarLogAdapter(BaseAdapter):
    format_id = "var_log"
    default_service_name = "fiims-risk"

    def is_event_start(self, line):
        return EVENT_START_RE.match(line)

    def parse_event(self, header_line, body_text):
        brackets, rest = _leading_brackets(header_line)
        timestamp = brackets[0] if brackets else ""
        level = ""
        for seg in brackets:
            if seg.strip() in LEVELS:
                level = seg.strip()
                break
        # VAR_LOG_PATTERN 中线程是第 5 个段（下标 4）：时间/profile/app/pid/线程。
        thread = brackets[4] if len(brackets) > 4 else ""
        message = _split_logger_message(rest)
        return empty_parsed(
            timestamp=timestamp,
            level=level,
            thread=thread,
            message=message,
            exception=self.extract_exception(body_text, message),
            caused_by=self.extract_caused_by(body_text),
            frames=self.count_frames(body_text),
            header=header_line,
            body=body_text,
        )
