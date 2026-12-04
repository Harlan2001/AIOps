# -*- coding: utf-8 -*-
"""向后兼容入口（已重构为多格式适配器架构）。

历史上本模块是 VAR_LOG_PATTERN 的单一解析器；现公共逻辑已下沉到
formats/common.py，各格式实现位于 formats/*.py。本文件保留原有全部
公开符号与默认 var_log 适配器的模块级函数，使既有调用方（log_collector
与现有单测）无需改动。新代码请直接使用：

    from ai_ops.iquant.formats import get_adapter
    adapter = get_adapter("var_log")   # 或 qtp / quotation / spring_boot
    parsed_list = adapter.parse_log_text(text, service_name)
"""
# ---- 公共能力（与格式无关） ----
from .formats.common import (
    CLASSIFY_RULES,
    DEFAULT_INCLUDE_LEVELS,
    DIGIT_RE,
    EXCEPTION_NAME_RE,
    CAUSED_BY_RE,
    STACK_FRAME_RE,
    LEVELS,
    UNCLASSIFIED_CN,
    WS_RE,
    BaseAdapter,
    classify,
    empty_parsed,
    make_fingerprint,
    render_text,
)
# ---- var_log 适配器与其内部构件 ----
from .formats.var_log import (
    EVENT_START_RE,
    VarLogAdapter,
    _LOGGER_MSG_RE,
    _leading_brackets,
    _split_logger_message,
)

# 历史下划线别名（保持旧引用可用）。
_EXCEPTION_NAME_RE = EXCEPTION_NAME_RE
_CAUSED_BY_RE = CAUSED_BY_RE
_STACK_FRAME_RE = STACK_FRAME_RE
_DIGIT_RE = DIGIT_RE
_WS_RE = WS_RE

# 默认 var_log 适配器实例：模块级函数委托给它，行为与重构前完全一致。
_VAR_LOG = VarLogAdapter()


def _truncate(text, limit=300):
    from .formats.common import _truncate as _impl
    return _impl(text, limit)


def _skeleton(text):
    from .formats.common import _skeleton as _impl
    return _impl(text)


def split_events(text):
    return _VAR_LOG.split_events(text)


def parse_event(header_line, body_text):
    return _VAR_LOG.parse_event(header_line, body_text)


def parse_log_text(text, service_name="fiims-risk", include_levels=None):
    return _VAR_LOG.parse_log_text(
        text, service_name=service_name, include_levels=include_levels)
