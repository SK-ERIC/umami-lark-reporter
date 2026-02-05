"""
监控告警推送器

负责发送系统监控告警消息到飞书。
"""

import asyncio
import time
from enum import Enum
from typing import Optional, Dict, Any

import httpx
from structlog import get_logger
from tenacity import retry, stop_after_attempt, wait_fixed

from ..config.settings import MonitoringConfig

logger = get_logger(__name__)


class AlertLevel(str, Enum):
    """告警级别"""
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class AlertType(str, Enum):
    """告警类型"""
    REPORT_FAILURE = "report_failure"
    API_ERROR = "api_error"
    SYSTEM_ERROR = "system_error"
    DATA_ANOMALY = "data_anomaly"
    HEALTH_CHECK_FAILED = "health_check_failed"


class AlertMessage:
    """告警消息"""
    
    def __init__(
        self,
        level: AlertLevel,
        alert_type: AlertType,
        title: str,
        content: str,
        details: Optional[Dict[str, Any]] = None,
        timestamp: Optional[float] = None
    ):
        self.level = level
        self.alert_type = alert_type
        self.title = title
        self.content = content
        self.details = details or {}
        self.timestamp = timestamp or time.time()
    
    def to_lark_message(self) -> Dict[str, Any]:
        """转换为飞书消息格式"""
        level_emoji = {
            AlertLevel.INFO: "ℹ️",
            AlertLevel.WARNING: "⚠️", 
            AlertLevel.ERROR: "❌",
            AlertLevel.CRITICAL: "🚨"
        }
        
        from datetime import datetime
        formatted_time = datetime.fromtimestamp(self.timestamp).strftime('%Y-%m-%d %H:%M:%S')
        
        text = f"""{level_emoji[self.level]} **{self.level.value.upper()}** - {self.title}

{self.content}

**类型**: {self.alert_type.value}
**时间**: {formatted_time}"""
        
        if self.details:
            text += "\n**详情**: "
            for key, value in self.details.items():
                text += f"\n- {key}: {value}"
        
        return {
            "msg_type": "text",
            "content": {
                "text": text
            }
        }


class AlertPusher:
    """告警推送器
    
    负责发送系统告警消息到指定的飞书webhook。
    """
    
    def __init__(self, monitoring_config: MonitoringConfig):
        self.config = monitoring_config
        self._session: Optional[httpx.AsyncClient] = None
        self.alert_history: list = []
        self.error_count = 0
        
    async def __aenter__(self):
        """异步上下文管理器入口"""
        self._session = httpx.AsyncClient(timeout=10)
        return self
        
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """异步上下文管理器退出"""
        if self._session:
            await self._session.aclose()
            
    @property 
    def session(self) -> httpx.AsyncClient:
        """获取HTTP会话"""
        if self._session is None:
            raise RuntimeError("AlertPusher not initialized. Use async with context.")
        return self._session
    
    async def record_error(self, error_type: str):
        """记录错误"""
        self.error_count += 1
        logger.warning("记录错误", error_type=error_type, count=self.error_count)
        
        # 检查是否达到告警阈值
        if self.error_count >= self.config.error_threshold and self.config.alert_webhook:
            await self.send_alert(
                AlertLevel.WARNING,
                AlertType.SYSTEM_ERROR,
                f"系统错误次数达到阈值",
                f"在过去一段时间内，系统错误次数已达到 {self.error_count} 次，超过配置的阈值 {self.config.error_threshold}",
                {"error_type": error_type, "count": self.error_count}
            )
            
    def should_alert(self, alert_type: AlertType) -> bool:
        """检查是否应该发送告警"""
        if not self.config.alert_webhook:
            return False
            
        # 避免重复告警
        recent_alerts = [
            alert for alert in self.alert_history 
            if alert.alert_type == alert_type and 
            time.time() - alert.timestamp < 300  # 5分钟内相同类型告警不重复发送
        ]
        
        return len(recent_alerts) == 0
    
    @retry(
        stop=stop_after_attempt(2),
        wait=wait_fixed(1),
        reraise=False
    )
    async def send_alert(
        self,
        level: AlertLevel,
        alert_type: AlertType,
        title: str,
        content: str,
        details: Optional[Dict[str, Any]] = None
    ) -> bool:
        """发送告警"""
        if not self.config.alert_webhook:
            logger.debug("告警webhook未配置，跳过发送")
            return False
            
        if not self.should_alert(alert_type):
            logger.debug("告警重复，跳过发送", alert_type=alert_type.value)
            return False
            
        alert = AlertMessage(level, alert_type, title, content, details)
        message = alert.to_lark_message()
        
        try:
            response = await self.session.post(
                self.config.alert_webhook,
                json=message
            )
            
            if response.status_code == 200:
                result = response.json()
                if result.get("code") == 0 or result.get("StatusCode") == 0:
                    self.alert_history.append(alert)
                    # 清理过期的告警历史
                    cutoff_time = time.time() - 3600  # 保留1小时
                    self.alert_history = [
                        a for a in self.alert_history 
                        if a.timestamp > cutoff_time
                    ]
                    
                    logger.info(
                        "告警发送成功",
                        level=level.value,
                        alert_type=alert_type.value
                    )
                    return True
                    
            logger.warning(
                "告警发送失败",
                status_code=response.status_code,
                response=response.text[:500]
            )
            
        except Exception as e:
            logger.exception("发送告警时发生异常", error=str(e))
            
        return False
    
    async def health_check(self) -> Dict[str, Any]:
        """健康检查"""
        health_status = {
            "timestamp": time.time(),
            "status": "healthy",
            "checks": {}
        }
        
        # 仅记录日志，不再发送测试消息到飞书
        if self.config.alert_webhook:
            logger.debug("告警服务健康检查", webhook=self.config.alert_webhook[:30] + "...")
            health_status["checks"]["alert_webhook"] = True
        
        return health_status


# 预定义告警模板
class AlertTemplates:
    """告警模板"""
    
    @staticmethod
    def report_failure(report_name: str, error: str, details: Optional[Dict] = None):
        """报告执行失败告警"""
        return AlertLevel.ERROR, AlertType.REPORT_FAILURE, \
               f"报告执行失败 - {report_name}", \
               f"报告 '{report_name}' 执行失败。\n错误: {error}", \
               details
    
    @staticmethod 
    def api_error(api_name: str, error: str, endpoint: str, details: Optional[Dict] = None):
        """API错误告警"""
        return AlertLevel.WARNING, AlertType.API_ERROR, \
               f"API调用失败 - {api_name}", \
               f"API调用失败: {api_name}\n端点: {endpoint}\n错误: {error}", \
               details
    
    @staticmethod
    def data_anomaly(metric: str, expected: Any, actual: Any, change_percent: float):
        """数据异常告警"""
        return AlertLevel.WARNING, AlertType.DATA_ANOMALY, \
               f"数据异常 - {metric}", \
               f"检测到数据异常:\n指标: {metric}\n变化幅度: {change_percent:.1f}%", \
               {"expected": expected, "actual": actual, "change_percent": change_percent}


__all__ = ["AlertLevel", "AlertType", "AlertMessage", "AlertPusher", "AlertTemplates"]
