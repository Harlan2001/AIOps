# -*- coding: utf-8 -*-
"""错误历史记录取数（GaussDB 版，替代 Oracle 的 engine/tlog.py）。

信创环境无全量日志（ULOG.TLOG 不存在），诊断输入来自 GaussDB 中按错误域
拆分的错误/报警历史表。本模块：
  - 用 SOURCES 注册表描述每个错误来源（当日表/历史表、日期列、文本列、主键、业务列）
  - get_record / list_records / list_by_date 取数
  - 统一标准化为诊断记录 dict（对齐 pipeline / rule_engine）

当日表与历史表结构可能不同（如 alarm 当日表 tc_alarm_note 无 alarm_date、
主键也少一列），Source 支持用 today_date_col / today_key_cols 单独声明当日表。

诊断记录字段：
  text       : 报错文本（来源表的错误原因/报警信息列）
  ldate      : 业务日期（YYYYMMDD）
  errcode    : 错误码（错误表无独立错误码，默认 0，类型靠文本匹配）
  lsection   : 调用链位置（错误表无，留空）
  source     : 错误来源标识；source_label 为中文名
  key        : 主键 dict（记录追溯）
  params     : runbook 参数（业务字段原列名 + 短名 member/client/contract...）
"""
from collections import namedtuple

from .db import query

SCHEMA = "dimple"


class RecordKeyError(ValueError):
    """get_record 入参不合法：缺主键列，或传入了非主键列（避免静默 NULL/静默忽略）。"""


Source = namedtuple(
    "Source",
    ["id", "label", "his", "today", "date_col", "text_col", "key_cols", "biz_cols",
     "today_date_col", "today_key_cols"])
Source.__new__.__defaults__ = (None, None)  # 当日表专属列缺省回退到历史表定义

# 业务字段原列名 -> runbook 习惯短名
_SHORT = {
    "member_id": "member", "client_id": "client", "contract_id": "contract",
    "trader_no": "trader", "exch_code": "exch", "bs_flag": "bs",
    "eo_flag": "eo", "user_id": "user", "variety_id": "variety",
    "market_type": "market", "purpose_code": "purpose",
}

SOURCES = {
    "ftr_err": Source(
        "ftr_err", "期货错误委托",
        "tt_his_ftr_err_order", "tt_ftr_err_order",
        "trade_date", "reason",
        ["trade_date", "trader_no", "local_no", "purpose_code"],
        ["member_id", "client_id", "contract_id", "exch_code", "trader_no",
         "bs_flag", "eo_flag", "qty", "order_type", "status",
         "force_offset_reason", "purpose_code"]),
    "quote_err": Source(
        "quote_err", "报价错误委托",
        "tt_his_quote_err_order", "tt_quote_err_order",
        "trade_date", "reason",
        ["trade_date", "trader_no", "local_no"],
        ["member_id", "client_id", "contract_id", "trader_no",
         "bs_flag", "order_type", "status"]),
    "alarm": Source(
        "alarm", "敞口/止损报警",
        "tc_his_alarm_note", "tc_alarm_note",
        "alarm_date", "alarm_note",
        ["alarm_date", "seq_no", "alarm_type"],
        ["member_id", "client_id", "user_id", "variety_id",
         "market_type", "purpose_code", "alarm_type"],
        # 当日表 tc_alarm_note（977 清单 #55）：无 alarm_date，时间列为 alarm_time，
        # 主键仅 (seq_no, alarm_type)，与历史表不同，必须单独声明。
        # 空字符串明确表示没有日期列。alarm_time 只保存时分秒。
        today_date_col="",
        today_key_cols=["seq_no", "alarm_type"]),
    "quote_alarm": Source(
        "quote_alarm", "报价风控预警",
        "tc_his_quote_alarm_note", "tc_quote_alarm_note",
        "trade_date", "risk_info",
        ["trade_date", "seq_no"],
        ["member_id", "contract_id", "risk_type"]),
    "rule_alarm": Source(
        "rule_alarm", "合规报警",
        "tc_his_rule_alarm_note", "tc_rule_alarm_note",
        "alarm_date", "alarm_note",
        ["alarm_date", "seq_no", "member_id", "alarm_type"],
        ["client_id", "exch_code", "member_id", "alarm_type"],
        today_key_cols=["seq_no", "alarm_type"]),
    "data_check": Source(
        "data_check", "数据检查",
        "tp_data_check_log", None,
        "check_date", "err_desc",
        ["check_date", "seq_no"],
        ["check_item", "op_flag", "operator", "exch_code"]),
    "flow_control": Source(
        "flow_control", "结算流程控制",
        "tc_his_flow_control", None,
        "clear_date", "err_msg",
        ["clear_date", "flow_code", "exch_code"],
        ["flow_code", "exch_code", "oper_name", "oper_result"]),
}


def date_col_of(src, history):
    """生效日期列：当日表优先用 today_date_col，无声明则回退历史表列。"""
    if not history and src.today_date_col is not None:
        return src.today_date_col or None
    return src.date_col


