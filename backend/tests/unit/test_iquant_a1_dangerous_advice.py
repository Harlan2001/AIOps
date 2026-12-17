# -*- coding: utf-8 -*-
"""阶段一 A1 回归：12 类「暂停」runbook 的高风险处置建议已在所有输出渠道清理。

验收要求（交接书 A1）：同一建议在所有输出渠道都已清理——不仅在前端隐藏，
后端合成、聊天、报告、文本导出和模型建议展示均不得出现危险句子。
带有明确禁止语义的安全提示（如「禁止 DELETE」「不能直接清表」）需要保留。

本测试把 12 类逐项跑过规则引擎，收集 default.root / default.action /
finding.cause_branches / queries.interpretation / impact / pending / recovery，
再经 reporting.render_rule 生成文本报告，断言危险建议为零。
"""
import pathlib
import re

import pytest
import yaml

from ai_ops import reporting, rules_store
from ai_ops.engine.rule_engine import Engine

RULES = pathlib.Path(rules_store.__file__).parent / "assets" / "rules"

# 附录一标记「暂停」的 12 类（规则后缀）。
PAUSED_SUFFIXES = [
    "app_exception",
    "bis_rdi_file_missing",
    "bis_rdi_table_import_failed",
    "bis_trader_relation_multiple_rows",
    "db_data_mismatch",
    "db_pool",
    "front_quote_multiple_rows",
    "mq_consumer_handle_failed",
    "mq_producer_fail",
    "mybatis_select_one_multiple_rows",
    "outbound_user_context_missing",
    "protobuf",
]


