"""按 iQuant 服务匹配单条日志。只有已有完整诊断路径允许补读归档。"""

import re
from dataclasses import dataclass

from ai_ops.iquant import iquant_core, iquant_log, iquant_log_archive


@dataclass
class LogMatch:
    diagnostic_text: str
    event_text: str
    header: re.Match | None
    headers: list[re.Match]
    rule: dict | None
    archive_evidence: list[dict]


def match_event(text, collected_event, errcode, log_types, match_type, *, recover_logs):
    archive_evidence = []
    diagnostic_text = collected_event or text
    event_text, header, headers = iquant_log.split_event(diagnostic_text)
    service = header["service"] if header else None
    candidates = [t for t in log_types if not t.get("service") or t["service"] == service]
    tcfg, _ = match_type(event_text, str(errcode), types=candidates)
    if (
        recover_logs
        and tcfg
        and tcfg["id"] == "iquant_log_bis_missing_request_parameter_unresolved"
    ):
        recovered, archive_check = iquant_log_archive.lookup_missing_parameter(header)
        archive_evidence.append(archive_check)
        if recovered:
            full_type, _ = match_type(recovered, str(errcode), types=candidates)
            if full_type:
                event_text, tcfg = recovered, full_type
    elif (
        recover_logs
        and not tcfg
        and (recovered := iquant_core.recover_short_event(diagnostic_text, event_text, header))
    ):
        full_event, origin = recovered
        full_type, _ = match_type(full_event, str(errcode), types=candidates)
        if full_type:
            event_text, tcfg = full_event, full_type
            archive_evidence.append(
                {
                    "id": "core_archive",
                    "title": "已补齐同一事件的异常堆栈",
                    "kind": "log",
                    "primary": False,
                    "r": {"status": "ok", "cols": ["查证来源"], "rows": [[origin]]},
                }
            )
    # 专用规则优先，未命中时统一识别原始异常类型。
    if not tcfg and event_text:
        generic = iquant_log.generic_type(event_text)
        if generic:
            tcfg = next((t for t in candidates if t["id"] == generic), None)
    if not tcfg and collected_event:
        # 采集端仍提供通用异常分类，专用规则无匹配时使用原有类型。
        tcfg, _ = match_type(text, str(errcode), types=candidates)
    return LogMatch(diagnostic_text, event_text, header, headers, tcfg, archive_evidence)
