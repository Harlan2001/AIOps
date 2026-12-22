# iQuant 实时监控模块交接文档

| 项 | 说明 |
| --- | --- |
| 对接对象 | iQuant 固收量化系统（55 环境）事中风控 · 日间异常风控事件 |
| 数据来源 | 接口 `POST /risk/dayAbnormalRiskEvent/queryTable`（单端点，覆盖 7 类风控项） |
| 后端代码 | `backend/src/ai_ops/iquant/` 及 `pipeline.py`、`service.py`、`engine/`、`llm/`、`store/` |
| 触发方式 | APScheduler 定时任务 `iquant_realtime`，默认每 5 分钟一次 |

---

## 1. 模块概述

本模块采用**接口级拉模式（准实时）**：定时主动调用 iQuant 查询接口拉取已判定的离散告警事件，经字段标准化、规则匹配、生成根因与处置建议后，写入 AIOps 自有数据库，供前端「实时异常」页展示。

- 不直连 iQuant 数据库，不解析其日志文件，仅通过 HTTP API 取数；
- 存在最长约一个轮询周期（5 分钟）的延迟，非实时日志流；
- 规则引擎运行时零模型；长尾可升级 LLM，LLM 不可用时自动回退规则。

数据流向：

```
iQuant 事件接口 → 鉴权/分页拉取 → 增量过滤 → 字段标准化 → 规则引擎匹配
→ runbook 生成结论 → 置信度计算 → 落 AIOps 库 → 前端实时页展示
```

---

## 2. 端到端处理流程

| 步骤 | 处理内容 | 关键文件 |
| --- | --- | --- |
| 1 鉴权 | 明文密码登录 `/oauth/token` 取 token，支持过期自动刷新与 401 重试 | `iquant/client.py` |
| 2 拉取 | 按 `{pageNo, pageSize, data}` 分页请求，取顶层 `data/total`，总页数自行计算 | `iquant/client.py`、`collector.py` |
| 3 过滤 | eventId 指纹去重，仅保留未闭环（NEW/NOTIFIED），脏数据丢弃 | `iquant/collector.py` |
| 4 标准化 | 嵌套 JSON 二次解析、ISO 时间转业务日期、字段拼接为诊断文本 | `iquant/collector.py` |
| 5 规则匹配 | 分类后按 keyword → synonym → fuzzy 三级匹配类型，self_evidence 免查库 | `engine/rule_engine.py` |
| 6 生成结论 | 走 runbook 的 default 模板，渲染根因与处置建议 | `assets/rules/runbooks/rb_iquant_*.yaml` |
| 7 置信度 | 按统一规则计算（1.0 / 0.8 / 0.6 / 0.4） | `pipeline.py` |
| 8 落库 | best-effort upsert，成功后才推进游标 | `store/persist.py`、`store/diag_repo.py` |

---

## 3. 关键机制

**鉴权与请求**
- 登录成功码 `000000`，业务接口成功码 `200000`；请求头带 `Bearer token`、`branch: czbank`、`lang: zh`。
- 纯标准库 urllib 实现，异常统一封装为 `IquantError`。

**增量、游标与互斥**
- 指纹：对 `iquant:<端点>:<eventId>` 做 sha256，仅基于稳定主键，不纳入会变动的文本。
- 游标 `CursorStore`：已处理指纹默认永久保留，并记录截断时的下轮起始页，支持跨轮续扫。
- 跨进程文件锁（Windows `msvcrt` / POSIX `fcntl`）保证多 worker 仅一个实例采集。
- 闭环事件（HANDLED/IGNORED）默认跳过且不写游标，开启 `handle_closed` 可补采。

**字段标准化与文本渲染**
- `triggerValue / thresholdValue / controlAction` 为 JSON 字符串，解析后生成 `*Parsed` 字段；时间由 ISO 串转为 `YYYYMMDD`。
- `_render_text()` 为采集层硬编码拼接：仅对风控项、风险级别、事件状态三个封闭枚举做中文翻译，其余字段加中文标签；命中详情/阈值的英文键名原样保留（紧凑 JSON），不逐键翻译。
- 原始全字段保留在 `params`，拼接文本不丢数据。

**规则匹配与 self_evidence**
- 分类：biz（业务异常）/ noise（噪音）/ ora（技术错误）/ other（未识别）。
- 匹配：精确关键词优先，未命中再走同义词、字符模糊（阈值保守，宁可不召回）。
- iQuant 类型标记 `self_evidence`，证据由事件自带，runbook `steps` 为空、不执行 SQL，直接置主证据成功。

**置信度（Dimple/iQuant 统一）**

