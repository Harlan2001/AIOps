"""单次读取配置文件末尾，不推进正式采集游标，不回放诊断或调用模型。"""

from ai_ops.iquant import log_collector as logs
from ai_ops.iquant.iquant_log import HEADER

LIMIT = 128 * 1024


def read_events(client, target, path, day, emit):
    size, inode = client.stat_file(path)
    start = max(0, size - LIMIT)
    data = client.read_range(path, start, size - start)
    adapter = logs.get_adapter(target.get("format"))
    service = target["service_name"]
    count = 0
    offset = 0
    for header, body in adapter.split_events(data.decode("utf8", "replace")):
        position = data.find(header.encode(), offset)
        if position < 0:
            continue
        offset = position + len(header.encode())
        parsed = adapter.parse_event(header, body)
        if parsed.get("level") not in ("ERROR", "FATAL") or logs.is_ignored(
            parsed, target.get("ignore_patterns")
        ):
            continue
        stamp = parsed.get("timestamp") or ""
        if stamp[:10].replace("-", "") != day:
            continue
        match = HEADER.match(header)
        trace = match["trace"] if match else None
        # 文件偏移用于识别同一行重读。消息模板只用于聚合，不会吞掉重复报错。
        key = [target["host"], path, inode, start + position, header]
        emit(
            "log",
            service,
            stamp,
            parsed.get("message") or parsed.get("exception") or "ERROR",
            key,
            logs.make_fingerprint(parsed, service),
            trace,
        )
        count += 1
    return dict(name=service, state="尾部采样" if start else "已读取", count=count)


def collect(day, emit):
    cfg = logs.load_log_config()
    if not logs.is_enabled(cfg):
        return [dict(name="日志", state="未启用")]
    clients = {}
    status = []
    try:
        for target in logs.normalize_targets(cfg):
            key = (
                target["host"],
                target.get("port"),
                target.get("username"),
                target.get("key_filename"),
                target.get("password"),
            )
            for path in target["files"]:
                try:
                    if key not in clients:
                        clients[key] = logs.build_ssh_client({**target, "timeout": 4})
                    status.append(read_events(clients[key], target, path, day, emit))
                except Exception:
                    status.append(dict(name=target["service_name"], state="读取失败"))
    finally:
        for client in clients.values():
            client.close()
    return status
