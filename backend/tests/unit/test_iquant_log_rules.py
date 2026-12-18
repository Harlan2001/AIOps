from unittest.mock import MagicMock

import pytest

from ai_ops.engine import db
from ai_ops.engine.rule_engine import Engine
from ai_ops.iquant import bis_evidence
from ai_ops.iquant.log_collector import build_record
from ai_ops.iquant.log_parser import parse_log_text
from ai_ops.pipeline import rule_confidence


@pytest.fixture(scope="module")
def engine():
    return Engine()


@pytest.mark.parametrize(("event", "rule", "confidence"), [
    ("[clear] [ERROR] DailyDVServiceImpl 178 :债券指标计算调用kslib出错-e\n"
     "com.kingstar.ceres.exception.AppException: 曲线不存在，请先构建曲线",
     "clear_curve_missing", 1.0),
    ("[bis] [ERROR] RDIParseHandler 111 :\n"
     "java.io.FileNotFoundException: sample.zip (No such file or directory)\n"
     "at com.kingstar.ceres.bis.handler.RDIParseHandler.parserHandler(RDIParseHandler.java:94)",
     "bis_rdi_file_missing", 1.0),
    ("org.springframework.web.client.HttpClientErrorException$BadRequest: 400 Bad Request\n"
     "at com.kingstar.ceres.api.grpcservice.LoginHelperImpl.login(LoginHelperImpl.java:42)",
     "api_login_http_400", 1.0),
    ("[bis] [ERROR] RDIParseHandler 111 :\n"
     "java.io.FileNotFoundException: sample.zip (Permission denied)\n"
     "at com.kingstar.ceres.bis.handler.RDIParseHandler.parserHandler(RDIParseHandler.java:94)",
     "unclassified", 0.4),
    ("[bis] [ERROR] RDIParseHandler 111 :\n"
     "java.io.FileNotFoundException: sample.zip (Permission denied)\n"
     "at com.kingstar.ceres.bis.handler.RDIParseHandler.parserHandler(RDIParseHandler.java:94)\n"
     "java.io.IOException: another path (No such file or directory)",
     "unclassified", 0.4),
    ("DailyDVServiceImpl 178 :债券指标计算调用kslib出错-e\n"
     "com.kingstar.ceres.exception.AppException: 其他计算错误",
     "app_exception", 0.4),
])
def test_iquant_log_requires_evidence_from_same_event(engine, event, rule, confidence):
    result = engine.diagnose({"source": "iquant_log_unclassified", "text": event})
    assert result["runbook"] == f"rb_iquant_log_{rule}"
    assert result["action"]
    if rule == "bis_rdi_file_missing":
        assert result["evidence"][0]["kind"] == "log"
        assert ["缺失文件路径", "sample.zip"] in result["evidence"][0]["r"]["rows"]
    else:
        assert result["evidence"] == []
    assert rule_confidence(result) == confidence


def test_iquant_log_rules_do_not_match_business_inputs(engine):
    event = ("DailyDVServiceImpl 178 :债券指标计算调用kslib出错-e\n"
             "com.kingstar.ceres.exception.AppException: 曲线不存在，请先构建曲线")
    result = engine.diagnose({"source": "manual", "text": event})
    assert not result.get("runbook", "").startswith("rb_iquant_log_")


TRADER_INFO = (
    "[2026-12-02 14:12:38.269 +0800] [DEV] [bis] [100] [http-exec-8] [] [trace1] [] "
    "[/v1/inst/info/get] [ INFO] com.kingstar.ceres.bis.facade.impl.CfetsTraderRelationFacadeImpl "
    "267 : enter queryTraderAndOperator:查询operatorId=,traderId=映射的本方交易员机构信息"
)
TRADER_ERROR = (
    "[2026-12-02 14:12:38.408 +0800] [DEV] [bis] [100] [http-exec-8] [] [trace1] [] "
    "[/v1/inst/info/get] [ERROR] com.kingstar.ceres.bis.config.GlobalExceptionHandler 19 :\n"
    "org.apache.ibatis.exceptions.TooManyResultsException: Expected one result (or null) "
    "to be returned by selectOne(), but found: 7\n"
    "\tat com.kingstar.ceres.bis.facade.impl.CfetsTraderRelationFacadeImpl."
    "queryTradeAndCfetsRelation(CfetsTraderRelationFacadeImpl.java:277)"
)


