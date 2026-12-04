# -*- coding: utf-8 -*-
"""交易日历与交易时段判断（纯函数，本地时区，无外部依赖）。

固收（FICC）同时涉及两类市场，默认以银行间本币市场为主：
  - 交易所（沪深）：09:30-11:30 / 13:00-15:00；
  - 银行间（CFETS 本币）：09:00-12:00 / 13:30-16:30。

节假日为内置默认表（含 2026 年主要法定假期），以官方公告为准，可由
调用方传入额外/覆盖日期；周末一律视为非交易日（调休补班市场也不开市）。
"""
from datetime import datetime, time

# ---- 会话状态枚举 ----
HOLIDAY = "holiday"          # 非交易日（周末或节假日）
PRE_OPEN = "pre_open"        # 交易日、开盘前
TRADING = "trading"          # 交易时段内
LUNCH = "lunch_break"        # 交易日、午间休市
CLOSED = "closed"            # 交易日、已收盘

# ---- 交易时段（本地时间，(开始, 结束) 列表）----
EXCHANGE_SESSIONS = (
    (time(9, 30), time(11, 30)),
    (time(13, 0), time(15, 0)),
)
INTERBANK_SESSIONS = (
    (time(9, 0), time(12, 0)),
    (time(13, 30), time(16, 30)),
)
DEFAULT_MARKET = "interbank"
_MARKET_SESSIONS = {
    "exchange": EXCHANGE_SESSIONS,
    "interbank": INTERBANK_SESSIONS,
}

# 内置节假日（YYYY-MM-DD），连续假期完整列出（含周末），以官方公告为准。
DEFAULT_HOLIDAYS = frozenset({
    # 元旦
    "2026-01-01", "2026-01-02", "2026-01-03",
    # 春节（除夕 2.16 起）
    "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19",
    "2026-02-20", "2026-02-21", "2026-02-22",
    # 清明
    "2026-04-04", "2026-04-05", "2026-04-06",
    # 劳动节
    "2026-05-01", "2026-05-02", "2026-05-03", "2026-05-04", "2026-05-05",
    # 端午
    "2026-06-19", "2026-06-20", "2026-06-21",
    # 中秋
    "2026-09-25", "2026-09-26", "2026-09-27",
    # 国庆、中秋连休
    "2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04",
    "2026-10-05", "2026-10-06", "2026-10-07", "2026-10-08",
})


def _norm_holidays(extra=None):
    """合并内置节假日与调用方传入日期（支持字符串/date）。"""
    dates = set(DEFAULT_HOLIDAYS)
    for value in extra or ():
        dates.add(value.isoformat() if hasattr(value, "isoformat") else str(value))
    return dates


def is_trading_day(dt, extra_holidays=None):
    """交易日 = 非周末且不在节假日集合。"""
    if dt.weekday() >= 5:  # 周六=5、周日=6
        return False
    return dt.date().isoformat() not in _norm_holidays(extra_holidays)


def sessions_for(market):
    """取指定市场的交易时段，未知市场回退银行间。"""
    return _MARKET_SESSIONS.get(market, INTERBANK_SESSIONS)


def _within(clock, sessions):
    return any(start <= clock < end for start, end in sessions)


def is_market_open(dt, market=DEFAULT_MARKET, extra_holidays=None):
    """当前是否处于交易时段（非交易日/非时段均为 False）。"""
    if not is_trading_day(dt, extra_holidays):
        return False
    return _within(dt.time(), sessions_for(market))


def session_state(dt, market=DEFAULT_MARKET, extra_holidays=None):
    """返回会话状态枚举（HOLIDAY/PRE_OPEN/TRADING/LUNCH/CLOSED）。"""
    if not is_trading_day(dt, extra_holidays):
        return HOLIDAY
    clock = dt.time()
    sessions = sessions_for(market)
    if _within(clock, sessions):
        return TRADING
    first_start = sessions[0][0]
    last_end = sessions[-1][1]
    if clock < first_start:
        return PRE_OPEN
    if clock >= last_end:
        return CLOSED
    return LUNCH  # 落在两段之间即午间休市


def describe(dt=None, market=DEFAULT_MARKET, extra_holidays=None):
    """输出可直接展示/落库的日历快照 dict。"""
    dt = dt or datetime.now()
    state = session_state(dt, market, extra_holidays)
    return {
        "datetime": dt.replace(microsecond=0).isoformat(),
        "market": market,
        "is_trading_day": state != HOLIDAY,
        "session": state,
        "market_open": state == TRADING,
    }
