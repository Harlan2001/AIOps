# -*- coding: utf-8 -*-
"""诊断服务层（阶段 2·① / D1 方案 C）：为 CLI 与 HTTP API 提供统一业务编排。

定位：
  - 纯 Python，零 UI 依赖；
  - CLI 与 FastAPI 共用同一服务面，Vue 工作台通过 HTTP API 访问；
  - 只做编排，不改诊断逻辑。

D1 方案 C 的两条诊断路径（响应统一为 contract.DiagnosisResult 形状）：
  - diagnose_rule_only：默认零 token，只跑规则引擎，不检索 KB、不调 LLM，kb_card=None；
  - diagnose_escalated：委托 ai_ops.pipeline.diagnose，规则命中仍零 token，
    仅长尾显式升级 LLM；部署未允许时由 API 依据 escalation_allowed 返回 409。

组件：Engine / KnowledgeClient / LLMClient 默认自建，可注入复用。
取数委托 ai_ops.engine.error_records（GaussDB 7 张错误历史表）。
"""
import time
from datetime import datetime
from socket import create_connection

from ai_ops import pipeline
from ai_ops.config import diagnostic_db, load_config
from ai_ops.engine import error_records as ER
from ai_ops.engine import parser as P
from ai_ops.engine.rule_engine import Engine
from ai_ops.kb.client import KnowledgeClient
from ai_ops.llm.client import LLMClient
from ai_ops.store import persist

# 真实记录演示（页①，从 GaussDB 错误表取数）
REAL_DEMOS = [
    ("演示① 敞口不够（GaussDB 真实记录）", "exposure",
     {"trade_date": "20250304", "trader_no": "trader",
      "local_no": "000000000001", "purpose_code": "ZY"}),
    ("演示③ 平仓数量不够（GaussDB 真实记录）", "close_posi",
     {"trade_date": "20250321", "trader_no": "trader9",
      "local_no": "000000000006", "purpose_code": "ZY"}),
    ("演示④ 策略资金不足（GaussDB 真实记录，最高频）", "fund",
     {"trade_date": "20250321", "trader_no": "trader1",
      "local_no": "000000240421", "purpose_code": "ZY"}),
]


def build_engine():
    return Engine()


def build_kb():
    return KnowledgeClient()


def build_llm():
    return LLMClient()


# 单请求批量取数/诊断的硬上限（B7：杜绝无 LIMIT 全量回放拖垮服务）
MAX_BATCH = 200


