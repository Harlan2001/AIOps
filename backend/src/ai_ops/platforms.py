"""平台和来源映射。旧记录没有来源时不推测其归属。"""

from typing import Literal

Platform = Literal["dimple", "iquant"]
METAL_HISTORY_SOURCES = (
    "ftr_err",
    "quote_err",
    "alarm",
    "quote_alarm",
    "rule_alarm",
    "data_check",
    "flow_control",
)


# 纯业务来源不作为异常。采集与历史查询共用同一份固定清单。
DIMPLE_BUSINESS_SOURCES = {
    # 正常委托/成交流水
    "dimple_trader_order",
    "dimple_member_order",
    # 行情类
    "dimple_real_time_quot",
    "dimple_real_time_arbi_quot",
    # 持仓类
    "dimple_integrate_posi",
    "dimple_trade_purpose_posi",
    "dimple_member_hold",
    "dimple_self_run_trader_hold",
    "dimple_rfq_posi",
    # 资金类
    "dimple_fund_realtime",
    "dimple_estimate_account_remain",
    # 库存类
    "dimple_member_inventory",
    "dimple_self_run_trader_stock",
    "dimple_estimate_storage_remain",
    "dimple_client_storage_flow",
    # 成交类
    "dimple_self_run_trader_deal",
    "dimple_member_transaction",
    "dimple_rfq_match",
    "dimple_rfq_uncheck_match",
    # 配置/费率/限额查询（无超限标志，仅展示当前参数）
    "dimple_defer_fee_rate",
    "dimple_member_qty_weight_limit",
    "dimple_trader_qty_weight_limit",
    # 业务操作/申报记录
    "dimple_option_exec",
    "dimple_self_hedging",
    "dimple_trader_delivery_declare",
    "dimple_trader_delivery_declare_trade",
    "dimple_rfq_default_declaration",
}

# 额度与限额 ifOver 表示"超限/成立"的取值；采集层与历史查询共用同一口径。
QUOTA_OVER_TOKENS = {"1", "1.0", "true", "y", "yes", "是", "超限"}


def source_platform(source):
    if not source:
        return None
    if source.startswith("iquant_"):
        return "iquant"
    if source.startswith("dimple_") or source in METAL_HISTORY_SOURCES or source == "manual_dimple":
        return "dimple"
    return None
