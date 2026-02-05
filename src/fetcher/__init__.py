"""
数据获取模块

负责从Umami API获取数据，包括缓存和错误处理。
"""

from .client import UmamiClient

__all__ = ["UmamiClient"]