class DiagnosticService:
    """诊断服务：取数 → 诊断 → 证据增强；页面 / CLI / API 共用同一服务面。"""

    def __init__(self, eng=None, kb=None, llm=None):
        self.eng = eng if eng is not None else build_engine()
        self.kb = kb if kb is not None else build_kb()
        self.llm = llm if llm is not None else build_llm()

    # ---- 取数（委托 error_records，GaussDB 7 来源）----

    def sources(self):
        return ER.SOURCES

    def get_record(self, source, key):
        """按来源主键取单条错误记录；无结果返回 None。"""
        return ER.get_record(source, key)

    def list_records(self, source, date, history=True, limit=None, offset=0):
        """按来源/日期取错误记录（仅文本非空）；稳定主键排序，支持分页。"""
        return ER.list_records(source, date, history=history,
                               limit=limit, offset=offset)

    def count_records(self, source, date, history=True):
        """某来源/日期符合条件的记录总数（巡检截断时报告未扫描数）。"""
        return ER.count_records(source, date, history=history)

    def demo_record(self, key):
        """按演示 key 取对应真实错误记录（页①一键演示）。"""
        for _label, _key, d in REAL_DEMOS:
            if _key == key:
                return ER.get_record("ftr_err", d)
        return None

    # ---- D1 升级硬熔断（部署级允许位）----

    def escalation_allowed(self):
        """config/llm.yaml 的 allow_escalation（默认 false，私有化合规默认不允许升级）。"""
        cfg = load_config("llm")
        return bool(cfg.get("allow_escalation", False))

    # ---- 诊断：D1 两条路径，统一 DiagnosisResult 形状 ----

    @staticmethod
    def _base_envelope(rec, rule_res, kb_card, escalated):
        return {
            "text": rec.get("text", ""),
            "errcode": rec.get("errcode", 0),
            "ldate": rec.get("ldate", ""),
            "loc": pipeline._loc_str(P.parse_lsection(rec.get("lsection"))),
            "rule_res": rule_res,
            "kb_card": kb_card,
            "answer": None,
            "source": "",
            "escalated": escalated,
        }

    def _rule_only_core(self, rec):
        """默认路径：只跑规则引擎并适配为契约结构；不检索 KB、不调 LLM（零 token）。"""
        rule_res = self.eng.diagnose(rec)
        out = self._base_envelope(rec, rule_res, kb_card=None, escalated=False)
        cls = rule_res.get("class")
        if cls in ("noise", "ora"):
            out["answer"] = {"root": rule_res.get("verdict"),
                             "actions": [], "confidence": 1.0}
            out["source"] = "规则快速路径（噪音/技术错误，零 token）"
            return out
        if not rule_res.get("type"):
            # 未识别类型：无 runbook 取证，低置信度，结论为引擎兜底 verdict
            out["answer"] = {"root": rule_res.get("verdict"),
                             "actions": [], "confidence": pipeline.LOW_CONFIDENCE}
            out["source"] = "规则快速路径（未识别类型，零 token）"
            return out
        primary_ok = bool(rule_res.get("primary_evidence_ok"))
        # 与 pipeline 完全一致的统一置信度：精确命中+证据成功 1.0，同义词 0.8，模糊 0.6，无证据 0.4
        confidence = pipeline.rule_confidence(rule_res)
        # 复用 pipeline 的 answer 构造（actions 重命名、secondary、evidence_note）
        out["answer"] = pipeline._rule_answer(rule_res, confidence)
        if primary_ok:
            out["source"] = "规则快速路径（纯规则，零 token）"
        else:
            out["source"] = "规则快速路径（纯规则，主检查无成功取证，已降置信度，零 token）"
        return out

    def _escalated_core(self, rec):
        """升级路径：委托 pipeline（共享 engine/kb/llm），按实际执行路径标记 escalated。

        只有 telemetry.path == 'llm'（真正由 LLM 给出结论）才计为升级；
        规则快路径或 LLM 不可用的规则兜底均不计入 LLM 升级数。
        """
        # 显式升级：传 force_llm=True 以跳过规则快速路径、真正调用 LLM；
        # LLM 未配置/调用失败时 pipeline 内部仍会优雅回退到规则结论。
        out = pipeline.diagnose(
            rec, force_llm=True, eng=self.eng, kbcli=self.kb, llm=self.llm)
        telemetry = out.get("telemetry") or {}
        out["escalated"] = telemetry.get("path") == "llm"
        return out

    def diagnose_rule_only(self, rec, _ctx=None):
        """默认纯规则路径（带 best-effort 落库）。"""
        out = self._rule_only_core(rec)
        self._persist(rec, out, _ctx)
        return out

    def diagnose_auto(self, rec):
        """仅在部署允许且规则不足时使用模型，单次诊断只产生一条记录。"""
        if not self.escalation_allowed() or not self.llm.available():
            return self.diagnose_rule_only(rec)
        out = pipeline.diagnose(rec, eng=self.eng, kbcli=self.kb, llm=self.llm,
                                auto_fallback=True)
        out["escalated"] = (out.get("telemetry") or {}).get("path") == "llm"
        self._persist(rec, out, None)
        return out

    def diagnose_escalated(self, rec, _ctx=None):
        """可选 LLM 升级路径（带 best-effort 落库）。"""
        out = self._escalated_core(rec)
        self._persist(rec, out, _ctx)
        return out

    def diagnose_escalated_ephemeral(self, rec):
        """已有日志详情的临时升级预览：不新增诊断事件、不改写原日志。"""
        return self._escalated_core(rec)

    def diagnose(self, rec):
        """兼容入口：等价于默认纯规则路径。"""
        return self.diagnose_rule_only(rec)

    def _persist(self, rec, out, ctx):
        """统一 best-effort 落库；失败不抛异常，但在结果内标记供采集层重试。"""
        ctx = ctx or {}
        trigger_type = ctx.get("trigger_type") or "manual"
        batch_id = ctx.get("batch_id")
        is_error = isinstance(out, dict) and bool(out.get("_diagnose_error"))
        persisted = persist.persist_diagnosis(
            rec, out, trigger_type, batch_id=batch_id,
            diag_status="error" if is_error else "success",
            error_msg=out.get("_diagnose_error") if is_error else None)
        if persisted is False and isinstance(out, dict):
            # 数据库临时故障时不能让实时采集把该事件永久标记为已处理。
            out["_persist_error"] = "诊断结果落库失败"

    def diagnose_many(self, recs):
        """批量诊断（纯规则），返回 [(record, contract_result), ...]。"""
        ctx = {"trigger_type": "manual_batch"}
        return [(r, self.diagnose_rule_only(r, _ctx=ctx)) for r in recs]

    def diagnose_many_isolated(self, recs, escalate_flags=None, _ctx=None):
        """批量诊断（逐项隔离，B7/D1）：单条异常不拖垮整批。

        escalate_flags 为与 recs 对齐的 bool 序列，True 的条目走升级路径，
        其余纯规则；source+date 整表回放不传该参数，默认全部纯规则。
        诊断抛异常时第二项返回 {"_diagnose_error": "..."}，由 API 序列化。
        _ctx 提供 trigger_type/batch_id（巡检传 scheduled + 批次号）。
        """
        ctx = _ctx or {"trigger_type": "manual_batch"}
        out = []
        for i, r in enumerate(recs):
            do_escalate = bool(escalate_flags and escalate_flags[i])
            try:
                if do_escalate:
                    res = self.diagnose_escalated(r, _ctx=ctx)
                else:
                    res = self.diagnose_rule_only(r, _ctx=ctx)
            except Exception as e:
                res = {"_diagnose_error": "%s: %s" % (
                    type(e).__name__, str(e)[:200])}
                self._persist(r, res, ctx)
            out.append((r, res))
        return out

    # ---- 证据增强（KB 知识卡，仅升级路径使用；保留方法供页面显式调用）----

    def kb_card(self, text):
        """知识库机制卡；知识库不可用时返回 None（静默降级）。"""
        if not self.kb.available():
            return None
        return self.kb.diagnose_card(text)

    # ---- 环境预检 ----

    # GaussDB 探测缓存（N4）：避免每次 /healthz 都阻塞 1.5s
    _GAUSS_TTL = 30.0
    _GAUSS_CACHE = {}

    @staticmethod
    def check_gauss(timeout=1.5, force=False, *, platform=None):
        """检查所选诊断库端口，仅代表网络可达性，不检查权限或采集新鲜度。"""
        try:
            dedicated = diagnostic_db(platform) if platform else None
            cfg = dedicated or load_config("db")
            host = str(cfg.get("host") or "").strip()
            port = int(cfg.get("port") or 0)
        except (TypeError, ValueError, OverflowError):
            host, port = "", 0
        checked = datetime.now().strftime("%H:%M:%S")
        if not host or not 1 <= port <= 65535:
            return {"ok": False, "msg": "GaussDB 连接未配置或无效", "checked": checked}

        # 按平台和目标隔离短时缓存，切换平台时不复用另一个库的探测结果。
        now = time.monotonic()
        cached = DiagnosticService._GAUSS_CACHE.get(platform)
        if (not force and cached and cached[0] == (host, port)
                and now - cached[1] < DiagnosticService._GAUSS_TTL):
            return cached[2]
        label = "独立配置" if dedicated else "原有配置"
        try:
            with create_connection((host, port), timeout=timeout):
                ok, msg = True, f"{label}，端口可达"
        except OSError as exc:
            ok, msg = False, f"{label}，端口不可达（{type(exc).__name__}）"
        data = {"ok": ok, "msg": msg, "checked": checked}
        DiagnosticService._GAUSS_CACHE[platform] = ((host, port), now, data)
        return data
