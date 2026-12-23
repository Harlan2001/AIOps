# -*- coding: utf-8 -*-
"""数据访问与本地游标管理。

- readonly：业务库快照、参数绑定和查询范围检查；
- file_lock：跨进程互斥，防止同时写同一采集游标；

- connection：独立、受管控的写连接（与引擎只读 query 隔离）；
- diag_repo：诊断日志的领域仓储（指纹去重、落库、后续查询/标注）；
- persist：best-effort 落库门面，供 service 调用，失败不阻断诊断。
"""
