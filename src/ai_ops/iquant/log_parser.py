# -*- coding: utf-8 -*-
"""iQuant 技术报错日志解析器（纯函数，零外部依赖）。

设计依据：fiims-risk 的 logback 配置（risk-service/logback.xml + 平台
logback_common.xml）。写入 runtime.log 的 FILE appender 采用 VAR_LOG_PATTERN，
每条日志以方括号分段，形如：

    [2026-11-24 10:23:11.456 +0800] [DEV] [risk] [74910] [thread] [user]
    [traceId] [spanId] [/uri] [ERROR] c.k.x.Class 123 :首行消息
    java.lang.NullPointerException: ...
        at com.aaa(...)
    Caused by: java.lang.IllegalStateException: ...

本模块负责：
  1. 按"时间戳方括号开头"切分日志事件（堆栈/ Caused by 并入上一事件）；
  2. 解析级别、线程、首行消息与异常类名；
  3. 按异常类名 + 消息特征归类为确定性中文技术类型；
  4. 渲染供规则引擎使用的中文文本，并生成稳定去重指纹。

仅做字符串处理，不读文件、不连 SSH，便于离线单测。
"""
import hashlib
import re

# 事件起始：行首方括号内的 yyyy-MM-dd HH:mm:ss.SSS（可带时区）。
EVENT_START_RE = re.compile(
    r"^\[(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3})(?: [+-]\d{4})?\]")

# 日志级别（logback %p）。
LEVELS = ("ERROR", "WARN", "INFO", "DEBUG", "TRACE")
DEFAULT_INCLUDE_LEVELS = ("ERROR",)

# 级别段之后形如 "%logger %L :%msg"，logger 为无空格全限定名，%L 为行号数字。
_LOGGER_MSG_RE = re.compile(r"^.*?\s(\d+)\s*:\s?(.*)$", re.S)

# 异常类名（全限定名，以 Exception/Error/Throwable 结尾；兼容内部类 $ 命名）。
_EXCEPTION_NAME_RE = re.compile(
    r"((?:[a-zA-Z_][\w$]*\.)*[A-Z][\w$]*(?:Exception|Error|Throwable))\b")
_CAUSED_BY_RE = re.compile(
    r"Caused by:\s*((?:[a-zA-Z_][\w$]*\.)*[A-Z][\w$]*(?:Exception|Error|Throwable))")
_STACK_FRAME_RE = re.compile(r"^\s*at\s+[\w$.<>]+\(")

# 指纹骨架：数字（含长 hex/ id）占位，压缩空白。
_DIGIT_RE = re.compile(r"\d+")
_WS_RE = re.compile(r"\s+")

# 未归类时使用的中文措辞；不注册对应类型，规则引擎因此不命中、保留真实低置信度。
UNCLASSIFIED_CN = "未识别技术异常"


# ---------------- 事件切分 ----------------

def split_events(text):
    """把整段日志文本切分为 (header_line, body_text) 列表。

    匹配 EVENT_START_RE 的行开启新事件；其后到下一个事件头之间的所有行
    （堆栈、Caused by、空行）作为该事件 body。首个事件头之前的孤立行忽略。
    """
    events = []
    header = None
    body_lines = []
    for line in (text or "").splitlines():
        if EVENT_START_RE.match(line):
            if header is not None:
                events.append((header, "\n".join(body_lines)))
            header = line
            body_lines = []
        elif header is not None:
            body_lines.append(line)
    if header is not None:
        events.append((header, "\n".join(body_lines)))
    return events


# ---------------- header 解析 ----------------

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


def parse_event(header_line, body_text):
    """解析单个事件为结构化 dict。"""
    brackets, rest = _leading_brackets(header_line)
    timestamp = brackets[0] if brackets else ""
    level = ""
    level_idx = None
    for i, seg in enumerate(brackets):
        seg = seg.strip()
        if seg in LEVELS:
            level, level_idx = seg, i
            break
    # VAR_LOG_PATTERN 中线程是第 5 个段（下标 4）：时间/profile/app/pid/线程。
    thread = brackets[4] if len(brackets) > 4 else ""
    message = _split_logger_message(rest)

    # 异常类名：优先取 body 堆栈中的第一个，其次首行消息内的。
    match = _EXCEPTION_NAME_RE.search(body_text or "") \
        or _EXCEPTION_NAME_RE.search(message or "")
    exception = match.group(1) if match else None
    caused_by = _CAUSED_BY_RE.findall(body_text or "")
    frames = sum(
        1 for ln in (body_text or "").splitlines() if _STACK_FRAME_RE.match(ln))

    return {
        "timestamp": timestamp,
        "level": level,
        "level_idx": level_idx,
        "thread": thread,
        "message": message,
        "exception": exception,
        "caused_by": caused_by,
        "frames": frames,
        "header": header_line,
        "body": body_text,
    }


