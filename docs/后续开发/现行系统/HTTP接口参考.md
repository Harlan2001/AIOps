# HTTP 接口参考

2026-12-18 · 当前工作区 · [产品与验收](产品范围与验收.md) · [运维平台数据](运维平台数据字典.md) · [外部来源](外部平台数据源.md)

这是 **AIOps 向工作台提供的接口**。Dimple、iQuant 的上游接口由后端调用，浏览器不接触业务库凭据。用户认证、会话任务持久化和新版审计接口尚未交付。`platform` 和 `line` 用于业务筛选，不能证明调用者身份。

## 从哪里查请求和响应

[完整 OpenAPI 快照](../../../backend/tests/snapshots/openapi.json)由[契约测试](../../../backend/tests/unit/test_openapi_snapshot.py)核对，更新流程见[开发与变更规范](开发与变更规范.md)。

- 服务已在隔离环境启动时，可在同一后端地址打开 `/docs`、`/redoc` 和 `/openapi.json`。接口路径以[路由](../../../backend/src/ai_ops/api.py)为准，请求体和部分响应由 [Pydantic 模型](../../../backend/src/ai_ops/api_models.py)定义。
- 当前 17 条路径中，单条、批量、历史升级 3 条声明了结构化响应模型。其余 14 条的成功响应主要由代码组装。下表按实际返回值说明，前端消费方式见 [TypeScript 类型](../../../frontend/src/types/contract.ts) 和 [API 客户端](../../../frontend/src/api)。字段变更必须同时核对调用方。
- 在根目录执行以下命令只读取路由定义，不启动 Web 服务和定时任务。首次安装见[后端说明](../../../backend/README.md)。

```powershell
.\backend\.venv\Scripts\python.exe -X utf8 -B -c "from ai_ops.api import app; print(*app.openapi()['paths'], sep=chr(10))"
```

下文 GET 参数放在查询串，POST 使用 JSON 请求体。路径中的 `{log_id}` 为日志整数主键。日期统一传八位业务日，例如 `20261218`。只有部分入口显式校验日历日期，调用端也应校验。`platform` 可选 `dimple`、`iquant`，对应条线 `metal`、`ficc`。

## 诊断、记录与规则

| 方法与路径 | 输入 | 成功返回与副作用 |
|---|---|---|
| `POST /v1/diagnose` | `DiagnoseRequest`，见下文 | `DiagnosisResultModel`。规则可能取证，启用持久化时尝试记账 |
| `POST /v1/batch-diagnose` | 非空 `items` 或 `source` 加 `date` | `count`、`truncated`、`max_batch`、`results`。逐条查看 `record`、`result`、`error`。最多 200 条 |
| `GET /v1/records` | 必填 `source`、`date`，`limit` 默认 200，限制 1–200 | 访问外部历史表，返回 `count`、`limit` 和 `records`。摘要含 `text/ldate/source/source_label/errcode/key` |
| `GET /v1/rules` | 可选 `platform` | 本地返回 `total`、`rules`、`noise_keywords`、`coverage`。每条规则的 `guidance` 为手册步骤标题或通用建议的字符串数组，缺少内容时为空数组。仅展示，不执行取证。查 iQuant 技术日志规则须指定 `iquant`。规则数不能代表实际覆盖率 |

**单条文本示例**　下列请求仅用于说明字段，不要将现场日志发往未授权环境。

```json
{"platform":"dimple","text":"客户交易可用资金不足，无法开仓","ldate":"20261218","include_report":true}
```

| 参数 | 行为 |
|---|---|
| `text`、`platform`、`text_source` | 粘贴文本。`text_source` 只能显式指定 `iquant_log`，一条 ERROR 首行可带多行堆栈。平台不匹配会拒绝 |
| `ldate`、`errcode`、`lsection` | 可选业务日期、整数错误码、原始定位信息，默认空串、0、空串 |
| `record` | 取数示例为 `{"source":"quote_alarm","date":"20261218","key":{"seq_no":123}}`。有来源时走主键取数，日期仅补缺失的日期键。不要混传文本和取数参数。键名见[来源表](外部平台数据源.md) |
| `escalate`、`auto_fallback` | 均默认 false。显式升级优先，部署禁止时返回 409。自动兜底在部署允许且模型可用时按证据分流。关闭模型仍可能查库或读归档 |
| `include_report` | 默认 false。开启后附上规则报告 `report`，不能据此判断模型是否执行 |

读返回值时，先看 `rule_res` 的类型、缺参和证据，再看 `answer.root`、`actions`、`confidence`。`kb_card` 可以为空。`source` 描述本次诊断路径，与输入的错误来源代码含义不同。`escalated=true` 表示最终采用了模型答案。模型不可用时可能返回 200 和规则兜底。`telemetry` 有值时可辅助排查。HTTP 成功不能证明已落库、已确认根因或已恢复服务。

