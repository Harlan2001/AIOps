# iQuant 报错诊断交接

整理日期为 2026-12-03。本文件记录本轮对话确认的范围、证据和接手入口。

## 一、当前要做什么

**优先做 iQuant 报错诊断，首期覆盖交易端和管理端。** 收到报错后，系统需要实际读日志、对照源码，并在授权范围内查询相关接口或数据，定位到具体字段、记录或任务，再给出处理建议和验证恢复的办法。开盘前健康检查暂缓，后续由业务方明确就绪标准后再展开。

iQuant 技术日志、iQuant 日间风控事件和 Dimple 业务报错分别匹配自己的规则。工作台和诊断执行框架可以共用。普通风控触发按风控事件记录，涉及系统故障时再关联技术日志。

## 二、源码核实的业务关系

| 链路 | 已核实的职责和连接 |
| --- | --- |
| **参考数据和盘前导入** | `bis` 解析 RDI 文件、记录导入任务并提供交易基础数据。任务满足完成通知条件时，`BisSDKUtils.rdiDoAdvise` 调用 `fiims-front` 更新债券资料。 |
| **现券自动报价** | 源码默认配置中，`mds` 清洗行情并发布 `MDS_INDICATOR`，`strategy` 消费指标并把现券指令发到 `BOND_EXECUTION_COMMAND`，`bond` 消费后执行报价。`bond` 也直接向 `bis` 查基础资料、向 `mds` 查行情。 |
| **交易与管理端** | `fiims-commons` 提供组合、交易台、账户和日历等公共数据。`fiims-front` 提供管理端资料、行情、估值和曲线。`fiims-trade` 维护交易和持仓，互换持仓提交后可异步通知 `fiims-risk` 做交易后检查。符合自动撤单条件时，`fiims-risk` 调用 `bond` 执行相关处置。 |
| **相关依赖** | `swap` 执行互换订单，`pricinganalysis/PA` 做曲线分析和组合对冲，`fiims-pricer` 提供定价计算，`fiims-clear` 做持仓结转和日度指标。诊断时沿报错关联的业务步骤检查这些服务。 |

主要源码入口包括 `RDIParseHandler`、`AbstractBondCleaningOperator`、`BaseStrategyHandler`、`ExecutionCommandMessageListener` 和 `DayAbnormalRiskBondActionFeign`。按[服务与源码对应清单](../../../var/reference/iquant/2026-11-24/55环境分支最新源码_20261124/55环境分支最新源码_20261124/源码对应清单.json)定位所在源码包和分支。现场部署制品版本、实际消息主题以及跨服务调用需用目标环境证据进一步核实。

## 三、日志、源码和访问现状

| 资料或入口 | 本轮验证结果 |
| --- | --- |
| [55 环境部署清单](../../../var/reference/iquant/2026-11-24/55环境服务部署清单_20261124.xlsx) | 2026-11-24 的现场快照，覆盖 `.48` 至 `.55` 八台主机。用于核对服务、主机、部署路径、端口和数据库。 |
| [日志路径分类](../../../var/reference/iquant/2026-11-24/classify_microsvc_logs_result.txt) | 按采集形态登记 33 个 A 类应用日志服务、4 个 B 类 journal 服务和 25 个 C 类其他日志条目。业务诊断按服务职责和实际依赖确定优先级。 |
| [A 类现场样本](../../../var/local-run/iquant-log-review/) | 已逐一读取 34 个样本文件，32 个非空。15 个服务有 `ERROR`，共 8,456 条。691 条命中 6 个具体规则，7,765 条进入未分类。统计单位是日志条，同一次故障可以重复记录。 |
| C 类现场日志 | 已登录 `.54` 验证 `quotation-cmds`、`quotation-common`、`quotation-futures` 三个日志可读，已登录 `.55` 验证 `fiims-pricer` 的 `nohup.out` 可读。每个文件实读 256 字节，均在 12 月 3 日更新。其余 C 类和 B 类仍待按服务验证。 |
| iQuant 数据库 | 授权环境的 openGauss 业务端口实测 TCP 可达。数据库登录、业务表和数据库侧日志的只读权限仍待确认。 |
| 源码范围 | 有核心交易和管理服务的源码。`ksauth`、`rdi` 和 `config-center` 等服务缺对应源码，排查时先依靠日志、调用记录和现场结果。 |

