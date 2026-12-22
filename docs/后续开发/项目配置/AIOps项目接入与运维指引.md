# AIOps 项目接入说明

## 项目怎么工作

AIOps 接收手动输入的报错、Dimple 的报错和告警、iQuant 的风控事件及微服务日志。它先根据报错找对应的 Runbook，再给出排查步骤。Dimple 的业务规则可以只读查库取证。新增的 iQuant 日志规则主要处理连接超时、文件缺失、数据库异常、依赖数据缺失等技术问题。

诊断结果保存在 GaussDB 的 `dimple.aiops_diag_log`，网页的实时页和历史页从这里读取。默认使用规则诊断，主动开启升级时才可能调用 LLM。

## 环境配置

从仓库根目录的 `config/*.example` 查看配置字段。当前工作区的实际地址、账号、凭据来源和待核验项见本地 `var/reference/AIOps环境接入清单.md`。

开发启动从仓库根目录的 `config/` 读取 YAML，当前进程中受支持的 `AIOPS_*` 环境变量优先。容器通过 Compose 显式传递环境变量并挂载 `config/`。切换环境时核对实际生效的配置和工作账号的权限。

## 常用操作

- **启动项目**。运行 `./start.ps1`，前端打开 `http://127.0.0.1:5173`，API 文档打开 `http://127.0.0.1:8000/docs`。容器默认用 18081 和 18000。
- **查 iQuant 日志**。先在分类 TXT 的 A 段按服务名找服务器和路径。比如 `fiims-risk` 在 `.49`，读取 `/home/admin/app/ceres_fiims_risk/logs/risk/runtime.log`。此前取到的日志片段在本机 `var/local-run/iquant-log-review/`。[分类 TXT](../../../var/reference/iquant/2026-11-24/classify_microsvc_logs_result.txt)
- **用源码查根因**。先在源码包内的 `源码对应清单.json` 找服务对应的仓库，再用日志里的类名、方法和行号定位。现场日志直接确认发生了什么，源码说明触发条件和后续动作。[部署清单](../../../var/reference/iquant/2026-11-24/55环境服务部署清单_20261124.xlsx) · [源码包](../../../var/reference/iquant/2026-11-24/55环境分支最新源码_20261124.zip) · [日志接入规范](../iquant/iQuant日志采集对接工程管控与协作规范.md)

## 改哪里

| 要改什么 | 从哪里看 |
| --- | --- |
| API 和诊断逻辑 | [API](../../../backend/src/ai_ops/api.py) · [应用用例](../../../backend/src/ai_ops/application/) · [服务](../../../backend/src/ai_ops/service.py) · [规则引擎](../../../backend/src/ai_ops/engine/rule_engine.py) |
| Dimple 取数和规则 | [数据库取数](../../../backend/src/ai_ops/engine/error_records.py) · [实时采集](../../../backend/src/ai_ops/dimple/collector.py) · [Dimple 规则](../../../backend/src/ai_ops/assets/rules/errors.yaml) |
| iQuant HTTP 采集 | [客户端](../../../backend/src/ai_ops/iquant/client.py) · [采集器](../../../backend/src/ai_ops/iquant/collector.py) |
| iQuant 技术日志 Runbook | [类型注册表](../../../backend/src/ai_ops/assets/rules/iquant_log_errors.yaml) · [Runbook 目录](../../../backend/src/ai_ops/assets/rules/runbooks/) |
| 调度、结果存储和实时页面 | [调度器](../../../backend/src/ai_ops/scheduler/runner.py) · [结果存储](../../../backend/src/ai_ops/store/diag_repo.py) · [实时页](../../../frontend/src/views/realtime/RealtimeView.vue) |
| 项目配置和部署 | [配置读取](../../../backend/src/ai_ops/config.py) · [本地启动](../../../start.ps1) · [容器配置](../../../docker-compose.yml) |
