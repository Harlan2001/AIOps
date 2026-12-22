"""iQuant 排障用例。专项查询与工作流继续使用既有平台校验和取证实现。"""

from ai_ops.application import Conflict, InvalidInput
from ai_ops.application.diagnosis import text_record
from ai_ops.iquant import bis_call_investigation, iquant_core, workflow


def _inspect(svc, text):
    record = text_record({"text": text, "text_source": "iquant_log"})
    # 保留短日志归档补全，只延后业务库快照。纯本地匹配使用 Engine.match_record。
    return svc.eng.diagnose(record, check_bis_snapshot=False)


def investigate_bis(svc, text, database_action=None):
    if database_action == "service":
        raise InvalidInput("此诊断仅支持风控结果或 BIS 机构记录查询。")
    rule_result = _inspect(svc, text)
    if not (analysis := rule_result.get("call_analysis")):
        raise InvalidInput("请提供包含请求路径和链路标识的 BIS 机构查询缺参日志。")
    return bis_call_investigation.run(analysis, database_action=database_action)


def investigate_workflow(svc, text, action="inspect", run_id=None, step_id=None, revision=1):
    try:
        if action == "inspect":
            return workflow.inspect_case(text, _inspect(svc, text))
        if not run_id or not step_id:
            raise InvalidInput("请先关联证据，再执行本次报告中的具体查询步骤。")
        return workflow.query_step(text, lambda: _inspect(svc, text), run_id, step_id,
                                   revision=revision, action=action)
    except workflow.WorkflowChanged as error:
        raise Conflict(str(error)) from error
    except workflow.WorkflowUnavailable as error:
        raise InvalidInput(str(error)) from error


def investigate_core(svc, text, database_action=None):
    if database_action not in (None, "service"):
        raise InvalidInput("此诊断仅支持匹配的服务库查询。")
    result = _inspect(svc, text)
    if result.get("core_investigation"):
        if investigation := iquant_core.run(
            text, result, query_database=database_action == "service"
        ):
            return investigation
    raise InvalidInput("请提供受支持的 iQuant 核心服务报错，保留完整日志首行。")