def _date_expression(src, history):
    # tt_trade_date 在交易初始化时追加。单条 SQL 同时确定业务日和数据，
    # 未初始化时 MAX 为 NULL，不用服务器自然日给当日表补日期。
    return date_col_of(src, history) or f"(SELECT MAX(trade_date) FROM {SCHEMA}.tt_trade_date)"


def key_cols_of(src, history):
    """生效主键列：当日表优先用 today_key_cols，无声明则回退历史表列。"""
    if not history and src.today_key_cols:
        return src.today_key_cols
    return list(src.key_cols)


def _table(src, history):
    name = src.his if history else (src.today or src.his)
    return "%s.%s" % (SCHEMA, name)


def _select(src, columns, history, where=None, params=None, limit=None,
            order_by=None, offset=None):
    if date_col_of(src, history) is None:
        columns = [*columns, _date_expression(src, history) + " AS business_day"]
    sql = "SELECT %s FROM %s" % (", ".join(columns), _table(src, history))
    if where:
        sql += " WHERE " + where
    if order_by:
        sql += " ORDER BY " + ", ".join(order_by)
    if limit:
        sql += " LIMIT %d" % int(limit)
    if offset:
        sql += " OFFSET %d" % int(offset)
    cols, rows = query(sql, params)
    return [dict(zip(cols, r)) for r in rows]


def _all_cols(src, history):
    dc = date_col_of(src, history)
    kc = key_cols_of(src, history)
    return sorted(set([src.text_col] + kc + src.biz_cols + ([dc] if dc else [])))


def _validate_key(src, key, history):
    """校验主键入参：缺列显式报错、非主键列显式报错（杜绝 col=NULL 与静默忽略）。"""
    key_cols = key_cols_of(src, history)
    key = key or {}
    missing = [c for c in key_cols if key.get(c) in (None, "")]
    if missing:
        raise RecordKeyError(
            "来源 %s 缺少必需主键列 %s；该来源完整主键为 %s"
            % (src.id, missing, key_cols))
    unknown = [c for c in key if c not in key_cols]
    if unknown:
        raise RecordKeyError(
            "来源 %s 收到非主键参数 %s（已拒绝而非静默忽略）；该来源主键为 %s"
            % (src.id, unknown, key_cols))
    return key_cols


def _normalize(src, d, history):
    params = {}
    for col in src.biz_cols:
        val = d.get(col)
        params[col] = val
        short = _SHORT.get(col)
        if short:
            params[short] = val
    return {
        "text": (d.get(src.text_col) or "").strip(),
        "ldate": d.get(date_col_of(src, history) or "business_day") or "",
        "errcode": 0,
        "lsection": "",
        "source": src.id,
        "source_label": src.label,
        "key": {k: d.get(k) for k in key_cols_of(src, history)},
        "params": params,
    }


def get_record(source, key, history=True, *, date=None):
    """按主键取单条错误记录；key 为含全部主键列的 dict，无结果返回 None。

    主键列缺失或混入非主键列时抛 RecordKeyError（不再静默拼出 col=NULL）。
    """
    src = SOURCES[source]
    key_cols = _validate_key(src, key, history)
    where = " AND ".join("%s = :%s" % (c, c) for c in key_cols)
    params = dict(key)
    if date is not None:
        where += f" AND {_date_expression(src, history)} = :requested_day"
        params["requested_day"] = date
    rows = _select(src, _all_cols(src, history), history, where, params, limit=1)
    return _normalize(src, rows[0], history) if rows else None


def _record_filter(src, history, only_text):
    where = _date_expression(src, history) + " = :date"
    if only_text:
        # 当日表存在非 NULL 的空白说明，不能作为有文本的报错送诊。
        where += f" AND TRIM({src.text_col}) <> ''"
    return where


def list_records(source, date, history=True, only_text=True, limit=None,
                 offset=0):
    """按日期取某来源的错误记录列表；按主键稳定排序，offset 分页。

    only_text 仅保留报错文本非空的记录；稳定 ORDER BY 保证分页不重不漏。
    """
    src = SOURCES[source]
    kc = key_cols_of(src, history)
    where = _record_filter(src, history, only_text)
    params = {"date": date}
    order_by = list(kc)
    rows = _select(src, _all_cols(src, history), history, where, params,
                   limit=limit, order_by=order_by, offset=offset)
    return [_normalize(src, d, history) for d in rows]


def count_records(source, date, history=True, only_text=True):
    """按与 list_records 相同的过滤条件统计总数（只读 COUNT）。"""
    src = SOURCES[source]
    where = _record_filter(src, history, only_text)
    params = {"date": date}
    sql = "SELECT COUNT(*) FROM %s WHERE %s" % (_table(src, history), where)
    cols, rows = query(sql, params)
    return int(rows[0][0])


def list_by_date(date, sources=None, history=True, only_text=True, limit=None):
    """跨来源取某日全部错误记录；limit 为每个来源的最大取数条数（N5）。"""
    out = []
    for sid in (sources or list(SOURCES)):
        out.extend(list_records(sid, date, history=history,
                                only_text=only_text, limit=limit))
    return out
