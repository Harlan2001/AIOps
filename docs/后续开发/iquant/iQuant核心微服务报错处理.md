# iQuant 核心微服务报错处理

已为 13 个核心微服务接入报错取证。工作台能关联日志和授权的只读数据，定位失败对象，给出处置与复测步骤，并生成可复制的取证单。

## 一、服务与错误覆盖

```mermaid
flowchart LR
    root["iQuant 核心微服务取证"]
    root --> query["基础数据与风控"]
    root --> file["文件下载与导入"]
    root --> market["行情、策略与现券"]
    root --> calc["计算与清算"]
    root --> access["接入与调度"]
    root --> common["通用异常"]

    query --> bis["bis · 接口缺参、交易员映射多行"]
    query --> risk["fiims-risk · 风控回包联查、连接池校验"]
    query -.-> gateway["ks-gateway · 入口与 HTTP 状态取证"]
    file --> rdi["rdi · FTP 文件缺失、批次下载失败"]
    file --> importjob["bis · 缺 ZIP、目标表导入失败"]
    market --> frontmq["fiims-front（含仿真）· 消费失败、行情汇总多行"]
    market --> markets["mds · 指标发送失败<br/>mds、strategy、bond · 连接池校验"]
    calc --> clear["fiims-clear · 曲线缺失、到期券资料查询失败<br/>fiims-clear、pricinganalysis/PA · 用户上下文缺失"]
    access --> front["fiims-front · 心跳失效、重连被拒"]
    access --> trade["fiims-trade · Tomcat 接受连接失败"]
    access --> swap["swap · XXL-JOB 注册超时"]
    common --> generic["fiims-commons、fiims-pricer · 通用取证<br/>空引用、查询无记录、非空约束等"]

    classDef root fill:#183858,color:#ffffff,stroke:#183858
    classDef group fill:#e4f0f7,color:#183858,stroke:#789ab5
    class root root
    class query,file,market,calc,access,common group
```

## 二、按错误类型处理

