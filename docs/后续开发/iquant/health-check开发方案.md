# 盘前交易就绪检查（能否交易）开发方案

> 版本：v1.0　|　模块定位：替代"35 个微服务技术健康检查"，回答一个业务问题——**现在是否具备交易条件、能不能下单**
> 适用系统：iQuant 固收量化交易系统

---

## 1. 背景与目标

### 1.1 需求转变

之前做的是**技术视角**的健康检查：服务进程在不在、actuator 是不是 UP、端口通不通。这只能说明"应用没挂"，不能说明"业务能交易"。

老板要的是**业务视角的交易就绪门禁（Trading Readiness Gate）**：在交易日开盘前，自动判断一笔订单从发起到成交所需的全部前置条件是否满足，并给出一句话结论：**可以交易 / 暂不可交易（附具体卡点）**。

### 1.2 设计目标

| 目标 | 说明 |
|---|---|
| 业务结论导向 | 输出"能否交易"，而不是一堆组件状态 |
| 卡点可定位 | 不通过时明确指出是哪个文件、哪条通道、哪个环节 |
| 快速可靠 | 全流程并发、单端超时控制，整轮 ≤ 10s，避免重蹈 60s 超时 |
| 只读无害 | 所有探测不产生真实委托、不修改业务数据 |
| 配置化 | 文件清单、通道清单、阈值都走 YAML，不写死 |

---

## 2. 总体设计：三个业务维度 + 一个门禁

一笔订单要能成交，链路上必须同时满足三类条件，对应三个检查维度：

1. **bis 基础信息就绪**：bis 服务健康 + 每日初始化任务（结转/RDI导入/持仓初始化）全部成功
2. **核心服务就绪**：commons、front（大前台）、risk 三个交易核心服务 actuator 健康
3. **交易通道连通**：CFETS/SGE/SHFE 三条通道的前置/网关日志中有 session 建立成功记录

```
                 盘前交易就绪检查
 ┌──────────────────┬──────────────────┬──────────────────┐
 ① bis 基础信息就绪   ② 核心服务就绪      ③ 交易通道连通
 （主数据+初始化）    （服务健康）       （链路能收发报文）
 actuator UP +       commons/front/     登录/CA/网关/
 init tasks全部成功   risk actuator UP   日志session证据
 └──────────────────┴──────────────────┴──────────────────┘
                        ↓ 全部 PASS
              门禁：tradable（可以交易）
                  任一 FAIL → not_ready + blockers
```

**门禁聚合规则**：
- 非交易日 / 非开盘前后时段 → `outside_hours`（不做交易判定，直接返回）
- 交易时段内：三个维度全部通过 → `tradable`；任一维度有阻断项 → `not_ready`，并把每个阻断项以 `{维度, 对象, 原因}` 列入 `blockers`
- 任一子检查超时/异常 → 该子项判失败（保守拦截，绝不因"查不到"而放行）

整体数据流：

```
配置加载 → 三维度线程池并发检查 → 汇总 blockers → 生成门禁快照
       → 内存 + JSON 持久化（复用现有 preopen/store）→ 前端展示
```

---

## 3. 维度一：基础业务信息检查（bis）

bis 服务（基础信息服务，`10.242.184.51:9050`）持有交易所需的主数据与业务开关，并在每日开盘前执行**初始化任务**（结转、RDI 导入、持仓初始化等）。本维度确认"bis 自身健康且初始化已完成"。

### 3.1 检查项

| # | 检查项 | 数据来源 | 通过标准 | 状态 |
|---|---|---|---|---|
| 1 | bis 服务健康 | `GET :9050/actuator/health` | `status: UP`，关键组件 db/consul/clientConfigServer 均为 UP | ✅ 已实现（现有 preopen） |
| 2a | 交易日历 | 现有 calendar 模块 + bis carryover 的节假日表 | 当日为交易日（银行间市场） | ✅ 已实现 |
| 2b | 产品开关 | bis 配置（`init-bond`/`init-swap`/`init-repo` 等） | 各产品分类的初始化开关正常 | ⚠️ 需确认实际配置值 |
| 3 | **bis 每日初始化任务** | `GET /v1/base_init/list`（bis 自带的初始化结果查询 API） | 全部必需任务的 `taskStatus` 为 `2`（成功） | ✅ API 已确认存在 |

