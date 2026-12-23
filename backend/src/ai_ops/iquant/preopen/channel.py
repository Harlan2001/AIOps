# -*- coding: utf-8 -*-
"""维度三：交易通道连通检查（CFETS / SGE / SHFE），基于前置机实时心跳。

证据来源（黄金标准）：前置机每 5 秒输出一条“发送心跳”，其中 connections
列出该前置维护的每个交易会话，含 address、serviceID、当前 status。这是前置
机自身维护的实时权威状态，天然区分不同会话，比 grep 历史登录事件再做时间
比较更可靠。

两层检查：
  1. TCP 网络连通性 —— socket.connect（2s 超时），不通直接判失败
  2. 实时心跳 —— 解析每个会话 status；必需会话不通即失败，可选会话不通仅告警

会话角色（以 CFETS 为例）：
  - IPD（交易/下单，CFETS-IPD-INFI-1）是交易硬条件，required: true
  - MKT（行情，CFETS-MKT-INFI-1）影响行情接收但不阻断下单，required: false

设计原则：不发请求，只读取前置机日志。所有探测只读，不产生委托、不修改
业务数据。
"""
import json
import logging
import re
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from ..ssh_client import SshLogClient, SshLogError

logger = logging.getLogger(__name__)

# ---- 通道状态 ----
CH_PASS = "pass"
CH_FAIL = "fail"

# ---- 会话聚合状态 ----
SESS_ESTABLISHED = "established"      # 全部会话正常
SESS_DISCONNECTED = "disconnected"    # 存在必需会话不通
SESS_DEGRADED = "degraded"            # 仅可选会话不通
SESS_UNAVAILABLE = "evidence_unavailable"  # 心跳采集/解析失败

# 心跳行 body 提取：body='{...}'}
_BODY_RE = re.compile(r"body='(.*)'\}\s*$")


def _shell_quote(value):
    """单引号包裹并转义内部单引号。"""
    return "'" + str(value).replace("'", "'\"'\"'") + "'"


# ---------------- 第 1 层：TCP 连通性 ----------------

def tcp_probe(host, port, timeout=2):
    """TCP socket.connect 探测前置端口是否可达，返回 (reachable, error)。"""
    try:
        sock = socket.create_connection((str(host), int(port)), timeout=timeout)
        sock.close()
        return True, ""
    except (socket.timeout, TimeoutError):
        return False, "TCP 连接超时（%ss）" % timeout
    except ConnectionRefusedError:
        return False, "TCP 连接被拒绝（端口 %s）" % port
    except socket.gaierror:
        return False, "主机名解析失败：%s" % host
    except OSError as e:
        return False, "网络不可达：%s" % e


# ---------------- 第 2 层：实时心跳采集 ----------------

def collect_heartbeat(client, log_path, window_minutes=1):
    """远程取最近一条心跳并解析每个会话。

    Returns:
        dict: {connections: [{address, service_id, status}], error}
    """
    result = {"connections": [], "error": ""}
    command = "grep -a %s %s | tail -1" % (
        _shell_quote("发送心跳"), _shell_quote(log_path))

    try:
        _code, stdout, stderr = client.exec_shell(command)
    except SshLogError as e:
        result["error"] = "远程命令执行失败：%s" % e
        return result

    if stderr.strip():
        result["error"] = "远程命令错误：%s" % stderr.strip()[:200]
        return result

    line = stdout.strip()
    if not line:
        result["error"] = "未找到前置机心跳记录"
        return result

    m = _BODY_RE.search(line)
    if not m:
        result["error"] = "心跳行格式无法解析"
        return result

    try:
        # 文件最后一行可能是前置停机前的旧心跳，不能作为本次连通证据。
        stamp = re.search(r"\d{4}[-/]\d{2}[-/]\d{2}[ T]\d{2}:\d{2}:\d{2}", line[:100])
        if not stamp:
            return {"connections": [], "error": "心跳缺少采集时间"}
        observed = datetime.fromisoformat(stamp[0].replace("/", "-"))
        age = (datetime.now() - observed).total_seconds()
        if window_minutes <= 0 or not -5 <= age <= window_minutes * 60:
            return {"connections": [], "error": "心跳过期或时钟不一致"}
        body = json.loads(m.group(1))
        if not body.get("connections"):
            return {"connections": [], "error": "心跳未提供会话状态"}
        for conn in body.get("connections", []):
            info = json.loads(conn.get("info") or "{}")
            if not isinstance(conn.get("status"), bool) or not info.get("serviceID"):
                return {"connections": [], "error": "心跳会话编号或状态无效"}
            result["connections"].append({
                "address": conn.get("address", ""),
                "service_id": info.get("serviceID", ""),
                "status": conn["status"],
            })
    except (ValueError, KeyError, TypeError, AttributeError):
        result = {"connections": [], "error": "心跳内容或时间解析失败"}
    return result


# ---------------- 单通道判定 ----------------

