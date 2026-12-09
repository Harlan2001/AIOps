# -*- coding: utf-8 -*-
"""行情 Java 服务适配器（4 段，级别在最前，含线程方括号）。

logback pattern：
    [%level] %d{yyyy-MM-dd HH:mm:ss.SSS} [%thread] %logger{50} - %msg%n
行形如：
    [ERROR] 2026-11-24 10:23:11.456 [http-nio-8080-exec-1] c.k.x.QuotationService - 推送失败
"""
import re

from .common import BaseAdapter, empty_parsed

# 事件起始：行首级别方括号。
EVENT_START_RE = re.compile(r"^\[(ERROR|WARN|INFO|DEBUG|TRACE)\]")

# [级别] 时间 [线程] logger - 消息。
_HEADER_RE = re.compile(
    r"^\[(?P<level>[A-Z]+)\]\s+"
    r"(?P<date>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})\s+"
    r"\[(?P<thread>[^\]]+)\]\s+"
    r"(?P<logger>\S+)\s+-\s?(?P<msg>.*)$")


class QuotationAdapter(BaseAdapter):
    format_id = "quotation"
    default_service_name = "quotation-cmds"

    def is_event_start(self, line):
        return EVENT_START_RE.match(line)

    def parse_event(self, header_line, body_text):
        m = _HEADER_RE.match(header_line)
        if not m:
            return empty_parsed(header=header_line, body=body_text)
        message = m.group("msg").strip()
        return empty_parsed(
            timestamp=m.group("date"),
            level=m.group("level"),
            thread=m.group("thread"),
            message=message,
            exception=self.extract_exception(body_text, message),
            caused_by=self.extract_caused_by(body_text),
            frames=self.count_frames(body_text),
            logger=m.group("logger"),
            header=header_line,
            body=body_text,
        )
