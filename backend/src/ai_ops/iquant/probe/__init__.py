# -*- coding: utf-8 -*-
"""iQuant 服务状态主动探测包。

覆盖三类"主动探测"能力，与被动日志采集（iquant.log_collector）相互独立：
  - calendar：交易日历与交易时段判断；
  - probes  ：进程 / 监听端口 / 日志启动标志探测；
  - status  ：初始化状态、health、可交易状态三态判定与快照存储。
"""
