# -*- coding: utf-8 -*-
"""规则引擎（运行时零模型）：正则解析 -> 类型匹配 -> 参数化只读 SQL 诊断树 -> 结构化结论。"""
import re
import warnings
from collections import defaultdict

from ai_ops import rules_store
from ai_ops.engine import parser as P
from ai_ops.engine.db import query
from ai_ops.engine.semantic import SemanticMatcher
from ai_ops.iquant import (
    bis_call_analysis,
    bis_evidence,
    iquant_core,
    iquant_log,
    log_matching,
)
from ai_ops.platforms import source_platform

_BIND_RE = re.compile(r"(?<!:):([A-Za-z_]\w*)")


class Engine:
    def __init__(self):
        self.types, self.noise_kw = rules_store.load_registries(include_iquant_logs=False)
        self.iquant_log_types = rules_store.load_iquant_log_types()
        self._runbooks = {}
        # 本地语义召回（同义词 + 字符 bigram），仅在精确关键词未命中时兜底
        self._semantic = SemanticMatcher(self.types)
        self.business_types = {
            "dimple": [t for t in self.types if not t["id"].startswith("iquant_")],
            "iquant": [t for t in self.types if t["id"].startswith("iquant_")],
        }
        self._scoped_semantic = {key: SemanticMatcher(types)
                                 for key, types in self.business_types.items()}
        self._warmup()

    def _warmup(self):
        """加载期 fail-fast（阶段 3·②）：预热全部 runbook 并用 977 表清单校验每条 SQL；
        清单缺失时降级 warning（wheel 交付不含 docs/），校验失败时启动即拦截。"""
        from ai_ops.engine import schema_check as SC
        if not SC.catalog_available():
            warnings.warn(
                "表结构清单缺失，跳过规则加载期 fail-fast 校验，运行时降级仍显式可见。")
            return
        errors = []
        for t in (*self.types, *self.iquant_log_types):
            rb_name = t.get("runbook")
            if not rb_name:
                continue
            rb = self._load_runbook(rb_name)  # 预热进 _runbooks 缓存
            errors.extend(SC.validate_runbook(rb_name, rb))
        if errors:
            lines = ["规则加载期校验失败（%d 处 SQL 引用与 977 表清单不一致，拒绝启动）："
                     % len(errors)]
            lines += ["  - %s" % e["msg"] for e in errors[:50]]
            if len(errors) > 50:
                lines.append("  ... 其余 %d 处省略" % (len(errors) - 50))
            raise RuntimeError("\n".join(lines))

    def _classify(self, text, errcode):
        """ora / other / biz 判定用解析器通用规则；噪音判定由 noise_rules.yaml 驱动。"""
        if P.is_tech_error(text):
            return "ora"
        if not P.is_chinese(text):
            return "other"
        # 例行成功/恢复通知先于全局“告警”错误词，保持既有噪音语义。
        if P.is_routine_alarm(text, self.noise_kw):
            return "noise"
        if any(k in text for k in P.ERROR_KW):
            return "biz"
        if errcode and errcode != 0:
            return "biz"
        if any(k in text for k in self.noise_kw):
            return "noise"
        return "other"

    def close(self):
        """连接在每次 query 内即开即关，无需常驻连接（保留方法以兼容编排层）。"""
        return

    def _load_runbook(self, name):
        if name not in self._runbooks:
            self._runbooks[name] = rules_store.load_runbook(name)
        return self._runbooks[name]

    def runbook_guidance(self, name):
        """公开手册中的检查标题或通用建议，不执行取证，不返回 SQL 与条件分支。"""
        book = self._load_runbook(name)
        titles = [step["title"] for step in book.get("steps", []) if step.get("title")]
        return titles or [item for item in book.get("default", {}).get("action", [])
                          if isinstance(item, str) and item.strip()]

    def match_type(self, text, errcode, *, types=None):
        """关键词命中为必要条件（错误码在不同业务场景会被复用，不能单独决定类型）；
        错误码仅用于关键词命中后的排序。

        平分规则（B10 修复）：总分相同时，按"命中的最长关键词"长度决胜——完整短语
        （如"自成交预警"）优先于其短子串（如"自成交"），避免子串类型把预警类报错
        误路由到 error 级 runbook；关键词长度仍相同时保留先定义者（确定性）。
        """
        best, best_key = None, None
        for t in self.types if types is None else types:
            keywords = t.get("keywords", [])
            matched = [kw for kw in keywords if kw in text]
            if not matched or (t.get("match_all") and len(matched) != len(keywords)):
                continue
            if t.get("match_regex") and not re.search(t["match_regex"], text):
                continue
            kw_hits = len(matched)
            score = kw_hits * 10
            if errcode and errcode in t.get("err_codes", []):
                score += 2
            longest = max(len(k) for k in matched)
            # 比较键：总分 → 命中关键词最长长度（越长越具体）
            key = (score, longest)
            if best_key is None or key > best_key:
                best, best_key = t, key
        return best, (best_key[0] if best_key else 0)

    def match_with_meta(self, text, errcode, *, platform=None):
        """精确关键词优先；未命中再走本地语义召回。

        返回 (type_cfg, score, meta)；meta 含 match_kind（keyword/synonym/fuzzy）
        与 semantic_score（语义层相似度，精确命中时为 None）。
        """
        t, score = self.match_type(text, errcode, types=self.business_types.get(platform))
        if t is not None:
            return t, score, {"match_kind": "keyword", "semantic_score": None}
        t2, kind, sscore = self._scoped_semantic.get(platform, self._semantic).match(text)
        if t2 is not None:
            return t2, 0, {"match_kind": kind, "semantic_score": sscore}
        return None, 0, {"match_kind": None, "semantic_score": None}

    def _build_params(self, raw, ldate, type_cfg, rb, base=None):
        # 基础：错误记录自带的业务字段（member/client/contract/trader...）
        params = {k: v for k, v in (base or {}).items()
                  if v not in (None, "")}
        # 报错文本里显式写出的 [字段=>值] 覆盖（param_alias 归一化）
        alias = type_cfg.get("param_alias", {})
        for cn, val in P.extract_params(raw).items():
            params[alias.get(cn, cn)] = val
        # 默认诊断日期 = 日志日期
        params["trade_date"] = ldate[:10].replace("-", "") if ldate else ""
        # 额外参数（从原文正则）
        for name, cfg in (rb.get("extra_params") or {}).items():
            m = re.search(cfg["regex"], raw)
            if m:
                params[name] = m.group(1)
        # 日期覆盖（如从成交编号提取业务日期）
        df = rb.get("date_from")
        if df:
            src = params.get(df["field"])
            if src:
                m = re.search(df["regex"], src)
                if m:
                    params["trade_date"] = m.group(1)
        # 参数值映射（报错文本中文 -> 库内码值，如 市场:现货->0）
        for name, vmap in (rb.get("param_value_maps") or {}).items():
            if params.get(name) in vmap:
                params[name] = vmap[params[name]]
        return params

    @staticmethod
    def _sql_parameters(sql, params):
        need = set(_BIND_RE.findall(sql))
        missing = sorted(k for k in need if params.get(k) in (None, ""))
        return need, missing

    def _run_sql(self, sql, params):
        need, missing = self._sql_parameters(sql, params)
        if missing:
            return {"status": "missing_params", "missing": missing}
        b = {k: params[k] for k in need}
        try:
            cols, rows = query(sql, b)
        except Exception as e:
            # 表/列缺失、连接失败等：诊断降级为 error，不让单条失败拖垮整条诊断
            return {"status": "error", "error": str(e)[:200]}
        return {"status": "ok", "cols": cols, "rows": [list(r) for r in rows]}

    @staticmethod
    def _fmt(tpl, params):
        if not tpl:
            return ""
        return tpl.format_map(defaultdict(lambda: "（缺失）", params))

    @staticmethod
    def _log_evidence(rb, params, header=None):
        rows = iquant_log.event_fields(header)
        rows.extend([cfg["evidence_label"], params[name]]
                    for name, cfg in (rb.get("extra_params") or {}).items()
                    if cfg.get("evidence_label") and params.get(name))
        if not rows:
            return []
        return [{"id": "log_extract", "title": "原始日志中的证据", "kind": "log",
                 "primary": True,
                 "r": {"status": "ok", "cols": ["字段", "日志内容"], "rows": rows}}]

    def match_record(self, record) -> dict:
        """只解析传入记录并匹配本地规则。无归档、SQL、快照或模型访问。

        返回类型、参数与待核验步骤摘要。未执行检查，不生成根因或证据成功标记。
        """
        res, _ = self._prepare_record(record, recover_logs=False)
        if rule := res.get("type"):
            steps = self._load_runbook(rule["runbook"])["steps"]
            res["planned_steps"] = [
                {"id": step["id"], "title": step.get("title"), "kind": step["type"],
                 "missing": self._sql_parameters(step["sql"], res["params"])[1]}
                for step in steps
            ]
        return res

    def _prepare_record(self, record, *, recover_logs):
        text = (record.get("text") or "").strip()
        errcode = record.get("errcode") or 0
        ldate = record.get("ldate") or ""
        lsection = record.get("lsection") or ""
        source = str(record.get("source") or "")
        from_iquant_log = source == "iquant_log" or source.startswith("iquant_log_")
        res = {
            "class": "other" if from_iquant_log else self._classify(text, errcode),
            "text": text, "errcode": errcode,
            "ldate": ldate, "lsection": lsection, "loc": P.parse_lsection(lsection),
        }

        if res["class"] == "noise":
            res["verdict"] = "非故障提示（定时任务成功/无数据流水），无需诊断"
            return res, None
        if res["class"] == "ora":
            res["verdict"] = "数据库技术错误（SQLSTATE/基础设施，本期不诊断，建议转 DBA/运维）"
            return res, None
        log = None
        if from_iquant_log:
            log = log_matching.match_event(
                text, record.get("log_event"), errcode, self.iquant_log_types,
                self.match_type, recover_logs=recover_logs,
            )
            tcfg = log.rule
            meta = {"match_kind": "keyword" if tcfg else None, "semantic_score": None}
            if tcfg is None:
                tcfg = next((t for t in self.iquant_log_types
                             if t["id"] == "iquant_log_unclassified"), None)
        else:
            # 业务报错保留同义词及模糊匹配；技术日志按同一事件的原始证据匹配。
            tcfg, _, meta = self.match_with_meta(text, errcode, platform=source_platform(source))
        if not tcfg:
            if res["class"] == "other":
                res["verdict"] = "未识别类型，进入通用兜底 / 回流待补规则"
            else:
                res["verdict"] = "业务报错但未匹配规则，进入兜底 / 回流待补规则"
            return res, log
        # 记录匹配方式：keyword 精确 / synonym 口语同义词 / fuzzy 字符模糊
        res["match_kind"] = meta["match_kind"]
        res["semantic_score"] = meta["semantic_score"]

        rb = self._load_runbook(tcfg["runbook"])
        params_text = log.event_text if log else text
        params = self._build_params(params_text, ldate, tcfg, rb, base=record.get("params"))
        if log:
            params.setdefault("exception", iquant_log.exception_name(log.event_text) or "未记录异常类")
        res.update({"type": tcfg, "runbook": rb["id"], "params": params, "evidence": log.archive_evidence if log else []})

        return res, log

    def _run_checks(self, steps, params, res):
        # 跑完所有检查，收集全部失败项，再按"主检查优先"综合判定
        failures = []
        sql_errors = []
        missing_params = []
        for step in steps:
            r = self._run_sql(step["sql"], params)
            ev = {"id": step["id"], "title": step.get("title"), "kind": step["type"],
                  "primary": bool(step.get("primary")), "r": r}
            res["evidence"].append(ev)
            if step["type"] == "sql_check":
                if r["status"] == "ok":
                    exists = len(r["rows"]) > 0
                    want = step.get("expect", {}).get("exists", True)
                    if exists != want:
                        of = step.get("on_fail", {})
                        failures.append({
                            "primary": bool(step.get("primary")),
                            "title": step.get("title"),
                            "root": self._fmt(of.get("root", ""), params),
                            "action": [self._fmt(a, params) for a in of.get("action", [])],
                        })
                elif r["status"] == "error":
                    sql_errors.append({"step": step.get("id"), "error": r.get("error", "")})
                elif r["status"] == "missing_params":
                    # B4：缺参不再静默跳过，显式写入结构化结果，API/报告/调用方可感知
                    missing_params.append(
                        {"step": step.get("id"), "missing": r.get("missing", [])})
        if sql_errors:
            res["sql_errors"] = sql_errors
        if missing_params:
            res["missing_params"] = missing_params

        # B8：证据可信度标记——主检查是否有成功取证、全部检查是否完整
        check_evs = [ev for ev in res["evidence"] if ev["kind"] == "sql_check"]
        primary_evs = [ev for ev in check_evs if ev["primary"]]
        # 有 primary 标记时以 primary 为准；无 primary 的 runbook 退化为任一 sql_check
        watch = primary_evs if primary_evs else check_evs
        primary_ok = any(ev["r"]["status"] == "ok" for ev in watch)
        evidence_complete = bool(check_evs) and all(
            ev["r"]["status"] == "ok" for ev in check_evs)
        return failures, primary_ok, evidence_complete

    def diagnose(self, record, *, check_bis_snapshot=True):
        """兼容完整诊断。延后业务快照时仍允许按原逻辑补齐短日志。"""
        res, log = self._prepare_record(record, recover_logs=True)
        if not (tcfg := res.get("type")):
            return res
        source = str(record.get("source") or "")
        rb = self._load_runbook(tcfg["runbook"])
        params = res["params"]
        defer_snapshot = record.get("defer_business_snapshot") or not check_bis_snapshot
        steps = [] if log and defer_snapshot else rb["steps"]
        failures, primary_ok, evidence_complete = self._run_checks(steps, params, res)
        # 只有明确标记来源的 iQuant 事件才使用自带证据。
        from_iquant = source.startswith("iquant") and source != "iquant_manual"
        if tcfg.get("self_evidence") and from_iquant:
            # iQuant 告警：证据（命中值/阈值/管控动作）由事件自带，无需业务库 SQL 取证。
            # 精确关键词命中 + 自带证据即视为主证据成功，置信度由统一规则给 1.0，不在此写死。
            res["self_evidence"] = True
            res["primary_evidence_ok"] = True
            res["evidence_complete"] = True
            if log:
                header, headers = log.header, log.headers
                evidence_header = header if tcfg.get("service") else None
                res["evidence"].extend(self._log_evidence(rb, params, evidence_header))
                related = iquant_log.related_evidence(tcfg["id"], header, headers)
                res["evidence"].extend(related)
                if not defer_snapshot:
                    res["evidence"].extend(bis_evidence.check(
                        tcfg["id"], related, environment=header.groupdict().get("env") if header else None,
                    ))
                for item in related:
                    item.pop("query_keys", None)
        else:
            res["primary_evidence_ok"] = primary_ok
            res["evidence_complete"] = evidence_complete

        primary = [f for f in failures if f["primary"]]
        if primary:
            chosen = primary[0]
            secondary = [f for f in failures if f is not chosen]
        elif failures:
            chosen = failures[0]
            secondary = failures[1:]
        else:
            chosen = None
            secondary = []

        if chosen is None:
            verdict = rb.get("default", {"root": "未给出结论", "action": []})
            res["root"] = self._fmt(verdict.get("root", ""), params)
            res["action"] = [self._fmt(a, params) for a in verdict.get("action", [])]
        else:
            res["root"] = chosen["root"]
            res["action"] = chosen["action"]
            res["secondary"] = secondary
        res["verdict"] = "诊断完成"
        if log:
            header = log.header
            case = iquant_log.technical_case(rb, header, log.event_text)
            result = iquant_log.finding(tcfg, rb, params, log.event_text, header, res["evidence"], case=case)
            res["finding"] = result
            if tcfg["id"] == bis_call_analysis.BIS_MISSING_PARAMETER_RULE and not result.get("queries"):
                res["action"] = result["pending"] + result["recovery"]
            if (tcfg["id"] == bis_call_analysis.BIS_MISSING_PARAMETER_RULE
                    and params.get("missing_field") == "instId"):
                fields = {item["label"]: item["value"] for item in result["fields"]}
                origin = "本次采集的 BIS ERROR" if record.get("log_event") else "本次提交的 BIS ERROR"
                analysis = bis_call_analysis.analyze(header, fields.get("归档来源", origin), log.diagnostic_text)
                if analysis:
                    res["call_analysis"] = analysis
            if "call_analysis" not in res and iquant_core.supports(tcfg["id"], header):
                res["core_investigation"] = True
            for key in ("pending", "recovery"):
                result[key] = [self._fmt(item, params) for item in result[key]]
            if result["pending"]:
                res["evidence_complete"] = False
            if result["status"] == "partial":
                res["primary_evidence_ok"] = False
                res["evidence_complete"] = False
            elif observed_root := (rb.get("finding") or {}).get("root_observed"):
                res["root"] = self._fmt(observed_root, params)
            if case:
                res["root"] = case["summary"]
                if params.get("rdi_file_path"):
                    res["root"] += f" 日志文件路径：{params['rdi_file_path']}。"
                if str(params.get("returned_rows", "")).isdecimal():
                    res["root"] += f" 日志记录实际返回 {params['returned_rows']} 条。"
                res["action"] = [case["check"], *result["pending"], case["verify"]]
                if tcfg["id"] == "iquant_log_bis_trader_relation_multiple_rows":
                    values = {f["label"]: f["value"] for f in result["fields"]}
                    if values.get("operatorId") == values.get("traderId") == "（空）":
                        res["root"] = "交易员双键为空，两个业务筛选条件均未生效。" + (
                            f"实际返回 {params['returned_rows']} 条。" if params.get("returned_rows") else "")
                        res["action"] = [*result["pending"], case["verify"]]
            if record.get("input_mode") == "text":
                from ai_ops.iquant.report_analysis import explain
                res["analysis"] = explain(res)
        return res
