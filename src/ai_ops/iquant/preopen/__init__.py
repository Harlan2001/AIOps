# -*- coding: utf-8 -*-
"""iQuant 开盘前健康检查（bis / commons / front / risk）。

双通道：HTTP 拉取 actuator 健康端点为主，SSH 读取 xxl-job 任务结果并兜底；
输出每服务 health/init 两维状态与全局可交易门禁，不依赖 LLM。
"""