### 3.2 bis 每日初始化任务清单（从 bis 源码 `InitTaskConstant.java` 确认）

bis 每天开盘前需要跑完以下任务，全部成功才能确认基础信息就绪：

| 任务 ID | 任务名称 | 执行时机 | 说明 |
|---|---|---|---|
| `10` | 结转任务（CarryOver） | 前一日日终自动 | 将前一日行情/成交/债券信息/节假日等数据结转至当日表。涉及 **Bond/Swap/Standard/Repo/Lend/StandardIRS** 六个产品分类，共 80+ 张表的结转 |
| `20` | RDI 文件导入任务 | 每日自动 | 从 CFETS 导入 Reference Data Interface 文件（债券信息、成员信息、节假日、ABS 信息、XBond 可交易券等），入库到对应业务表 |
| `30` | 重置序列号任务 | 每日开盘前 | 重置报单/报价的流水号序列（`B_CLIENT_ORDER_ID`、`XBOND_MD_REQ_ID` 等） |
| `60` | 日终持仓统计 | 前一日日终 | 统计前一日日终持仓数据 |
| `70` | 日初持仓初始化 | 每日开盘前 | 基于日终持仓初始化当日可用持仓 |
| `80` | 债券成交利差计算 | 每日自动 | 计算债券成交与 IRS 的利差数据 |

**bis 涉及的产品分类（可配置开关）：**

| category_code | 产品线 | 配置开关 |
|---|---|---|
| `3` | BOND 债券 | `init-bond` |
| `5` | SWAP 利率互换 | `init-swap` |
| `8` | STANDARD 标债远期 | `init-standard` |
| `9` | REPO 质押式回购 | `init-repo` |
| `10` | LEND 债券借贷 | `init-lend` |
| `1` | CREDIT_LENDING 信用拆借 | `init-creditLending` |
| `11` | STANDARD_IRS 标准利率互换 | `init-standard-irs` |

### 3.3 RDI 文件导入详情（任务 20 的核心内容）

RDI（Reference Data Interface）是 CFETS 下发的参考数据文件，由 bis 的 `RdiImportHelper` 自动下载、解析、入库。从源码确认的文件类型：

| 文件前缀 / 标识 | 导入目标表 | 内容 |
|---|---|---|
| —（RDI 标准接口） | `T_BOND_BASIS_INFO` | 基础债券信息 |
| —（RDI 标准接口） | `T_BANK_PARTY_INFO` | 本币银行间成员信息 |
| —（RDI 标准接口） | `T_XBOND_INFO` | X-Bond 可交易债券信息 |
| —（RDI 标准接口） | `T_BANK_CONTACT_INFO` | 银行间交易成员通讯录 |
| —（RDI 标准接口） | `T_TRADE_HOLIDAYS` | 交易节假日 |
| —（RDI 标准接口） | `T_SETTLE_HOLIDAYS` | 结算节假日 |
| —（RDI 标准接口） | `T_ABS_INFO` | 资产支持证券信息 |
| —（RDI 标准接口） | `T_ABS_RATING` | 资产支持证券信用评级 |
| —（RDI 标准接口） | `T_IRS_INFO` / `T_IRS_CONTARCT_INFO` | 利率互换合约信息 |
| —（RDI 标准接口） | `T_STANDARD_IRS_INFO` | 标准利率互换信息 |
| —（RDI 标准接口） | `T_PRE_ISSUE_BOND_INFO` | 预发行债券信息 |
| `BDPR_BOSH_EOD-DATA_` | 中债估值表 | 中债估值数据 |
| `CNBD_CPT-DATA_` | 中债登曲线估值 | 中债登曲线估值 |
| — | `T_BOND_PORTFOLIO` | 投组信息文件 |
| — | `T_CB_ESTIMATE` | 久期数据 |
| 信用债可押券库 | 回购信用债可押券 | 质押式回购信用债可押券信息 |
| — | STP 文件 | Straight Through Processing 文件 |