| 命中方式 | 主证据成功 | 置信度 |
| --- | --- | --- |
| keyword 精确 | 是 | 1.0 |
| synonym 同义词 | 是 | 0.8 |
| fuzzy 模糊 | 是 | 0.6 |
| 未识别 / 证据失败 | 否 | 0.4 |

**落库**
- 定时任务走 `upsert`（指纹去重），手工/批量走 `insert`；落库失败标记 `_persist_error` 且不推进游标，下轮重试。
- 取证用数据库连接为只读，仅允许 SELECT。

**固定模板 runbook 的设计原因**：iQuant 事件为风控引擎已判定、证据自带的成品，类型属 7 类封闭枚举，无需多分支查库；且 AIOps 库无 iQuant 业务表。模板化使结论确定可复现、零 token、离线可跑。未来如需深下钻，须先接入业务表再编写带 SQL steps 的 runbook。

---

## 4. LLM 升级

- 入口：`DiagnosticService._escalated_core()` 调用 `pipeline.diagnose(force_llm=True)`；仅当 `telemetry.path == 'llm'` 才计为升级。
- 流程：跳过规则快速路径 → 懒加载知识库 KB → 组装规则识别结果、参数、事件证据、KB 卡 → 调用 OpenAI 兼容接口，要求只输出 JSON。
- 熔断：`llm.yaml` 的 `allow_escalation` 默认 `false`，未允许时 API 返回 409。
- 回退：LLM 未配置或调用失败时，自动返回规则结论或通用兜底，保证离线可运行。

---

## 5. 与 Dimple 的差异

| 维度 | Dimple | iQuant | 差异原因 |
| --- | --- | --- | --- |
| 鉴权 | RSA 加密 + 密码反转 | 明文密码 | iQuant 前端即明文，RSA 方式实测 400 |
| 端点数量 | 30+ | 1（覆盖 7 类） | 仅事中风控事件符合实时离散告警语义 |
| 成功码/列表键 | 000000 / `records`、`pages` | 200000 / `data`、`total` | 对方分页框架不同 |
| 数据过滤 | 含大量正常业务数据，需过滤 | 全是告警，仅过滤闭环状态 | 端点产出性质不同 |
| 指纹 | 多字段拼接 | 仅 eventId | 事件文本会随触发次数更新 |
| 取证方式 | 只读 SQL 诊断树 | self_evidence，steps 为空 | 证据自带、根因已判定；本地无 iquant 业务表 |
| 规则书 | 多分支诊断树 | 固定 default 模板 | 无需条件分支 |
| LLM | 共用同一升级链路 | 共用同一升级链路 | 仅输入证据不同 |

---

## 6. 关键文件索引

| 文件 | 职责 |
| --- | --- |
| `iquant/client.py` | 明文鉴权、token 管理、分页查询、401 重试 |
| `iquant/collector.py` | 端点注册、分页拉取、指纹、游标、跨进程锁、采集主流程 |
| `assets/rules/iquant_errors.yaml` | 7 类 iQuant 类型注册（self_evidence） |
| `assets/rules/runbooks/rb_iquant_*.yaml` | 7 个固定模板 runbook |
| `engine/parser.py` | 分类关键词、技术错误识别、参数抽取 |
| `engine/semantic.py` | 同义词与字符 bigram/编辑距离语义召回 |
| `engine/rule_engine.py` | 分类、类型匹配、取证、结论渲染 |
| `pipeline.py` | 规则 + KB + LLM 编排、统一置信度、路径决策 |
| `service.py` | 业务编排、force_llm 升级、批量隔离 |
| `llm/client.py`、`llm/prompts.py` | 大模型调用、提示词构建与 JSON 解析 |
| `store/persist.py`、`store/diag_repo.py` | 落库门面、upsert、实时条件、排序、统计 |
| `scheduler/runner.py` | 定时任务注册 |

---

## 7. 已知事项与待办

1. 尚有 3–5 个服务源码未获取，拿到后需复核是否存在其他告警源。
2. 未匹配事件统一为 0.4 置信度；消化方式是在 `iquant_errors.yaml` 补类型关键词、在 `runbooks/` 补规则书，禁止人为写死置信度。
3. LLM 的 system 提示词为 Dimple/iQuant 共用，当前角色描述写死为 Dimple 口径，iQuant 场景可后续按来源动态化。
4. iQuant 来源不加入 `BUSINESS_SOURCES`（其本身即告警，加入会被异常过滤误排除）。
5. 前端实时页按 `business_date` 倒序展示，Dimple 与 iQuant 合并；前端改动需 `npm run build`，纯后端改动重启后端生效。
