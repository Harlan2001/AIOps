# IQUANT A 类技术异常诊断报告

2026-12-16 · 55 环境历史样本 · 只读取证

34 份文件共 8,456 条 ERROR。排除 75 条曲线不存在、118 条仅有非成功业务返回且未见技术异常的日志，保留 **8,263 条**。共 15 个出现技术异常的服务或实例、26 个场景、18 份规则手册。场景按日志发出位置、服务及异常机制拆分，编号不表示严重程度。未将 WARN 或其他日志形态纳入计数。

[可检索的逐条原始位置和诊断依据](../../../reports/IQUANT-A-diagnosis.html) · [原始服务分类](../../../var/reference/iquant/2026-11-24/classify_microsvc_logs_result.txt)

## 值班首查顺序

1. **优先区分真实阻断和重复告警。** A03、A04、A12 合计 5,620 行。查任务结果或鉴权结果后再决定是否降噪。不要把缺上下文或缓存未命中等同业务失败。
2. **按同轮聚合。** 普通前台和 CMDM 共 1,215 条 TCP ERROR，文件内能排出 405 组三段序列。连接 ID、重启与恢复时间仍需独立验证。A07、A13、A20 可能是同轮导入故障的多层记录。RDI 10 月下载样本不能解释 12 月的 BIS 文件缺失。
3. **找最内层可验证的故障。** A14 和 A22 同为消费失败，分别走查询基数和事务生命周期两条路径。A01 先核对参数，A23 先核对同子调用报文，避免先动库。

## 数据库与版本证据

本次使用 DEV 只读连接。仅用授权归档回包中 20 个不同 resultId 查询 risk.risk_result，返回 20 行、20 个不同键、20 个 NULL、0 个非 NULL 空白值。未输出标识和业务内容。以下为聚合查询结构，实际调用对每个 ID 单独绑定参数。

```sql
SELECT count(*), count(DISTINCT result_id),
       count(CASE WHEN trade_part IS NULL THEN 1 END),
       count(CASE WHEN trim(trade_part) = '' THEN 1 END)
FROM risk.risk_result
WHERE result_id IN (:id0, :id1, :id2, :id3, :id4, :id5, :id6, :id7, :id8, :id9,
                    :id10, :id11, :id12, :id13, :id14, :id15, :id16, :id17, :id18, :id19)
```

另查 pg_class、pg_namespace、pg_attribute、pg_index 和 has_table_privilege。下列三表均无 SELECT 权限，仅见目录元数据，没有业务行结果。以下索引是本次连接目标当前可见的有效索引，不能代替事发时 DDL 或确认模拟实例的连接目标。

| 表 | 当前目录证据 | 判断边界 |
|---|---|---|
| bond.t_cfets_trader_relation | id 唯一，operator_id 与 cfets_trader 联合非唯一 | 不保证单键唯一，双空时禁止扫描复现 |
| front.auto_sample_bond_summary_quotes | id 唯一，bond_code 为 varchar(32)，update_time 为 varchar(10) | 未看到双键唯一性保障，无法证明具体写入原因 |
| bond.t_init_task | id 唯一，四键 op_date、category_code、task_id、step_id 联合唯一 | 只反映当前状态，重试历史需日志或审计 |

源码取自 2026-11-24 快照。章节中列出的提交为离线源码版本，未证明等于线上构建。标注 SDK、依赖或仅日志位置的条目未取得对应实现。文中的 SQL 为供核对的固定参数模板，除已说明的聚合统计和目录核查外未执行。当前快照、日志缺失与证据不足均不能判定恢复。

## 场景索引

