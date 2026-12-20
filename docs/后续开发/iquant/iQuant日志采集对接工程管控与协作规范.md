# iQuant 运行日志采集对接 · 工程管控与协作规范

---

## 1. 目标与范围

### 1.1 目标
把 iQuant 技术报错（运行日志中的 ERROR / 异常）纳入统一实时监控，达到与 Dimple 一致的闭环能力：

1. SSH 无 agent 拉取各服务 `runtime.log` 的增量；
2. 解析 ERROR 事件、异常类名与堆栈，按确定性规则归类；
3. 走统一规则引擎，命中 runbook 给出**证据**与**处理建议（action）**；
4. 未归类异常保留真实低置信度，可升级 LLM；
5. 结果落库并出现在统一实时页，支持增量、不重复、断点续传。

### 1.2 范围边界
| 类别 | 数量 | 本期是否处理 |
|---|---|---|
| A. `runtime.log`（标准 logback） | 33（28 运行 / 5 未运行） | **是，本规范对象** |
| B. systemd journal 服务 | 4 | 否，后续单独立项（需 journalctl 通道） |
| C. 其他形态（量化平台目录 / stderr / 自定义日志） | 25 | 否，格式不统一，后续逐个评估 |

> 5 个未运行服务仍要登记配置，但不阻塞验收；联调时以"历史文件可解析"为准。

---

## 2. 共同认知

1. **统一拉模式**：定时（默认 5 分钟）经 SFTP 拉文件增量，不在对方机器装 agent、不直连对方数据库。
2. **格式已验证统一**：33 个 `runtime.log` 同属一套 logback `VAR_LOG_PATTERN`（10 段方括号：时间/profile/app/pid/线程/user/trace/span/uri/级别，后接 `%logger %L :%msg`，堆栈并入事件）。已从 fiims-risk、fiims-clear、ceres-api 源码交叉确认，**解析器无需按服务改写**。
3. **复用而非新建**：`log_parser`（解析/归类/指纹）、规则引擎、LLM、落库与统一实时页全部复用既有能力，本期只做"多服务/多机器"扩展与内容补全。
4. **记录自动入页**：`source` 以 `iquant_` 开头即满足实时页与固收（FICC）过滤条件，前端无需改动。
5. **滚动规则**：当前 `runtime.log`，归档 `runtime.<日期>.<序号>.log`，按天 + 大小滚动，保留 10 天。

---

## 3. 目标架构与多服务配置

### 3.1 模块职责
```
backend/src/ai_ops/iquant/
  client.py        业务接口客户端（既有，本期不动）
  collector.py     业务告警采集 + 进程锁（既有，本期不动）
  ssh_client.py    单台服务器 SFTP 只读客户端（按需小改：连接复用）
  log_parser.py    纯函数：切事件/解析/归类/渲染/指纹（已通用，原则上不动）
  log_collector.py 主流程：多 target 调度、增量、去重、诊断落库（本期重点改造）
backend/src/ai_ops/assets/rules/
  iquant_log_errors.yaml        技术报错类型注册表（本期按需增补）
  runbooks/rb_iquant_log_*.yaml 各类型 runbook（本期内容补全）
```

### 3.2 多服务配置 schema
现有配置是"单 host + 扁平 files"，无法支撑跨机器。统一改为 **defaults + targets** 结构：

```yaml
enabled: true
defaults:                 # 全局默认，target 可覆盖
  port: 22
  username: admin
  timeout: 10
  interval_minutes: 5
  include_levels: [ERROR]
  max_bytes_per_run: 2000000
targets:
  - name: fiims-risk              # 唯一标识，用于 cursor 与日志
    host: 10.242.184.49
    service_name: fiims-risk
    files:
      - /home/admin/app/ceres_fiims_risk/logs/risk/runtime.log
  - name: fiims-clear
    host: 10.242.184.49           # 同 host 多服务复用一个 SSH 连接
    service_name: fiims-clear
    files:
      - /home/admin/app/ceres_fiims_clear/logs/clear/runtime.log
```

