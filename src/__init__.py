"""
umami-lark-reporter - Umami Data Analytics Automation System

System for automatically generating Umami website analytics reports and sending to Lark groups.

Key features:
- Multiple report types (daily/weekly/monthly)
- Flexible scheduling system with cron expressions
- Beautiful Lark card templates
- Automatic data fetching and processing
- Comprehensive error handling and monitoring
"""

__version__ = "0.1.0"
__author__ = "Your Name"
__email__ = "your.email@example.com"

from .config.settings import Settings
from .scheduler.reporter import ReportScheduler
from .fetcher.client import UmamiClient
from .renderer.builder import CardBuilder
from .pusher.lark import LarkPusher
from .pusher.alert import AlertPusher, AlertLevel, AlertType, AlertTemplates

__all__ = [
    "Settings",
    "ReportScheduler",
    "UmamiClient",
    "CardBuilder",
    "LarkPusher",
    "AlertPusher",
    "AlertLevel", 
    "AlertType",
    "AlertTemplates",
]
