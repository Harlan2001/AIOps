# -*- coding: utf-8 -*-
"""Spring Boot 通用 pattern 适配器（裸时间开头，级别无方括号）。

logback pattern：
    %d{yyyy-MM-dd HH:mm:ss.SSS} [%thread] %-5level %logger{36} - %msg%n
行形如：
    2026-11-24 10:23:11.456 [http-nio-8080-exec-1] ERROR c.k.x.PricingService - 定价异常
"""
import re

from .common import BaseAdapter, empty_parsed

# 事件起始：行首裸时间戳。
EVENT_START_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}")

# 时间 [线程] 级别 logger - 消息。
_HEADER_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})\s+"
    r"\[(?P<thread>[^\]]+)\]\s+"
    r"(?P<level>[A-Z]+)\s+"
    r"(?P<logger>\S+)\s+-\s?(?P<msg>.*)$")


class SpringBootAdapter(BaseAdapter):
    format_id = "spring_boot"
    default_service_name = "fiims-pricer"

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