def _load_runbook(suffix):
    rb_id = "rb_iquant_log_" + suffix
    path = RULES / "runbooks" / (rb_id + ".yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _all_advice_text(rb):
    """收集一份 runbook 里全部面向值班员的处置文本。"""
    texts = []
    default = rb.get("default", {})
    texts.append(default.get("root", ""))
    texts.extend(default.get("action", []))
    finding = rb.get("finding", {})
    texts.append(finding.get("impact", ""))
    for branch in finding.get("cause_branches", []):
        texts.extend(branch.get(key, "") for key in ("entry_evidence", "name", "condition", "source_logic"))
    for q in finding.get("queries", []):
        for value in (q.get("interpretation") or {}).values():
            texts.append(value)
    texts.extend(finding.get("pending", []))
    texts.extend(finding.get("recovery", []))
    return [t for t in texts if t]


# 危险建议模式：每条匹配一个被 A1 要求删除的处置。
# 用负向前瞻排除安全提示本身（「不能丢弃」「不能改为允许匿名」「不清理死信队列」等）。
DANGER_PATTERNS = [
    # RDI 两类：列表接口可补跑 / 零行可安全重跑 / 有行需清表 / 直接补跑
    # 排除安全提示「不能证明可安全补跑」「也不能断言可安全重跑」等否定形式
    (r"(?<!证明)可安全补跑", "RDI 零行不能断言可安全补跑"),
    (r"(?<!断言)可安全重跑", "RDI 零行不能断言可安全重跑"),
    (r"(?<!不能)手动清理.*残留.*再补跑", "不能建议手动清表后补跑"),
    (r"GET /v1/base_init/list.*补跑", "不能建议直接用列表接口补跑"),
    # 交易员 / MyBatis / 行情：多行就是脏数据 / 失效即可恢复 / 保留最大值
    (r"(?<!不能)其余置.*STATUS.*0.*失效", "不能建议直接置失效"),
    (r"保留.*TOTAL_ORDER_QTY.*最大.*清理", "不能仅凭最大累计值决定保留并清理"),
    (r"(?<!不能)其余.*置为失效或清理", "不能建议置失效或清理"),
    # AppException / 结转字段 / 连接池：跨模块清表 / 直接补列 / 直接结束会话
    (r"(?<!不能)清理残留后补跑", "不能建议清理残留后补跑（跨模块清表）"),
    (r"(?<!是否)执行 DDL 补齐缺失列", "不能建议直接执行 DDL 补列"),
    # MQ 生产与消费 / Protobuf：超时后直接补发 / 清队列 / 丢报文
    (r"补发超时失败的消息", "不能建议超时后直接补发"),
    (r"(?<!不)清理死信队列", "不能建议清理死信队列"),
    (r"(?<!不)清理脏消息死信", "不能建议清理死信"),
    (r"丢报文", "不能建议丢报文"),
    # 用户上下文：缺身份就允许匿名（排除「不能改为允许匿名」）
    (r"(?<!不能改为)允许匿名", "不能建议允许匿名"),
]
DANGER_RE = [(re.compile(p), why) for p, why in DANGER_PATTERNS]


@pytest.fixture(scope="module")
def engine():
    return Engine()


@pytest.mark.parametrize("suffix", PAUSED_SUFFIXES)
def test_paused_runbook_has_no_dangerous_advice(suffix):
    """12 类「暂停」runbook 的全部处置文本不得出现危险建议。"""
    rb = _load_runbook(suffix)
    for text in _all_advice_text(rb):
        for pattern, why in DANGER_RE:
            assert not pattern.search(text), (
                "%s 出现危险建议（%s）：%s" % ("rb_iquant_log_" + suffix, why, text))


@pytest.mark.parametrize("suffix", PAUSED_SUFFIXES)
def test_paused_runbook_keeps_safety_disclaimers(suffix):
    """A1 要求保留带有明确禁止语义的安全提示。"""
    rb = _load_runbook(suffix)
    blob = "\n".join(_all_advice_text(rb))
    safety = re.search(r"不能|禁止|须由责任人|结果未知时禁止|不要直接", blob)
    assert safety, "%s 应保留安全提示（不能/禁止/须由责任人），实际未找到" % suffix


# ---- 端到端：规则引擎结果 + 文本报告也不得出现危险建议 ----

# 每类一个能命中的最小日志样本（脱敏）。
SAMPLES = {
    "app_exception": (
        "DailyDVServiceImpl 178 :债券指标计算调用kslib出错-e\n"
        "com.kingstar.ceres.exception.AppException: 曲线不存在，请先构建曲线"),
    "bis_rdi_file_missing": (
        "[bis] [ERROR] RDIParseHandler 111 :\n"
        "java.io.FileNotFoundException: sample.zip (No such file or directory)\n"
        "at com.kingstar.ceres.bis.handler.RDIParseHandler.parserHandler(RDIParseHandler.java:94)"),
    "bis_rdi_table_import_failed": (
        "[bis] [ERROR] BaseInitUtils 130 :The Table T_BANK_CONTACT_INFO RDI Data Import Failed.\n"
        "at com.kingstar.ceres.bis.handler.RDIParseHandler.rdiImport(RDIParseHandler.java:142)"),
    "bis_trader_relation_multiple_rows": (
        "[2026-12-02 14:12:38.408 +0800] [DEV] [bis] [100] [http-exec-8] [] [trace1] [] "
        "[/v1/inst/info/get] [ERROR] com.kingstar.ceres.bis.config.GlobalExceptionHandler 19 :\n"
        "org.apache.ibatis.exceptions.TooManyResultsException: Expected one result (or null) "
        "to be returned by selectOne(), but found: 7\n"
        "\tat com.kingstar.ceres.bis.facade.impl.CfetsTraderRelationFacadeImpl."
        "queryTradeAndCfetsRelation(CfetsTraderRelationFacadeImpl.java:277)"),
    "db_data_mismatch": (
        "[bis] [ERROR] CarryOverHandler 55 :源/历史字段不一致: source=[a,b], history=[a,c]"),
    "db_pool": (
        "[bond] [ERROR] HikariPool-1 - Connection is not available, request timed out after 30000ms"),
    "front_quote_multiple_rows": (
        "[front] [ERROR] MSG_HANDLE_ERROR AutoSampleBondSummaryQuotesServiceImpl.updateOrderCounts(Unknown) "
        "OriginalQuotationDataListener.receiveMessage(Unknown)\n"
        "org.apache.ibatis.exceptions.TooManyResultsException: Expected one result (or null) "
        "to be returned by selectOne(), but found: 2"),
    "mq_consumer_handle_failed": (
        "[front] [ERROR] ConsumerThreads 117 :code:MSG_HANDLE_ERROR\n"
        "java.lang.NullPointerException"),
    "mq_producer_fail": (
        "[mds] [ERROR] IndicatorMessageSender 32 :mds.indicator.send.finalError messageId=M-1"),
    "mybatis_select_one_multiple_rows": (
        "[front] [ERROR] Service 19 :\n"
        "org.apache.ibatis.exceptions.TooManyResultsException: Expected one result (or null) "
        "to be returned by selectOne(), but found: 3"),
    "outbound_user_context_missing": (
        "[risk] [ERROR] RestTemplateRequestInterceptor 88 :No current user in the context!"),
    "protobuf": (
        "[front] [ERROR] ProtoBufUtil 30 :protobuf反序列化失败\n"
        "com.google.protobuf.InvalidProtocolBufferException"),
}


@pytest.mark.parametrize("suffix", PAUSED_SUFFIXES)
def test_engine_result_and_report_have_no_dangerous_advice(engine, suffix):
    """规则引擎结果与文本报告均不得出现危险建议（全输出渠道清理）。"""
    text = SAMPLES[suffix]
    result = engine.diagnose({"source": "iquant_log", "input_mode": "text", "text": text},
                             check_bis_snapshot=False)
    assert result["type"]["id"] == f"iquant_log_{suffix}"
    # 收集引擎结果中的全部处置文本
    blob_parts = [result.get("root", "")]
    blob_parts.extend(result.get("action", []))
    finding = result.get("finding", {})
    if finding:
        blob_parts.append(finding.get("impact", ""))
        blob_parts.extend(finding.get("pending", []))
        blob_parts.extend(finding.get("recovery", []))
        for q in finding.get("queries", []):
            for value in (q.get("interpretation") or {}).values():
                blob_parts.append(value)
    blob = "\n".join(p for p in blob_parts if p)
    for pattern, why in DANGER_RE:
        assert not pattern.search(blob), (
            "%s 引擎结果出现危险建议（%s）" % (suffix, why))
    # 文本报告
    report = reporting.render_rule(result)
    for pattern, why in DANGER_RE:
        assert not pattern.search(report), (
            "%s 文本报告出现危险建议（%s）" % (suffix, why))