@pytest.mark.parametrize(("info_trace", "error_service", "related", "rule"), [
    ("trace1", "bis", True, "bis_trader_relation_multiple_rows"),
    ("trace2", "bis", False, "bis_trader_relation_multiple_rows"),
    ("trace1", "bond", False, "mybatis_select_one_multiple_rows"),
])
def test_trader_relation_requires_service_and_associates_same_request(
    engine, info_trace, error_service, related, rule,
):
    info = TRADER_INFO.replace("[trace1]", f"[{info_trace}]")
    error = TRADER_ERROR.replace("[bis]", f"[{error_service}]")
    result = engine.diagnose({"source": "iquant_log", "text": f"{info}\r\n{error}"})
    assert result["type"]["id"] == f"iquant_log_{rule}"
    if error_service == "bis":
        assert result["params"]["returned_rows"] == "7"
    correlation = [ev for ev in result["evidence"] if ev["id"] == "related_log"]
    assert bool(correlation) is related
    if related:
        assert ["operatorId", "（空）"] in correlation[0]["r"]["rows"]
        assert ["traderId", "（空）"] in correlation[0]["r"]["rows"]


def test_iquant_rule_does_not_take_stack_from_next_info_record(engine):
    error, stack = TRADER_ERROR.rsplit("\n", 1)
    result = engine.diagnose({"source": "iquant_log", "text": f"{error}\n{TRADER_INFO}\n{stack}"})
    assert result["type"]["id"] == "iquant_log_mybatis_select_one_multiple_rows"
    assert all("CfetsTraderRelationFacadeImpl" not in field["value"]
               for field in result["finding"]["fields"])


@pytest.mark.parametrize("step_record_id", ["103", "104"])
def test_rdi_status_uses_worker_step_record(engine, step_record_id):
    def info(time, thread, message):
        return f"[2026-12-02 {time} +0800] [DEV] [bis] [100] [{thread}] [] [] [] [] [ INFO] {message}"

    worker = info("08:00:00.836", "Thread-1",
                  "com.kingstar.ceres.bis.facade.impl.InitTaskFacedeImpl 158 :exit queryStepStatus "
                  "entity=InitTaskEntity(id=103, opDate=20261202, categoryCode=11, taskId=20, stepId=1, "
                  "resMsg=标准利率互换信息导入, errorMsg=未执行, taskStatus=null, stepStatus=0)")
    error = (
        "[2026-12-02 08:00:00.840 +0800] [DEV] [bis] [100] [Thread-1] [] [] [] [] [ERROR] "
        "RDIParseHandler 111 :\n"
        "java.io.FileNotFoundException: /rdi/20261202/sample.zip (No such file or directory)\n"
        "\tat com.kingstar.ceres.bis.handler.RDIParseHandler.parserHandler(RDIParseHandler.java:94)"
    )
    outcome = info("08:00:00.840", "Timer-1",
                   "com.kingstar.ceres.bis.helper.InitTimerBaseHelper 326 :推送步骤执行状态变化开始,"
                   f"entity=InitTaskEntity(id={step_record_id}, opDate=20261202, categoryCode=11, "
                   "taskId=20, stepId=1, resMsg=标准利率互换信息导入, errorMsg=执行失败, "
                   "taskStatus=null, stepStatus=0, operatorId=system)")
    update = info("08:00:00.865", "Timer-1",
                  "com.kingstar.ceres.bis.facade.impl.InitTaskFacedeImpl 275 "
                  ":入库数据：date=20261202,taskId=20,taskStatus=-1,type=11")
    result = engine.diagnose({"source": "iquant_log", "text": "\n".join([worker, error, outcome, update])})
    rows = dict(result["evidence"][1]["r"]["rows"])
    assert rows["步骤记录 ID"] == "103"
    if step_record_id == "103":
        assert rows["步骤结果"] == "执行失败（stepStatus=0）"
        assert rows["任务状态更新请求"] == "taskStatus=-1（待查落库结果）"
    else:
        assert "步骤结果" not in rows
        assert "任务状态更新请求" not in rows