约定：
- **同一 host 只建立一个 `SshLogClient`**，遍历该 host 下全部 target 后统一关闭；
- 口令/私钥优先走环境变量（`AIOPS_IQUANT_LOG_*`），yaml 不写明文；
- 每个 target 必须可在《盘点清单》中找到对应路径，**禁止臆造路径**；
- 旧扁平配置提供一次性迁移，迁移后删除旧写法，不长期双轨。

### 3.3 游标状态隔离
- cursor 主键粒度：`host + "|" + file_path`（而非仅文件路径），保证多机器同名文件互不覆盖；
- 指纹按 `(inode, fingerprint)` 分代：logrotate 换 inode 后同内容事件允许重新诊断，同 inode 内重复轮询去重；
- 单文件诊断失败不推进 offset，下轮整段重读，已成功条目靠指纹跳过。

---

## 4. 统一开发规范

### 4.1 命名规范
| 对象 | 规则 | 示例 |
|---|---|---|
| 类型 id | `iquant_log_<语义小写下划线>` | `iquant_log_npe` |
| runbook id | 与类型 id 同名替换为 `rb_` 前缀 | `rb_iquant_log_npe` |
| 记录 source | 已归类用类型 id；未归类固定 `iquant_log_unclassified` | — |
| target name | 服务语义名，小写连字符 | `fiims-risk` |

### 4.2 置信度与去重红线
- **禁止写死统一置信度**；
- 统一走 `rule_confidence()`：精确命中 → 1.0；同义/模糊 → 0.8/0.6；无类型或证据不足 → 0.4；
- `self_evidence: true` 且来源以 `iquant` 开头者，引擎置 `primary_evidence_ok=True`、`evidence_complete=True`；
- 未归类不强行匹配，`source=iquant_log_unclassified`，文本含「未识别技术异常」，规则不命中 → 0.4，可走 LLM。

### 4.3 runbook 编写与补充规范（证据必须可追溯）

> **总原则：先取证、后下笔；无代码依据不写结论。** 每一条 `root` / `action` 都必须能回指到 iQuant 源码位置或 KB 知识卡，禁止只看异常类名望文生义、禁止凭通用经验脑补根因。

#### 4.3.1 证据来源与优先级

| 优先级 | 证据来源 | 能回答什么 | 在 runbook 中的角色 |
|---|---|---|---|
| 1 | **日志事件本身（直接证据）** | 异常类名、首行消息、完整堆栈（含 `Caused by`）、抛出类与行号、线程、traceId、uri | 确定是哪类错、从哪个类哪一行抛出 |
| 2 | **iQuant 源码（根因依据）** | `throw` 抛出点、错误码枚举、try-catch 包装、日志打印点、下游调用、配置 | 根因描述与处置动作的**唯一权威来源** |
| 3 | **KB 知识库（交叉验证/补充）** | 代码来源、日志锚点、分支化处置、只读 SQL、必备事实 | 辅助定位、补充处置，不替代代码 |

取证顺序固定为：**日志锚点 → 代码抛出点 → 错误码/枚举 → catch 包装链 → 配置 → KB 交叉验证**。当 KB 与当前分支代码不一致时，**一律以代码为准**。

#### 4.3.2 源码、清单与 KB 的位置

**源码根（注意有两层同名目录）：**

```
55环境分支最新源码_20261124
├─ 仓库源码\<repo>__<branch>__<commit>.zip   # 31 个源码包
├─ 源码对应清单.json                          # 服务 ↔ 源码包映射（packages / services）
├─ README.txt / SHA256SUMS.txt
```

- 每个 zip 内的 `SOURCE-PROVENANCE.json` 记录仓库地址、分支、commit、适用服务；包内**不含 `.git`**，需先解压再检索。
- **服务 → 源码包定位三步**：① 由日志 `app` 段或服务名，在清单 `services[]` 中按 `name` 找到该服务；② 取其 `package` 字段，或在 `packages[]` 中按 `archive_relative` 找到 zip；③ 解压后按堆栈里的类名与行号定位代码。
- 对 `source_status = 缺少 Git 仓库地址` 的 14 个服务，**本期不臆造根因**，在 runbook/登记表标注"待补源码"，拿到源码后再写。
- **KB 入口**：`KnowledgeClient`（`backend/src/ai_ops/kb/client.py`），纯本地 BM25、离线、可静默降级；便捷方法 `diagnose_card(中文症状, table=None)`，不可用时返回 `None`，不阻断主流程。