### 3.4 判定逻辑

1. **bis actuator UP** → 服务可达（已有，继续保留）
2. **calendar 确认交易日** → 非交易日直接 `outside_hours`（已有）
3. **`GET /v1/base_init/list`** → 从 bis API 获取当日 taskList + stepList，检查：
   - 全部任务的 `taskStatus == "2"`（成功）
   - 任一任务 `taskStatus == "-1"`（失败）→ 阻断，附带 `errorMsg`
   - 任一任务 `taskStatus == "0"`（未执行）或 `"1"`（执行中）→ 阻断，原因写明具体任务名
4. 步骤级检查（stepList）：`stepStatus == "0"`（失败）的步骤 → 阻断，附带 `resMsg` + `errorMsg`

> **数据获取方式**：优先调用 bis 的 HTTP API（`GET :9050/v1/base_init/list`），bis 不可用时回退直接查 `T_INIT_TASK` 表（需确认 AIOps 数据库是否有权限访问 bis 的 schema）。

---

## 4. 维度二：核心服务就绪检查（commons / front / risk）

iQuant 除 bis 外还有三个交易核心服务，各带 Spring Boot Actuator。本维度确认这些服务本身及其依赖组件（db/consul/clientConfigServer）健康。

### 4.1 检查项

| 服务 | 主机 | actuator 端口 | 说明 |
|---|---|---|---|
| commons | `10.242.184.49` | `:9600` | 通用服务/公共能力 |
| front | `10.242.184.49` | `:9640` | **大前台**（直连 CFETS 的交易前端） |
| risk | `10.242.184.49` | `:9610` | 风控服务 |

> **注意**：front 服务是大前台，其 actuator 健康是本维度的一部分。大前台与 CFETS 之间的**通道连通性**由维度三独立检查，不在本维度范围内。

### 4.2 判定逻辑

- `GET /actuator/health` → `status: UP` 且关键组件 db/consul/clientConfigServer 均为 UP → 通过
- `status: DOWN` → 阻断
- 组件级降级（如 consul 不可达但 db 正常）→ `degraded`，记录但按保守策略阻断（降级状态下交易有风险）
- HTTP 超时/不可达 → 该服务判 `down`，阻断

> ✅ **本维度已实现**。当前 `checks.py` 中的 `run_preopen()` 已对四个服务（bis/commons/front/risk）做 actuator 并发健康检查，维度一新增的 bis init task 检查在此基础上扩展 bis 部分。

### 4.3 配置（已有，无需改动）

当前 [iquant_preopen.yaml.example](../../../config/iquant_preopen.yaml.example) 中的 targets 已覆盖全部四个服务，维度二直接复用。
---

## 5. 维度三：交易通道检查（本方案重点）

### 5.1 "交易通道"是什么

交易通道是**本系统到交易所撮合主机之间的整条报盘链路**。一条订单的报文要依次经过：

```
交易员/策略 → 交易前置（登录、权限、CA 签名）
            → 交易网关 / 报盘机（会话保持、报文收发、断线重连）
            → 交易所撮合主机（CK 撮合、保证金/合约校验）
```

"通道可用"不是简单的"网络通"，而是四个层面都成立：**链路连通 → 已认证登录 → 会话有效 → 日志中存在 session 建立成功的证据**。
不同市场是**相互独立的通道**，需要分别检查（如 SGE 通道、SHFE 通道、银行间通道），每条通道独立判定。

### 5.2 为什么不能只看"登录状态"或"端口通不通"

- 端口能连上，只说明主机活着，不代表报盘服务可用；
- 显示"已登录"，不代表会话没失效、证书没过期、撮合端能正常响应；
- **禁止通过交易通道发送任何请求（含只读查询）来做连通性验证**——生产通道上发单/查询均有风险，不可作为日常检查手段；
- 通道连通的证据应来自**各通道前置机/网关自身日志**中的 session 建立成功记录。