def test_rdi_two_starts_finds_nearest_step_not_first(engine):
    """B1.1 反例：同线程先后两次启动，应找最近一次启动后的步骤，不能遇启动行提前返回。"""
    def info(time, thread, message):
        return f"[2026-12-02 {time} +0800] [DEV] [bis] [100] [{thread}] [] [] [] [] [ INFO] {message}"

    first_start = info("07:00:00.000", "Thread-1",
                       "com.kingstar.ceres.bis.handler.RDIImportThread 80 :enter rdi import run ")
    first_step = info("07:00:00.500", "Thread-1",
                      "com.kingstar.ceres.bis.facade.impl.InitTaskFacedeImpl 158 :exit queryStepStatus "
                      "entity=InitTaskEntity(id=100, opDate=20261202, categoryCode=11, taskId=20, stepId=1, "
                      "resMsg=标准利率互换信息导入, errorMsg=未执行, taskStatus=null, stepStatus=0)")
    second_start = info("08:00:00.000", "Thread-1",
                        "com.kingstar.ceres.bis.handler.RDIImportThread 80 :enter rdi import run ")
    second_step = info("08:00:00.836", "Thread-1",
                       "com.kingstar.ceres.bis.facade.impl.InitTaskFacedeImpl 158 :exit queryStepStatus "
                       "entity=InitTaskEntity(id=103, opDate=20261202, categoryCode=11, taskId=20, stepId=1, "
                       "resMsg=标准利率互换信息导入, errorMsg=未执行, taskStatus=null, stepStatus=0)")
    error = (
        "[2026-12-02 08:00:00.840 +0800] [DEV] [bis] [100] [Thread-1] [] [] [] [] [ERROR] "
        "RDIParseHandler 111 :\n"
        "java.io.FileNotFoundException: /rdi/20261202/sample.zip (No such file or directory)\n"
        "\tat com.kingstar.ceres.bis.handler.RDIParseHandler.parserHandler(RDIParseHandler.java:94)"
    )
    text = "\n".join([first_start, first_step, second_start, second_step, error])
    result = engine.diagnose({"source": "iquant_log", "text": text})
    rows = dict(result["evidence"][1]["r"]["rows"])
    # 应取第二次启动后的步骤（id=103），不是第一次（id=100）
    assert rows["步骤记录 ID"] == "103"


@pytest.mark.parametrize(("message", "rule", "label", "value"), [
    ("ks.fintech.auth2.domain.model.access.DataPermissionAccessService 108 "
     ":cannot find role in cache role-42",
     "auth_role_cache_miss", "角色 ID", "role-42"),
    ("org.postgresql.core.v3.QueryExecutorImpl 135 :IO Exception.recieved "
     "packetType:69last PacketType:-1connection info:127.0.0.1:9000/127.0.0.2:15400buffer :",
     "pg_connection_io", "客户端与数据库连接地址", "127.0.0.1:9000/127.0.0.2:15400"),
    ("org.test.Logger 10 :insert failed\n"
     "org.postgresql.util.PSQLException: ERROR: null value in column \"trade_date\" "
     "of relation \"orders\" violates not-null constraint",
     "db_not_null_constraint", "非空字段", "trade_date"),
    ("org.test.Logger 10 :pricing failed\n"
     'java.lang.NullPointerException: Cannot invoke "Object.toString()" because "curve" is null',
     "null_pointer", "JVM 指出的空引用表达式", "curve"),
    ("org.test.Logger 10 :query failed\n"
     "org.springframework.dao.EmptyResultDataAccessException: Incorrect result size: expected 1, actual 0",
     "query_expected_record_missing", "服务", "ksauth"),
])
def test_technical_finding_reports_logged_value(engine, message, rule, label, value):
    # ksauth can produce an empty environment slot in a full runtime.log header.
    event = "[2026-12-02 08:00:00.840 +0800] [] [ksauth] [1] [worker] [] [] [] [] [ERROR] " + message
    result = engine.diagnose({"source": "iquant_log", "text": event})
    assert result["type"]["id"] == f"iquant_log_{rule}"
    finding = result["finding"]
    assert finding["status"] == "observed"
    assert {"label": label, "value": value} in finding["fields"]
    assert finding["pending"] and finding["recovery"]
    if rule == "null_pointer":
        assert "curve" in result["root"]