def evaluate_channel(ch_cfg, ssh_defaults, cfg, session=None):
    """对单条通道执行 TCP + 心跳检查，返回通道结果 dict。"""
    ch_id = ch_cfg.get("id", "unknown")
    market = ch_cfg.get("market", "unknown")
    gw_host = str(ch_cfg.get("gateway_host") or "").strip()
    gw_port = int(ch_cfg.get("gateway_port", 22))
    ssh_host = str(ch_cfg.get("ssh_host") or gw_host).strip()
    log_path = str(ch_cfg.get("log_path") or "").strip()
    session_defs = ch_cfg.get("sessions") or []
    timeouts = cfg.get("timeouts") or {}
    tcp_timeout = int(timeouts.get("tcp", 2))
    sftp_timeout = int(timeouts.get("sftp", 10))

    base = {
        "id": ch_id,
        "market": market,
        "network": "unknown",
        "session_status": SESS_UNAVAILABLE,
        "reason": "",
        "sessions": [],
        "state": CH_FAIL,
    }

    # ---- Layer 1: TCP 不通是明确失败 ----
    if not gw_host:
        base["reason"] = "未配置网关地址（gateway_host）"
        return base

    reachable, tcp_err = tcp_probe(gw_host, gw_port, tcp_timeout)
    base["network"] = "reachable" if reachable else "unreachable"
    if not reachable:
        base["session_status"] = SESS_DISCONNECTED
        base["reason"] = "网络不可达：%s（%s:%s）" % (tcp_err, gw_host, gw_port)
        return base

    if not log_path:
        base["reason"] = "未配置日志路径（log_path），无法读取心跳"
        return base

    # ---- Layer 2: SSH + 实时心跳 ----
    ssh_port = int(ch_cfg.get("ssh_port") or ssh_defaults.get("port", 22))
    ssh_user = ch_cfg.get("ssh_username") or ssh_defaults.get("username", "admin")
    ssh_pwd = ch_cfg.get("ssh_password") or ssh_defaults.get("password") or None
    ssh_key = ch_cfg.get("ssh_key") or ssh_defaults.get("key_filename") or None

    client = SshLogClient(
        host=ssh_host, port=ssh_port, username=ssh_user,
        password=ssh_pwd, key_filename=ssh_key, timeout=sftp_timeout)
    try:
        hb = collect_heartbeat(client, log_path, int(cfg.get("session_log_window_minutes", 1)))
    except SshLogError as e:
        hb = {"connections": [], "error": "SSH 连接失败（%s:%s）：%s" % (
            ssh_host, ssh_port, e)}
    finally:
        client.close()

    if hb.get("error"):
        base["session_status"] = SESS_UNAVAILABLE
        base["reason"] = hb["error"]
        return base

    conns = {c["service_id"]: c for c in hb["connections"]}

    # 未配置会话定义：退化为对心跳内全部连接整体判断，任一 down 即失败
    if not session_defs:
        session_defs = [{"service_id": sid, "required": True, "role": sid}
                        for sid in conns]

    required_down, optional_down = [], []
    for sd in session_defs:
        sid = str(sd.get("service_id") or "")
        required = bool(sd.get("required", True))
        conn = conns.get(sid)
        if conn is None:
            ok = False
            address = ""
        else:
            ok = conn["status"]
            address = conn["address"]
        item = {
            "service_id": sid,
            "role": sd.get("role", sid),
            "required": required,
            "address": address,
            "status": ok,
        }
        base["sessions"].append(item)
        if not ok:
            (required_down if required else optional_down).append(item)

    if required_down:
        base["session_status"] = SESS_DISCONNECTED
        names = "、".join(x["role"] or x["service_id"] for x in required_down)
        base["reason"] = "必需会话未连通：%s" % names
        return base

    base["state"] = CH_PASS
    if optional_down:
        base["session_status"] = SESS_DEGRADED
        names = "、".join(x["role"] or x["service_id"] for x in optional_down)
        base["reason"] = "可选会话未连通（不阻断交易）：%s" % names
        return base

    base["session_status"] = SESS_ESTABLISHED
    base["reason"] = "全部会话正常"
    return base


# ---------------- 维度入口 ----------------

def run_channel_check(cfg, session=None):
    """执行维度三：全部通道并发检查，返回 {state, channels, blockers}。"""
    channels_cfg = cfg.get("channels") or []
    if not channels_cfg:
        logger.info("维度三 交易通道：无通道配置（skip）")
        return {"state": "skip", "channels": [], "blockers": []}

    ssh_defaults = cfg.get("ssh_defaults") or {}
    logger.info("维度三 交易通道：%d 条通道并发", len(channels_cfg))

    def _check_one(ch):
        try:
            return evaluate_channel(ch, ssh_defaults, cfg, session)
        except Exception as exc:
            logger.warning("通道 %s 检查异常：%s", ch.get("id", "?"), exc)
            return {
                "id": ch.get("id", "unknown"),
                "market": ch.get("market", "unknown"),
                "network": "unknown",
                "session_status": SESS_UNAVAILABLE,
                "reason": "通道检查异常：%s" % exc,
                "sessions": [],
                "state": CH_FAIL,
            }

    id_order = {ch.get("id", ""): i for i, ch in enumerate(channels_cfg)}
    if len(channels_cfg) == 1:
        results = [_check_one(channels_cfg[0])]
    else:
        with ThreadPoolExecutor(max_workers=len(channels_cfg)) as pool:
            futures = {pool.submit(_check_one, ch): ch for ch in channels_cfg}
            results = [f.result() for f in as_completed(futures)]
        results.sort(key=lambda r: id_order.get(r.get("id", ""), 99))

    blockers = [{
        "dimension": "trade_channels",
        "object": "%s (%s)" % (r["id"], r["market"]),
        "reason": r.get("reason", "通道不可用"),
    } for r in results if r.get("state") != CH_PASS]

    state = "fail" if blockers else "pass"
    return {"state": state, "channels": results, "blockers": blockers}
