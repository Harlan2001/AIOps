# iQuant 微服务监控与智能诊断简报

**2026 年 12 月 16 日 09:32 · 北京时间**

12 月 11 日上线后，AIOps 已能每 5 分钟自动读取新增报错、匹配排查手册并保存诊断结果。值班人员可以直接从实时异常（`/realtime`）查看故障位置和排查建议。

## 一、部署后监控效果

```mermaid
flowchart LR
    A["6 台主机 · 39 个日志文件"] --> B["每 5 分钟增量采集"]
    B --> C{"匹配诊断规则"}
    C -->|命中| D["提取异常和调用栈<br/>给出排查建议"]
    C -->|未命中| E["保留原始线索<br/>提示补充证据"]
    D --> F["诊断落库 · 实时异常页"]
    E --> F
    G["进程、端口、启动日志"] --> H["服务状态与盘前检查"]
```

| 监控项 | 线上实测 | 说明 |
|---|---|---|
| 自动诊断 | 2,909 条成功入库，涉及 21 个服务或实例 | 2,297 条命中具体或通用规则，占 **79.0%**。另有 612 条未分类 |
| 服务探测（`/status`） | 39 个目标，31 个正常，8 个未匹配预期进程 | 8 个均未标为交易关键服务，需核对是否按计划停用 |
| 盘前检查（`/preopen`） | 当天 08:50，4 个服务健康检查均通过 | 仅 commons 确认初始化完成。bis、front、risk 缺少就绪证据，整体未就绪 |
| 采集进度 | 34 个文件读到当次文件尾，3 个为空，2 个仍有积压 | 09:31 时 repo 约积压 31 MB，fiims-risk 约 7 MB，部分异常可能延迟展示 |

统计从 12 月 11 日 10:34 首批入库开始，按线上定时采集记录的最终诊断类型计数。**规则命中率不代表根因准确率**。同一故障可能产生多条日志。

## 二、覆盖了哪些微服务

历史 A 类清单包含 33 个使用 `runtime.log` 的应用。当前线上采集覆盖其中 **22 个**，另接入 17 个清单外目标，合计 39 个。接入表示配置了采集，服务运行状态另行判断。

| 范围 | 服务名称 |
|---|---|
| A 类已接入 · 22 个 | fiims-clear、fiims-commons、fiims-commons-simu、fiims-front、fiims-front-simu、fiims-report、fiims-risk、fiims-risk-simu、fiims-trade、fiims-workflow、api、bis、bond、lend、mds、pricinganalysis、strategy、swap、flow、trade-monitor、datasync、front_cmdm |
| A 类未接入 · 11 个 | front-manager、rdi、audit、config-center、ks-gateway、ks-websocket、ksauth、ficc-websocket、front_credit_lending、front_lending、front_repo |
| 清单外已接入 · 17 个 | bond-backtest、live-trade、quant-public-resource、quant-report、quant-research-factor、quant-support、simulation-transaction、ceres-credit-lending、repo、sbf、sswap、api-54、ceres_trade、quotation-cmds、quotation-common、quotation-futures、fiims-pricer |

8 个未匹配预期进程的目标为 fiims-commons-simu、fiims-front-simu、fiims-report、fiims-risk-simu、ceres-credit-lending、sbf、api-54、fiims-pricer。A 类 api 的两条历史路径目前只接入一条。

## 三、高频技术报错与诊断能力

按线上诊断类型统计，SQL 执行异常和服务调用超时合计 **1,200 条**，占全部入库记录的 **41.3%**。以下只列技术故障，未将债券资料获取失败、曲线缺失等业务提示计入技术故障排名。

在单条诊断（`/diagnose`）选择 **iQuant 技术日志**，每次复制一个代码块。下列片段根据线上记录脱敏整理，省略了无关堆栈，编号可用于对照原报告。

### 1. 数据库 SQL 执行异常 · 854 条

其中 fiims-risk 749 条、quotation-common 100 条、BIS 5 条。以 #45694 为例，报告能定位到风控服务的调用方法和第 197 行。具体是字段映射、表结构还是 SQL 语法问题，还要看数据库原始错误信息。

```text
[risk] [ERROR] com.kingstar.ceres.risk.utils.SetRedis 283 :InitRiskConfig normalRisk exception
org.springframework.jdbc.BadSqlGrammarException: 数据库SQL执行异常
    at com.kingstar.ceres.risk.service.impl.ReconciliationCalculateResultServiceImpl.recordYesterdayHTKC(ReconciliationCalculateResultServiceImpl.java:197)
Caused by: org.postgresql.util.PSQLException
```

### 2. 服务调用超时 · 346 条

全部来自 live-trade。#45864 显示建立连接超时，应先找调用目标和对应时段的监听记录。单凭这段日志无法判断下游是否宕机。

```text
[live-trade] [ERROR] 服务调用超时
java.net.SocketTimeoutException: connect timed out
```

### 3. TCP 重连被拒绝 · 35 条

front_cmdm 19 条、fiims-front 16 条。#45534 的外层异常是 IOException，沿异常链可以看到连接被拒绝。与上一类超时相比，应优先核对目标端口是否监听、客户端地址是否正确。

```text
[front_cmdm] [ERROR] com.kingstar.front.client.KsSocketClient 42 :start tcp error:
java.io.IOException: java.util.concurrent.ExecutionException: java.net.ConnectException: Connection refused
    at com.kingstar.front.client.KsSocketClient.connect(KsSocketClient.java:39)
Caused by: java.util.concurrent.ExecutionException: java.net.ConnectException: Connection refused
Caused by: java.net.ConnectException: Connection refused
```

### 4. 调度执行器注册超时 · 31 条

全部来自 swap。#45530 同样出现连接超时，但调用栈能把故障缩小到执行器向调度中心注册的环节。先检查管理端地址、监听及后续注册结果，任务是否漏跑要另查执行记录。

```text
[swap] [ERROR] com.xxl.job.core.util.XxlJobRemotingUtil 143 :connect timed out
java.net.SocketTimeoutException: connect timed out
    at com.xxl.job.core.util.XxlJobRemotingUtil.postBody(XxlJobRemotingUtil.java:143)
    at com.xxl.job.core.biz.client.AdminBizClient.registry(Unknown Source)
    at com.xxl.job.core.thread.ExecutorRegistryThread$1.run(Unknown Source)
```

### 还有哪些报错不能自动判因？

612 条未分类记录中，front_cmdm 占 324 条。以 #45847 为例，日志只说明退出回调中的会话为空，还需关联前序登录、断连及会话清理记录，才能判断是否异常退出。

```text
[front_cmdm] [ERROR] ceres.kingstar.front.cmdm.cfetsclient.ClientListener 63 :[onLogout method] IMIXSession:null
```

线上有 45 个技术日志规则条目，含通用规则及兜底。本地新增的 [26 个专项排查场景](../后续开发/iquant/IQUANT-A类技术异常诊断与Runbook.md) 尚未部署。交易员映射、导入任务和行情汇总三张表暂不能直接读取业务记录。

## 四、下一步

优先处理 repo 和 fiims-risk 采集积压，补齐盘前初始化证据。再针对 front_cmdm 的 324 条未分类记录梳理高频报错，该服务占未分类总量的 **52.9%**。随后分批发布专项手册，优先补接网关、认证和 RDI 日志，方便跨服务追踪。

> 数据来源为 12 月 11 日部署验收记录、12 月 16 日线上诊断明细、容器配置与采集游标、服务探测和盘前检查结果。范围仅限 iQuant，历史离线回放未计入线上数据。