#### 4.3.3 代码取证六要素

| # | 取证要素 | 找什么 | 推荐检索词 | 落到 runbook 的哪里 |
|---|---|---|---|---|
| 1 | 异常抛出点 | `throw new XxxException(错误码, 消息)` | `throw new` | `root` 语义、注册表 `keywords` |
| 2 | 异常类与错误码 | `AppException`/`BusinessException` 定义、`CommonCode`/`ErrorCode` 常量或枚举 | `CommonCode`、`ErrorCode`、`enum`、`class .*Exception` | 错误码含义，**直接引用、不自行翻译** |
| 3 | catch 与异常包装 | `catch (… e)`、`throw new XxxException(e)` | `catch (`、`Caused by` | 辨别真实首因，不把包装异常当根因 |
| 4 | 日志打印点 | `log.error(...)` / `logger.error(...)` 模板 | `log.error`、`.error(` | 对齐日志消息与 `keywords`、KB 锚点 |
| 5 | 下游调用 | `@FeignClient`、`RestTemplate`/Feign、目标 URL | `FeignClient`、`RestTemplate`、`http` | timeout/connect/downstream 的下游对象 |
| 6 | 配置 | `application*.yml` / `bootstrap*.yml` 中数据源、连接池、redis、mq、host、超时 | `datasource`、`pool`、`timeout`、`url` | db_pool/timeout/connect 类根因 |

- 检索工具：优先用 Grep 工具 / IDE 全局搜索，范围限定 `src/main`，排除 `src/test`；PowerShell 可用 `Select-String`。
- 真实示例（fiims-risk）：代码中 `throw new AppException(CommonCode.FAILED, "外部成交编号：…未找到对应的交易！！")`，而 `CommonCode` 中 `FAILED = 100002`——**消息文案与错误码都直接取自代码，不另造措辞**。

#### 4.3.4 如何结合 KB 知识库

- **检索键用中文症状**：取日志消息里的中文业务短语（`KnowledgeClient._clean_symptom` 会自动剥离英文、数字、占位符），**不要用数字错误码**检索（两套编码体系不一致）。
- 知识卡字段用法：

| 字段 | 内容 | 编写时怎么用 |
|---|---|---|
| `sources` | repository/path/symbol/revision | 直接给出代码位置，按图索骥；并核对 `revision` 与当前 commit 是否一致 |
| `log_context` | template/search_anchor/level/logger | 反查日志打印点，确认 `keywords` 与锚点 |
| `branches` | when_all/exclude_when/next_checks/actions | 分支化处置；action 含 allowed_when/forbidden_when/side_effects/verification/rollback_boundary |
| `readonly_queries` | purpose/table/dialect/sql/interpretation | 只读 SQL，**默认不自动执行**，留作未来开放库访问后的 `steps` 素材 |
| `required_facts` | 下结论前必须满足的事实 | 作为 `root` 成立的前置核对项 |

- 规则：KB 命中必须回 `sources` 核对代码；版本不一致以代码为准；`available()=False` 时不阻断，纯代码取证即可；只读 SQL 不自动执行、不写入会被引擎自动跑的步骤。

#### 4.3.5 两类 runbook 与字段写法

- **A 类：自带证据（self_evidence，本期 9 类技术报错）**——证据就在日志堆栈，`steps: []`。
- **B 类：查库/查下游增强型（未来）**——`steps` 非空，结构对齐 Dimple。

| 字段 | 硬性要求 |
|---|---|
| `id` | `rb_iquant_log_<语义小写下划线>`，与注册表 `type_id` 一一对应 |
| `title` | 与代码/错误码语义一致，不生造名称 |
| `steps` | A 类必须为 `[]`；B 类 `type` 仅可用引擎支持的 `sql_check`/`sql_query`，SQL 必须**只读、`:param` 占位**，禁止写死值或任何写操作 |
| `default.root` | 必填，含具体证据与占位符，结论能回指代码，不写空话 |
| `default.action` | ≥ 2 条、可执行，按"立即止血 / 根因修复 / 验证"组织；变更类动作要写验证方式与回滚边界；禁止"请联系管理员"式无信息量建议 |
| 占位符 | 仅可使用解析器实际产出字段（如 `{exception}`/`{thread}`/`{trade_date}`），禁止引用不存在的占位符 |
| 文件头注释 | 写明报错形态、代码来源（repo/path/symbol/分支 commit）、证据类型，便于评审追溯 |