未分类日志主要来自用户上下文或角色缓存提示、连接反复重试、RDI 取文件失败和数据库连接 I/O 异常。`fiims-front` 的 1,110 条连接报错能归成 370 轮重连。现券报价、行情和策略核心服务在当前样本中没有 `ERROR`，但 `bond`、`mds` 和 `strategy` 都有连接池校验失败的 `WARN`，可以作为关联证据。

## 四、诊断流程和现有实现

1. **识别来源和事件。** 按平台、服务及事件来源分流，合并同一条错误的首行与堆栈，对同一任务或重试序列聚合并保留原文。
2. **分类并取证。** 在对应来源的规则范围内匹配。已知类型且关键证据足够时，执行预定义检查，报告实际字段、记录或任务，并给出处理建议。
3. **按证据升级。** 已知类型但证据不足、或遇到未知类型时，目标是用大模型辅助判断下一步查什么。判断要引用实际取得的证据，仍无法验证的内容保留为待确认。
4. **用现场结果验证。** 处置由运维人员按业务流程执行。恢复以任务结果、订单回报或数据状态为准。

当前手工诊断可以用 `text_source=iquant_log` 进入独立技术日志规则。Dimple 业务规则和 iQuant 风控规则仍共用通用候选池，来源隔离已列为后续工作。当前工作台和 HTTP API 在明确请求升级且部署允许时才尝试大模型，定时诊断默认纯规则。技术日志自动增量采集和按证据自动升级尚待开发。[诊断 API](../../../backend/src/ai_ops/api.py) · [规则引擎](../../../backend/src/ai_ops/engine/rule_engine.py) · [规则加载](../../../backend/src/ai_ops/rules_store.py) · [采集调度](../../../backend/src/ai_ops/scheduler/runner.py)

## 五、下一步先做三个真实案例

| 案例 | 当前现场证据 | 首批验证目标 |
| --- | --- | --- |
| **BIS 请求缺参** | 日志中的 `MissingServletRequestParameterException` 明确指出缺少 `instId`。 | 报告指出具体缺失字段，并通过请求记录或调用链核对触发入口和调用方。 |
| **BIS 单条查询返回多行** | 交易员关系查询预期返回一条，实际返回七条，堆栈定位到 `CfetsTraderRelationFacadeImpl.queryTradeAndCfetsRelation`。 | 按当时的查询条件做只读取证，找出对应记录，再区分重复数据和查询范围过宽。 |
| **BIS 导入找不到 ZIP** | 日志和源码均指向 `RDIParseHandler` 打开文件失败，已有可回放的诊断规则。 | 关联同一业务日的文件投递、BIS 任务和步骤状态，并核对任务最终结果。BIS 的 `T_INIT_TASK` 或任务列表接口可作为候选证据。 |

样本中暂未找到可用于复现的明确 Java 空指针事件。缺参案例先用于验证字段级定位，后续取得真实空指针样本后再补对应规则。

接手时先用[现场日志样本](../../../var/local-run/iquant-log-review/)、[源码对应清单](../../../var/reference/iquant/2026-11-24/55环境分支最新源码_20261124/55环境分支最新源码_20261124/源码对应清单.json)和[现有 iQuant 技术日志规则](../../../backend/src/ai_ops/assets/rules/iquant_log_errors.yaml)回放这三个案例。缺哪项现场证据就按案例补齐。跨服务诊断优先取得同一时段的 A 类日志和已验证可读的 C 类日志，按链路标识或业务键对齐。

## 六、BIS 手工诊断回放

在工作台选择「iQuant 技术日志」，粘贴一条 ERROR 首行和堆栈。可同时粘贴同一请求或任务的 INFO 行。工作台和 `POST /v1/diagnose` 共用这些规则。API 使用 `text_source=iquant_log`，可选择返回文本报告。

