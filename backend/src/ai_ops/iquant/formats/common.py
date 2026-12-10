# -*- coding: utf-8 -*-
"""多格式日志解析的公共层（纯函数，零外部依赖）。

设计要点：
- 不同日志格式（VAR_LOG / QTP / 行情 / Spring Boot / Python）的"事件头"
  结构不同，但"异常类名 + 堆栈 + 归类 + 渲染 + 指纹"逻辑完全相同；
- 本模块沉淀这些与格式无关的部分，并定义统一 parsed schema 与适配器基类；
- 各格式适配器只实现 is_event_start / parse_event 两个差异点。
"""
import hashlib
import re

# 日志级别（logback %p）。
LEVELS = ("ERROR", "WARN", "INFO", "DEBUG", "TRACE")
DEFAULT_INCLUDE_LEVELS = ("ERROR",)

# 异常类名（全限定名，以 Exception/Error/Throwable 结尾；兼容内部类 $ 命名）。
EXCEPTION_NAME_RE = re.compile(
    r"((?:[a-zA-Z_][\w$]*\.)*[A-Z][\w$]*(?:Exception|Error|Throwable))\b")
CAUSED_BY_RE = re.compile(
    r"Caused by:\s*((?:[a-zA-Z_][\w$]*\.)*[A-Z][\w$]*(?:Exception|Error|Throwable))")
STACK_FRAME_RE = re.compile(r"^\s*at\s+[\w$.<>]+\(")

# 指纹骨架：数字（含长 hex/ id）占位，压缩空白。
DIGIT_RE = re.compile(r"\d+")
WS_RE = re.compile(r"\s+")

# 未归类时使用的中文措辞；不注册对应类型，规则引擎因此不命中、保留真实低置信度。
UNCLASSIFIED_CN = "未识别技术异常"

# 统一 parsed schema 字段（下游 build_record / 规则引擎 / runbook 只依赖这些）。
PARSED_FIELDS = ("timestamp", "level", "thread", "message", "exception",
                 "caused_by", "frames", "logger", "line_no", "header", "body")
# 列表/数值型字段的默认值。
_LIST_FIELDS = ("caused_by",)
_INT_FIELDS = ("frames",)


def empty_parsed(**over):
    """生成符合统一 schema 的空 parsed dict，再用 over 覆盖。"""
    base = {}
    for k in PARSED_FIELDS:
        if k in _LIST_FIELDS:
            base[k] = []
        elif k in _INT_FIELDS:
            base[k] = 0
        else:
            base[k] = ""
    base.update(over)
    return base


# ---------------- 异常归类（与格式无关） ----------------
# 规则按特异性排序：(异常类名/消息中匹配的小写子串, 类型 id, 中文关键词)。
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
    # 协议反序列化失败：业务代码常把它包成泛化 RuntimeException（按异常类名识别不到），
    # 需按消息内容里的稳定短语识别。
    (("protobuf反序列化失败",), "iquant_log_protobuf", "协议反序列化失败"),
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


def is_ignored(parsed, patterns):
    """噪声过滤：消息命中任一忽略子串（大小写不敏感）即返回 True。

    配置驱动，框架不硬编码具体噪声文本；patterns 为空/缺省不过滤。
    命中的事件不诊断、不落库，仅在 summary 计数，保证可观测且不刷屏。
    """
    if not patterns:
        return False
    msg = (parsed.get("message") or "").lower()
    return any(str(p).strip().lower() in msg for p in patterns if str(p).strip())


# ---------------- 渲染与指纹 ----------------
def _truncate(text, limit=300):
    text = text or ""
    return text if len(text) <= limit else text[:limit] + "…"


def _skeleton(text):
    return WS_RE.sub(" ", DIGIT_RE.sub("#", text or "")).strip()[:160]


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


def make_fingerprint(parsed, service_name="fiims-risk"):
    """稳定去重指纹：服务 + 归类（或异常类名）+ 消息骨架，不含时间戳。"""
    type_id, _cn = classify(parsed)
    key = type_id or parsed.get("exception") or "unknown"
    raw = "%s|%s|%s" % (service_name, key, _skeleton(parsed.get("message")))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ---------------- 适配器基类 ----------------
class BaseAdapter:
    """日志格式适配器基类：子类只实现 is_event_start 与 parse_event。"""

    format_id = "base"
    default_service_name = "fiims-risk"

    def is_event_start(self, line):
        """判断一行是否为新事件的起始行；返回 match/真值或 None。子类实现。"""
        raise NotImplementedError

    def parse_event(self, header_line, body_text):
        """把单个事件解析为统一 parsed dict。子类实现。"""
        raise NotImplementedError

    def split_events(self, text):
        """基于 is_event_start 切分 (header, body)，各格式通用。"""
        events = []
        header = None
        body_lines = []
        for line in (text or "").splitlines():
            if self.is_event_start(line):
                if header is not None:
                    events.append((header, "\n".join(body_lines)))
                header = line
                body_lines = []
            elif header is not None:
                body_lines.append(line)
        if header is not None:
            events.append((header, "\n".join(body_lines)))
        return events

    # 堆栈/异常提取（Java 各格式通用；Python 等可覆盖）。
    @staticmethod
    def extract_exception(body_text, message):
        match = EXCEPTION_NAME_RE.search(body_text or "") \
            or EXCEPTION_NAME_RE.search(message or "")
        return match.group(1) if match else None

    @staticmethod
    def extract_caused_by(body_text):
        return CAUSED_BY_RE.findall(body_text or "")

    @staticmethod
    def count_frames(body_text):
        return sum(1 for ln in (body_text or "").splitlines()
                   if STACK_FRAME_RE.match(ln))

    def parse_log_text(self, text, service_name=None, include_levels=None):
        """整段文本 -> 符合级别要求的 parsed 列表（各格式通用主流程）。"""
        wanted = set(include_levels or DEFAULT_INCLUDE_LEVELS)
        service_name = service_name or self.default_service_name
        out = []
        for header_line, body_text in self.split_events(text):
            parsed = self.parse_event(header_line, body_text)
            if parsed["level"] in wanted:
                out.append(parsed)
        return out
