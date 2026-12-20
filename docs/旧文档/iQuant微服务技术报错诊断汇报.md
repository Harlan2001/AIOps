# iQuant 微服务技术报错诊断汇报

**截至 2026 年 12 月 3 日**

工作台已支持跨服务的 iQuant 技术日志诊断。本轮回放 **34 份历史日志**，其中 **15 个服务或实例**出现了 ERROR。**8,456 条 ERROR** 均匹配到规则，共命中 **21 种类型**。同一故障可以产生多条日志，例如心跳失败、准备重连和重连失败可属于同一轮重连。

目前内置 **28 条具体规则、4 条通用异常指引、1 条缺参待查证规则和 1 条未识别兜底**。工作台能提取日志中的字段、失败步骤或连接对象，按场景给出处置建议和恢复验证办法。BIS 的交易员映射和 RDI 任务已经接入独立的可选只读查询，现场登录、库表权限和实际查询结果待联调。[技术规则清单](../../backend/src/ai_ops/assets/rules/iquant_log_errors.yaml) · [现场证据与联调状态](../后续开发/iquant/iQuant技术日志后续开发方案.md#七常见技术报错覆盖与结果展示)

## 一、覆盖范围框架图

```mermaid
flowchart TB
    Root["iQuant 技术报错诊断<br/>15 个服务或实例 · 21 种现场命中类型"]
    Biz["交易基础与计算<br/>bis · fiims-clear · pricinganalysis/PA"]
    Channel["应用连接与行情<br/>fiims-front 常规及仿真 · fiims-trade · front_cmdm"]
    Platform["平台与接入<br/>api · ksauth · ficc-websocket · config-center"]
    Task["文件与调度<br/>rdi · swap · front_repo · front_credit_lending"]
    BizCases["接口缺参、单条查询多行<br/>导入失败、曲线或资料缺失、用户上下文缺失"]
    ChannelCases["心跳失效、TCP 重连拒绝<br/>行情汇总多行、消息处理失败、接入异常"]
    PlatformCases["令牌请求拒绝、角色缓存未命中<br/>身份信息解析失败、数据库响应读取失败"]
    TaskCases["远端文件不存在、FTP 登录失败<br/>下载批次失败、调度注册超时"]
    Root --> Biz --> BizCases
    Root --> Channel --> ChannelCases
    Root --> Platform --> PlatformCases
    Root --> Task --> TaskCases
    classDef root fill:#183858,color:#ffffff,stroke:#183858
    classDef group fill:#dcecf6,color:#183858,stroke:#789ab5
    classDef example fill:#f4f7fa,color:#25374a,stroke:#b6c7d6
    class Root root
    class Biz,Channel,Platform,Task group
    class BizCases,ChannelCases,PlatformCases,TaskCases example
```

## 二、各微服务的错误类型和处理方式

以下是本轮历史样本中实际命中的类型。每行第一列按部署服务或日志文件区分实例。部分日志的服务标识与部署名不同，例如 `clear` 对应 `fiims-clear`，两个 `fiims-front` 实例均记录为 `front`。

### 交易基础与计算

| 服务与错误 | 程序查证和输出 | 处置与恢复验证 | 样本入口 |
| --- | --- | --- | --- |
| **bis** 请求缺少必填参数 | 从 Spring 异常提取缺失参数，显示接口、链路和参数解析失败位置。可附同链路请求日志。 | 核对源字段、出站请求和转发记录，根据缺值发生的环节修复。用原入口重发带有效参数的请求，核对业务响应。 | [BIS 第 4926 行](../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L4926) |
| **bis** 交易员关系单查多行 | 提取实际返回行数和失败方法。附同链路 INFO 可识别 `operatorId`、`traderId`。具备授权及查询键后可查当前映射记录。 | 核对当时生效的查询条件和业务键，判断是查询范围过宽还是映射重复。复测原业务入口及空参场景。 | [BIS 第 4085 行](../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L4085) |
| **bis** 导入时本地 ZIP 缺失 | 提取 ZIP 路径和打开文件失败位置。附任务日志可关联业务日期、任务、步骤和状态更新请求。具备授权后可查询当前任务和步骤记录。 | 核对同日文件投递和任务落库。确认影响范围后依既有流程补齐文件及失败步骤，验收父任务、步骤和目标数据。 | [BIS 第 1504 行](../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L1504) |
| **bis** RDI 目标表导入失败 | 从导入结果日志提取失败目标表。结合同线程前序日志核对失败步骤。 | 根据前序异常排查打开文件、解析或写入，确认是否已有部分数据。恢复后核对任务和目标表。 | [BIS 第 1528 行](../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L1528) |
| **fiims-clear** 到期持仓查询债券资料失败 | 识别查询债券资料的失败位置。按源码，该次循环跳过受影响持仓，调用详情需对照下游响应。 | 核对债券代码、下游响应码和批次影响。恢复资料查询后，验证被跳过的持仓已按预期处理。 | [清算服务第 619 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-clear_0.log#L619) |
| **fiims-clear** 日度指标计算缺少曲线 | 识别 kslib 返回的曲线不存在。附同线程 INFO 时，提取债券代码、计算日期。 | 根据债券计算配置核对实际曲线与构建结果。补齐后先验单券指标，再检查同日已有指标的覆盖。 | [清算服务第 28 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-clear_0.log#L28) |
| **fiims-clear** 下游请求缺少用户上下文 | 定位到 RestTemplate 拦截器未取得当前用户。 | 核对调用是在用户请求、异步线程还是定时任务里运行，确认应使用的身份和下游实际响应。复测原业务入口。 | [清算服务第 166 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-clear_0.log#L166) |
| **pricinganalysis/PA** 下游请求缺少用户上下文 | 用同一规则定位 PA 调用的用户上下文缺失。 | 沿报错链路区分用户请求和后台任务，检查身份传播。复测计算或查询，核对下游和最终业务响应。 | [定价分析第 2 行](../../var/local-run/iquant-log-review/10.242.184.51_pricinganalysis_PA_0.log#L2) |

### 应用连接与行情

| 服务与错误 | 程序查证和输出 | 处置与恢复验证 | 样本入口 |
| --- | --- | --- | --- |
| **fiims-front** TCP 心跳会话失效 | 识别会话失效或准备重连，显示客户端日志位置和报错时间。 | 查同线程前一次断链及之后的重连，验证心跳和消息消费进度恢复。 | [管理端第 2 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-front_0.log#L2) |
| **fiims-front** TCP 重连被拒绝 | 识别 `Connection refused`。附同线程连接初始化 INFO 时显示客户端、目标地址和端口。 | 核对对端监听、部署及连接记录。恢复后验证重连、心跳和消息收发。 | [管理端第 6 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-front_0.log#L6) |
| **fiims-front-simu** 行情汇总查询返回多行 | 专项规则用行情监听和汇总调用栈定位失败步骤。源码显示该次累加尚未执行，行情明细保存此前已被调用。 | 按债券和处理日期核对实际汇总记录、上游投递与并发处理。核准补算范围后验证汇总行与明细相符。 | [仿真实例第 84 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-front-simu_0.log#L84) |
| **fiims-front-simu** MyBatis 单查返回多行 | 通用规则提取实际返回行数和应用栈位置，供定位查询入口。 | 核对 Mapper、SQL、入参、命中记录和业务键，复测查询唯一性。 | [仿真实例第 293 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-front-simu_0.log#L293) |
| **fiims-front-simu** 消息消费处理失败 | 识别消费失败和异常链，显示应用调用位置。 | 以消息标识核对队列、重试、消费或死信结果。补做前确认幂等状态，恢复后核对业务结果与消费进度。 | [仿真实例第 5599 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-front-simu_0.log#L5599) |
| **fiims-trade** Tomcat 接受连接失败 | 定位到接入线程和底层异常。 | 核对监听端口和同期请求是否受影响，恢复后用原业务入口验证连接和响应。 | [交易服务第 608 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-trade_0.log#L608) |
| **front_cmdm** TCP 心跳会话失效 | 识别该实例的心跳失效和重连准备日志。 | 查同线程的前序断链与后续重连，验证心跳及消息消费进度。 | [front_cmdm 第 13 行](../../var/local-run/iquant-log-review/10.242.184.54_front_cmdm_0.log#L13) |
| **front_cmdm** TCP 重连被拒绝 | 定位拒绝连接的异常。附对应 INFO 可解析 TCP 目标。 | 核对目标服务监听和连接记录，验证重连、心跳和消息收发。 | [front_cmdm 第 17 行](../../var/local-run/iquant-log-review/10.242.184.54_front_cmdm_0.log#L17) |

### 平台与接入

| 服务与错误 | 程序查证和输出 | 处置与恢复验证 | 样本入口 |
| --- | --- | --- | --- |
| **api** 登录令牌接口返回 HTTP 400 | 识别 gRPC 登录流程中调用 OAuth 令牌接口时被拒绝。 | 沿链路查网关或认证服务的脱敏错误码，核对表单字段和认证配置。用获准测试账号验证正常登录响应。 | [API 服务第 4416 行](../../var/local-run/iquant-log-review/10.242.184.51_api_1.log#L4416) |
| **ksauth** 角色缓存未命中 | 提取具体角色 ID。日志头的环境字段为空时仍可识别服务及事件。 | 核对角色主数据、用户绑定和缓存加载。用相同角色复测权限请求及缓存命中。 | [权限服务第 5 行](../../var/local-run/iquant-log-review/10.242.184.52_ksauth_0.log#L5) |
| **ficc-websocket** Header 用户信息解析失败 | 定位到 WebSocket 接入拦截器的身份解析失败。 | 核对客户端握手请求、网关转发规则及身份字段。验证握手、订阅和接收消息。 | [WebSocket 服务第 18 行](../../var/local-run/iquant-log-review/10.242.184.53_ficc-websocket_0.log#L18) |
| **config-center** 数据库连接读取响应失败 | 识别驱动的 I/O 异常，提取客户端与数据库连接地址。 | 对照连接池、数据库会话和网络日志。先确认事务结果再决定是否补做，最后从原业务入口复测。 | [配置中心第 25 行](../../var/local-run/iquant-log-review/10.242.184.52_config-center_0.log#L25) |

### 文件与调度

| 服务与错误 | 程序查证和输出 | 处置与恢复验证 | 样本入口 |
| --- | --- | --- | --- |
| **rdi** 远端 FTP 文件不存在 | 提取 FTP 返回的远端 ZIP 路径，定位到下载环节。 | 核对同业务日的文件生成、投递和远端目录，验证 ZIP 下载及其对应 BIS 导入结果。 | [RDI 第 9 行](../../var/local-run/iquant-log-review/10.242.184.51_rdi_0.log#L9) |
| **rdi** 下载批次记录包含失败项 | 识别汇总失败。单文件失败行可提取文件名。 | 关联当批单文件错误，区分登录、路径及传输问题。确认所需文件全部下载成功，再验对应导入步骤。 | [RDI 第 27 行](../../var/local-run/iquant-log-review/10.242.184.51_rdi_0.log#L27) |
| **swap** XXL-JOB 注册连接超时 | 区分执行器注册阶段的连接超时与业务任务本身失败。 | 核对生效的 `xxl.job.admin.addresses`、调度中心监听和网络。验证执行器重新上线，并检查故障窗口内的任务执行记录。 | [互换服务第 21 行](../../var/local-run/iquant-log-review/10.242.184.51_swap_0.log#L21) |
| **front_repo** FTP 登录失败 | 定位到回购前置的 FTP 客户端登录失败。 | 核对目标和返回码、账号状态及同轮重试。用获准账号验证登录及目标目录访问。 | [回购前置第 201 行](../../var/local-run/iquant-log-review/10.242.184.54_front_repo_0.log#L201) |
| **front_credit_lending** FTP 登录失败 | 定位到信用拆借前置的 FTP 客户端登录失败。 | 核对该实例的 FTP 目标、返回码和重试结果，验证重新登录及文件下载。 | [信用拆借前置第 102 行](../../var/local-run/iquant-log-review/10.242.184.54_front_credit_lending_0.log#L102) |

### 已配置但本轮现场样本未命中的规则

| 服务或范围 | 错误类型 | 查证、处置与验证 |
| --- | --- | --- |
| **bis** | 结转实体字段不一致 | 从日志定位源实体与历史实体的映射不一致。核对字段清单、顺序和真实表结构，按批准范围补处理后核对结转及归档结果。 |
| **mds** | 指标消息最终发送失败 | 识别发送终止日志，用消息键、队列及异常查创建、发送或 ACK 阶段。对齐消费状态后按幂等要求处置，验证下游数据。 |
| **跨服务** | SM4 配置解密失败 | 识别解密路径，沿底层异常定位密文转换、密钥初始化或解密。核对配置来源和版本，验证配置加载与对应依赖调用。 |
| **跨服务** | Feign 负载均衡初始化失败 | 识别构造阶段失败，核对客户端接口、注解和已生效的下游配置。修正后以既有只读调用或联调任务验证。 |
| **跨服务** | Java 空引用 | JVM 消息明确指出空引用表达式时直接展示。其余场景展示异常类型和应用栈位置，按部署源码和原始入参核对。用有效及缺值两种输入复测。 |
| **跨服务** | 查询未返回预期记录 | 识别实际返回 0 条，按业务键、日期、状态核对查询条件与记录。复测正常返回，并检查无记录时的业务分支。 |
| **跨服务** | 数据库非空约束拒绝写入 | 提取列名及消息中可用的表名，沿链路核对数据库映射、写入入参和数据源。修复后验证原操作和写入结果。 |

另有 `KException/KRuntimeException`、`ServiceException`、`BusinessException`、`AppException` 四类通用指引，分别面向工作流、量化平台服务、业务操作和应用异常。工作台保留日志位置和可用异常链，提示按流程实例、请求或业务单号核对真实状态。没有命中精确规则的报错会进入未识别兜底，展示已解析的信息和待查证项。Java 空引用、预期查询结果为空、数据库非空约束已通过合成样本验证。[规则注册表](../../backend/src/ai_ops/assets/rules/iquant_log_errors.yaml) · [专项回归测试](../../backend/tests/unit/test_iquant_log_rules.py)

## 三、一条报错的完整处理链路

```mermaid
flowchart TD
    Input["单条诊断<br/>选择 iQuant 技术日志，粘贴 ERROR、堆栈和相关 INFO"]
    Parse["切分本条事件<br/>解析服务、时间、请求路径、链路标识和异常栈"]
    Match{"技术规则匹配"}
    Run["执行对应 Runbook<br/>提取字段、记录数、文件路径或失败步骤"]
    Relate["关联同请求、线程或任务的日志<br/>对两个 BIS 场景按授权和查询键读取当前库结果"]
    Partial["保留可观察信息<br/>标出缺少的上下文和待查证项"]
    AI["用户显式触发且部署允许时<br/>可由大模型辅助排查"]
    Result["工作台展示<br/>问题判断 · 具体定位 · 证据 · 建议 · 恢复验证"]
    Confirm["运维按业务流程处置<br/>用原请求、任务或业务数据复核恢复"]
    Input --> Parse --> Match
    Match -->|匹配具体场景| Run --> Relate --> Result
    Match -->|通用异常或未匹配| Partial --> Result
    Partial -.-> AI -.-> Result
    Result --> Confirm
    classDef primary fill:#183858,color:#ffffff,stroke:#183858
    classDef step fill:#e4f0f7,color:#183858,stroke:#789ab5
    classDef optional fill:#f8efd9,color:#4d3b16,stroke:#bb965b
    class Input,Result primary
    class Parse,Match,Run,Relate,Confirm step
    class Partial,AI optional
```

以 **BIS 交易员关系多行**为例，程序从 `TooManyResultsException` 提取 **7 条**，根据应用栈定位到 `CfetsTraderRelationFacadeImpl.queryTradeAndCfetsRelation`。附上同链路 INFO 时，程序还能核对 `operatorId` 与 `traderId` 都为空。源码中两个参数同时为空会跳过相应筛选条件。页面给出这个排查方向，并列出历史 SQL 与命中记录待查证。授权启用后的查询展示**当前库结果**，要确认事故发生时的记录仍需历史快照或审计。处理后经原入口验证返回正确映射。[匹配与结果构造](../../backend/src/ai_ops/engine/rule_engine.py#L176) · [关联取证](../../backend/src/ai_ops/iquant/iquant_log.py#L118) · [BIS 只读查询](../../backend/src/ai_ops/iquant/bis_evidence.py#L28)

## 四、现场演示样本

打开 [单条诊断](http://127.0.0.1:5173/diagnose)，选择 **粘贴报错 → iQuant 技术日志**。每次直接复制一个案例下面的整个日志块，保留其中的 INFO 行，业务日期留空，点击「开始诊断」。换样本时直接替换文本再点「重新诊断」。如果点了「清空」，重新选择 iQuant 技术日志。

汇报时可先用 **A 接口缺参、H 数据库非空字段和 G 重复 accept** 展示三个不同失败环节。B 适合补充演示跨行关联。每个案例的来源链接可在 VS Code 中核对。按 **Ctrl+Shift+V** 可预览前面的两张框架图。

### A · BIS 接口缺少必填参数

**历史来源**　[10.242.184.51_bis_0.log 第 4926 行](../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L4926)，下方摘录原文件第 4926–4928 行。

**演示重点**　在 `/v1/inst/bank_party_info/query` 的参数解析阶段定位到缺少 `instId`。建议核对源字段、调用方出站请求和转发记录，再从原入口用有效参数复测。

```text
[2026-12-02 16:51:56.148 +0800] [DEV] [bis] [1903583] [http-nio-9050-exec-8] [ZYbankQuant] [10aa233149c865fe] [] [/v1/inst/bank_party_info/query] [ERROR] com.kingstar.ceres.bis.config.GlobalExceptionHandler 19 :
org.springframework.web.bind.MissingServletRequestParameterException: Required request parameter 'instId' for method parameter type String is not present
	at org.springframework.web.method.annotation.RequestParamMethodArgumentResolver.handleMissingValueInternal(RequestParamMethodArgumentResolver.java:218)
```

**截断日志的补证演示**　也可以只粘贴下面两行。本地已配置 [BIS 日志归档](../../config/iquant_log.yaml.example)。程序按服务、请求路径、时间和链路信息查询同一条 ERROR，从[归档第 4927 行](../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L4927)确认缺少 `instId`，页面会同时显示归档来源。归档未找到唯一匹配，或匹配的异常正文同样被截断时，页面保留「字段名待核实」。

```text
[2026-12-02 16:51:56.148 +0800] [DEV] [bis] [1903583] [http-nio-9050-exec-8] [ZYbankQuant] [10aa233149c865fe] [] [/v1/inst/bank_party_info/query] [ERROR] com.kingstar.ceres.bis.config.GlobalExceptionHandler 19 :
org.springframework.web.bind.MissingServletRequestParameterException
```

**调用链与运维取证演示**　带 BIS 日志首行和缺参异常的片段也可由默认入口识别。诊断后，右侧显示网关入口、风控列表查询和 BIS 缺参位置。源码显示风控结果的 `TRADE_PART` 被传给 BIS 作为 `instId`。同链路的历史回包有 20 条，其中都没有输出 `tradePart`。这是候选范围，原始字段值和直接出站参数仍待核对。[网关日志](../../var/local-run/iquant-log-review/10.242.184.52_ks-gateway_0.log#L2867) · [风控回包](../../var/local-run/iquant-log-review/10.242.184.49_fiims-risk_0.log#L56)

点击 **运行取证脚本**，展开「历史回包候选记录」可见 20 个 `resultId` 和各自的订单号。接入出站、入站及订单证据后，脚本可锁定触发记录，比较原始 `TRADE_PART`、调用前参数和请求两端的值，再按授权从 BIS 主数据核验机构码。风控库结果标为当前快照。本次历史样本会在缺少证据的步骤显示待核实。[取证数据源与格式](../后续开发/iquant/iQuant技术日志后续开发方案.md#八bis-缺参的运维取证接入)

### B · 债券指标计算缺少曲线

**历史来源**　[10.242.184.49_fiims-clear_0.log 第 28 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-clear_0.log#L28)，下方摘录原文件第 24、25、28、29 行。

**演示重点**　显示计算日期 `20261202` 和债券代码 `111905159`。用这两个值核对实际选择的曲线和构建状态，补齐后复测单券指标。

```text
[2026-12-02 00:30:00.333 +0800] [DEV] [clear] [49520] [Thread-56] [] [] [] [] [ INFO] com.kingstar.ceres.clear.service.impl.DailyDVServiceImpl 104 :开始生成日期=20261202的dailyDv01数据
[2026-12-02 00:30:00.947 +0800] [DEV] [clear] [49520] [Thread-56] [] [] [] [] [ INFO] com.kingstar.ceres.clear.service.impl.DailyDVServiceImpl 150 :开始计算bondCode=111905159的债券每日指标
[2026-12-02 00:30:00.961 +0800] [DEV] [clear] [49520] [Thread-56] [] [] [] [] [ERROR] com.kingstar.ceres.clear.service.impl.DailyDVServiceImpl 178 :债券指标计算调用kslib出错-e
com.kingstar.ceres.exception.AppException: 曲线不存在，请先构建曲线
```

### C · TCP 客户端重连被拒绝

**历史来源**　[10.242.184.49_fiims-front_0.log 第 6 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-front_0.log#L6)，下方摘录原文件第 5–10 行。

**演示重点**　识别 `Connection refused`，并从 INFO 行提取客户端 `fiims_front` 和目标 `10.242.184.54:8050`。检查目标监听，验证重连、心跳及消息收发。

```text
[2026-12-02 13:47:27.646 +0800] [DEV] [front] [72003] [Thread-61] [] [] [] [] [ INFO] com.kingstar.front.client.KsSocketClient 36 :begin connect tcp server,config:KsSocketClientConfig{name='fiims_front', host='10.242.184.54', port=8050, clientType='consumer', localIp='127.0.0.1', charset=UTF-8, heartRate=30}
[2026-12-02 13:47:27.674 +0800] [DEV] [front] [72003] [Thread-61] [] [] [] [] [ERROR] com.kingstar.front.client.KsSocketClient 42 :start tcp error:
java.io.IOException: java.util.concurrent.ExecutionException: java.net.ConnectException: Connection refused
	at org.smartboot.socket.transport.AioQuickClient.start(AioQuickClient.java:160)
	at org.smartboot.socket.transport.AioQuickClient.start(AioQuickClient.java:181)
	at com.kingstar.front.client.KsSocketClient.connect(KsSocketClient.java:39)
```

### D · BIS 单条查询返回 7 条

**历史来源**　[10.242.184.51_bis_0.log 第 4085 行](../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L4085)，下方摘录原文件第 4084–4100 行。

**演示重点**　显示实际返回 7 条、失败方法和两个空入参。根据实际查询条件核对命中记录，区分范围过宽和映射重复，再经原入口复测。

```text
[2026-12-02 14:12:38.269 +0800] [DEV] [bis] [1903583] [http-nio-9050-exec-8] [admin] [2e2cfccaf5e68809] [] [/v1/inst/info/get] [ INFO] com.kingstar.ceres.bis.facade.impl.CfetsTraderRelationFacadeImpl 267 :enter queryTraderAndOperator:查询operatorId=,traderId=映射的本方交易员机构信息
[2026-12-02 14:12:38.408 +0800] [DEV] [bis] [1903583] [http-nio-9050-exec-8] [admin] [2e2cfccaf5e68809] [] [/v1/inst/info/get] [ERROR] com.kingstar.ceres.bis.config.GlobalExceptionHandler 19 :
org.apache.ibatis.exceptions.TooManyResultsException: Expected one result (or null) to be returned by selectOne(), but found: 7
	at com.baomidou.mybatisplus.core.mapper.BaseMapper.selectOne(BaseMapper.java:177)
	at java.lang.invoke.MethodHandle.invokeWithArguments(MethodHandle.java:627)
	at com.baomidou.mybatisplus.core.override.MybatisMapperProxy$DefaultMethodInvoker.invoke(MybatisMapperProxy.java:162)
	at com.baomidou.mybatisplus.core.override.MybatisMapperProxy.invoke(MybatisMapperProxy.java:89)
	at com.sun.proxy.$Proxy359.selectOne(Unknown Source)
	at com.baomidou.mybatisplus.extension.service.impl.ServiceImpl.getOne(ServiceImpl.java:202)
	at com.baomidou.mybatisplus.extension.service.IService.getOne(IService.java:320)
	at com.baomidou.mybatisplus.extension.service.IService$$FastClassBySpringCGLIB$$f8525d18.invoke(<generated>)
	at org.springframework.cglib.proxy.MethodProxy.invoke(MethodProxy.java:218)
	at org.springframework.aop.framework.CglibAopProxy.invokeMethod(CglibAopProxy.java:386)
	at org.springframework.aop.framework.CglibAopProxy.access$000(CglibAopProxy.java:85)
	at org.springframework.aop.framework.CglibAopProxy$DynamicAdvisedInterceptor.intercept(CglibAopProxy.java:703)
	at com.kingstar.ceres.bis.service.impl.CfetsTraderRelationServiceImpl$$EnhancerBySpringCGLIB$$bcd51532.getOne(<generated>)
	at com.kingstar.ceres.bis.facade.impl.CfetsTraderRelationFacadeImpl.queryTradeAndCfetsRelation(CfetsTraderRelationFacadeImpl.java:277)
```

### E · 角色缓存未命中

**历史来源**　[10.242.184.52_ksauth_0.log 第 5 行](../../var/local-run/iquant-log-review/10.242.184.52_ksauth_0.log#L5)，下方摘录原文件第 5 行。

**演示重点**　只有一条报错也能识别 `ksauth` 并提取角色 ID `20210913000000`，再核对角色主数据、用户绑定和缓存加载情况。

```text
[2026-12-02 14:44:04.843 +0800] [] [ksauth] [2906] [http-nio-8210-exec-3] [] [] [] [] [ERROR] ks.fintech.auth2.domain.model.access.DataPermissionAccessService 108 :cannot find role in cache 20210913000000
```

### F · WebSocket 握手 Header 解析不到用户信息

**历史来源**　[10.242.184.53_ficc-websocket_0.log 第 18 行](../../var/local-run/iquant-log-review/10.242.184.53_ficc-websocket_0.log#L18)，下方摘录原文件第 18 行。

**演示重点**　定位到 `ClientChannelInterceptor` 的 Header 身份解析失败。日志没有给出具体 Header 名，建议对照原始握手请求与网关转发记录，复测握手、订阅和消息接收。

```text
[2026-12-02 08:45:04.225 +0800] [DEV] [ficc-websocket] [613229] [http-nio-8230-exec-4] [] [] [] [] [ERROR] com.kingstar.ficc.websocket.security.ClientChannelInterceptor 29 :未从header中解析到用户信息.
```

### G · Tomcat 接受连接时检测到重复 accept

**历史来源**　[10.242.184.49_fiims-trade_0.log 第 608 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-trade_0.log#L608)，下方摘录原文件第 608–613 行。

**演示重点**　页面显示 Tomcat 接受连接失败、`Acceptor:175` 和 `java.io.IOException`。原始日志进一步指出 `http-nio-9630-Acceptor` 检测到重复 accept。结合监听端口与同期请求判断影响，恢复时从原业务入口复测连接和响应。

```text
[2026-12-02 15:04:26.421 +0800] [DEV] [trade] [76377] [http-nio-9630-Acceptor] [] [] [] [] [ERROR] org.apache.tomcat.util.net.Acceptor 175 :Socket accept failed
java.io.IOException: Duplicate accept detected. This is a known OS bug. Please consider reporting that you are affected: https://bugs.launchpad.net/ubuntu/+source/linux/+bug/1924298
	at org.apache.tomcat.util.net.NioEndpoint.serverSocketAccept(NioEndpoint.java:548)
	at org.apache.tomcat.util.net.NioEndpoint.serverSocketAccept(NioEndpoint.java:78)
	at org.apache.tomcat.util.net.Acceptor.run(Acceptor.java:129)
	at java.lang.Thread.run(Thread.java:748)
```

### H · 数据库拒绝写入空的非空字段

**合成回归样本**　异常正文来自[单元测试第 143–146 行](../../backend/tests/unit/test_iquant_log_rules.py#L143)，首行使用演示服务名。本轮 iQuant 历史日志未发现同类现场记录。

**演示重点**　页面定位到 `orders.trade_date` 的值为空，写入触发数据库非空约束。按调用链核对字段映射、写入参数和原始记录。修复后用有效值复测并核对目标记录。这个案例验证的是字段值为空。数据库列不存在属于另一类异常。

```text
[2026-12-03 10:00:00.000 +0800] [DEV] [demo-db] [1] [worker] [] [] [] [] [ERROR] demo.OrderWriteService 37 :insert failed
org.postgresql.util.PSQLException: ERROR: null value in column "trade_date" of relation "orders" violates not-null constraint
```

### I · 消费报错只显示 message:null

**历史来源**　[10.242.184.49_fiims-front-simu_0.log 第 5599 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-front-simu_0.log#L5599)。先粘贴原事件的 **5599–5606 行**，模拟只收到上层告警和外层堆栈的情况。

**演示重点**　页面能定位到 **消息消费者处理失败**、异常 `KspMQException` 和消费处理栈，并提示按队列、时间、消息标识查内层异常及重试结果。`message:null` 和 `inner error:null` 是外层异常记录里的值，单凭这段看不出具体业务字段为空。

```text
[2026-11-11 04:34:51.036 +0800] [DEV] [front] [4237] [cashbondSimu::XBOND_QUOTATION_QUEUE_8] [] [] [] [] [ERROR] com.kingstar.ceres.mq.component.ConsumerThreads 117 :code:MSG_HANDLE_ERROR
message:null
inner error:null
com.kingstar.ceres.mq.KspMQException: code:MSG_HANDLE_ERROR
message:null
inner error:null
	at com.kingstar.ceres.mq.anno.KspListenerAnnotationBeanPostProcessor$2.messageHandle(KspListenerAnnotationBeanPostProcessor.java:177)
	at com.kingstar.ceres.mq.component.ConsumerThreads$ConsumeThread.run(ConsumerThreads.java:115)
```

**可选对比**　把同一事件的[第 5627 行](../../var/local-run/iquant-log-review/10.242.184.49_fiims-front-simu_0.log#L5627)追加到上面，点击「重新诊断」。页面会新增「最内层异常」`java.lang.IllegalStateException`。异常原文指向 JPA 的 `EntityManagerFactory` 已关闭，排查可转向事务和应用生命周期。关闭的具体原因仍需核对同期日志。

```text
Caused by: java.lang.IllegalStateException: EntityManagerFactory is closed
```

#### 在 VS Code 中直接跳到原始日志

```powershell
code -g 'C:\project\AIYUN\AIOps\var\local-run\iquant-log-review\10.242.184.51_bis_0.log:4926'
code -g 'C:\project\AIYUN\AIOps\var\local-run\iquant-log-review\10.242.184.49_fiims-clear_0.log:28'
code -g 'C:\project\AIYUN\AIOps\var\local-run\iquant-log-review\10.242.184.49_fiims-front_0.log:6'
code -g 'C:\project\AIYUN\AIOps\var\local-run\iquant-log-review\10.242.184.51_bis_0.log:4085'
code -g 'C:\project\AIYUN\AIOps\var\local-run\iquant-log-review\10.242.184.52_ksauth_0.log:5'
code -g 'C:\project\AIYUN\AIOps\var\local-run\iquant-log-review\10.242.184.53_ficc-websocket_0.log:18'
code -g 'C:\project\AIYUN\AIOps\var\local-run\iquant-log-review\10.242.184.49_fiims-trade_0.log:608'
code -g 'C:\project\AIYUN\AIOps\var\local-run\iquant-log-review\10.242.184.49_fiims-front-simu_0.log:5599'
```

## 五、现场联调边界

- **请求链路**　BIS 缺参已能定位缺失字段和失败阶段。要确认字段在源记录、出站请求还是转发过程中丢失，需要对应的调用方出站记录及相关业务记录。
- **业务库**　BIS 已配置固定的参数化只读查询逻辑，默认关闭。获准开启后可验证 `T_CFETS_TRADER_RELATION` 和 `T_INIT_TASK`，数据库结果按查询时状态展示，待完成现场登录和表权限联调。
- **采集范围**　当前现场演示入口为手工粘贴。覆盖数字来自这一批历史日志，其他服务的自动增量采集、未见故障的规则补充和现场恢复验证按业务流程推进。