| 手册 | 服务实例 | 场景 | ERROR 行数 |
|---|---|---|---|
| [A01](#a01) | bis | 双空条件与七行返回 | 1 |
| [A02](#a02) | ficc-websocket | 握手身份解析 | 29 |
| [A03](#a03) | fiims-clear | 后台清算线程缺少身份 | 124 |
| [A04](#a04) | pricinganalysis_PA | 定时任务出站身份 | 4198 |
| [A05](#a05) | fiims-front | 前台 TCP 重连拒绝 | 370 |
| [A06](#a06) | front_cmdm | CMDM TCP 重连拒绝 | 35 |
| [A07](#a07) | bis | 文件异常向外传播 | 19 |
| [A08](#a08) | fiims-front | 前台心跳会话失效 | 370 |
| [A09](#a09) | front_cmdm | CMDM 心跳会话失效 | 35 |
| [A10](#a10) | fiims-front | 前台准备重连 | 370 |
| [A11](#a11) | front_cmdm | CMDM 准备重连 | 35 |
| [A12](#a12) | ksauth | 角色缓存反复未命中 | 1298 |
| [A13](#a13) | bis | ZIP 打开阶段失败 | 19 |
| [A14](#a14) | fiims-front-simu | 模拟行情两个入口查询多行 | 48 |
| [A15](#a15) | config-center | 数据库协议读取异常 | 161 |
| [A16](#a16) | swap | XXL-JOB 执行器注册超时 | 436 |
| [A17](#a17) | front_credit_lending | 信用拆借前台 FTP 认证 | 20 |
| [A18](#a18) | front_repo | 回购前台 FTP 认证 | 16 |
| [A19](#a19) | fiims-trade | Tomcat 重复接收 | 1 |
| [A20](#a20) | bis | 表级导入失败摘要 | 19 |
| [A21](#a21) | api | 令牌接口 HTTP 400 | 1 |
| [A22](#a22) | fiims-front-simu | 模拟消费者事务创建失败 | 1 |
| [A23](#a23) | bis | BIS 必填参数缺失 | 1 |
| [A24](#a24) | rdi | FTP 路径不可见 | 374 |
| [A25](#a25) | rdi | RDI 文件级失败项 | 188 |
| [A26](#a26) | rdi | RDI 下载列表不可读 | 94 |

<a id="a01"></a>

## A01 · bis · 双空条件与七行返回

1 条，2026-12-02 14:12:38.408 +0800 至 2026-12-02 14:12:38.408 +0800。样例 [10.242.184.51_bis_0.log 第 4085 行](../../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L4085) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_bis_trader_relation_multiple_rows.yaml)

**现场证据**　14:12:38.253 BondSDKUtil:382 记录 null 与空串，.269 BIS 两个空值，.408 selectOne 返回 7 行，.411 Bond 收到 521900、data=null，.412 记录失败。Bond 归档 3636–3638 行，BIS 4084–4086 行，同 Trace 跨度 159 ms。

**源码或栈位置**　ceres_bond c1c51c9d69ae · BondSDKUtil.java:382–391 仅双 null 返回；ceres_bis 2dfdafc92489 · UserInfoController.java:216–217，CfetsTraderRelationFacadeImpl.java:266–277

**技术判断与边界**　Bond 第 383 行仅在两项均为 null 时短路，不能拦截 null 加空串。BIS 两个业务筛选均未生效。未拿到最终 SQL 和运行版本，不能断言物理全表扫描。当前 DEV 仅 id 唯一，operator_id 与 cfets_trader 是非唯一组合索引。无键跳过查库，不能归因为映射重复。

**首查**　取同一 Trace、线程、接口中最近的查询参数。operatorId 非空优先，仅明确为空时才看 traderId。

**分支处置**　双空时回查上游字段生成与入口校验；有效键存在时保留全部状态比对，不凭状态字段删除记录。

**数据库取证**　无有效键不查库。按实际生效的单键查询 t_cfets_trader_relation，不能用两个字段并集扩大结果。

**恢复验证**　测试双空按契约被拦截及单键正常返回，核查同次调用方响应；避免缓存掩盖实际查询。

**参考 SQL · 按生效键核查映射 · operatorId**　operatorId 已核实非空时只使用此查询。

```sql
SELECT id, operator_id, cfets_trader, status, trader_org
FROM bond.t_cfets_trader_relation
WHERE operator_id = :operatorId AND :operatorId <> ''
ORDER BY id LIMIT 21

```

零行 / 单行 / 多行的判读依次为 核对实际绑定值、实例和历史快照。 / 当前唯一，不代表事故时唯一。 / 保留不同状态，21 条为截断边界。由数据负责人确认历史唯一性，不能直接删除。

**参考 SQL · 按生效键核查映射 · traderId**　仅 operatorId 明确为空且 traderId 非空时使用此查询。

```sql
SELECT id, operator_id, cfets_trader, status, trader_org
FROM bond.t_cfets_trader_relation
WHERE cfets_trader = :traderId AND :traderId <> ''
ORDER BY id LIMIT 21

```

零行 / 单行 / 多行的判读依次为 核对实际绑定值、实例和历史快照。 / 当前唯一，不代表事故时唯一。 / 保留不同状态，21 条为截断边界。由数据负责人确认历史唯一性，不能直接删除。


<a id="a02"></a>

## A02 · ficc-websocket · 握手身份解析

29 条，2026-12-02 08:45:04.225 +0800 至 2026-12-02 16:51:36.539 +0800。样例 [10.242.184.53_ficc-websocket_0.log 第 18 行](../../../var/local-run/iquant-log-review/10.242.184.53_ficc-websocket_0.log#L18) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_websocket_user_header_missing.yaml)

**现场证据**　29 条来自 10 个 HTTP 线程。缺少可贯通的 Trace，不能当作 29 个用户或会话。

**源码或栈位置**　ClientChannelInterceptor:29，缺少对应实现

**技术判断与边界**　最早可见位置为拦截器。需网关握手日志与连接标识对照，单凭应用报错无法确定是哪一跳丢失。

**首查**　逐跳核对握手和消息阶段、会话 ID、必要头名称与存在性，隐藏值。

**分支处置**　入口即缺失时查客户端握手；转发后缺失时查网关映射；头存在时查解析协议和身份有效期。

**数据库取证**　无需业务表。用户记录存在不能证明 Header 已送达。

**恢复验证**　授权客户端握手及后续消息成功，缺失身份仍按契约拒绝。


<a id="a03"></a>

## A03 · fiims-clear · 后台清算线程缺少身份

124 条，2026-12-02 00:30:01.229 +0800 至 2026-12-02 05:00:17.146 +0800。样例 [10.242.184.49_fiims-clear_0.log 第 166 行](../../../var/local-run/iquant-log-review/10.242.184.49_fiims-clear_0.log#L166) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_outbound_user_context_missing.yaml)

**现场证据**　124 条分布于 2 个线程，没有 Trace；窗口跨 00:30 至 05:00。附近可见指标计算日志，仅作线索。

**源码或栈位置**　RestTemplateRequestInterceptor:34，公共依赖实现未随源码包提供

**技术判断与边界**　按任务起止和线程截断，不用时间最近的请求补身份。没有下游拒绝证据前，不能认定接口调用失败。

**首查**　清算线程可能无 Trace，按进程、线程与任务开始和结束划定范围。按线程和 Trace 找到任务入口，核对调用前身份来源与调用后状态。

**分支处置**　若后台任务按契约无需用户，确认服务身份已传递后再调整日志级别。若下游拒绝，检查任务入口身份初始化和线程切换时的传播、清理。

**数据库取证**　无业务行查询。优先核对调用日志，不能用用户表当前记录证明线程上下文。

**恢复验证**　同一任务再次执行，核对下游响应和身份隔离，不沿用上一请求的身份。


<a id="a04"></a>

## A04 · pricinganalysis_PA · 定时任务出站身份

4198 条，2026-12-02 15:28:12.465 +0800 至 2026-12-02 16:52:45.312 +0800。样例 [10.242.184.51_pricinganalysis_PA_0.log 第 2 行](../../../var/local-run/iquant-log-review/10.242.184.51_pricinganalysis_PA_0.log#L2) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_outbound_user_context_missing.yaml)

**现场证据**　4,198 条来自单个调度线程，525 个非空 Trace，其中 524 个各 8 条，另 1 个有 6 条。

**源码或栈位置**　RestTemplateRequestInterceptor:34，公共依赖实现未随源码包提供

**技术判断与边界**　重复模式支持按一轮调度聚合。样本尾部可能截断，无法仅由 8 条推导 8 个下游接口。优先抽一个完整 Trace 找响应。

**首查**　优先按调度线程和同 Trace 分组，核对相邻调用及每个下游的返回。按线程和 Trace 找到任务入口，核对调用前身份来源与调用后状态。

**分支处置**　若后台任务按契约无需用户，确认服务身份已传递后再调整日志级别。若下游拒绝，检查任务入口身份初始化和线程切换时的传播、清理。

**数据库取证**　无业务行查询。优先核对调用日志，不能用用户表当前记录证明线程上下文。

**恢复验证**　同一任务再次执行，核对下游响应和身份隔离，不沿用上一请求的身份。


<a id="a05"></a>

## A05 · fiims-front · 前台 TCP 重连拒绝

370 条，2026-12-02 13:47:27.674 +0800 至 2026-12-02 16:52:21.544 +0800。样例 [10.242.184.49_fiims-front_0.log 第 6 行](../../../var/local-run/iquant-log-review/10.242.184.49_fiims-front_0.log#L6) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_socket_reconnect_refused.yaml)

**现场证据**　普通前台 370 条 start tcp error 均有 Connection refused，按 ERROR 顺序与 A08、A10 组成 370 组三段序列。

**源码或栈位置**　fiims_front 46dfe7f525ba · CmdsTcpClientInit.java:32–34 使用客户端配置。KsSocketClient:42，ConnectException

**技术判断与边界**　核对 CmdsTcpClientConfig 生效的 IP、端口与目标进程监听。分组只是时间顺序，无法认定 370 次独立中断。

**首查**　从同轮初始化提取客户端、地址和端口，核对同一时刻的目标监听。

**分支处置**　没有监听时核对启动与发布记录。有监听时核实地址映射、端口及网络拒绝记录，区分连接超时和连接拒绝。

**数据库取证**　无业务行查询。不能跨实例套用地址。

**恢复验证**　原目标建连成功，持续心跳并实际收到消息；重连成功不能证明空窗数据已补齐。


<a id="a06"></a>

## A06 · front_cmdm · CMDM TCP 重连拒绝

35 条，2026-12-02 16:35:04.642 +0800 至 2026-12-02 16:52:04.963 +0800。样例 [10.242.184.54_front_cmdm_0.log 第 17 行](../../../var/local-run/iquant-log-review/10.242.184.54_front_cmdm_0.log#L17) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_socket_reconnect_refused.yaml)

**现场证据**　35 条建连拒绝均处在 CMDM 样本，观察窗口约 17 分钟。

**源码或栈位置**　cmdm d8a030f31efa · KsSocketPushService.java:93 使用本实例 host、port。KsSocketClient:42，ConnectException

**技术判断与边界**　源码使用本实例 host、port。即使 SDK 相同，也不能用普通前台地址推断同一故障。

**首查**　从同轮初始化提取客户端、地址和端口，核对同一时刻的目标监听。

**分支处置**　没有监听时核对启动与发布记录。有监听时核实地址映射、端口及网络拒绝记录，区分连接超时和连接拒绝。

**数据库取证**　无业务行查询。不能跨实例套用地址。

**恢复验证**　原目标建连成功，持续心跳并实际收到消息；重连成功不能证明空窗数据已补齐。


<a id="a07"></a>

## A07 · bis · 文件异常向外传播

19 条，2026-12-02 08:00:00.840 +0800 至 2026-12-02 08:00:04.194 +0800。样例 [10.242.184.51_bis_0.log 第 1516 行](../../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L1516) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_bis_rdi_file_missing.yaml)

**现场证据**　19 条第 52 行处理异常均有文件不存在异常，与 A13 分属外层捕获和内层抛出。

**源码或栈位置**　ceres_bis 2dfdafc92489 · RDIParseHandler.java:47,52 调用并捕获 parserHandler 异常

**技术判断与边界**　核对同线程完整路径、时间与栈，再与表级摘要合并。当前 t_init_task 具备日期、类别、任务、步骤四键唯一索引，但没有读取行的权限。

**首查**　按线程、路径和同轮任务回查 parserHandler 第 111 行，核对第 94 行栈帧。

**分支处置**　同轮同路径且栈相符时归并为一次失败链；若路径不同或已进入下一步骤，保留独立事件。

**数据库取证**　以四键查 t_init_task，先确认重试轮次，同键当前值不能证明最初状态。

**恢复验证**　原任务最后一次尝试无打开异常且步骤落库成功，确认未重复导入。

**参考 SQL · 按四键核对导入步骤**　同轮 opDate 文本 同轮 categoryCode，保留前导零 任务号，数值 步骤号，数值

```sql
SELECT id, op_date, category_code, task_id, step_id, task_status, step_status,
       error_msg, last_updated_time
FROM bond.t_init_task
WHERE op_date = :day AND category_code = :category
  AND task_id = :task AND step_id = :step
ORDER BY last_updated_time DESC NULLS LAST, id LIMIT 2

```

零行 / 单行 / 多行的判读依次为 核对实例、归档和四键。零行不能证明任务未执行。 / 检查更新时间和结果，最新记录可能覆盖历史尝试。 / 检查实际模式和唯一约束，暂停自动判因。


<a id="a08"></a>

## A08 · fiims-front · 前台心跳会话失效

370 条，2026-12-02 13:47:27.645 +0800 至 2026-12-02 16:52:21.493 +0800。样例 [10.242.184.49_fiims-front_0.log 第 2 行](../../../var/local-run/iquant-log-review/10.242.184.49_fiims-front_0.log#L2) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_socket_heartbeat_inactive.yaml)

**现场证据**　370 条在普通前台；同文件后续 ERROR 依次出现准备重连及连接拒绝。

**源码或栈位置**　fiims_front 46dfe7f525ba · CmdsTcpClientInit.java:32–34 使用客户端配置。KsSocketClient:88，SDK 栈位置

**技术判断与边界**　把第一次失效至下一次确认恢复作为候选故障窗口，不把第 88 行当作网络断开时间。

**首查**　限定同进程、线程和客户端，向前找最后一次成功心跳及关闭原因。

**分支处置**　向后只看下一轮心跳前的初始化与连接结果。若先有远端断开，查对端发布记录，否则对照空闲超时与网络中断。

**数据库取证**　无业务行查询。用连接日志和端口监听证据。

**恢复验证**　同一连接恢复心跳并出现有效接收记录，记录空窗时长。


<a id="a09"></a>

## A09 · front_cmdm · CMDM 心跳会话失效

35 条，2026-12-02 16:35:04.635 +0800 至 2026-12-02 16:52:04.960 +0800。样例 [10.242.184.54_front_cmdm_0.log 第 13 行](../../../var/local-run/iquant-log-review/10.242.184.54_front_cmdm_0.log#L13) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_socket_heartbeat_inactive.yaml)

**现场证据**　35 条会话不可用，后续 ERROR 顺序为准备重连、连接拒绝。

**源码或栈位置**　cmdm d8a030f31efa · KsSocketPushService.java:93 使用本实例 host、port。KsSocketClient:88，SDK 栈位置

**技术判断与边界**　定位前一次成功心跳和连接实例；仅凭客户端日志不能判定服务停止。

**首查**　限定同进程、线程和客户端，向前找最后一次成功心跳及关闭原因。

**分支处置**　向后只看下一轮心跳前的初始化与连接结果。若先有远端断开，查对端发布记录，否则对照空闲超时与网络中断。

**数据库取证**　无业务行查询。用连接日志和端口监听证据。

**恢复验证**　同一连接恢复心跳并出现有效接收记录，记录空窗时长。


<a id="a10"></a>

## A10 · fiims-front · 前台准备重连

370 条，2026-12-02 13:47:27.645 +0800 至 2026-12-02 16:52:21.494 +0800。样例 [10.242.184.49_fiims-front_0.log 第 3 行](../../../var/local-run/iquant-log-review/10.242.184.49_fiims-front_0.log#L3) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_socket_heartbeat_inactive.yaml)

**现场证据**　370 条准备重连日志位于心跳失效与 TCP 拒绝之间。

**源码或栈位置**　fiims_front 46dfe7f525ba · CmdsTcpClientInit.java:32–34 使用客户端配置。KsSocketClient:92，SDK 栈位置

**技术判断与边界**　第 92 行为动作意图。查看同轮第 36 行初始化与第 42 行结果，不从准备日志认定恢复。

**首查**　按同一实例和线程匹配会话失效、客户端初始化与结果。

**分支处置**　只有准备日志时核查重连线程是否退出。若出现拒绝，沿本轮目标查监听。若目标变化，先核对配置版本。

**数据库取证**　无业务行查询。按尝试关联，避免重复计数。

**恢复验证**　核对新连接建立、首个有效响应与后续心跳，防止只有初始化成功。


<a id="a11"></a>

## A11 · front_cmdm · CMDM 准备重连

35 条，2026-12-02 16:35:04.636 +0800 至 2026-12-02 16:52:04.960 +0800。样例 [10.242.184.54_front_cmdm_0.log 第 14 行](../../../var/local-run/iquant-log-review/10.242.184.54_front_cmdm_0.log#L14) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_socket_heartbeat_inactive.yaml)

**现场证据**　35 条准备重连，属于 CMDM 自身的 SDK 日志序列。

**源码或栈位置**　cmdm d8a030f31efa · KsSocketPushService.java:93 使用本实例 host、port。KsSocketClient:92，SDK 栈位置

**技术判断与边界**　区分发起重连与连接成功。核对服务实例、客户端名称和目标是否在重试中发生变化。

**首查**　按同一实例和线程匹配会话失效、客户端初始化与结果。

**分支处置**　只有准备日志时核查重连线程是否退出。若出现拒绝，沿本轮目标查监听。若目标变化，先核对配置版本。

**数据库取证**　无业务行查询。按尝试关联，避免重复计数。

**恢复验证**　核对新连接建立、首个有效响应与后续心跳，防止只有初始化成功。


<a id="a12"></a>

## A12 · ksauth · 角色缓存反复未命中

1298 条，2026-12-02 14:44:04.843 +0800 至 2026-12-02 16:48:24.186 +0800。样例 [10.242.184.52_ksauth_0.log 第 5 行](../../../var/local-run/iquant-log-review/10.242.184.52_ksauth_0.log#L5) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_auth_role_cache_miss.yaml)

**现场证据**　1,298 条对应单一日志角色键，跨 11 个 HTTP 线程。相同文件另有 DataRoleLocalCacheService:214 未找到角色记录。

**源码或栈位置**　DataPermissionAccessService:108，缺少 ksauth 实现

**技术判断与边界**　优先查单键负缓存、加载与刷新链路；无 Trace，不能把邻近记录强行配对或判断鉴权失败率。

**首查**　按节点和脱敏角色键统计未命中，关联缓存加载、刷新版本与最终鉴权结果。

**分支处置**　仅单节点异常时查同步和初始化。多节点一致时再由授权方按键比对权威角色版本，核查删除与失效时序。

**数据库取证**　无已核准的角色源表映射。禁止通过清空全局缓存或绕开权限校验来验证。

**恢复验证**　同节点重新获取预期权限且不同权限的测试主体仍被正确隔离。


<a id="a13"></a>

## A13 · bis · ZIP 打开阶段失败

19 条，2026-12-02 08:00:00.840 +0800 至 2026-12-02 08:00:04.194 +0800。样例 [10.242.184.51_bis_0.log 第 1504 行](../../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L1504) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_bis_rdi_file_missing.yaml)

**现场证据**　19 条均出现 RDIParseHandler.java:94，覆盖 18 个不同文件名。第 111 行重新抛出。

**源码或栈位置**　ceres_bis 2dfdafc92489 · RDIParseHandler.java:94,110–112 打开 ZIP、记错并重新抛出

**技术判断与边界**　失败发生于打开 ZIP。第 52 行可能是同一异常的二次打印。不能拿 10 月 29 日 RDI 样本解释 12 月 2 日的本地文件缺失。

**首查**　提取完整路径、日期、同轮任务与步骤，核对第 94 行打开的路径及应用进程可见性。

**分支处置**　下载端有成功回执时核对交付时序、挂载和读取权限；否则找同日同文件下载记录。不能用不同日期的 FTP 错误推断本次原因。

**数据库取证**　只按 op_date、category_code、task_id、step_id 四键查询任务快照；缺任一项时暂停查库。

**恢复验证**　确认同路径文件完整可读、解析结束、目标步骤最终状态成功，先核对部分提交风险。

**参考 SQL · 按四键核对导入步骤**　同轮 opDate 文本 同轮 categoryCode，保留前导零 任务号，数值 步骤号，数值

```sql
SELECT id, op_date, category_code, task_id, step_id, task_status, step_status,
       error_msg, last_updated_time
FROM bond.t_init_task
WHERE op_date = :day AND category_code = :category
  AND task_id = :task AND step_id = :step
ORDER BY last_updated_time DESC NULLS LAST, id LIMIT 2

```

零行 / 单行 / 多行的判读依次为 核对实例、归档和四键。零行不能证明任务未执行。 / 检查更新时间和结果，最新记录可能覆盖历史尝试。 / 检查实际模式和唯一约束，暂停自动判因。


<a id="a14"></a>

## A14 · fiims-front-simu · 模拟行情两个入口查询多行

48 条，2026-11-11 04:34:22.663 +0800 至 2026-11-11 04:34:49.375 +0800。样例 [10.242.184.49_fiims-front-simu_0.log 第 84 行](../../../var/local-run/iquant-log-review/10.242.184.49_fiims-front-simu_0.log#L84) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_front_quote_multiple_rows.yaml)

**现场证据**　48 条均为返回 2 行。25 条 MARKET 队列进入 receiveMarketMessage:143，23 条 XBOND 队列进入 receiveMessage:109，均在 updateOrderCounts:54 失败。

**源码或栈位置**　fiims_front 46dfe7f525ba · OriginalQuotationDataListener.java:107–109,141–143 → AutoSampleBondSummaryQuotesServiceImpl.java:54 → AutoSampleBondSummaryQuotesMapper.xml:5–8

**技术判断与边界**　监听器以本地 yyyyMMdd 和 securityId 调用，Mapper 对两个字段等值查询。当前 DEV 的 update_time 是 varchar(10)，唯一索引只有 id。模拟实例连接目标未证实一致，不能用 DEV 元数据证明模拟库存在重复写入或并发竞争。

**首查**　对齐队列、投递标识和同次主记录，取得 securityId 及处理端本地 yyyyMMdd，核对模拟与正式实例。

**分支处置**　按 bond_code 与 update_time 等值查询。多行时检查写入顺序、并发和重投；当前零或一行时调历史快照。不能任取首行或把汇总记录直接相加。

**数据库取证**　仅在环境和原始双键均确认后执行只读等值查询。update_time 使用处理日期文本，不能替换为当前日期。

**恢复验证**　核验同键唯一、原消息提交及消费确认，检查重复累计后才可决定补偿。

**参考 SQL · 按行情原始双键复核**　同次 masterEntity.securityId 处理进程本地日期 yyyyMMdd

```sql
SELECT id, bond_code, update_time, total_order_qty, total_order_count
FROM front.auto_sample_bond_summary_quotes
WHERE bond_code = :bondCode AND update_time = :updateDate
ORDER BY id LIMIT 21

```

零行 / 单行 / 多行的判读依次为 核对模拟与正式环境、日期与历史清理。 / 当前一条不能排除事故时多行。 / 保留 ID 和时间，21 行表示可能截断。停止直接合并，核查重复投递与并发写入。


<a id="a15"></a>

## A15 · config-center · 数据库协议读取异常

161 条，2026-12-02 00:15:01.142 +0800 至 2026-12-02 16:38:51.321 +0800。样例 [10.242.184.52_config-center_0.log 第 25 行](../../../var/local-run/iquant-log-review/10.242.184.52_config-center_0.log#L25) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_pg_connection_io.yaml)

**现场证据**　161 条记录均含 packetType 69，分布于 19 个 HTTP 线程，76 个 Trace。

**源码或栈位置**　PostgreSQL QueryExecutorImpl:135，需核对运行驱动版本

**技术判断与边界**　69 对应 ASCII E，可作为 PostgreSQL ErrorResponse 方向的线索。需原始 SQLSTATE、完整异常和驱动版本，不能只凭该字节判定底层网络故障。

**首查**　记录同次 SQLSTATE、后续异常链和连接池回收时间，关联数据库端同会话日志。

**分支处置**　若服务端已有错误响应，优先定位原始错误；若只有连接中断，核对实例切换、连接寿命和网络日志。

**数据库取证**　当前连接测试只代表当前可用。无同会话证据时不能推断历史事务结果。

**恢复验证**　验证同数据源新建连接及只读请求可用，原事务结果另查，禁止盲目重试写入。


<a id="a16"></a>

## A16 · swap · XXL-JOB 执行器注册超时

436 条，2026-12-02 14:42:03.684 +0800 至 2026-12-02 16:52:21.930 +0800。样例 [10.242.184.51_swap_0.log 第 21 行](../../../var/local-run/iquant-log-review/10.242.184.51_swap_0.log#L21) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_swap_xxl_registry_timeout.yaml)

**现场证据**　436 条堆栈均进入 AdminBizClient.registry，属于同一注册线程；14:42 至 16:52 内重复出现。

**源码或栈位置**　ceres_swap f33eccf9163c · XXLJobConfig.java:39 注入管理端地址；AdminBizClient.registry → XxlJobRemotingUtil:143

**技术判断与边界**　失败阶段为注册建连。需区分向管理端注册和管理端向执行器发起调度。无任务实例证据，不能认定漏跑次数。

**首查**　核对执行器实例、运行时 adminAddresses 和同线程注册结果。

**分支处置**　区分管理端地址和执行器回调地址。管理端无访问记录时查连接路径与监听，有记录时按请求时间排除其他重试。

**数据库取证**　如有调度中心授权，按实例和时间读取注册历史。业务表不能证明注册成功。

**恢复验证**　同一执行器恢复注册并持续在线，独立核对超时窗口任务实例，勿直接补跑。


<a id="a17"></a>

## A17 · front_credit_lending · 信用拆借前台 FTP 认证

20 条，2026-12-02 15:43:01.181 +0800 至 2026-12-02 16:43:36.495 +0800。样例 [10.242.184.54_front_credit_lending_0.log 第 102 行](../../../var/local-run/iquant-log-review/10.242.184.54_front_credit_lending_0.log#L102) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_ftp_login_failure.yaml)

**现场证据**　同文件出现 20 条 220、20 条 530、20 条登录失败。

**源码或栈位置**　rdi.monitor.ftp.FtpClient:146，未找到依赖实现

**技术判断与边界**　20 条均在同进程、同线程、同 Trace 的 2 秒窗口内匹配到前序 530，优先核对认证拒绝原因，不推断具体口令错误。

**首查**　限定 front_credit_lending 的独立连接配置。核对本实例使用的目标、协议、服务端认证时间与脱敏响应码。

**分支处置**　有认证响应时按账号状态、配置版本和来源限制核对；无认证记录则回查连接与握手。避免反复尝试导致锁定。

**数据库取证**　无业务表查询。核对服务端审计，避免把凭据写入报告。

**恢复验证**　按原实例执行一次授权登录及目录只读验证，核对下轮正常采集。


<a id="a18"></a>

## A18 · front_repo · 回购前台 FTP 认证

16 条，2026-12-02 16:23:27.425 +0800 至 2026-12-02 16:40:26.917 +0800。样例 [10.242.184.54_front_repo_0.log 第 201 行](../../../var/local-run/iquant-log-review/10.242.184.54_front_repo_0.log#L201) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_ftp_login_failure.yaml)

**现场证据**　同文件出现 16 条 220、16 条 530、16 条登录失败。

**源码或栈位置**　rdi.monitor.ftp.FtpClient:146，未找到依赖实现

**技术判断与边界**　16 条均按同进程、同线程、同 Trace 及 2 秒窗口匹配前序 530。核对本实例认证配置与审计，不推断口令错误。

**首查**　限定 front_repo 的独立连接配置。核对本实例使用的目标、协议、服务端认证时间与脱敏响应码。

**分支处置**　有认证响应时按账号状态、配置版本和来源限制核对；无认证记录则回查连接与握手。避免反复尝试导致锁定。

**数据库取证**　无业务表查询。核对服务端审计，避免把凭据写入报告。

**恢复验证**　按原实例执行一次授权登录及目录只读验证，核对下轮正常采集。


<a id="a19"></a>

## A19 · fiims-trade · Tomcat 重复接收

1 条，2026-12-02 15:04:26.421 +0800 至 2026-12-02 15:04:26.421 +0800。样例 [10.242.184.49_fiims-trade_0.log 第 608 行](../../../var/local-run/iquant-log-review/10.242.184.49_fiims-trade_0.log#L608) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_tomcat_socket_accept_failed.yaml)

**现场证据**　单条异常含 Duplicate accept detected，出现在 HTTP Acceptor 线程。

**源码或栈位置**　Tomcat Acceptor:175，依赖源码未核实

**技术判断与边界**　仅能定位连接接受阶段；没有句柄耗尽证据。后续健康检查也不能覆盖所有连接。

**首查**　锁定 Acceptor 线程的端口和 JVM 实例，查 JDK、Tomcat 版本及同窗口成功请求。

**分支处置**　若只有孤立异常且后续持续接收，保留监测。若连续异常，对齐连接器状态、进程资源和负载均衡探活，交容器负责人核对版本。

**数据库取证**　无业务行查询。依赖 JVM 和连接器记录。

**恢复验证**　同端口持续接受新连接，错误不再重复，探活和实际请求均成功。


<a id="a20"></a>

## A20 · bis · 表级导入失败摘要

19 条，2026-12-02 08:00:00.840 +0800 至 2026-12-02 08:00:04.194 +0800。样例 [10.242.184.51_bis_0.log 第 1528 行](../../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L1528) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_bis_rdi_table_import_failed.yaml)

**现场证据**　19 条 BaseInitUtils:475 涉及 19 张不同目标表。相近窗口出现 A13 与 A07。

**源码或栈位置**　ceres_bis 2dfdafc92489 · BaseInitUtils.java:471–475 根据日志类型输出失败摘要

**技术判断与边界**　monitorLog 按日志类型打印表名，并不执行导入 SQL。优先对齐任务尝试及文件异常，不把 19 条摘要计作 19 起数据库事故。

**首查**　找同线程、同轮任务中最早的明确异常，核对表映射、文件名、步骤和结果更新。

**分支处置**　若有同轮 ZIP 异常，先核查文件交付；只有明确的数据库异常才转查 SQLSTATE、事务和目标表。

**数据库取证**　先查 t_init_task 四键；目标表须从已审核映射中选择，不能把日志里的表名直接拼入 SQL。

**恢复验证**　核验最后一次步骤落库结果及目标记录完整性，未确认是否部分提交前不补跑。

**参考 SQL · 按四键核对导入步骤**　同轮 opDate 文本 同轮 categoryCode，保留前导零 任务号，数值 步骤号，数值

```sql
SELECT id, op_date, category_code, task_id, step_id, task_status, step_status,
       error_msg, last_updated_time
FROM bond.t_init_task
WHERE op_date = :day AND category_code = :category
  AND task_id = :task AND step_id = :step
ORDER BY last_updated_time DESC NULLS LAST, id LIMIT 2

```

零行 / 单行 / 多行的判读依次为 核对实例、归档和四键。零行不能证明任务未执行。 / 检查更新时间和结果，最新记录可能覆盖历史尝试。 / 检查实际模式和唯一约束，暂停自动判因。


<a id="a21"></a>

## A21 · api · 令牌接口 HTTP 400

1 条，2026-12-02 16:32:00.397 +0800 至 2026-12-02 16:32:00.397 +0800。样例 [10.242.184.51_api_1.log 第 4416 行](../../../var/local-run/iquant-log-review/10.242.184.51_api_1.log#L4416) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_api_login_http_400.yaml)

**现场证据**　gRPC 处理栈包含 LoginHelperImpl.java:42，源码第 31 行指定令牌端点，第 42 行发出 POST。

**源码或栈位置**　ceres_api 2ed9cf44c9d0 · LoginHelperImpl.java:31,42 → POST /oauth/token

**技术判断与边界**　HTTP 400 说明存在 HTTP 拒绝响应，缺少响应错误字段时不能推断凭据失效。保留脱敏错误码即可。

**首查**　同次关联 LoginHelper、网关与认证端的响应错误码及脱敏字段名。

**分支处置**　按接口版本核对 POST 表单编码、必要参数及客户端配置。若网关未转发，先检查请求校验；已转发时以认证服务错误码区分。

**数据库取证**　不读取账号、凭据或令牌表。以认证端脱敏响应作为证据。

**恢复验证**　授权测试身份按原流程完成登录，网关和认证端状态一致，不输出令牌。


<a id="a22"></a>

## A22 · fiims-front-simu · 模拟消费者事务创建失败

1 条，2026-11-11 04:34:51.036 +0800 至 2026-11-11 04:34:51.036 +0800。样例 [10.242.184.49_fiims-front-simu_0.log 第 5599 行](../../../var/local-run/iquant-log-review/10.242.184.49_fiims-front-simu_0.log#L5599) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_mq_consumer_handle_failed.yaml)

**现场证据**　异常链由 KspMQException 经 InvocationTargetException 到 CannotCreateTransactionException，内层 EntityManagerFactory is closed。

**源码或栈位置**　ConsumerThreads:117 → CannotCreateTransactionException → IllegalStateException；以实际栈为准

**技术判断与边界**　与 A14 同一消费框架，失败阶段却早于正常事务执行。需比对应用关闭和消费者停止时序，不能认定消息格式有误。

**首查**　按实例、消费者线程及投递标识对齐上下文关闭、资源释放与最后一次消费时间。

**分支处置**　若停止期间仍接收消息，核对先停消费、等待在途处理、再关闭资源的顺序。运行期发生则查容器刷新和过期 Bean 引用。

**数据库取证**　当前库可连接不能证明原工厂有效。先核对事务生命周期与消息偏移。

**恢复验证**　同实例可新建事务，核对投递、提交及 ACK 三者状态。结果未明时禁止重复投递。


<a id="a23"></a>

## A23 · bis · BIS 必填参数缺失

1 条，2026-12-02 16:51:56.148 +0800 至 2026-12-02 16:51:56.148 +0800。样例 [10.242.184.51_bis_0.log 第 4926 行](../../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L4926) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_bis_missing_request_parameter.yaml)

**现场证据**　BIS 归档第 4926 行。关联到网关 HTTP 200 与 Risk 列表回包，20 条均省略 tradePart。按同 Trace 提取的 20 个不同 resultId 限定查询，当前命中 20 条，20 个 NULL，0 个非 NULL 空白串。

**源码或栈位置**　fiims_risk a5868a99a99c · RiskResultServiceImpl.java:80–91 缓存未命中时传 tradePart；ceres_bis 2dfdafc92489 · IUserInfoRestful.java:51，UserInfoController.java:266

**技术判断与边界**　Risk 第 82 行取 tradePart，第 84–89 行按键复用或调用 BIS。与空值向下传递假设一致。回包省略、当前 NULL 都不能证明当次出站缺参，也不能把 20 条判作 20 次失败。需原始出站、入站及事发历史值。

**首查**　核对机构查询接口及同一子调用的出入站参数。关联 Risk 时以 resultId 标识候选，不能仅凭同一 Trace 指定失败行。

**分支处置**　出站即缺失时追查 tradePart 映射与缓存分支；出站有值时核对网关转发、参数拼写和绑定类型。

**数据库取证**　仅按可信归档中的候选 resultId 查 risk.risk_result，区分 NULL、空串、未匹配及无权限。当前值须与事故时点分开。

**恢复验证**　验证有值和空值两条路径，核对同一子调用响应，不以外层 HTTP 200 认定已恢复。

**参考 SQL · 按候选结果核对 trade_part**　同环境授权归档回包中的单个 resultId，不能取自任意粘贴文本

```sql
SELECT result_id, CASE WHEN trade_part IS NULL THEN 'null'
       WHEN trim(trade_part) = '' THEN 'blank' ELSE 'value' END AS parameter_state
FROM risk.risk_result WHERE result_id = :resultId LIMIT 2

```

零行 / 单行 / 多行的判读依次为 未匹配，核对归档时点和环境。 / 当前为空时对照历史值及同次出站，当前有值时核对映射和序列化。 / 候选主键不唯一，停止单行归因。


<a id="a24"></a>

## A24 · rdi · FTP 路径不可见

374 条，2026-10-29 06:58:02.686 +0800 至 2026-10-29 10:04:02.766 +0800。样例 [10.242.184.51_rdi_0.log 第 8 行](../../../var/local-run/iquant-log-review/10.242.184.51_rdi_0.log#L8) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_rdi_ftp_remote_missing.yaml)

**现场证据**　374 条涉及两个 ZIP 文件名，分别出现 188 与 186 次。包含 187 条 FTP 异常摘要和 187 条路径栈。

**源码或栈位置**　FtpUtil 与 ftp4j，当前快照缺 RDI 服务源码

**技术判断与边界**　两种打印形式可能来自同一尝试，应以线程、同路径及尝试边界去重。不同日期样本之间不建立因果关系。

**首查**　从完整路径分离目录、文件和业务日，按连接与线程比对同次异常摘要和栈。

**分支处置**　核查远端投递回执、可见范围、大小写和目录日期。仅同路径同轮次可合并，不能与跨日 BIS 导入关联。

**数据库取证**　FTP 目录可见性以服务器日志为准，不能用数据库任务状态代替文件交付证据。

**恢复验证**　实际下载完成并校验大小及完整性，独立确认下游接收。


<a id="a25"></a>

## A25 · rdi · RDI 文件级失败项

188 条，2026-10-29 06:58:02.800 +0800 至 2026-10-29 10:04:02.878 +0800。样例 [10.242.184.51_rdi_0.log 第 27 行](../../../var/local-run/iquant-log-review/10.242.184.51_rdi_0.log#L27) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_rdi_download_failure_summary.yaml)

**现场证据**　188 条失败项对应两个文件名，各出现 94 次。

**源码或栈位置**　FileDownLoad · fail file info，未取得对应实现

**技术判断与边界**　按文件名与同轮命令响应对照，不能仅按文件名跨批拼接。摘要与 A24 的逐文件数量不完全相符，需要保留未匹配项。

**首查**　在本批次窗口按文件名、目录及业务日向前查找 FTP 响应。

**分支处置**　若同名有多路径，保留候选；只有唯一同轮匹配才归因。找不到原始响应时记录缺口。

**数据库取证**　不按文件名模糊查全库。需要明确任务、步骤、日期和类别后才核对下游状态。

**恢复验证**　对照预期清单与交付结果，确认同一文件在后续尝试中成功。


<a id="a26"></a>

## A26 · rdi · RDI 下载列表不可读

94 条，2026-10-29 06:58:02.799 +0800 至 2026-10-29 10:04:02.878 +0800。样例 [10.242.184.51_rdi_0.log 第 26 行](../../../var/local-run/iquant-log-review/10.242.184.51_rdi_0.log#L26) · [Runbook](../../../backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_rdi_download_failure_summary.yaml)

**现场证据**　94 条列表摘要仅包含 Java Stream 对象标识，缺少实际列表。

**源码或栈位置**　FileDownLoad · fail list info，未取得对应实现

**技术判断与边界**　对象引用不能反推出文件。建议采集端在一次遍历内同时生成计数和有限明细，记录批次 ID，避免记录凭据或完整敏感目录。

**首查**　核查摘要是否只打印 Java Stream 对象，按任务开始、结束与线程还原逐文件明细。

**分支处置**　若只有对象标识，不能反推出列表。后续采集应保留受限长度的文件清单、批次号与计数，避免重复消费流。

**数据库取证**　不把对象哈希当作文件名、任务号或主键。

**恢复验证**　以成功和失败明细的去重结果对齐原始清单，核实最终批次状态。