因此检查采用**四层递进**，并以第 4 层"前置机/网关日志证据采集"作为黄金判据。

### 5.3 通道清单

iQuant 系统对接三个交易市场，对应三条相互独立的交易通道：

| 通道 | 对接市场 | 连接方式 | 前置/网关 |
|---|---|---|---|
| **CFETS 通道** | 中国外汇交易中心（银行间外汇/本币） | 大前台直连 | front 服务（`:9640`），大前台前置机 |
| **SGE 通道** | 上海黄金交易所（上金所） | SGE 网关/报盘机 | `SgeSignHttpHandle` / `SgeExchFileServiceImpl` 所在网关 |
| **SHFE 通道** | 上海期货交易所（上期所） | SHFE 网关/报盘机 | `ShfeExchFileServiceImpl` 所在网关 |

> **注意**：大前台（front 服务）唯一直连的外部市场是 CFETS，SGE/SHFE 通过各自独立的网关对接，不走大前台。三条通道都需要在开盘前检查，每条通道独立判定。

### 5.4 四层检查逻辑

#### 第 1 层：网络连通性（网络层，快速排障）

- 对每条通道的前置/网关主机端口做 TCP 连通探测（带超时，建议 2s）
- 结合核心服务 actuator 中 `discoveryComposite` 及下游依赖状态
- 不通 → 直接判该通道失败，原因定位到"网络/端口不可达"

#### 第 2 层：认证与登录状态（会话层）

| 检查项 | 数据来源 | 说明 |
|---|---|---|
| 登录状态 | 各通道前置/网关的会话状态接口或会话状态表 | 是否已登录、登录时间、会话号/token 是否有效 |
| 权限 | 交易前置权限校验 | 交易员/席位是否具备对应市场报盘权限 |
| CA 签名/证书 | 各通道签名服务（如 `SgeSignHttpHandle` 等） | 签名服务可用、证书未过期（对应"签名方式异常""获取签名数据失败"） |
| 席位状态 | 席位/会员主数据 | 本方席位 `member_id` 状态正常，会员资格有效 |

#### 第 3 层：网关状态与心跳（佐证层）

- 读取各通道交易网关的连接状态、**最近一次心跳时间**、通道状态码、断线重连记录
- 心跳超时或存在"认证失败/连接重置"类报错 → 通道判异常
- 对应已有线索："同步交易所合约失败，请检查交易网关"、"查询委托请求等待回调失败"

#### 第 4 层：前置机/网关日志证据采集（日志层，黄金标准，决定最终结论）

> **设计原则：不发请求，只看日志。**通道是否真正连通，由各通道前置机/网关自身运行时日志中的 session 建立成功记录来证明。

**数据源**：各通道前置机/网关的运行时日志（由现有 `iquant_log` 采集体系通过 SFTP 拉取）。

**采集方式**：在现有技术报错日志采集通道（[iquant_log.yaml.example](../../../config/iquant_log.yaml.example)）上扩展，新增对前置机/网关 `runtime.log` / `application.log` 的 **INFO 级别** session 连接成功日志的采集（当前仅采集 ERROR 级别）。

**关键日志匹配模式**（以各通道实际日志格式为准，以下为候选）：

| 通道 | 日志来源 | 典型关键字 |
|---|---|---|
| CFETS | 大前台 front 服务日志 | `session established` / `会话建立成功` / `CFETS login success` |
| SGE | SGE 网关日志 | `SGE session connected` / `上金所连接成功` / `网关登录成功` |
| SHFE | SHFE 网关日志 | `SHFE session connected` / `上期所连接成功` / `网关登录成功` |

**判定标准**：

- 在最近一个时间窗口内（如最近 5 分钟），该通道前置机/网关日志中出现 **session 建立成功** 的记录 → 该通道真正连通，通过
- 日志中无 session 成功记录、或出现 `session disconnected` / `连接断开` / `重连失败` 等断开类日志 → 该通道失败，按日志信息定位环节
- 每条通道独立判定，全部通过本维度才通过