def test_null_pointer_with_only_stack_does_not_claim_field(engine):
    event = (
        "[front] [ERROR] pricing failed\n"
        "java.lang.NullPointerException\n"
        "\tat com.kingstar.ceres.front.PriceService.getPrice(PriceService.java:24)"
    )
    result = engine.diagnose({"source": "iquant_log", "text": event})
    assert result["finding"]["status"] == "partial"
    fields = {item["label"]: item["value"] for item in result["finding"]["fields"]}
    assert "空引用表达式" not in " ".join(fields)
    assert fields["应用栈位置"].endswith("PriceService.java:24)")
    assert not result["primary_evidence_ok"]


@pytest.mark.parametrize(("exception", "runbook"), [
    ("NullPointerException", "rb_iquant_log_null_pointer"),
    ("OutOfMemoryError", "rb_iquant_log_oom"),
])
def test_collected_event_uses_raw_stack_and_keeps_generic_fallback(engine, exception, runbook):
    event = (
        "[2026-12-02 16:51:56.148 +0800] [DEV] [front] [5] [worker] [] [] [] [] [ERROR] Service 19 :\n"
        f"java.lang.{exception}\n"
        "\tat com.kingstar.ceres.front.PriceService.getPrice(PriceService.java:24)"
    )
    record = build_record(parse_log_text(event)[0], "front")
    result = engine.diagnose(record)
    assert result["runbook"] == runbook
    fields = {item["label"]: item["value"] for item in result["finding"]["fields"]}
    assert fields["应用栈位置"].endswith("PriceService.java:24)")


@pytest.mark.parametrize("has_context", [True, False])
def test_bis_readonly_snapshot_needs_matching_trace(engine, monkeypatch, has_context):
    monkeypatch.setattr(bis_evidence, "load_config", lambda _: {
        "enabled": True, "environment": "DEV", "schema": "commons", "database": "postgres",
    })
    calls = []

    def query(sql, params, cfg):
        calls.append((sql, params, cfg))
        return ["id", "operator_id"], [("31", "O'Reilly")]

    monkeypatch.setattr(bis_evidence, "query_readonly_snapshot", query)
    info = TRADER_INFO.replace("operatorId=,", "operatorId=O'Reilly,")
    if not has_context:
        info = info.replace("trace1", "trace2")
    result = engine.diagnose({"source": "iquant_log", "text": f"{info}\n{TRADER_ERROR}"})
    snapshot = result["evidence"][-1]["r"]
    assert "实际返回 7 条" in result["root"]
    if has_context:
        assert snapshot["rows"] == [["31", "O'Reilly"]]
        assert "当前条件匹配 1 条" in snapshot["message"]
        assert "WHERE operator_id = :value" in calls[0][0]
        assert calls[0][1] == {"value": "O'Reilly"}
        assert "WHERE operator_id = 'O''Reilly'" in snapshot["query"]["sql"]
        assert snapshot["query"]["missing"] == []
    else:
        assert snapshot["status"] == "not_run"
        assert not calls


def test_readonly_snapshot_binds_values_without_transaction_or_set(monkeypatch):
    connection = MagicMock()
    connection.closed = False
    result_stmt = MagicMock(return_value=[("31",)])
    result_stmt.column_names = ["id"]
    connection.prepare.return_value = result_stmt
    fit = MagicMock(return_value=lambda: connection)
    monkeypatch.setattr(db.driver.default, "fit", fit)
    cfg = {"host": "example.test", "port": 15400, "database": "bis", "user": "reader", "password": "sample"}

    cols, rows = db.query_readonly_snapshot("SELECT id WHERE operator_id = :op", {"op": "O'Reilly"}, cfg)

    assert (cols, rows) == (["id"], [("31",)])
    assert fit.call_args.kwargs["database"] == "bis"
    connection.connect.assert_called_once()
    connection.xact.assert_not_called()
    connection.prepare.assert_called_once_with("SELECT id WHERE operator_id = $1")
    result_stmt.assert_called_once_with("O'Reilly")
    connection.close.assert_called_once()
    with pytest.raises(PermissionError):
        db.query_readonly_snapshot("SELECT id FROM risk.risk_result FOR UPDATE", {}, cfg)
    with pytest.raises(db.SnapshotConfigurationError):
        db.query_readonly_snapshot("SELECT 1", {}, {**cfg, "password": ""})
    assert fit.call_count == 1


def test_readonly_preview_keeps_missing_binds_and_escapes_literals():
    preview = db.readonly_sql_preview("SELECT id WHERE code = :code AND bond = :bond AND day = :day",
                                      {"code": r"A\B'C", "day": 20261202})
    assert preview == {
        "sql": r"SELECT id WHERE code = E'A\\B''C' AND bond = :bond AND day = 20261202;",
        "missing": ["bond"],
    }


