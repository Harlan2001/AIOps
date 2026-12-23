# -*- coding: utf-8 -*-
"""best-effort 落库门面（方向一·阶段 0）。

- 持久化默认关闭（config/store.yaml enabled=false），关闭时完全不碰数据库；
- 开启后把诊断结果经仓储 upsert 落库；
- 任何落库异常都被吞掉并记录，绝不向上抛出，保证"记账"故障不阻断主诊断。
"""

import logging

from ..config import load_config
from . import diag_repo

_logger = logging.getLogger("ai_ops.store")


def is_enabled() -> bool | None:
    """区分显式关闭和无法判断。配置错误不应让采集游标越过尚未保存的数据。"""
    try:
        enabled = load_config("store").get("enabled", False)
        if not isinstance(enabled, bool):
            raise ValueError("store.enabled 应为布尔值")
        return enabled
    except Exception as error:
        _logger.warning("读取持久化开关失败（%s）", type(error).__name__)
        return None


def persist_diagnosis(rec, out, trigger_type, batch_id=None, diag_status="success", error_msg=None):
    """落库一条诊断；返回 True=成功、False=配置或写入失败、None=未启用。

    异常仍静默记录、绝不向上抛出，保证"记账"故障不阻断主诊断；但用 False
    把失败显式告知编排层，实时采集可据此不推进游标、留待下轮重试。

    巡检（scheduled）用 upsert 去重；手工/批量事件用 insert 记为独立事件，
    不因内容指纹相同而互相覆盖。
    """
    enabled = is_enabled()
    if enabled is None:
        return False
    if not enabled:
        return None
    try:
        entry = diag_repo.build_entry(
            rec, out, trigger_type, batch_id=batch_id, diag_status=diag_status, error_msg=error_msg
        )
        if trigger_type == "scheduled":
            diag_repo.upsert_log(entry)
        else:
            diag_repo.save_log(entry)
        return True
    except Exception as e:  # noqa: BLE001 - 落库失败不得影响诊断主流程
        _logger.warning("诊断结果落库失败（%s）", type(e).__name__)
        return False