> 关键原则：**前置机/网关日志中的 session 成功记录是"通道连通"的最终证据**。前 3 层都正常但日志中无 session 成功记录，仍判该通道不可用（说明链路存在隐性故障）；反之日志中有 session 成功记录即可确认通道可用。整个过程不向任何生产通道发送请求。

### 5.5 通道检查输出

每条通道输出：`{通道标识, 对接市场, 网络状态, 登录状态, 证书状态, 最近心跳, 最近session日志时间, session状态, 失败原因}`。

任一必需通道失败 → 阻断，例如：
- "CFETS 通道：大前台日志中无近期 session 建立记录（网关 10.242.x.x 端口可达，最近 session 日志为 08:32:15 的 `disconnected`，疑似 CFETS 链路断开）"
- "SGE 通道：SGE 网关证书已过期，日志显示 `认证失败：certificate expired`"
- "SHFE 通道：SHFE 网关心跳超时，日志中最近 session 记录为 07:55:00，之后持续 `重连失败`"

---

## 6. 结果模型与接口设计

### 6.1 门禁快照（在现有 preopen 快照上演进）

```json
{
  "status": "ok",
  "checked_at": "2026-12-08T08:50:00",
  "calendar": { "is_trading_day": true, "session": "pre_open" },
  "preopen_state": "tradable",
  "dimensions": {
    "bis_init": { "state": "pass", "tasks": {"10":"2","20":"2","30":"2","70":"2"}, "rdi_tables": 17 },
    "core_services": { "state": "pass", "services": ["commons","front","risk"] },
    "trade_channels": { "state": "pass", "channels": ["CFETS", "SGE", "SHFE"] }
  },
  "blockers": [],
  "services": []
}
```

### 6.2 接口（复用现有路由，保持前端兼容）

- `GET /v1/iquant/preopen/status?refresh=true`：触发一次完整就绪检查
- 内部把 `run_preopen` 替换为三维度编排；非 refresh 仍读最新快照
- 调度任务沿用 `check_time`（默认 08:50），交易日自动执行，非交易日跳过

---

## 7. 工程落地规划

### 7.1 模块与文件

| 文件 | 职责 |
|---|---|
| `iquant/preopen/checks.py` | 三维度编排 + 门禁聚合（并发、超时、异常隔离）。维度二已实现 |
| `iquant/preopen/base_info.py`（新增） | 维度一：bis init task 检查（调用 `/v1/base_init/list`，判定任务/步骤状态） |
| `iquant/preopen/channel.py`（新增） | 维度三：通道四层检查 + 日志证据采集 |
| `iquant/client.py` | 复用鉴权与请求封装 |
| `iquant/log_collector.py`（需扩展） | 现有日志采集，新增 INFO 级别 session 关键字采集 |
| `config/iquant_preopen.yaml` | 维度一 init task 配置、通道清单、必需标记、超时阈值 |
| `tests/unit/test_iquant_preopen.py` | 维度一 bis init task 判定单测 + 维度三通道判定单测 |
| 前端 `preopen` 页面 | 展示门禁结论 + 三维度明细 + blockers |

### 7.2 并发与超时（防止再次超时）

- 三维度之间、同维度各对象之间全部用 `ThreadPoolExecutor` 并发
- 单次探测独立超时：TCP 2s、HTTP 3~5s；**整轮耗时上限 ≈ 最慢的单个子检查**，目标 ≤ 10s
- 每个子检查内部捕获异常并转为该对象失败，不允许异常冒泡拖垮整轮

### 7.3 配置示例（结构）

