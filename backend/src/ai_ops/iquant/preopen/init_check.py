# -*- coding: utf-8 -*-
"""xxl-job 初始化任务结果判定（经 SSH 读取，纯函数解析）。

任务走 xxl-job（非 Spring @Scheduled），调度中心网络不可达，因此从各服务
本地日志取证：
  - 通用：grep runtime.log 当日含 'xxl-job' 的行，按 JobThread（jobId）分组，
    成功 end 优先；无成功 end 且命中失败标志即失败，误报行（errorCode=200000
    却被打成 ERROR）排除；
  - bis：另有独立 xxl 日志目录，按 handleCode（200 成功 / 其他失败）判定。

本模块只产出任务级状态（succeeded/failed/unknown），服务级 init 在 checks 汇总。
"""
import re

from ..ssh_client import SshLogClient

# 任务注册行：jobId + 完整 handler 类名。
_REGIST_RE = re.compile(
    r"jobId:(\d+),\s*handler:.*?\[class\s+([\w.$]+)#execute\]")
# 任务线程标识：JobThread-<jobId>-<时间戳>。
_THREAD_RE = re.compile(r"JobThread-(\d+)-")
# bis 独立日志的结果码。
_HANDLE_RE = re.compile(r"handleCode=(\d+)")

JOB_SUCCEEDED = "succeeded"
JOB_FAILED = "failed"
JOB_UNKNOWN = "unknown"


# ---------------- 纯函数：单行解析 ----------------

def parse_regist(line):
    """返回 (job_id, handler 简单名)；非注册行返回 None。"""
    m = _REGIST_RE.search(line)
    if not m:
        return None
    return int(m.group(1)), m.group(2).split(".")[-1]


def parse_thread_id(line):
    """从 JobThread 标识提取 job_id，无则 None。"""
    m = _THREAD_RE.search(line)
    return int(m.group(1)) if m else None


def is_false_positive(line, markers):
    """一行同时包含全部误报标志子串即视为误报（如 errorCode=200000 成功）。"""
    return bool(markers) and all(m in line for m in markers)


def extract_message(line, limit=200):
    """取日志行最后一个冒号后的业务消息。"""
    msg = line.rsplit(":", 1)[1].strip() if ":" in line else line.strip()
    return msg[:limit]


# ---------------- 纯函数：任务分类 ----------------

def classify_jobs(lines, success_pattern, failure_pattern, fp_markers):
    """把当日 xxl 日志行按 jobId 分组并判定任务级状态。"""
    handlers = {}
    buckets = {}
    for line in lines:
        reg = parse_regist(line)
        if reg:
            handlers[reg[0]] = reg[1]
        jid = parse_thread_id(line)
        if jid is not None:
            buckets.setdefault(jid, []).append(line)

    jobs = []
    for jid in sorted(set(handlers) | set(buckets)):
        blines = buckets.get(jid, [])
        state = JOB_UNKNOWN
        message = None
        # 成功 end 优先：任务最终成功则其中的非致命异常不再判失败。
        if any(re.search(success_pattern, ln) for ln in blines):
            state = JOB_SUCCEEDED
        else:
            for ln in blines:
                if is_false_positive(ln, fp_markers):
                    continue
                if re.search(failure_pattern, ln):
                    state = JOB_FAILED
                    message = extract_message(ln)
                    break
        jobs.append({
            "job_id": jid, "handler": handlers.get(jid, ""),
            "state": state, "message": message,
        })
    return jobs


def parse_handle_code_jobs(text, handler="pricinganalysis"):
    """解析 bis 独立 xxl 日志的 handleCode 为任务列表。"""
    jobs = []
    for m in _HANDLE_RE.finditer(text or ""):
        code = int(m.group(1))
        jobs.append({
            "job_id": None, "handler": handler,
            "state": JOB_SUCCEEDED if code == 200 else JOB_FAILED,
            "message": None if code == 200 else "handleCode=%s" % code,
        })
    return jobs


def merge_jobs(*job_lists):
    """合并多来源任务（按 job_id 去重，无 job_id 的独立日志任务直接保留）。"""
    merged = []
    seen = set()
    for jobs in job_lists:
        for job in jobs:
            key = job.get("job_id")
            if key is not None:
                if key in seen:
                    continue
                seen.add(key)
            merged.append(job)
    return merged


# ---------------- SSH 读取 ----------------

def read_runtime_xxl(client, runtime_log, date_str, timeout=10):
    """grep runtime.log 当日含 xxl-job 的行，返回行列表。"""
    cmd = "grep 'xxl-job' %s | grep %s" % (
        SshLogClient._shell_quote(runtime_log),
        SshLogClient._shell_quote(date_str))
    _code, out, _err = client.exec_shell(cmd, timeout=timeout)
    return [ln for ln in out.splitlines() if ln.strip()]


def read_xxl_dir(client, xxl_log_dir, date_str, timeout=10):
    """读取 bis 独立 xxl 日志目录下当日全部 .log，返回文本。"""
    path = "%s/%s" % (str(xxl_log_dir).rstrip("/"), date_str)
    cmd = "cat %s/*.log 2>/dev/null" % SshLogClient._shell_quote(path)
    _code, out, _err = client.exec_shell(cmd, timeout=timeout)
    return out