批量优先使用非空 `items`，按文本项处理，空白项跳过，按项检查 `escalate`，即使超出截断范围也会校验。不要依赖单条的 `record`、`auto_fallback` 和 `include_report` 对批量项生效。来源加日期回放使用纯规则。实现见[诊断用例](../../../backend/src/ai_ops/application/diagnosis.py)。

## iQuant 排障

| 方法与路径 | 输入 | 成功返回与副作用 |
|---|---|---|
| `POST /v1/diagnose/workflow` | 必填 `text`，`action` 默认 `inspect`。后续 `query`、`reject`、`stop` 需原文、`run_id`、`step_id`、当前 `revision` | 返回运行号、修订、步骤及分析。查看可能读取归档，查询会按步骤重新核对范围 |
| `POST /v1/diagnose/bis-missing-parameter/investigate` | `text` 含请求路径和链路标识，`database_action` 省略或取 `risk/institution/all` | 关联调用链，返回原因、步骤、交接信息和可用的风控或机构快照 |
| `POST /v1/diagnose/iquant/investigate` | 保留完整首行的 `text`，`database_action` 省略或取 `service` | 返回服务、事实、证据和待确认项。指定 service 才尝试相应服务库快照 |

iQuant 技术日志使用 [LangGraph 审批图](../../../backend/src/ai_ops/iquant/technical_graph.py)。首次查看由服务端生成候选步骤。每次决定只针对一个可查询步骤和一个报告版本。旧客户端省略 revision 仅匹配第一版，后续必须传入最新返回值。query 先复查范围再执行。reject 只拒绝本步，返回新版本，允许另行申请。stop 结束本轮。两者均不重新诊断或取数。响应 nodes 记录本次经过的节点，awaiting_approval 表示仍有候选读取。复核范围变化、过期、重复决定返回 409。结果未知时旧运行失效，不能自动重放。

排障请求禁止多余字段。只有报告返回的可查询步骤才能继续。运行状态存于进程，最多 48 条、有效期一小时。过期、重启、原文改变、步骤不可用或并发冲突时重新检查报告，不循环重试。见[工作流实现](../../../backend/src/ai_ops/iquant/workflow.py)。

## 监控、历史与反馈

