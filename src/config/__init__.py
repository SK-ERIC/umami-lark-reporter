"""
配置系统模块

负责管理应用程序配置，支持YAML/JSON格式配置文件的加载和验证。
"""

from .settings import Settings, ReportConfig

__all__ = ["Settings", "ReportConfig"]
