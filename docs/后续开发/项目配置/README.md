# 项目配置与接入

[后续开发](../README.md) · [项目接入与运维指引](AIOps项目接入与运维指引.md) · [监控覆盖与联调范围](iQuant与Dimple平台微服务监控覆盖汇报.md) · [Dimple 知识库集成](知识库集成说明.md)

## 启动与配置查找顺序

1. 先查[仓库说明](../../../README.md)和[启动脚本](../../../start.ps1)，确认进程使用的工作区、环境及功能开关。
2. 默认读取项目根目录的 [config](../../../config/)。若设置了 `AIOPS_CONFIG_DIR`，按该目录查找。文件名去掉 `.example` 后才是运行配置。支持的字段可由环境变量覆盖，实际映射见[配置加载器](../../../backend/src/ai_ops/config.py)和[路径解析](../../../backend/src/ai_ops/paths.py)。
3. 调试前核对采集、模型升级、定时任务和写入开关。API 启动可能调度采集任务，健康检查可能探测数据库。离线测试应使用隔离的配置与状态目录，关闭真实调度和外部连接。

## 配置入口

| 范围 | 模板或实现 | 维护要点 |
|---|---|---|
| 业务取数和历史诊断 | [db](../../../config/db.yaml.example) · [store](../../../config/store.yaml.example) | 保留原有 GaussDB 连接与诊断日志开关。拟建 MySQL 应用库见[数据库方案](../AIOps智能体数据库设计方案.md) |
| Dimple、iQuant 采集 | [dimple](../../../config/dimple.yaml.example) · [iquant](../../../config/iquant.yaml.example) | 核对平台、环境、账号权限和轮询范围 |
| iQuant 日志 | [iquant_log](../../../config/iquant_log.yaml.example) | 核对服务、文件、归档、读取上限与游标目录 |
| 主动探测与盘前检查 | [iquant_probe](../../../config/iquant_probe.yaml.example) · [iquant_preopen](../../../config/iquant_preopen.yaml.example) | 查看缓存与立即探测分开，后者可能访问外部服务 |
| 巡检调度 | [schedule](../../../config/schedule.yaml.example) · [调度器](../../../backend/src/ai_ops/scheduler/runner.py) | 巡检与各平台采集单独启用，关闭巡检不会自动关闭其他任务 |
| 知识库和模型 | [kb](../../../config/kb.yaml.example) · [llm](../../../config/llm.yaml.example) | 先核对资源路径、部署授权和模型可用性 |

## 盘前检查配置核对

将获授权的环境文件放在 `config/iquant_preopen.yaml`，覆盖前保留本机备份。仓库只维护[无密码、默认关闭的示例](../../../config/iquant_preopen.yaml.example)。更新配置后在下一次后端启动时核对调度注册情况。

- 检查时间为 08:50。服务目标包括 bis、commons、front 和 risk。
- BIS 当日必需任务为 20、30、70。跨交易日任务不作为开盘前置条件。
- CFETS 使用 `channels[].sessions` 描述心跳会话。IPD 交易会话必需，MKT 行情会话可选。旧的关键字匹配与历史时间窗口不能替代实时心跳。
- 查询 `GET /v1/iquant/preopen/status` 只读取快照。主动刷新会触发实际探测，确认环境和授权后再执行。配置解析通过仅说明结构可用，不能据此判断可交易。

<a id="readonly"></a>
## iQuant 专项只读配置

`iquant_bis_db`、`iquant_risk_db` 和 `iquant_core_db` 的读取入口分别见 [BIS 取证](../../../backend/src/ai_ops/iquant/bis_evidence.py)、[风控快照](../../../backend/src/ai_ops/iquant/risk_snapshot_evidence.py)和[核心服务快照](../../../backend/src/ai_ops/iquant/iquant_core_db.py)。仓库当前没有对应的三份示例模板。现场使用时按授权范围配置独立只读账号，核对环境与业务键，缺少权限时保留证据缺口。

实际连接值、密钥和本地接入清单不放进文档。当前工作区内部资料位置为 `var/reference/AIOps环境接入清单.md` 和 `var/reference/iquant/2026-11-24/`。