样板对照：A 类见 `rb_iquant_log_npe.yaml`（短、`steps: []`）；B 类带步骤写法见 Dimple 的 `rb_contract_state.yaml`（`sql_check`/`sql_query` + `on_fail` + `default`）。

#### 4.3.6 新增 / 补充 runbook 标准流程

1. 取一个**代表性真实事件**（异常类 + 首行消息 + 完整堆栈）；
2. 定位服务，查 `源码对应清单.json`，解压对应源码包；
3. 按堆栈类名行号，并搜 `throw`/`catch`/`log.error`，定位抛出点与真实首因；
4. 查错误码枚举确认含义，不自行翻译；
5. 查 `application*.yml` 确认数据源/下游/超时配置；
6. （可选）用中文症状查 KB，取 `sources`/`branches` 交叉验证、补充处置；
7. 按 §4.3.5 字段规范写 runbook，文件头登记代码来源；
8. 同步注册表 `iquant_log_errors.yaml`（`type_id`/`keywords`/`self_evidence`/`err_codes`）；
9. 补单测并跑全量回归，再提交评审。

#### 4.3.7 证据可追溯评审 checklist

- [ ] 每条 `root` 断言都能回指代码（path/行号/symbol）或 KB 卡片；
- [ ] 异常类名、错误码、消息措辞与代码一致，无自行翻译/臆测；
- [ ] 已核对 `Caused by` 首因，未把包装异常当根因；
- [ ] `action` 可执行、含验证方式，无空话；
- [ ] 占位符均为解析器实际产出字段；
- [ ] `self_evidence` 与 `steps: []` 一致；若有 steps，SQL 全为只读、参数化；
- [ ] KB `revision` 与当前分支一致，否则已以代码为准；
- [ ] 注册表与 runbook 一一对应、无悬空/未引用 runbook；
- [ ] 单测与全量回归通过；正文无硬编码 IP/账号/口令/绝对路径。

#### 4.3.8 版本绑定与复核

- runbook 与代码版本绑定：文件头必须标注分支与 commit（取自 `SOURCE-PROVENANCE.json`）；
- 代码升级或分支变更后，相关 runbook **必须复核**才能继续使用；
- 环境特定信息（IP、账号、口令、绝对路径）一律不写进 runbook 正文，统一走配置与环境变量。

### 4.4 异常隔离
- 单 target / 单文件的连接、读取、诊断、落库异常只记 `errors` 并隔离，不影响其他 target 与调度器；
- 底层异常统一收敛为 `SshLogError`，不向主流程泄漏 paramiko/网络异常；
- 所有关键路径用结构化日志记录，便于事后排查。

---

## 5. 分工方案

按"层"切分，**不按服务数量平分**：内容层（runbook / 注册表 / targets / 内容测试）由一人独立完成，框架层（其余全部）由另一人完成，避免两人同时改同一核心文件产生冲突。

### 5.1 内容负责

| 交付物 | 路径 |
|---|---|
| 33 个 runbook | `backend/src/ai_ops/assets/rules/runbooks/rb_iquant_log_*.yaml` |
| 技术报错类型注册表 | `backend/src/ai_ops/assets/rules/iquant_log_errors.yaml` |
| 33 服务 targets 配置 | `config/iquant_log.yaml`（模板 `*.example`） |
| 内容 / 解析测试 | `tests/unit/` 下解析、归类、runbook 完整性用例 |

编写须遵循 §4.3，证据回指代码与 KB，不臆造。

### 5.2 框架负责

- 冻结并维护配置 schema、记录结构、cursor/指纹契约（§3、§6）；
- 多 target 主流程、连接复用、SSH 客户端、调度接入等核心代码（`backend/src/ai_ops/iquant/*.py`、`scheduler/`、`config.py`、`rules_store.py` 等）；
- 框架级测试、全量回归与最终验收；共用文件（如 `pyproject.toml`）统一由 A 修改。
