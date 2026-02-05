"""
报告调度器

使用APScheduler管理定时任务，支持cron表达式和时区管理。
"""

import asyncio
from typing import Dict, Any, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from structlog import get_logger

from ..config.settings import Settings, ReportConfig
from ..pusher.alert import AlertPusher, AlertTemplates, AlertLevel, AlertType
from ..fetcher.client import UmamiClient
from ..renderer.builder import CardBuilder
from ..pusher.lark import LarkPusher


logger = get_logger(__name__)


class ReportContext:
    """报告执行上下文，用于全链路追踪"""
    def __init__(self, trace_id: str, report_name: str):
        self.trace_id = trace_id
        self.report_name = report_name
        self.start_time = __import__('time').time()


class ReportScheduler:
    """报告调度器
    
    负责管理所有报告任务的生命周期和执行。
    """
    
    def __init__(self, settings: Settings):
        self.settings = settings
        self.scheduler = AsyncIOScheduler(timezone=settings.system.timezone)
        self.jobs: Dict[str, object] = {}
        self.alert_pusher: Optional[AlertPusher] = None
        
    def register_report(self, report_config: ReportConfig) -> None:
        """注册报告任务"""
        try:
            # 使用 from_crontab 解析标准 cron 表达式
            trigger = CronTrigger.from_crontab(
                report_config.cron,
                timezone=self.settings.system.timezone
            )
                
            job = self.scheduler.add_job(
                func=self._execute_report,
                trigger=trigger,
                id=report_config.name,
                args=[report_config],
                replace_existing=True,
                misfire_grace_time=3600,
            )
            self.jobs[report_config.name] = job
            
            # 安全获取下一次运行时间
            next_run = "Unknown"
            if hasattr(job, 'next_run_time') and job.next_run_time:
                next_run = str(job.next_run_time)
            
            logger.info(
                "注册报告任务成功",
                name=report_config.name,
                cron=report_config.cron,
                next_run=next_run
            )
        except Exception as e:
            logger.error(
                "注册报告任务失败",
                name=report_config.name,
                cron=report_config.cron,
                error=str(e)
            )
            # 如果注册失败，不抛出异常，让其他任务继续，但这里我们会看到日志
        
    async def _execute_report(self, config: ReportConfig, trace_id: Optional[str] = None):
        """执行报告生成与推送 (带全链路追踪)"""
        # 生成或使用已有的追踪ID
        if not trace_id:
            import uuid
            trace_id = str(uuid.uuid4())[:8]
            
        ctx = ReportContext(trace_id, config.name)
        log = logger.bind(trace_id=ctx.trace_id, report=ctx.report_name)
        
        log.info("开始执行报告任务", websites_count=len(config.website_ids))
        
        try:
            # 1. 计算时间范围
            import datetime
            import pytz
            tz = pytz.timezone(self.settings.system.timezone)
            now = datetime.datetime.now(tz)
            
            # 默认统计上一周期
            if config.type == "daily":
                # 昨天整天 (00:00:00 - 23:59:59)
                yesterday = now - datetime.timedelta(days=1)
                start_dt = yesterday.replace(hour=0, minute=0, second=0, microsecond=0)
                end_dt = yesterday.replace(hour=23, minute=59, second=59, microsecond=999)
                date_label = f"{start_dt.strftime('%Y-%m-%d')} 00:00 ~ 23:59"
            elif config.type == "weekly":
                # 上周 (周一到周日)
                days_since_monday = now.weekday()
                last_sunday = now - datetime.timedelta(days=days_since_monday + 1)
                last_monday = last_sunday - datetime.timedelta(days=6)
                start_dt = last_monday.replace(hour=0, minute=0, second=0, microsecond=0)
                end_dt = last_sunday.replace(hour=23, minute=59, second=59, microsecond=999)
                date_label = f"{start_dt.strftime('%Y-%m-%d')} ~ {end_dt.strftime('%Y-%m-%d')}"
            else: # monthly
                # 上个月
                first_of_this_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                last_day_of_last_month = first_of_this_month - datetime.timedelta(seconds=1)
                start_dt = last_day_of_last_month.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                end_dt = last_day_of_last_month
                date_label = f"{start_dt.strftime('%Y-%m-%d')} ~ {end_dt.strftime('%Y-%m-%d')}"

            start_at = int(start_dt.timestamp() * 1000)
            end_at = int(end_dt.timestamp() * 1000)
            generated_at = now.strftime('%Y-%m-%d %H:%M:%S')
                
            # 准备构建器
            builder = CardBuilder()
            
            # 2. 遍历所有网站获取数据并推送
            async with UmamiClient(self.settings.umami) as client:
                for website_id in config.website_ids:
                    try:
                        log.info("正在获取网站数据", website_id=website_id)
                        
                        # 获取网站基本信息
                        website_info = {}
                        try:
                            # 传入 trace_id 供底层 client 记录
                            website_info = await client._request("GET", f"websites/{website_id}")
                        except Exception as e:
                            log.warning("无法获取网站基本信息", website_id=website_id, error=str(e))
                        
                        website_name = website_info.get("name", f"网站 ({website_id[:8]})")
                        
                        # 获取统计数据
                        stats_raw = await client.get_website_stats(website_id, start_at, end_at)
                        log.debug("Umami 原始统计数据", website_id=website_id, stats=stats_raw)
                        
                        # 解析核心数据 (如果是新版 Umami，stats 直接就是数据；如果是旧版，可能在 data 字段)
                        stats = stats_raw.get("data", stats_raw) if isinstance(stats_raw, dict) else stats_raw
                        comparison = stats.get("comparison", {})

                        def get_val(data, key):
                            item = data.get(key, 0)
                            if isinstance(item, dict):
                                return item.get("value", 0)
                            return item

                        # 获取当前值
                        pv = get_val(stats, "pageviews")
                        uv = get_val(stats, "visitors")
                        visits = get_val(stats, "visits")
                        bounces = get_val(stats, "bounces")
                        totaltime = get_val(stats, "totaltime") if "totaltime" in stats else get_val(stats, "total_time")
                        
                        # 获取对比值
                        prev_pv = get_val(comparison, "pageviews")
                        prev_uv = get_val(comparison, "visitors") if "visitors" in comparison else get_val(comparison, "uv")
                        prev_visits = get_val(comparison, "visits")
                        prev_bounces = get_val(comparison, "bounces")
                        prev_totaltime = get_val(comparison, "totaltime") if "totaltime" in comparison else get_val(comparison, "total_time")

                        # 计算当前比例指标 (以 visits 为分母)
                        bounce_rate = (bounces / max(visits, 1)) * 100
                        avg_duration = (totaltime / max(visits, 1))
                        
                        # 计算对比比例指标
                        prev_bounce_rate = (prev_bounces / max(prev_visits, 1)) * 100
                        prev_avg_duration = (prev_totaltime / max(prev_visits, 1))

                        # 计算变化率函数
                        def get_change_info(curr, prev, reverse=False):
                            if prev == 0:
                                if curr > 0: return "100", "↑", "green" if not reverse else "red"
                                return "0", "", "grey"
                            
                            change = ((curr - prev) / prev) * 100
                            is_positive = change > 0
                            arrow = "↑" if is_positive else ("↓" if change < 0 else "")
                            # 对于跳出率，降低(negative)是绿色
                            color = "green" if (is_positive ^ reverse) else ("red" if abs(change) >= 0.1 else "grey")
                            return f"{abs(change):.0f}", arrow, color

                        pv_change, pv_arrow, pv_color = get_change_info(pv, prev_pv)
                        uv_change, uv_arrow, uv_color = get_change_info(uv, prev_uv)
                        visits_change, visits_arrow, visits_color = get_change_info(visits, prev_visits)
                        br_change, br_arrow, br_color = get_change_info(bounce_rate, prev_bounce_rate, reverse=True)
                        dur_change, dur_arrow, dur_color = get_change_info(avg_duration, prev_avg_duration)
                        
                        # 获取热门页面、引荐来源、浏览器、地域等详细数据 (周报/月报需要)
                        top_pages_md = "暂无数据"
                        referrers_md = "暂无数据"
                        top_browsers_md = "暂无数据"
                        top_os_md = "暂无数据"
                        top_devices_md = "暂无数据"
                        top_countries_md = "暂无数据"
                        
                        if config.type in ["weekly", "monthly"]:
                            try:
                                # 并发获取各类详细指标 (UmamiClient 已由于 Semaphore 限制并发，所以这里安全)
                                pages_task = client.get_top_pages(website_id, start_at, end_at, limit=5)
                                referrers_task = client.get_referrers(website_id, start_at, end_at, limit=5)
                                browsers_task = client.get_top_browsers(website_id, start_at, end_at, limit=5)
                                os_task = client.get_top_os(website_id, start_at, end_at, limit=5)
                                devices_task = client.get_top_devices(website_id, start_at, end_at, limit=5)
                                countries_task = client.get_top_countries(website_id, start_at, end_at, limit=5)
                                
                                results = await asyncio.gather(
                                    pages_task, referrers_task, browsers_task, os_task, devices_task, countries_task,
                                    return_exceptions=True
                                )
                                
                                def fmt_list(data):
                                    if isinstance(data, Exception) or not data: return "暂无数据"
                                    return "\n".join([f"{i+1}. {p['x']} ({p['y']:,})" for i, p in enumerate(data)])

                                top_pages_md = fmt_list(results[0])
                                referrers_md = fmt_list(results[1])
                                top_browsers_md = fmt_list(results[2])
                                top_os_md = fmt_list(results[3])
                                top_devices_md = fmt_list(results[4])
                                top_countries_md = fmt_list(results[5])
                                    
                            except Exception as e:
                                log.warning("获取详细数据全量失败", error=str(e))

                        metrics_data = {
                            "trace_id": ctx.trace_id,
                            "pv": f"{pv:,}",
                            "uv": f"{uv:,}",
                            "visits": f"{visits:,}",
                            "pv_change": pv_change,
                            "pv_arrow": pv_arrow,
                            "pv_color": pv_color,
                            "uv_change": uv_change,
                            "uv_arrow": uv_arrow,
                            "uv_color": uv_color,
                            "visits_change": visits_change,
                            "visits_arrow": visits_arrow,
                            "visits_color": visits_color,
                            "bounce_rate": f"{bounce_rate:.1f}",
                            "bounce_rate_change": br_change,
                            "br_arrow": br_arrow,
                            "br_color": br_color,
                            "avg_duration": f"{avg_duration:.0f}",
                            "avg_duration_change": dur_change,
                            "dur_arrow": dur_arrow,
                            "dur_color": dur_color,
                            "date_range": date_label,
                            "website_name": website_name,
                            "generated_at": generated_at,
                            "top_pages_md": top_pages_md,
                            "referrers_md": referrers_md,
                            "top_browsers_md": top_browsers_md,
                            "top_os_md": top_os_md,
                            "top_devices_md": top_devices_md,
                            "top_countries_md": top_countries_md
                        }
                        
                        # 3. 生成卡片
                        card_data = await builder.build_card(config.card_template, metrics_data, config)
                        
                        # 4. 推送到飞书
                        async with LarkPusher(config.lark_webhook) as pusher:
                            # 传入 log 实例以保持 trace_id 追踪
                            await pusher.send_card(card_data, log=log)
                            
                        duration = __import__('time').time() - ctx.start_time
                        log.info("网站报告发送成功", website_id=website_id, website_name=website_name, duration=f"{duration:.2f}s")
                        
                    except Exception as e:
                        log.error("单个网站报告处理失败", website_id=website_id, error=str(e))
                        if self.alert_pusher:
                            await self.alert_pusher.record_error(f"website_failed:{website_id}")
            
            log.info("报告任务全部执行完成")
            
        except Exception as e:
            log.exception("报告任务执行中发生严重错误", error=str(e))
            
            # 发送全局告警
            if self.alert_pusher:
                level, alert_type, title, content, details = AlertTemplates.report_failure(
                    config.name,
                    str(e),
                    {
                        "website_ids": config.website_ids,
                        "cron": config.cron
                    }
                )
                await self.alert_pusher.send_alert(level, alert_type, title, content, details)
                await self.alert_pusher.record_error("report_task_critical_failure")

    async def trigger_now(self, report_name: str) -> bool:
        """手动触发报告"""
        # 查找配置
        report_config = next((r for r in self.settings.reports if r.name == report_name), None)
        if not report_config:
            logger.error("手动触发失败：未找到报告配置", name=report_name)
            return False
            
        import uuid
        trace_id = str(uuid.uuid4())[:8]
        logger.info("手动触发报告执行", name=report_name, trace_id=trace_id)
        asyncio.create_task(self._execute_report(report_config, trace_id=trace_id))
        return True
    
    async def _health_check_loop(self):
        """健康检查循环"""
        if not self.alert_pusher:
            return
            
        while True:
            try:
                await asyncio.sleep(self.settings.monitoring.health_check_interval)
                health_status = await self.alert_pusher.health_check()
                
                if health_status["status"] == "unhealthy":
                    level, alert_type, title, content, details = (
                        AlertLevel.WARNING,
                        AlertType.HEALTH_CHECK_FAILED,
                        "健康检查失败",
                        "系统健康检查检测到异常",
                        health_status
                    )
                    await self.alert_pusher.send_alert(level, alert_type, title, content, details)
                    
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.exception("健康检查循环出错", error=str(e))
    
    async def start(self):
        """启动调度器"""
        # 初始化并进入告警推送器
        if self.settings.monitoring.alert_webhook:
            self.alert_pusher = AlertPusher(self.settings.monitoring)
            await self.alert_pusher.__aenter__()
            asyncio.create_task(self._health_check_loop())
        
        self.scheduler.start()
        logger.info(
            "调度器启动",
            timezone=self.settings.system.timezone,
            jobs=list(self.jobs.keys()),
            alerting_enabled=self.alert_pusher is not None
        )
        
    async def shutdown(self):
        """关闭调度器"""
        self.scheduler.shutdown()
        if self.alert_pusher:
            await self.alert_pusher.__aexit__(None, None, None)
        logger.info("调度器关闭")
    
    def get_status(self) -> Dict[str, Any]:
        """获取调度器状态"""
        return {
            "active_jobs": len(self.jobs),
            "job_names": list(self.jobs.keys()),
            "alerting_enabled": self.alert_pusher is not None,
            "error_count": self.alert_pusher.error_count if self.alert_pusher else 0
        }


__all__ = ["ReportScheduler"]
