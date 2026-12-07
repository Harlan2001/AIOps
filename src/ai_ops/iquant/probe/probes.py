# -*- coding: utf-8 -*-
"""底层探测：进程、监听端口、日志尾部（经 SSH/SFTP，无 agent）。

同一台主机只执行两条命令（ps、ss）即可覆盖该主机全部 target 的进程与端口
判定，日志尾部按 target 经 SFTP 读取；所有解析为纯函数，便于单测。
"""
from ..ssh_client import SshLogClient, SshLogError  # noqa: F401  (SshLogError 供调用方捕获)

PS_CMD = "ps -eo pid,etime,cmd"
SS_CMD = "ss -lnt"

# 匹配进程时需要排除的命令行（探测命令自身的 shell 包装、grep 等）。
_NOISE = ("grep", "ps -eo", "bash -c", "/bin/sh -c")


def parse_etime(value):
    """把 ps 的 etime 换算为秒。

    支持 [[dd-]hh:]mm:ss；无法识别返回 None。
    """
    days = 0
    value = str(value).strip()
    if "-" in value:
        day_part, value = value.split("-", 1)
        days = int(day_part)
    tokens = value.split(":")
    try:
        nums = [int(x) for x in tokens]
    except ValueError:
        return None
    if len(nums) == 3:
        hours, minutes, seconds = nums
    elif len(nums) == 2:
        hours, minutes, seconds = 0, nums[0], nums[1]
    else:
        return None
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def parse_ps(text):
    """解析 ps 输出为 [{pid, etime, age_seconds, cmd}]，自动跳过表头。"""
    procs = []
    for line in text.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit():
            continue
        pid, etime, cmd = parts
        procs.append({
            "pid": int(pid), "etime": etime,
            "age_seconds": parse_etime(etime), "cmd": cmd,
        })
    return procs


def match_process(procs, process_match):
    """返回命令行包含 process_match 的进程（排除探测命令自身）。"""
    hits = []
    for proc in procs:
        cmd = proc["cmd"]
        if process_match in cmd and not any(flag in cmd for flag in _NOISE):
            hits.append(proc)
    return hits


def parse_ss(text):
    """解析 ss -lnt 输出为监听端口集合（int）。"""
    ports = set()
    for line in text.splitlines():
        if "LISTEN" not in line:
            continue
        cols = line.split()
        if len(cols) >= 4 and ":" in cols[3]:
            ports.add(int(cols[3].rsplit(":", 1)[1]))
    return ports


def read_log_tail(client, path, tail_bytes):
    """经 SFTP 读取日志最后 tail_bytes 字节并解码；文件不存在由调用方处理。"""
    size, _inode = client.stat_file(path)
    length = int(tail_bytes)
    start = max(0, size - length)
    raw = client.read_range(path, start, size - start)
    return raw.decode("utf-8", "replace")


def has_marker(text, markers):
    """文本（大小写不敏感）是否包含任一标志子串。"""
    low = text.lower()
    return any(str(m).lower() in low for m in (markers or ()))


def collect_host_raw(client):
    """执行 ps、ss 两条命令，返回 (procs, listening_ports)。"""
    _rc, ps_text, _err = client.exec_shell(PS_CMD)
    _rc, ss_text, _err = client.exec_shell(SS_CMD)
    return parse_ps(ps_text), parse_ss(ss_text)
