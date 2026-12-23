# -*- coding: utf-8 -*-
"""双平台调度。每项任务独立加载配置，注册失败不影响其他任务和 API 启动。"""
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from ..dimple import collector as dimple_collector
from ..iquant import collector as iquant_collector
from ..iquant import log_collector as iquant_log_collector
from ..iquant.preopen import checks as preopen_checks
from ..iquant.preopen import store as preopen_store
from ..iquant.probe import status as probe_status
from ..iquant.probe import store as probe_store
from . import inspector

_logger = logging.getLogger("ai_ops.scheduler")


def _add_inspection_job(scheduler, svc, cfg):
    job_kwargs = {
        "func": inspector.run_inspection,
        "kwargs": {"svc": svc},
        "max_instances": 1,
        "coalesce": True,
        "id": "aiops_inspection",
        "replace_existing": True,
    }
    cron = (cfg.get("cron") or "").strip()
    if cron:
        scheduler.add_job(trigger=CronTrigger.from_crontab(cron), **job_kwargs)
    else:
        scheduler.add_job(
            trigger="interval",
            minutes=int(cfg.get("interval_minutes") or 120),
            **job_kwargs)


def _add_dimple_job(scheduler, svc, cfg):
    scheduler.add_job(
        func=dimple_collector.run_realtime_collection,
        kwargs={"svc": svc},
        trigger="interval",
        minutes=int(cfg.get("interval_minutes") or 5),
        max_instances=1,
        coalesce=True,
        id="dimple_realtime",
        replace_existing=True)


def _add_iquant_job(scheduler, svc, cfg):
    scheduler.add_job(
        func=iquant_collector.run_realtime_collection,
        kwargs={"svc": svc},
        trigger="interval",
        minutes=int(cfg.get("interval_minutes") or 5),
        max_instances=1,
        coalesce=True,
        id="iquant_realtime",
        replace_existing=True)


def _add_iquant_log_job(scheduler, svc, cfg):
    scheduler.add_job(
        func=iquant_log_collector.run_log_collection,
        kwargs={"svc": svc},
        trigger="interval",
        minutes=int(cfg.get("interval_minutes") or 5),
        max_instances=1,
        coalesce=True,
        id="iquant_log_realtime",
        replace_existing=True)


def _add_iquant_probe_job(scheduler, svc, cfg):
    # 主动探测不依赖 DiagnosticService，job 无 svc 入参；间隔独立于日志采集。
    scheduler.add_job(
        func=probe_store.run_probe_job,
        trigger="interval",
        minutes=int(cfg.get("interval_minutes") or 1),
        max_instances=1,
        coalesce=True,
        id="iquant_probe",
        replace_existing=True)


def _add_iquant_preopen_job(scheduler, svc, cfg):
    # 开盘前检查：按 check_time 每日 cron，job 内部跳过非交易日；无 svc 入参。
    check_time = (cfg.get("check_time") or "08:50").strip()
    hour_str, minute_str = check_time.split(":")
    scheduler.add_job(
        func=preopen_store.run_preopen_scheduled_job,
        trigger=CronTrigger(hour=int(hour_str), minute=int(minute_str)),
        max_instances=1,
        coalesce=True,
        id="iquant_preopen",
        replace_existing=True)


def build_scheduler(svc=None):
    """各任务只读一次启动配置，单项错误只记任务名与错误类型。"""
    jobs = (
        ("aiops_inspection", inspector.load_schedule, _add_inspection_job),
        ("dimple_realtime", dimple_collector.load_dimple_config, _add_dimple_job),
        ("iquant_realtime", iquant_collector.load_iquant_config, _add_iquant_job),
        ("iquant_log_realtime", iquant_log_collector.load_log_config, _add_iquant_log_job),
        ("iquant_probe", probe_status.load_probe_config, _add_iquant_probe_job),
        ("iquant_preopen", preopen_checks.load_preopen_config, _add_iquant_preopen_job),
    )
    scheduler = AsyncIOScheduler()
    from ai_ops.application import access, patrol
    if access.enabled() and patrol.automatic():
        scheduler.add_job(patrol.tick,trigger="interval",seconds=30,id="workspace_patrol",
                          coalesce=True,max_instances=1,replace_existing=True)
    for name, load, register in jobs:
        try:
            cfg = load()
            if cfg.get("enabled", False):
                register(scheduler, svc, cfg)
        except Exception as exc:
            _logger.error("定时任务 %s 注册失败，已跳过（%s）", name, type(exc).__name__)
    return scheduler if scheduler.get_jobs() else None


def start_scheduler(scheduler):
    """启动调度器（需在事件循环内调用）。"""
    if scheduler is None:
        return
    scheduler.start()
    for job in scheduler.get_jobs():
        _logger.info("定时任务已启动：%s（下次触发 %s）", job.id, job.next_run_time)


def shutdown_scheduler(scheduler):
    """关闭调度器；不等待正在执行的任务。"""
    if scheduler is not None and scheduler.running:
        scheduler.shutdown(wait=False)
