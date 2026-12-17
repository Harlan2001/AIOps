# 后续开发

[文档索引](../README.md) · [项目配置与接入](项目配置/README.md) · [旧文档](../旧文档/README.md)

## 开发主线

| 文档 | 适用场景 |
|---|---|
| [智能体总体开发计划](AIOps智能体总体开发计划.md) | 按 P0 至 P7 查任务、异常分支、批次和验收用例 |
| [后端技术架构与模块分层](AIOps后端技术架构与模块分层设计方案.md#implemented) | 对照当前代码入口和目标分层，确定修改位置 |
| [运行逻辑与决策机制](AIOps智能体运行逻辑与决策机制设计方案.md) | 区分主动询问、监控、模型升级和工具执行 |
| [数据库设计](AIOps智能体数据库设计方案.md) | 查看候选表、写入顺序与迁移边界 |
| [知识库与长期记忆](AIOps知识库与长期记忆设计方案.md) | 理解知识与处理经验的采集、审核、检索及失效 |
| [单包布局决策记录](adr/0001-单包src布局与目录约定.md) | 查阅原始目录决策。当前 Python 源码位于 `backend/src/ai_ops/` |

## iQuant 接入与排查

这些文档记录不同阶段的实现与排查依据。单条诊断的前端交接书保留供核对契约，前端改造继续暂停。候选规则位于 [drafts](iquant/drafts/)，运行时使用[后端规则包](../../backend/src/ai_ops/assets/rules/)。

- [health-check开发方案](iquant/health-check开发方案.md)
- [IQUANT-A类技术异常诊断与Runbook](iquant/IQUANT-A类技术异常诊断与Runbook.md)
- [IQUANT单条诊断两阶段实施与验收交接书](iquant/IQUANT单条诊断两阶段实施与验收交接书.md)
- [IQUANT单条诊断前端展示优化实施与验收交接书](iquant/IQUANT单条诊断前端展示优化实施与验收交接书.md)
- [iQuant实时监控对接开发说明](iquant/iQuant实时监控对接开发说明.md)
- [iQuant实时监控工作逻辑详解](iquant/iQuant实时监控工作逻辑详解.md)
- [iQuant技术日志后续开发方案](iquant/iQuant技术日志后续开发方案.md)
- [iQuant日志采集对接工程管控与协作规范](iquant/iQuant日志采集对接工程管控与协作规范.md)
- [iQuant智能运维排障流程产品文档](iquant/iQuant智能运维排障流程产品文档.md)
- [IQUANT智能运维项目开发指导书](iquant/IQUANT智能运维项目开发指导书.md)
- [iQuant核心微服务报错处理](iquant/iQuant核心微服务报错处理.md)
- [候选异常类型清单_源码普查](iquant/候选异常类型清单_源码普查.md)

## 业务字典与报错样本

GaussDB 表结构清单用于加载期 SQL 校验。调整其位置时应同步修改[清单读取路径](../../backend/src/ai_ops/engine/schema_check.py)，并运行[规则完整性测试](../../backend/tests/unit/test_runbook_integrity.py)。

- [C1_报错结构全量清单](error/C1_报错结构全量清单.md)
- [C2_报错结构全量清单](error/C2_报错结构全量清单.md)
- [GaussDB_dimple_全量表结构与字段含义清单](error/GaussDB_dimple_全量表结构与字段含义清单.md)
- [Java_报错结构全量清单](error/Java_报错结构全量清单.md)
- [业务字典待确认清单](error/业务字典待确认清单.md)
- [训练数据标准化规范与报错类型盘点](error/训练数据标准化规范与报错类型盘点.md)