```yaml
enabled: true
check_time: "08:50"

# ---- 维度一：bis 初始化任务 ----
bis_init:
  api: "http://10.242.184.51:9050/v1/base_init/list"
  required_tasks:            # taskId 及对应任务名（从 bis 源码 InitTaskConstant.java 确认）
    - { task_id: "10", name: "结转任务",       required: true }
    - { task_id: "20", name: "RDI文件导入任务", required: true }
    - { task_id: "30", name: "重置序列号任务",  required: true }
    - { task_id: "60", name: "日终持仓统计",   required: false }  # 前一日执行，缺失告警不阻断
    - { task_id: "70", name: "日初持仓初始化",  required: true }
    - { task_id: "80", name: "债券成交利差计算", required: false }

# ---- 维度三：交易通道 ----
channels:
  - { id: CFETS, market: CFETS, gateway_host: 10.242.x.x, log_source: front }
  - { id: SGE,   market: SGE,   gateway_host: 10.242.x.x, log_source: sge_gateway }
  - { id: SHFE,  market: SHFE,  gateway_host: 10.242.x.x, log_source: shfe_gateway }

# ---- 通用参数 ----
timeouts: { tcp: 2, http: 5, sftp: 10 }
session_log_window_minutes: 5
```

---

## 8. 待确认事项清单（调研阶段逐项落地）

> 以下为代码实现前必须向业务/网关负责人确认的内容。#1/#2 已从 bis 源码确认大半，剩余为口径确认；#3-#5 为通道相关。

| # | 待确认项 | 阻塞维度 | 阻塞程度 | 确认对象 |
|---|---|---|---|---|
| 1 | bis `T_INIT_TASK` 表是否在 AIOps 只读账号可访问的 schema 中（当前已知 API `GET /v1/base_init/list`，DB 直查作为兜底） | 维度一 | 🟡 API 可用则无阻塞 | bis 负责人 / DBA |
| 2 | `taskStatus` 的 `-1`（失败）是否在所有任务类型中含义一致；每个 `taskId` 下 `stepId` 的完整枚举 | 维度一 | 🟡 已从源码确认 6 个 taskId，stepId 需在测试环境跑一次看数据 | 测试环境验证 / bis 负责人 |
| 3 | 各通道前置/网关日志的真实路径与 session 成功/断开关键字格式 | 维度三 | 🔴 阻塞 channel.py 第4层 | 网关/运维负责人 |
| 4 | 各通道心跳/会话状态查询接口（若有） | 维度三 | 🟡 阻塞 channel.py 第2/3层 | 网关/前置机负责人 |
| 5 | CA 证书有效期与 SGE 签名服务（`SgeSignHttpHandle`）状态查询方式 | 维度三 | 🟡 阻塞 channel.py 第2层 SGE 通道 | 安全/网关负责人 |

**已从 bis 源码确认、无需再问的内容：**
- ✅ bis 每日初始化任务的 taskId 枚举（10/20/30/60/70/80）及对应任务名
- ✅ RDI 文件导入的目标表清单（T_BOND_BASIS_INFO 等 17 张表）
- ✅ bis API 端点 `GET /v1/base_init/list` 的返回结构（taskList + stepList）
- ✅ 交易日历与市场时段（calendar 模块已实现）

---

## 9. 开发排期建议与验收标准

### 9.1 排期（建议）

| 阶段 | 内容 | 依赖 |
|---|---|---|
| 第 1 步 | 完成第 8 节调研，确认 #1/#2（bis init task 口径）和 #3-#5（通道日志信息） | 网关/bis/运维负责人 |
| 第 2 步 | 实现维度一 bis init task 检查（`base_info.py`）——调用 `/v1/base_init/list`，判定 task/step 状态 | 依赖 #1、#2 调研结果 |
| 第 3 步 | 实现维度三通道日志证据采集（`channel.py`）——四层递进，log_collector 扩展 INFO 级别 | 依赖 #3、#4、#5 调研结果 |
| 第 4 步 | 三维度门禁聚合、配置化、前端联调、全量回归 | 前三步完成 |

### 9.2 验收标准

1. 交易日开盘前执行检查，整轮耗时 ≤ 10s，无超时
2. 人为制造故障（bis init task 失败、停网关、证书过期）时，门禁能准确判 `not_ready` 并定位到具体卡点
3. 全部条件满足时稳定输出 `tradable`，重复执行结果一致
4. 所有探测均为只读，不产生任何真实委托或业务数据变更
5. 新增单测覆盖各维度判定与异常分支，全量测试通过、无回归
