"""解析 iQuant ERROR 和用于交叉核对的原始日志行。"""
import re

HEADER = re.compile(
    r"^\[(?P<time>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} [+-]\d{4})\]"
    r" \[(?P<env>[^\]\r\n]*)\] \[(?P<service>[\w-]+)\]"
    r"(?: \[(?P<pid>\d+)\] \[(?P<thread>[^\]\r\n]+)\] \[(?P<account>[^\]\r\n]*)\]"
    r" \[(?P<trace>[^\]\r\n]*)\] \[(?P<span>[^\]\r\n]*)\] \[(?P<path>[^\]\r\n]*)\])?"
    r" +\[ *(?P<level>TRACE|DEBUG|INFO|WARN|ERROR|FATAL)\] ?(?P<message>[^\r\n]*)",
    re.MULTILINE,
)
_SHORT_HEADER = re.compile(r"^\[(?P<service>[\w-]+)\] +\[ERROR\]")
_LOGGER = re.compile(r"^(?P<logger>[\w.$]+) (?P<line>\d+|\?) :")
_EXCEPTION = re.compile(
    r"^[ \t]*(?P<cause>Caused by: )?(?P<name>[\w.$]*(?:Exception|Error))(?::|[ \t]*\r?$)",
    re.MULTILINE,
)
_APP_FRAME = re.compile(
    r"^[ \t]*at[ \t]+((?:com\.kingstar\.|ks\.fintech\.)[\w.$]+\([^\r\n)]+\))",
    re.MULTILINE,
)
def split_event(text):
    """规则只匹配 ERROR 首行和紧随其后的栈，INFO 仅用于关联取证。"""
    headers = list(HEADER.finditer(text))
    errors = [i for i, row in enumerate(headers) if row["level"] == "ERROR"]
    if not headers:
        return text, _SHORT_HEADER.match(text), []
    if len(errors) != 1:
        return "", None, []
    index = errors[0]
    end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
    error = headers[index]
    return text[error.start():end].rstrip(), error, headers


def event_fields(header):
    fields = header.groupdict() if header else {}
    return [[label, fields[name]] for name, label in (
        ("service", "服务"), ("time", "报错时间"), ("path", "请求路径"), ("trace", "链路标识"),
    ) if fields.get(name)]


def finding(rule, runbook, params, event_text, header, evidence):
    """把日志所见与待核对项放入独立契约，供工作台和文本报告使用。"""
    config = runbook.get("finding") or {}
    logged_fields = dict(event_fields(header))
    fields = {cfg["evidence_label"]: params[name]
              for name, cfg in (runbook.get("extra_params") or {}).items()
              if cfg.get("evidence_label") and params.get(name)}
    for item in evidence:
        if item["id"] == "related_log":
            fields.update((label, value) for label, value in item["r"]["rows"]
                          if not label.endswith("原文"))

    signatures = list(_EXCEPTION.finditer(event_text))
    if signatures:
        exception, *causes = signatures
        fields.setdefault("异常类型", exception["name"])
        if causes and causes[-1]["cause"] and causes[-1]["name"] != exception["name"]:
            fields.setdefault("最内层异常", causes[-1]["name"])
    if frame := _APP_FRAME.search(event_text):
        fields.setdefault("应用栈位置", frame[1])
    if header and (logger := _LOGGER.match(header.groupdict().get("message", ""))):
        line = logger["line"]
        fields.setdefault("日志位置", f"{logger['logger']}:{line}" if line != "?" else logger["logger"])

    required = config.get("requires", [])
    observed = bool(rule.get("self_evidence")) and all(params.get(name) for name in required)
    pending = config.get("pending", [])
    if not pending and not observed:
        pending = ["补充同一事件的完整异常链、请求或任务上下文，核对具体失败对象。"]
    return {
        "status": "observed" if observed else "partial",
        "fields": [{"label": label, "value": value} for label, value in (fields | logged_fields).items()],
        "pending": pending,
        "recovery": config.get("recovery", []),
    }