def test_rdi_snapshot_reports_current_task_and_step(monkeypatch):
    monkeypatch.setattr(bis_evidence, "load_config", lambda _: {
        "enabled": True, "environment": "DEV", "schema": "commons",
    })
    keys = {"day": "20261202", "category": "11", "task": "20", "step": "1"}
    query = MagicMock(return_value=(
        ["step_id", "task_status", "step_status"], [("0", "-1", None), ("1", None, "0")],
    ))
    monkeypatch.setattr(bis_evidence, "query_readonly_snapshot", query)

    result, = bis_evidence.check("iquant_log_bis_rdi_file_missing", [{"query_keys": keys}], environment="DEV")

    sql, params, _ = query.call_args.args
    assert "FROM commons.t_init_task" in sql
    assert params == keys
    assert "当前任务状态为 失败" in result["r"]["message"]
    assert "当前步骤状态为 0" in result["r"]["message"]
    assert "task_id = '20'" in result["r"]["query"]["sql"]
    assert "step_id IN ('0', '1')" in result["r"]["query"]["sql"]

    query.side_effect = db.py_opengauss.exceptions.InsufficientPrivilegeError(
        "opaque permission error", code="42501",
    )
    denied, = bis_evidence.check("iquant_log_bis_rdi_file_missing", [{"query_keys": keys}], environment="DEV")
    assert denied["r"]["status"] == "denied"
    assert "opaque permission error" not in denied["r"]["error"]
    assert "matched" not in denied["r"]


def test_trader_query_uses_operator_precedence_not_and(monkeypatch):
    """B1.2：operatorId 优先，不能用 AND 缩小集合。源码 operatorId 非空时仅按 operator_id。"""
    monkeypatch.setattr(bis_evidence, "load_config", lambda _: {
        "enabled": True, "environment": "DEV", "schema": "commons", "database": "postgres",
    })
    calls = []

    def query(sql, params, cfg):
        calls.append((sql, params))
        return ["id", "operator_id"], [("31", "O1")]

    monkeypatch.setattr(bis_evidence, "query_readonly_snapshot", query)
    # 两个参数都有值时，应仅按 operator_id 查，不能用 AND
    result, = bis_evidence.check(
        "iquant_log_bis_trader_relation_multiple_rows",
        [{"query_keys": {"operator": "O1", "trader": "T1"}}], environment="DEV")
    sql, params = calls[0]
    where = sql.split("WHERE")[-1] if "WHERE" in sql else ""
    assert "operator_id = :value" in where
    assert "AND" not in where
    assert "cfets_trader" not in where
    assert params == {"value": "O1"}


def test_trader_query_falls_back_to_trader_when_operator_empty(monkeypatch):
    """B1.2：operatorId 为空时才用 traderId（源码第 272-274 行）。"""
    monkeypatch.setattr(bis_evidence, "load_config", lambda _: {
        "enabled": True, "environment": "DEV", "schema": "commons", "database": "postgres",
    })
    calls = []

    def query(sql, params, cfg):
        calls.append((sql, params))
        return ["id", "operator_id"], [("31", "")]

    monkeypatch.setattr(bis_evidence, "query_readonly_snapshot", query)
    result, = bis_evidence.check(
        "iquant_log_bis_trader_relation_multiple_rows",
        [{"query_keys": {"operator": "", "trader": "T1"}}], environment="DEV")
    sql, params = calls[0]
    assert "WHERE cfets_trader = :value" in sql
    assert params == {"value": "T1"}


def test_trader_query_rejects_full_table_when_both_empty(monkeypatch):
    """B1.2：两者均空时不查，禁止全表复现。"""
    monkeypatch.setattr(bis_evidence, "load_config", lambda _: {
        "enabled": True, "environment": "DEV", "schema": "commons", "database": "postgres",
    })
    calls = []

    def query(sql, params, cfg):
        calls.append((sql, params))
        return [], []

    monkeypatch.setattr(bis_evidence, "query_readonly_snapshot", query)
    result, = bis_evidence.check(
        "iquant_log_bis_trader_relation_multiple_rows",
        [{"query_keys": {"operator": "", "trader": ""}}], environment="DEV")
    assert result["r"]["status"] == "not_run"
    assert not calls