在[诊断工作台](http://127.0.0.1:5173/diagnose)选择 **iQuant 技术日志**，复制任一代码块，点击 **开始诊断**，再点 **运行取证脚本**。

### 接口缺参与查询异常

```mermaid
flowchart LR
    A["BIS 缺 instId"] --> B["关联风控请求与回包<br/>按子调用锁定 resultId"] --> C["比对原值、出站与入站<br/>按原单据核验机构码并复测"]
    D["单查多行或无记录"] --> E["查原请求参数和实际查询条件"] --> F["按业务键核对记录<br/>重跑原查询"]
```

**演示样本**　BIS 请求缺少 `instId`。 [10.242.184.51_bis_0.log 第 4926–4928 行](../../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L4926)

```text
[2026-12-02 16:51:56.148 +0800] [DEV] [bis] [1903583] [http-nio-9050-exec-8] [ZYbankQuant] [10aa233149c865fe] [] [/v1/inst/bank_party_info/query] [ERROR] com.kingstar.ceres.bis.config.GlobalExceptionHandler 19 :
org.springframework.web.bind.MissingServletRequestParameterException: Required request parameter 'instId' for method parameter type String is not present
	at org.springframework.web.method.annotation.RequestParamMethodArgumentResolver.handleMissingValueInternal(RequestParamMethodArgumentResolver.java:218)
```

### 文件下载与导入失败

```mermaid
flowchart LR
    A["FTP 缺文件、批次失败或 BIS 导入失败"] --> B["按业务日和文件名关联下载记录"]
    B --> C["定位 BIS 任务、步骤与目标表"] --> D["核验下载回执及任务最终状态"]
```

**演示样本**　BIS 目标表 `T_STANDARD_IRS_INFO` 导入失败。 [10.242.184.51_bis_0.log 第 1528 行](../../../var/local-run/iquant-log-review/10.242.184.51_bis_0.log#L1528)

```text
[2026-12-02 08:00:00.840 +0800] [DEV] [bis] [1903583] [Thread-192] [] [] [] [] [ERROR] com.kingstar.ceres.bis.utils.BaseInitUtils 475 :The Table T_STANDARD_IRS_INFO RDI Data Import Failed.
```

### 曲线、资料或用户上下文缺失

```mermaid
flowchart LR
    A["曲线缺失或到期券资料查询失败"] --> B["定位计算日、债券和任务"] --> C["查曲线构建或下游资料响应<br/>复核指标和持仓"]
    D["用户上下文缺失"] --> E["按链路或任务日志定位执行入口"] --> F["核对运行身份和下游响应<br/>复测原计算"]
```

**演示样本**　清算服务计算单券指标时缺少曲线。 [10.242.184.49_fiims-clear_0.log 第 28–29 行](../../../var/local-run/iquant-log-review/10.242.184.49_fiims-clear_0.log#L28)

```text
[2026-12-02 00:30:00.961 +0800] [DEV] [clear] [49520] [Thread-56] [] [] [] [] [ERROR] com.kingstar.ceres.clear.service.impl.DailyDVServiceImpl 178 :债券指标计算调用kslib出错-e
com.kingstar.ceres.exception.AppException: 曲线不存在，请先构建曲线
```

### 消息发送、消费与行情汇总异常

```mermaid
flowchart LR
    A["指标发送或消息消费失败"] --> B["按队列和消息标识关联上下游"] --> C["核对发送、消费与业务回报"]
    D["行情汇总多行"] --> E["定位原行情、债券与处理日"] --> F["核对明细和汇总行<br/>复测汇总唯一性"]
```

**演示样本**　行情汇总查询应返回一行，实际返回两行。 [10.242.184.49_fiims-front-simu_0.log 第 84、98、107、120、123 行节选](../../../var/local-run/iquant-log-review/10.242.184.49_fiims-front-simu_0.log#L84)

```text
[2026-11-11 04:34:22.663 +0800] [DEV] [front] [4237] [cashbondSimu::XBOND_QUOTATION_QUEUE_8] [] [] [] [] [ERROR] com.kingstar.ceres.mq.component.ConsumerThreads 117 :code:MSG_HANDLE_ERROR
Caused by: org.mybatis.spring.MyBatisSystemException: nested exception is org.apache.ibatis.exceptions.TooManyResultsException: Expected one result (or null) to be returned by selectOne(), but found: 2
	at com.kingstar.ceres.front.service.impl.AutoSampleBondSummaryQuotesServiceImpl.updateOrderCounts(AutoSampleBondSummaryQuotesServiceImpl.java:54)
	at com.kingstar.ceres.front.listener.mq.OriginalQuotationDataListener.receiveMessage(OriginalQuotationDataListener.java:109)
Caused by: org.apache.ibatis.exceptions.TooManyResultsException: Expected one result (or null) to be returned by selectOne(), but found: 2
```

### 接入、重连与连接池异常

```mermaid
flowchart LR
    A["心跳失效或重连被拒"] --> B["关联同轮重连和 TCP 目标"] --> C["核对对端监听、心跳和消息接收"]
    D["Tomcat 接受连接失败"] --> E["定位监听端口和底层异常"] --> F["查网关连接结果和原交易状态"]
    G["连接池校验 WARN"] --> H["核对同进程同池的连接申请超时"] --> I["验证数据库连接获取和原业务响应"]
```

**演示样本**　管理端 TCP 心跳会话失效。 [10.242.184.49_fiims-front_0.log 第 2 行](../../../var/local-run/iquant-log-review/10.242.184.49_fiims-front_0.log#L2)

```text
[2026-12-02 13:47:27.645 +0800] [DEV] [front] [72003] [Thread-61] [] [] [] [] [ERROR] com.kingstar.front.client.KsSocketClient 88 :发送心跳 session not Alive
```

### 调度注册超时

```mermaid
flowchart LR
    A["XXL-JOB 注册超时"] --> B["关联同线程注册结果和执行器"]
    B --> C["核对调度中心状态及原任务结果"]
```

**演示样本**　互换服务 XXL-JOB 执行器注册超时。 [10.242.184.51_swap_0.log 第 21、22、40、41 行节选](../../../var/local-run/iquant-log-review/10.242.184.51_swap_0.log#L21)

```text
[2026-12-02 14:42:03.684 +0800] [DEV] [swap] [591027] [xxl-job, executor ExecutorRegistryThread] [] [] [] [] [ERROR] com.xxl.job.core.util.XxlJobRemotingUtil 143 :connect timed out
java.net.SocketTimeoutException: connect timed out
	at com.xxl.job.core.biz.client.AdminBizClient.registry(AdminBizClient.java:42)
	at com.xxl.job.core.thread.ExecutorRegistryThread$1.run(ExecutorRegistryThread.java:48)
```