[独立诊断连接](../项目配置/换机与数据库连接手册.md#diagnostic-store)启用后，列表和统计建议始终传入 `line=ficc` 或 `line=metal`。无条线的列表只在指定来源或仅查 Dimple 时能确定平台。详情、临时升级和标注必须带 `platform=iquant` 或 `platform=dimple`。未指定且无法判断平台时返回 422，避免同号记录串读或错误合计。原有共库模式仍支持全部条线与无平台请求。

| 方法与路径 | 输入 | 成功返回与副作用 |
|---|---|---|
| `GET /v1/inspections` | 必填 `platform=iquant` 或 `dimple` | 返回本平台 `phases` 汇总。存在有效快照时 `summary.risks` 按事件给出 metric、event_id、first_at 和 reasons，多条风险依据只计一次。缺少快照返回空对象，格式错误或平台不匹配返回 503。见[快照说明](../项目配置/换机与数据库连接手册.md#business-checks) |
| `POST /v1/inspections/handling` | platform、event_id、revision（初始 0）、operation（handle/pass/fail）、operator、detail | 仅当日模拟事件，返回 state、revision、entries。旧版本或状态冲突返回 409。仅填脱敏模拟内容。 |
| `GET /v1/inspections/plans`、`POST /v1/inspections/plans` | GET 用 platform。POST 另传 phase、day、at（HH:mm）、operation（schedule/run） | 当天模拟计划和执行记录。无计划 totals 为空，未到期不计，重试只统计最新一次。 |
| `POST /v1/inspections/threshold` | platform、metric、checked_at、revision、limit（非负数字，null 撤销） | 模拟快照当日草稿。GET 巡检 checks 的 draft 提供版本和试算，delta 为实际值减草稿上限。未发布，不改变原判断。 |
| `POST /v1/inspections/unknown` | platform、group_id、revision、operation（read/defer/resume） | GET 巡检的 log_replay.tasks[].impacts 给出模拟上下游与关联指标，空列表表示范围未知。此 POST 用于模拟回放未知组的人工跟进。返回 state、revision、updated_at。样本或版本变化返回 409。不会授权分析。 |
| `POST /v1/inspections/feedback` | platform、report_id、revision、verdict（correct/partial/wrong/unknown）、adopted 与 effect（yes/no/unknown） | 仅模拟复核报告，初始版本 0。未确认采用时效果只能 unknown。返回新版本及纠正关系，GET 巡检 feedback 返回当日统计。 |
| `POST /v1/inspections/action` | platform、event_id、action。ack 确认提醒，mute 静默 15 分钟，resume 恢复提醒，escalate 提升优先级。retry 另需 context_id | 仅模拟活动事件。前四项返回 incident 字段。retry 只发一次新的确认令牌，不执行取证。过期、失败、缺失、无效允许重新申请一次，拒绝或冲突不重试。 |
| `GET /v1/inspections/report` | platform 和 source（mock 或 snapshot） | 重新读取指定来源的当日指标及内存事件，返回 platform、source、日报 text 和交接清单 handover。日报含当日风险跟进及依据，不输出事件编号或人工处置原文。清单按高优先级、待确认、首次时间排序，保留静默与待核实事项。缺文件或来源变化返回 409，坏文件返回 503。 |
| `POST /v1/inspections/ask` | `platform`、GET 返回的 `checks[指标].context_id`、1 至 300 字 `question` | 返回 intent、stage、metric、source、checked_at、reply。只读已获得的内存证据，不触发取数或授权。错平台、证据更新、恢复或进程重启后返回 409。 |
| `POST /v1/inspections/review` | JSON 含 `platform`、`token`、`decision`（confirm 或 reject），可选布尔值 `include_log`，默认 false | 拒绝返回 rejected，不读文件。确认后 verified 仅表示快照复核一致。若明确请求模拟日志，另看 `evidence.status` 和 `summary`、`next_step`。仅 matched 时附带 `experience` 候选，保存操作由用户决定。过期、重复、快照变化返回 409，快照格式异常返回 503。 |
| `GET /healthz` | 可选 `platform=iquant` 或 `dimple`，省略时检查原 GaussDB | `status`、`service`、`gauss`、规则和噪声词数量、时间。可能发 TCP 探测。HTTP 200 也可能为 `degraded` |
| `GET /v1/iquant/status` | 可选 `service`、`refresh=false` | 服务快照或单项。无快照为 `no_data`，主动刷新会运行探测并写快照 |
| `GET /v1/iquant/preopen/status` | 同上 | 盘前快照或服务状态。刷新可能访问外部系统，不能作为普通轮询 |
| `GET /v1/diagnoses/monitor-summary` | 必填 `business_date`、`line=metal` 或 `ficc` | 当日实时异常 `total/biz/technical/failed`，metal 附 `collection`。采集失败时统计可能不完整 |
| `GET /v1/diagnoses/stats` | 可选 `start_date/end_date`、`line=all`、`top_n=10`（1–50）、`breakdown=false` | 汇总 `total/by_date/top_types/by_class/escalated/abnormal/abnormal_rate/annotated`。细分时另含 `by_source/by_category` |
| `GET /v1/diagnoses` | 见下方列表参数 | `total` 与 `items`，按业务日、创建时间、主键倒序，无业务日排在最后。列表不带完整结果 |
| `GET /v1/diagnoses/{log_id}` | 路径 ID，可选 `platform` | 单条完整日志，含 `result_json`。平台不匹配和记录不存在均返回 404 |
| `POST /v1/diagnoses/{log_id}/escalate` | 路径 ID，可选查询参数 `platform` | 返回临时诊断结果。可能查库、调用模型，不新增或改写历史日志 |
| `POST /v1/diagnoses/{log_id}/annotation` | 路径 ID，可选查询参数 `platform`。JSON 必填 `annot_status` 和非空 `annotator`，可选 `correct_answer` | 标注值 `correct/wrong`。更新旧日志，返回 `id/annot_status/annotator/status`。署名来自请求，不能充当已认证身份 |

**列表筛选**　`offset` 默认 0，负数按 0 处理。`limit` 默认 50，限制 1–200。`line` 默认 `all`。可组合 `source`、`diag_class`、`category`、`diag_type`、`diag_status`（success/error）、`escalated`、`annot_status`、`start_date`、`end_date`。`missing_type=true` 优先于 `diag_type`。`anomaly_only`、`dimple_only`、`realtime_only`、`missing_type` 默认关闭。示例为 `GET /v1/diagnoses?line=ficc&realtime_only=true&anomaly_only=true&limit=20`。

**失败处理**　[错误映射](../../../backend/src/ai_ops/api.py)采用 `detail`。业务错误通常是字符串，FastAPI 字段校验可能返回数组。404 先查平台、来源和记录，409 查部署开关与工作流状态，422 修正参数，503 核对连接与存储权限。写操作遇到超时先核对实际结果。未实现统一幂等键，重复提交手工诊断可能留下多条记录。

**改接口时**　同步更新路由、模型、前端类型和调用方、此页请求示例及[接口测试](../../../backend/tests/unit/test_api.py)。至少验证正常、非法输入、资源不可用及平台隔离。不要只根据 Swagger 猜测动态返回值。

### 巡检排障节点

三项专项模拟告警的 workflow.nodes 按执行顺序返回已完成的 LangGraph 节点。match 和 plan 后暂停，审批通过才执行 snapshot。仅显式授权 include_log 时继续 evidence、validate。拒绝直接从 approval 进入 finish，不读取文件。步骤展示使用 workflow.steps。拒绝响应仍只含 rejected 状态。重试申请会得到新的确认令牌，旧令牌失效。检查点仅保留在单进程内存中。
