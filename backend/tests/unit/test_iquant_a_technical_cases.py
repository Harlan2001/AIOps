"""仅使用脱敏提交文本，不依赖历史归档或业务库。"""
import pytest

from ai_ops.engine.rule_engine import Engine
from ai_ops.iquant import iquant_log, report_analysis


def log(service, message, *, level="ERROR", thread="worker", path="/", ms=200):
    return (f"[2026-12-02 14:12:38.{ms:03d} +0800] [DEV] [{service}] [100] [{thread}] "
            f"[] [trace1] [] [{path}] [{level}] {message}")


@pytest.fixture(scope="module")
def diagnose():
    engine = Engine()

    def run(text):
        return engine.diagnose({"source": "iquant_log", "text": text, "input_mode": "text"},
                               check_bis_snapshot=False)
    return run


def test_empty_keys_no_space_and_no_scan(diagnose):
    path = "/v1/inst/info/get"
    facade = "com.kingstar.ceres.bis.facade.impl.CfetsTraderRelationFacadeImpl"
    info = log("bis", f"{facade} 267 :enter queryTraderAndOperator:查询operatorId=,traderId=映射的本方交易员机构信息",
               level=" INFO", path=path, ms=100)
    err = log("bis", "GlobalExceptionHandler 19 :", path=path)
    stack = ("org.apache.ibatis.exceptions.TooManyResultsException: Expected one result (or null) "
             "to be returned by selectOne(), but found: 7\n"
             f"\tat {facade}.queryTradeAndCfetsRelation(CfetsTraderRelationFacadeImpl.java:277)")
    result = diagnose("\n".join([info, err, stack]))
    assert result["finding"]["technical_case"] == "A01"
    assert not result["finding"].get("queries")
    assert [b["state"] for b in result["analysis"]["branches"]] == ["supported", "excluded"]
    assert "7 条" in result["analysis"]["conclusion"]
    other = diagnose("\n".join([info.replace("trace1", "trace2"), err, stack]))
    assert all(b["state"] == "pending" for b in report_analysis.explain(other)["branches"])


@pytest.mark.parametrize("entry", ["receiveMessage", "receiveMarketMessage"])
def test_quote_listener_variants(entry, diagnose):
    result = diagnose(log("front", "ConsumerThreads 117 :code:MSG_HANDLE_ERROR\n"
                          "org.apache.ibatis.exceptions.TooManyResultsException: Expected one result (or null) "
                          "to be returned by selectOne(), but found: 2\n"
                          "at AutoSampleBondSummaryQuotesServiceImpl.updateOrderCounts(Unknown)\n"
                          f"at OriginalQuotationDataListener.{entry}(Unknown)"))
    assert result["finding"]["technical_case"] == "A14"
    assert entry in [row["value"] for row in result["finding"]["fields"]]
    assert [b["state"] for b in result["analysis"]["branches"]] == ["supported", "pending", "pending"]


def test_ftp_does_not_expose_reply_or_join_other_thread():
    reply = log("front_repo", "FtpCommandListener 30 :530 private-text", level=" INFO", ms=100)
    failure = log("front_repo", "FtpClient 146 :FTP Client failed login.")
    for thread, expected in [("worker", True), ("unrelated", False)]:
        _, header, headers = iquant_log.split_event(reply.replace("worker", thread) + "\n" + failure)
        rows = iquant_log.related_evidence("iquant_log_ftp_login_failure", header, headers)
        assert bool(rows) == expected
        assert "private-text" not in str(rows)


def test_jpa_variant_requires_nested_cause(diagnose):
    event = log("front", "ConsumerThreads 117 :code:MSG_HANDLE_ERROR\n"
                "CannotCreateTransactionException: EntityManagerFactory is closed")
    assert diagnose(event)["finding"]["technical_case"] == "A22"
    assert not diagnose(event.replace("is closed", "unavailable"))["finding"].get("technical_case")