| 案例 | 本地回放和源码核对 | 现场待验证 |
| --- | --- | --- |
| 请求缺参 | BIS 样本第 4926–4928 行记录 `/v1/inst/bank_party_info/query` 缺 `instId`，失败位置为 `RequestParamMethodArgumentResolver.handleMissingValueInternal`。BIS 源码 `IUserInfoRestful.java:50–51` 和 `UserInfoController.java:265–267` 声明这是 GET 接口，且该参数必填。相同链路的网关与 `fiims-risk` 日志指向风控结果查询，`RiskResultServiceImpl.java:81–89` 从结果记录的 `tradePart` 构造 BIS 查询。 | 用调用方出站记录确认这次请求的发起点和对应结果记录，再核对原始 `tradePart`、序列化结果和部署版本。 |
| 单条查询返回七条 | BIS 样本第 4084–4100 行记录两个参数为空、`selectOne()` 返回 7 条和失败方法。同链路的 `bond` 样本第 3636–3638 行及 `BondSDKUtil.java:380–391` 记录调用上下文。`CfetsTraderRelationFacadeImpl.java:266–277` 只在参数非空时添加 `OPERATOR_ID` 或 `CFETS_TRADER` 条件。 | 核对当时执行的 SQL 及数据快照。读取 BIS `T_CFETS_TRADER_RELATION` 的 `ID`、`OPERATOR_ID`、`CFETS_TRADER` 和 `STATUS`，核对有效查询条件、行数及业务键是否重复。当前查询结果只能说明当前数据。 |
| RDI 导入缺 ZIP | BIS 样本第 1503–1515、1530、1535 行可作为一组粘贴。工作线程查询的步骤记录 ID 与协调线程推送的失败步骤一致，对应业务日期 `20261202`、类别 `11`、任务 `20`、步骤 `1`。该步骤日志为 `执行失败`，任务日志请求写入 `taskStatus=-1`。源码 `InitTaskFacedeImpl.java:270–276` 在执行更新前打印该行。 | 缺少同日文件投递凭证和 BIS 只读查询结果。从 `T_INIT_TASK` 按 `OP_DATE=20261202`、`CATEGORY_CODE=11`、`TASK_ID=20` 查询 `STEP_ID` 为 `0` 和 `1` 的记录，核对 `TASK_STATUS`、`STEP_STATUS`、`ERROR_MSG` 与 `LAST_UPDATED_TIME`。`GET /v1/base_init/list` 按调用时的初始化日期取数，适合核对当前业务日。 |

以上行号对应 `10.242.184.51_bis_0.log` 和 `10.242.184.51_bond_0.log`。源码快照用于解释代码行为，现场制品版本仍待核对。BIS 业务库的登录和目标表读取权限，以及任务列表接口的调用授权，均待确认。

## 七、常见技术报错覆盖与结果展示

按独立 ERROR 首行及其后堆栈回放 34 份现场样本，共识别 8,456 条 ERROR，覆盖样本中出现的 21 种规则类型。重复日志也计入条数，分类只确认日志中可观察到的现象。新增现场规则覆盖用户上下文缺失、角色缓存未命中、心跳及重连、数据库 I/O、FTP 登录和下载、消息消费失败和接入线程错误等。Java 空引用、预期查询结果为空和数据库非空约束另有合成回归样本。

工作台在结论后展示「具体定位」「待查证」「恢复验证」。可抽取角色 ID、远端文件、实际返回行数、数据库非空列和 JVM 明确指出的空引用表达式。附上同一线程的 INFO 时，曲线错误可关联到计算日期和债券代码，TCP 重连错误可关联到目标地址。JVM 未说明空引用对象时，保留异常类型和应用栈位置。