# ---------------- 异常归类 ----------------
# 规则按特异性排序：(异常类名/消息中匹配的小写子串, 类型 id, 中文关键词)。
# 命中具体类型即确定性证据；匹配不上返回 None，由规则引擎按真实低置信度处理。
CLASSIFY_RULES = [
    (("nullpointerexception",), "iquant_log_npe", "应用空指针异常"),
    (("outofmemoryerror",), "iquant_log_oom", "应用内存溢出"),
    (("classcastexception",), "iquant_log_class_cast", "类型转换异常"),
    (("illegalargumentexception",), "iquant_log_illegal_arg", "非法参数异常"),
    (("timeoutexception", "sockettimeoutexception",
      "connecttimeoutexception", "readtimedout"),
     "iquant_log_timeout", "服务调用超时"),
    (("connection refused", "connectexception",
      "unknownhostexception", "noroutehostexception"),
     "iquant_log_connect", "网络连接失败"),
    (("connection is not available", "cannot get a connection",
      "getconnectiontimeout", "pool-connection", "connectionpool"),
     "iquant_log_db_pool", "数据库连接池失败"),
    (("badsqlgrammar", "sqlexception", "dataaccessexception",
      "jdbcexception", "mybatsystemexception"),
     "iquant_log_sql", "数据库SQL执行异常"),
    (("feignexception", "httpservererrorexception",
      "httpclienterrorexception", "restclientexception",
      "502 bad gateway", "status 503", "status 500"),
     "iquant_log_downstream", "下游服务调用失败"),
]


def classify(parsed):
    """返回 (类型 id, 中文关键词)；未识别返回 (None, UNCLASSIFIED_CN)。"""
    haystack = " ".join(filter(None, [
        (parsed.get("exception") or "").lower(),
        (parsed.get("message") or "").lower()])).strip()
    if not haystack:
        return None, UNCLASSIFIED_CN
    for tokens, type_id, cn in CLASSIFY_RULES:
        if any(tok in haystack for tok in tokens):
            return type_id, cn
    return None, UNCLASSIFIED_CN


# ---------------- 渲染与指纹 ----------------

def _truncate(text, limit=300):
    text = text or ""
    return text if len(text) <= limit else text[:limit] + "…"


def render_text(parsed, service_name="fiims-risk"):
    """渲染供规则引擎使用的中文文本（不以 ERROR: 开头，避免被误判为 ora）。"""
    _type_id, cn = classify(parsed)
    parts = ["技术报错：%s" % cn, "服务 %s" % service_name]
    if parsed.get("exception"):
        parts.append("异常 %s" % parsed["exception"])
    if parsed.get("timestamp"):
        parts.append("发生时间 %s" % parsed["timestamp"])
    if parsed.get("message"):
        parts.append("消息 %s" % _truncate(parsed["message"]))
    return "，".join(parts)


def _skeleton(text):
    return _WS_RE.sub(" ", _DIGIT_RE.sub("#", text or "")).strip()[:160]


def make_fingerprint(parsed, service_name="fiims-risk"):
    """稳定去重指纹：服务 + 归类（或异常类名）+ 消息骨架，不含时间戳。

    同一类持续报错（如反复 NPE）指纹相同，全局只诊断一次。
    """
    type_id, _cn = classify(parsed)
    key = type_id or parsed.get("exception") or "unknown"
    raw = "%s|%s|%s" % (service_name, key, _skeleton(parsed.get("message")))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------- 高层入口 ----------------

def parse_log_text(text, service_name="fiims-risk", include_levels=None):
    """把整段日志文本解析为符合级别要求的 parsed 事件列表。"""
    wanted = set(include_levels or DEFAULT_INCLUDE_LEVELS)
    out = []
    for header_line, body_text in split_events(text):
        parsed = parse_event(header_line, body_text)
        if parsed["level"] in wanted:
            out.append(parsed)
    return out
