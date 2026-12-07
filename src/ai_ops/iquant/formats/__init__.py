# -*- coding: utf-8 -*-
"""日志格式适配器注册表：按 format id 取得对应适配器。

新增格式时：实现 BaseAdapter 子类并在 _ADAPTER_CLASSES 登记即可，
主流程与下游无需改动。
"""
from .common import (
    CLASSIFY_RULES,
    PARSED_FIELDS,
    BaseAdapter,
    classify,
    empty_parsed,
    is_ignored,
    make_fingerprint,
    render_text,
)
from .qtp import QtpAdapter
from .quotation import QuotationAdapter
from .spring_boot import SpringBootAdapter
from .var_log import VarLogAdapter

_ADAPTER_CLASSES = (
    VarLogAdapter,
    QtpAdapter,
    QuotationAdapter,
    SpringBootAdapter,
)

# 每个 format 一个无状态实例，复用即可。
ADAPTERS = {cls.format_id: cls() for cls in _ADAPTER_CLASSES}
DEFAULT_FORMAT = "var_log"


def get_adapter(format_id=None):
    """按 format id 返回适配器；缺省返回 var_log；未知 id 抛 KeyError。"""
    if not format_id:
        return ADAPTERS[DEFAULT_FORMAT]
    if format_id not in ADAPTERS:
        raise KeyError("未知日志格式 %r，可选：%s"
                       % (format_id, ", ".join(ADAPTERS)))
    return ADAPTERS[format_id]


def available_formats():
    return tuple(ADAPTERS)


__all__ = [
    "ADAPTERS", "DEFAULT_FORMAT", "get_adapter", "available_formats",
    "BaseAdapter", "classify", "render_text", "make_fingerprint",
    "empty_parsed", "is_ignored", "PARSED_FIELDS", "CLASSIFY_RULES",
]