两个 BIS 场景可通过独立的 [BIS 只读配置说明](../项目配置/README.md#readonly) 开启数据库取证。交易员关系查询需要同链路的原查询参数，RDI 任务查询需要同一工作线程提取的业务日期、类别、任务及步骤。页面会展示当前匹配结果，单次最多展示 20 条，历史事件仍需核对对应快照或审计。当前默认关闭，现场 BIS 只读账号、账户的默认 schema 和对应表权限仍待联调。缺参场景可识别同链路的风控端请求，直接调用方和字段来源需出站请求或业务记录证实。

## 八、BIS 缺参的运维取证接入

工作台的「运行取证脚本」按链路关联当前日志与历史归档，优先用同一子调用的记录锁定 `resultId`，再查原字段、定位参数传递环节并核验机构码。业务源码用于解释调用和字段映射，所有业务库操作均为只读查询。

| 取证源 | 怎么接入 | 能自动产出什么 |
| --- | --- | --- |
| 网关、风控和 BIS 日志 | 在 [日志配置](../../../config/iquant_log.yaml.example) 指定获授权的归档或滚动文件。滚动文件每次查看最新 8 MiB，来源显示行号或实际字节位置。 | 关联当次请求、BIS ERROR 和风控回包。同一条调用可用一致的子调用标识定位 Feign 出站请求。 |
| 原始字段、出站和入站记录 | 从已有日志或审计导出下列 JSONL 事件，并配置 `parameter_evidence_file`。 | 对齐同一子调用、确认业务记录，比较原始 `TRADE_PART`、调用前参数和两端 URL。 |
| 当前风控库 | 配置[独立只读账号](../项目配置/README.md#readonly)。 | 按已锁定或候选 `resultId` 查询 `RISK_RESULT`。结果标为当前快照。 |
| 原订单或成交与 BIS 机构主数据 | 用同一子调用的 `order_counterparty` 导出原业务记录，配置 [BIS 只读账号](../项目配置/README.md#readonly)。 | 按明确的原交易对手机构标识查 `T_BANK_PARTY_INFO`，唯一、匹配时展示 21 位 `INST_ID`。 |

下面为合成格式示例。先根据实际日志字段对齐 `trace_id`、环境、BIS 接口、子调用标识和 ERROR 时间。事件内的业务标识与请求参数来自对应日志或审计。字段没有记录时省略，明确记录为空值时保留 JSON 的 `null`。同时出现多个候选子调用时，保留待核实状态。

```jsonl
{"trace_id":"demo-trace","env":"DEV","path":"/v1/inst/bank_party_info/query","call_id":"demo-call","stage":"bis_error","service":"bis","time":"2026-12-02T16:51:56.148+08:00"}
{"trace_id":"demo-trace","env":"DEV","path":"/v1/inst/bank_party_info/query","call_id":"demo-call","stage":"risk_before_call","service":"fiims-risk","result_id":"R-2","order_id":"O-2","trade_part":"990000000000000000001","inst_id":"990000000000000000001"}
{"trace_id":"demo-trace","env":"DEV","path":"/v1/inst/bank_party_info/query","call_id":"demo-call","stage":"risk_outbound","service":"fiims-risk","request_url":"/v1/inst/bank_party_info/query"}
{"trace_id":"demo-trace","env":"DEV","path":"/v1/inst/bank_party_info/query","call_id":"demo-call","stage":"bis_inbound","service":"bis","request_url":"/v1/inst/bank_party_info/query"}
{"trace_id":"demo-trace","env":"DEV","path":"/v1/inst/bank_party_info/query","call_id":"demo-call","stage":"order_counterparty","result_id":"R-2","order_id":"O-2","id_kind":"party_id","institution_id":"991001"}
```

`id_kind` 可填 `party_id` 或 `inst_id`。已有业务记录明确允许无交易对手且当前单据无机构标识时，可导出 `counterparty_required:false`。流程会建议保留该业务空值并交接调用链证据。已核验机构码时，运维可按授权流程验证 BIS 查询，最终从原业务入口复测。本轮现场归档有 20 条候选结果，仍缺逐阶段出站证据及数据库授权。

工作台同时统计报错前 15 分钟内同环境、同接口、同字段的缺参日志，按链路汇总并列出来源和可见时间。重复归档记录只计一次，未记录链路标识的报错单独列出，统计范围以可读日志为限。原风控请求可唯一关联时，面板会展示原分页和已记录的筛选条件，供值班人员在原页面复测。

取证结果顶部显示当前定位、建议联系方和下一步检查。「复制取证单」包含环境、时间、链路及子调用标识、可复核的日志位置、触发记录或候选主键。取得同次参数证据后，可根据记录的值定位到原始取值、参数映射、请求构造或转发环节。当前库查询会单列未查到的主键，历史值与当前值各有标识。有唯一的原单据对手方和主数据映射时，展示核验后的机构码。

若 BIS 日志首行已有子调用标识，取证可以用该标识关联对应的已授权 JSONL 事件。存在明确的 `bis_error` 对齐记录时优先使用该事件。同一阶段存在冲突时，保留待核实状态。
