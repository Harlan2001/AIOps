"""读取授权的 iQuant 日志，并用日志身份关联同次事件。"""
import re
from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta

from ai_ops.iquant.iquant_log import HEADER
from ai_ops.iquant.iquant_log_archive import read_live_log

CORE_SERVICES = {
    "bis": "bis", "rdi": "rdi", "bond": "bond", "mds": "mds", "ctmmstrategy": "strategy",
    "front": "fiims-front", "risk": "fiims-risk", "commons": "fiims-commons", "trade": "fiims-trade",
    "swap": "swap", "clear": "fiims-clear", "pricinganalisys": "pricinganalysis/PA",
    "pricinganalysis": "pricinganalysis/PA", "pricer": "fiims-pricer", "ks-gateway": "ks-gateway",
}
_LEGACY_FILES = {"bis": ("archive_file", "bis_live_file"), "risk": ("risk_archive_file", "risk_live_file"),
                 "ks-gateway": ("gateway_archive_file", "gateway_live_file")}
_EVENT_KEYS = ("env", "service", "time", "pid", "thread", "trace", "span", "path", "level", "message")
_CLOCK = "%Y-%m-%d %H:%M:%S.%f %z"
_SAFE_TRACE = re.compile(r"[\w-]{1,96}", re.ASCII)
_GATEWAY_ACCESS = re.compile(r'"(?:GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS) ([^\s"]+) HTTP/[\d.]+"\s+(\d{3})\b')
_LOGGER_SITE = re.compile(r"^[\w.$]+ \d+\s*:")


@dataclass
class LogFile:
    name: str
    text: str
    offset: int = 0

    def __post_init__(self):
        self.lines = [match.start() for match in re.finditer("\n", self.text)]
        self.headers = list(HEADER.finditer(self.text))

    def location(self, position):
        if self.offset:
            return f"{self.name}@字节{self.offset + len(self.text[:position].encode('utf-8'))}"
        return f"{self.name}:{bisect_right(self.lines, position) + 1}"

    def entries(self, service=None):
        for index, header in enumerate(self.headers):
            if service and header["service"] != service:
                continue
            try:
                time = datetime.strptime(header["time"], _CLOCK)
            except ValueError:
                continue
            end = self.headers[index + 1].start() if index + 1 < len(self.headers) else len(self.text)
            yield LogEntry(self, header, time, end)


@dataclass
class LogEntry:
    file: LogFile
    header: re.Match
    time: datetime
    end: int

    def __getitem__(self, key):
        return self.header[key]

    @property
    def source(self):
        return self.file.location(self.header.start())

    @property
    def body(self):
        return self.file.text[self.header.start():self.end]

    @property
    def signature(self):
        return tuple(self[key] for key in _EVENT_KEYS)


def archived_files(config, service, contains=None):
    configured = config.get("core_log_files") or {}
    paths = configured.get(service, []) if isinstance(configured, dict) else []
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, list):
        paths = []
    paths = [*paths, *(config.get(key) for key in _LEGACY_FILES.get(service, ()))]
    paths = list(dict.fromkeys(path for path in paths if isinstance(path, str) and path))
    for path in paths[:4]:
        try:
            name, content, offset = read_live_log(path)
        except (OSError, ValueError):
            continue
        if not contains or contains in content:
            yield LogFile(name, content, offset)


def find_anchor(text, header, config):
    submitted = LogFile("提交文本", text)
    provided = next((row for row in submitted.entries(header["service"])
                     if row.header.start() == header.start()), None)
    if not provided:
        return None
    matches = {}
    for file in archived_files(config, provided["service"], provided["time"]):
        for row in file.entries(provided["service"]):
            if row.signature == provided.signature:
                matches.setdefault(row.body.strip().replace("\r\n", "\n"), row)
    return next(iter(matches.values())) if len(matches) == 1 else provided


def local_window(anchor, seconds, *, same_thread=True):
    """同一文件同一进程，默认还要求同线程和一致的链路 ID。"""
    duration = timedelta(seconds=seconds)
    for row in anchor.file.entries(anchor["service"]):
        if row["env"] != anchor["env"] or row["pid"] != anchor["pid"] or abs(row.time - anchor.time) > duration:
            continue
        if same_thread and (row["thread"] != anchor["thread"] or row["trace"] != anchor["trace"]):
            continue
        yield row


def linked_requests(config, anchor, accepted_services=CORE_SERVICES):
    trace = anchor["trace"]
    if not trace or not _SAFE_TRACE.fullmatch(trace):
        return []
    results = {}
    for service in accepted_services:
        if service == anchor["service"]:
            continue
        for file in archived_files(config, service, trace):
            for row in file.entries(service):
                if row["env"] != anchor["env"] or abs(row.time - anchor.time) > timedelta(seconds=120):
                    continue
                path, status = row["path"] if row["trace"] == trace else "", ""
                if service == "ks-gateway" and trace in row["message"].split()[-4:]:
                    if access := _GATEWAY_ACCESS.search(row["message"]):
                        path, status = access.groups()
                if not path:
                    continue
                path = path.split("?", 1)[0].split("#", 1)[0]
                if not path.startswith("/") or path.startswith((" /", "/actuator/")):
                    continue
                key = service, path
                if key not in results or abs(row.time - anchor.time) < abs(results[key][0].time - anchor.time):
                    results[key] = row, path, status
    return sorted(results.values(), key=lambda item: item[0].time)[:8]


def related_history(config, anchor):
    """仅返回同日志位置的近期候选，不把它们当作同一故障或已确认根因。"""
    site = _LOGGER_SITE.match(anchor["message"])
    if not anchor["env"] or not site:
        return []
    matches = {}
    for file in archived_files(config, anchor["service"], site[0]):
        for row in file.entries(anchor["service"]):
            if row["env"] != anchor["env"] or not anchor.time - timedelta(days=7) <= row.time < anchor.time:
                continue
            if row["level"] != anchor["level"] or not row["message"].startswith(site[0]):
                continue
            if anchor["path"] and row["path"] != anchor["path"]:
                continue
            key = row["trace"] or row.signature
            if key and (not anchor["trace"] or key != anchor["trace"]):
                if key not in matches or matches[key].time < row.time:
                    matches[key] = row
    ordered = sorted(matches.values(), key=lambda row: row.time, reverse=True)[:5]
    return [{"time": row["time"], "source": row.source} for row in ordered]
