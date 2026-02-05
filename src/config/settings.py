"""
应用程序设置和配置模型

使用Pydantic进行配置验证和类型检查。
"""

import os
from typing import List, Optional, Union
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings


class SystemConfig(BaseModel):
    """系统配置"""
    timezone: str = Field(default="Asia/Shanghai", description="时区设置")
    log_level: str = Field(default="INFO", description="日志级别")


class UmamiConfig(BaseModel):
    """Umami API配置"""
    base_url: str = Field(..., description="Umami服务器基础URL")
    api_key: str = Field(..., description="Umami API密钥")
    timeout: int = Field(default=30, description="API请求超时时间（秒）")
    max_retries: int = Field(default=3, description="最大重试次数")
    cache_ttl: int = Field(default=3600, description="缓存TTL（秒）")

    @field_validator("base_url")
    @classmethod
    def validate_base_url(cls, v: str) -> str:
        """验证基础URL格式"""
        parsed = urlparse(v)
        if not parsed.scheme or not parsed.netloc:
            raise ValueError("Invalid base URL format")
        return v.rstrip("/") + "/"

    @field_validator("api_key")
    @classmethod
    def validate_api_key(cls, v: str) -> str:
        """支持环境变量注入"""
        if v.startswith("${ ") and v.endswith(" }"):
            env_var = v[2:-1]
            return os.environ.get(env_var, "")
        elif v.startswith("${") and v.endswith("}"):
            env_var = v[2:-1]
            return os.environ.get(env_var, "")
        return v


class ReportConfig(BaseModel):
    """单个报告配置"""
    name: str = Field(..., description="报告名称")
    type: str = Field(..., description="报告类型: daily/weekly/monthly")
    cron: str = Field(..., description="Cron表达式")
    website_ids: List[str] = Field(..., description="网站ID列表")
    metrics: List[str] = Field(..., description="需要获取的指标")
    card_template: str = Field(..., description="卡片模板名称")
    lark_webhook: str = Field(..., description="飞书webhook URL")
    enabled: bool = Field(default=True, description="是否启用")
    time_range: Optional[dict] = Field(default=None, description="自定义时间范围")
    comparison: Optional[dict] = Field(default=None, description="对比配置")

    @field_validator("type")
    @classmethod
    def validate_report_type(cls, v: str) -> str:
        """验证报告类型"""
        valid_types = ["daily", "weekly", "monthly"]
        if v not in valid_types:
            raise ValueError(f"Invalid report type. Must be one of: {valid_types}")
        return v

    @field_validator("website_ids")
    @classmethod
    def validate_website_ids(cls, v: List[str]) -> List[str]:
        """验证网站ID非空"""
        if not v:
            raise ValueError("website_ids cannot be empty")
        return v

    @field_validator("metrics")
    @classmethod
    def validate_metrics(cls, v: List[str]) -> List[str]:
        """验证指标列表"""
        valid_metrics = [
            "all", "pv", "uv", "bounce_rate", "avg_duration", 
            "top_pages", "referrers", "devices", "trends", "comparison"
        ]
        for metric in v:
            if metric not in valid_metrics:
                raise ValueError(f"Invalid metric: {metric}")
        return v


class RedisConfig(BaseModel):
    """Redis配置"""
    url: Optional[str] = Field(default=None, description="Redis连接URL")
    host: str = Field(default="localhost", description="Redis主机")
    port: int = Field(default=6379, description="Redis端口")
    db: int = Field(default=0, description="Redis数据库")
    password: Optional[str] = Field(default=None, description="Redis密码")

    def get_url(self) -> str:
        """获取Redis连接URL"""
        if self.url:
            return self.url
        base = f"redis://{self.host}:{self.port}/{self.db}"
        if self.password:
            return f"redis://:{self.password}@{self.host}:{self.port}/{self.db}"
        return base


class MonitoringConfig(BaseModel):
    """监控配置"""
    enable_health_check: bool = Field(default=True, description="启用健康检查")
    health_check_interval: int = Field(default=60, description="健康检查间隔（秒）")
    prometheus_enabled: bool = Field(default=False, description="启用Prometheus指标")
    error_threshold: int = Field(default=5, description="错误阈值，触发告警")
    alert_webhook: Optional[str] = Field(default=None, description="告警推送地址")

    @field_validator("alert_webhook")
    @classmethod
    def validate_alert_webhook(cls, v: Optional[str]) -> Optional[str]:
        """支持环境变量注入"""
        if v and v.startswith("${") and v.endswith("}"):
            env_var = v[2:-1]
            return os.environ.get(env_var, "")
        return v


class SecurityConfig(BaseModel):
    """安全配置"""
    webhook_timeout: int = Field(default=10, description="Webhook超时时间")
    verify_signature: bool = Field(default=False, description="是否验证webhook签名")
    allowed_ips: List[str] = Field(default_factory=list, description="允许的IP列表")


class AdvancedConfig(BaseModel):
    """高级配置"""
    max_concurrent_reports: int = Field(default=3, description="最大并发报告数")
    enable_caching: bool = Field(default=True, description="启用缓存")
    cache_ttl_days: int = Field(default=7, description="缓存TTL（天）")
    batch_size: int = Field(default=100, description="批量处理大小")
    request_timeout: int = Field(default=30, description="请求超时时间")
    retry_delay: List[int] = Field(default=[1, 2, 4], description="重试延迟（秒）")


class Settings(BaseSettings):
    """应用程序主要设置"""
    
    # 系统配置
    system: SystemConfig = Field(default_factory=SystemConfig)
    
    # Umami配置
    umami: UmamiConfig
    
    # 报告配置列表
    reports: List[ReportConfig]
    
    # Redis配置（可选）
    redis: Optional[RedisConfig] = Field(default=None)
    
    # 监控配置
    monitoring: MonitoringConfig = Field(default_factory=MonitoringConfig)
    
    # 安全配置
    security: SecurityConfig = Field(default_factory=SecurityConfig)
    
    # 高级配置
    advanced: AdvancedConfig = Field(default_factory=AdvancedConfig)
    
    # 应用元数据
    app_name: str = Field(default="umami-lark-reporter", description="应用名称")
    app_version: str = Field(default="0.1.0", description="应用版本")
    
    model_config = {
        "env_nested_delimiter": ".",
        "env_file": [".env"],
        "env_file_encoding": "utf-8",
        "env_ignore_empty": True,
        "env_prefix": "",
        "extra": "ignore",  # 忽略未声明的环境变量
    }

    @model_validator(mode="after")
    def validate_reports(self) -> "Settings":
        """验证报告配置"""
        if not self.reports:
            raise ValueError("At least one report configuration is required")
        
        # 检查是否有重名的报告
        names = [r.name for r in self.reports]
        if len(names) != len(set(names)):
            raise ValueError("Duplicate report names found")
        
        return self


# 为向后兼容保留的别名
ReportSettings = Settings

__all__ = [
    "Settings", 
    "SystemConfig", 
    "UmamiConfig", 
    "ReportConfig", 
    "RedisConfig",
    "MonitoringConfig",
    "SecurityConfig",
    "AdvancedConfig"
]
