# -*- coding: utf-8 -*-
"""QTP 量化平台适配器（5 段，级别在最前，按级别分文件）。

logback pattern：
    [%level] %date{yyyy-MM-dd HH:mm:ss.SSS Z} %logger{96}:[%line] - %msg%n
行形如：
    [ERROR] 2026-11-24 10:23:11.456 +0800 c.k.x.BacktestService:[123] - 计算失败
"""
import re

from .common import BaseAdapter, empty_parsed

# 事件起始：行首级别方括号。
EVENT_START_RE = re.compile(r"^\[(ERROR|WARN|INFO|DEBUG|TRACE)\]")

# [级别] 时间 logger:[行号] - 消息（行号部分兼容缺失）。
_HEADER_RE = re.compile(
    r"^\[(?P<level>[A-Z]+)\]\s+"
    r"(?P<date>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}(?: [+-]\d{4})?)\s+"
    r"(?P<logger>\S+?)(?::\[(?P<line>\d+)\])?\s+-\s?(?P<msg>.*)$")


class QtpAdapter(BaseAdapter):
    format_id = "qtp"
    default_service_name = "quant-support"

    def is_event_start(self, line):
        return EVENT_START_RE.match(line)

    def parse_event(self, header_line, body_text):
        m = _HEADER_RE.match(header_line)
        if not m:  # 畸形头：保留原始行，级别留空，仍并入堆栈信息。
            return empty_parsed(header=header_line, body=body_text)
        message = m.group("msg").strip()
        return empty_parsed(
            timestamp=m.group("date"),
            level=m.group("level"),
            thread="",  # QTP 无线程字段
            message=message,
            exception=self.extract_exception(body_text, message),
            caused_by=self.extract_caused_by(body_text),
            frames=self.count_frames(body_text),
            logger=m.group("logger"),
            line_no=m.group("line") or "",
            header=header_line,
            body=body_text,
        )
