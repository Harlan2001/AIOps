# -*- coding: utf-8 -*-
"""维度一：bis 基础信息就绪检查（bis 初始化任务 API + 当日状态）。

调用 bis 的 /v1/base_init/list API。该接口返回扁平的步骤列表：
  - 任务级行 stepId="0"，带 taskStatus
  - 步骤级行 stepId!="0"，带 stepStatus
  - 每行带 opDate（yyyyMMdd），需按当日过滤，避免把历史日期任务混入

判定区分时段：
  - pre_open（开盘前）：required 任务 missing/未执行/执行中/失败均阻断（保守门禁）
  - trading（交易时段）：仅阻断当日"明确失败"（任务失败或步骤失败）；
    当日未展示的任务（missing）不阻断——已开盘说明初始化已完成
"""
import json
import logging
import urllib.error
import urllib.request
from datetime import datetime

logger = logging.getLogger(__name__)

# ---- bis 任务状态常量（从 bis 源码 InitTaskConstant.java 确认） ----
TASK_SUCCESS = "2"   # 成功
TASK_FAILED = "-1"   # 失败
TASK_PENDING = "0"   # 未执行
TASK_RUNNING = "1"   # 执行中

# ---- 步骤状态 ----
STEP_FAILED = "0"    # 步骤失败
STEP_SUCCESS = "1"   # 步骤成功

# 任务级行的 stepId
TASK_ROOT_STEP = "0"


class BisInitError(Exception):
    """bis 初始化任务 API 调用失败（网络/超时/非 JSON 等）。"""


# ---------------- API 调用 ----------------

def fetch_init_list(api_url, timeout=5):
    """GET bis /v1/base_init/list，返回解析后的 JSON dict；失败抛 BisInitError。

    api_url 形如 http://10.242.184.51:9050/v1/base_init/list。
    """
    url = str(api_url).strip()
    req = urllib.request.Request(
        url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=int(timeout)) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise BisInitError("HTTP %s" % e.code)
    except urllib.error.URLError as e:
        raise BisInitError("网络错误：%s" % e.reason)
    except TimeoutError:
        raise BisInitError("请求超时")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise BisInitError("响应不是合法 JSON")
    if not isinstance(data, dict):
        raise BisInitError("响应不是 JSON 对象")
    return data


# ---------------- 解析与判定 ----------------

def _unwrap(data):
    """兼容 iQuant 网关包装（retCode + data）与历史 result 包装、直接返回。"""
    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        return data["data"]
    if isinstance(data, dict) and isinstance(data.get("result"), dict):
        return data["result"]
    return data


def _split_today_rows(task_list, today):
    """把扁平列表按当日 opDate 过滤，并拆成任务级行与步骤级行。"""
    task_rows = {}
    step_rows = []
    for row in task_list:
        if not isinstance(row, dict):
            continue
        if str(row.get("opDate", "")) != today:
            continue
        tid = str(row.get("taskId", ""))
        if str(row.get("stepId", "")) == TASK_ROOT_STEP:
            task_rows[tid] = row
        else:
            step_rows.append(row)
    return task_rows, step_rows


def evaluate_init_tasks(data, required_tasks, today, session):
    """判定当日 bis 初始化任务与步骤状态。

    Args:
        data: fetch_init_list 返回的 JSON dict
        required_tasks: [{task_id, name, required}, ...]
        today: 当日日期字符串（yyyyMMdd）
        session: 当前时段（pre_open / trading 等）

    Returns:
        (state, tasks_detail, blockers)
    """
    payload = _unwrap(data)
    raw_list = payload.get("taskList") or []
    if not isinstance(raw_list, list):
        raw_list = []

    task_rows, step_rows = _split_today_rows(raw_list, today)
    is_pre_open = session == "pre_open"

    required_ids = {str(r["task_id"]) for r in required_tasks
                    if r.get("required", True)}

    tasks_detail = {}
    blockers = []

    for req in required_tasks:
        tid = str(req["task_id"])
        name = req["name"]
        row = task_rows.get(tid)

        if row is None:
            tasks_detail[tid] = {"status": "missing", "name": name}
            # 仅开盘前对缺失的必需任务阻断；交易时段缺失不阻断
            if is_pre_open and tid in required_ids:
                blockers.append({
                    "dimension": "bis_init",
                    "object": name,
                    "reason": "任务 %s(%s) 未在当日初始化列表中" % (name, tid),
                })
            continue

        status = str(row.get("taskStatus", ""))
        tasks_detail[tid] = {
            "status": status,
            "name": name,
            "taskName": row.get("resMsg", ""),
        }

        if status == TASK_FAILED:
            if tid in required_ids:
                blockers.append({
                    "dimension": "bis_init",
                    "object": name,
                    "reason": "任务 %s(%s) 执行失败：%s" % (
                        name, tid, row.get("errorMsg", "")),
                })
        elif status != TASK_SUCCESS:
            # 未执行 / 执行中 / 未知：仅开盘前阻断
            if is_pre_open and tid in required_ids:
                blockers.append({
                    "dimension": "bis_init",
                    "object": name,
                    "reason": "任务 %s(%s) 未完成（状态=%s）" % (
                        name, tid, status),
                })

    # 当日失败步骤：任何时段都属于明确失败，阻断
    for row in step_rows:
        if str(row.get("stepStatus", "")) == STEP_FAILED:
            tid = str(row.get("taskId", ""))
            step_name = row.get("resMsg", "") or row.get("stepId", "")
            blockers.append({
                "dimension": "bis_init",
                "object": "%s / %s" % (tid, step_name),
                "reason": "步骤失败：%s" % row.get("errorMsg", ""),
            })

    state = "fail" if blockers else "pass"
    return state, tasks_detail, blockers


# ---------------- 维度入口 ----------------

def run_bis_init_check(cfg, session=None):
    """执行维度一：bis 初始化任务就绪检查。

    Args:
        cfg: 完整 preopen 配置 dict（含 bis_init 段）
        session: 当前时段（pre_open / trading）

    Returns:
        {state, tasks, blockers}
    """
    bis_cfg = cfg.get("bis_init") or {}
    api_url = (bis_cfg.get("api") or "").strip()
    required_tasks = bis_cfg.get("required_tasks") or []
    timeout = int(cfg.get("http_timeout_seconds", 5))
    today = datetime.now().strftime("%Y%m%d")
    session = session or "pre_open"

    if not api_url:
        return {
            "state": "fail",
            "tasks": {},
            "blockers": [{
                "dimension": "bis_init",
                "object": "配置",
                "reason": "bis init API 地址未配置（bis_init.api）",
            }],
        }

    logger.info("维度一 bis init：调用 %s（当日=%s，时段=%s）",
                api_url, today, session)
    try:
        data = fetch_init_list(api_url, timeout)
    except BisInitError as e:
        logger.warning("维度一 bis init API 调用失败：%s", e)
        return {
            "state": "fail",
            "tasks": {},
            "blockers": [{
                "dimension": "bis_init",
                "object": "bis init API",
                "reason": "bis init API 不可达：%s" % e,
            }],
        }

    state, tasks_detail, blockers = evaluate_init_tasks(
        data, required_tasks, today, session)
    logger.info(
        "维度一 bis init：state=%s, tasks=%d, blockers=%d",
        state, len(tasks_detail), len(blockers))
    return {
        "state": state,
        "tasks": tasks_detail,
        "blockers": blockers,
    }
