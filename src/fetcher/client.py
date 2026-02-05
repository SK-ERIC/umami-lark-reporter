"""
Umami API 客户端

封装Umami HTTP API，提供数据获取和缓存功能。
"""

import asyncio
import time
from typing import Optional, Dict, List, Any
from urllib.parse import urljoin

import httpx
from structlog import get_logger
from tenacity import retry, stop_after_attempt, wait_exponential

from ..config.settings import UmamiConfig


logger = get_logger(__name__)


class UmamiClient:
    """Umami API 客户端
    
    封装Umami REST API，提供一致的异步接口。
    """
    
    def __init__(self, config: UmamiConfig, redis_client=None):
        self.config = config
        self.redis = redis_client
        self._session: Optional[httpx.AsyncClient] = None
        # 频率限制: 50次/15秒 -> 约 3.3次/秒
        # 使用单信号量 + 0.4秒延迟，确保速率控制在 2.5次/秒 左右，留有余地
        self._semaphore = asyncio.Semaphore(1) 
        
    async def __aenter__(self):
        """异步上下文管理器入口"""
        self._session = httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=self.config.timeout,
            headers={
                "x-umami-api-key": self.config.api_key,
                "Content-Type": "application/json",
                "Accept": "application/json"
            }
        )
        return self
        
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """异步上下文管理器退出"""
        if self._session:
            await self._session.aclose()
            
    @property
    def session(self) -> httpx.AsyncClient:
        """获取或创建HTTP会话"""
        if self._session is None:
            raise RuntimeError("Client not initialized. Use async with context.")
        return self._session
    
    @retry(
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, max=10),
        reraise=True
    )
    async def _request(self, method: str, endpoint: str, **kwargs) -> Any:
        """发送HTTP请求 (带频率控制和重试)"""
        url = endpoint.lstrip("/")
        
        async with self._semaphore:
            cache_key = None
            if method.upper() == "GET" and self.redis:
                import json
                params = kwargs.get("params", {})
                cache_key = f"umami:{endpoint}:{hash(frozenset(params.items()))}"
                try:
                    cached = await self.redis.get(cache_key)
                    if cached:
                        logger.debug("缓存命中", endpoint=endpoint)
                        return json.loads(cached)
                except Exception as e:
                    logger.warning("读取缓存失败", error=str(e))
            
            try:
                # 强制延迟以平滑请求速率 (避免突发流量超限)
                await asyncio.sleep(0.4)
                
                response = await self.session.request(method, url, **kwargs)
                
                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After", "5")
                    logger.warning("触发频率限制 (429)", retry_after=retry_after)
                    await asyncio.sleep(int(retry_after))
                    response.raise_for_status() # 触发 tenacity 重试
                
                response.raise_for_status()
                result = response.json()
                
                # 缓存GET请求结果
                if cache_key and self.redis and method.upper() == "GET":
                    import json
                    try:
                        await self.redis.setex(
                            cache_key, 
                            self.config.cache_ttl, 
                            json.dumps(result)
                        )
                    except Exception as e:
                        logger.warning("写入缓存失败", error=str(e))
                    
                return result
                
            except httpx.HTTPStatusError as e:
                logger.warning(
                    "HTTP状态错误",
                    status_code=e.response.status_code,
                    url=url,
                    response=e.response.text[:500]
                )
                raise
            except httpx.RequestError as e:
                logger.warning("请求错误", url=url, error=str(e))
                raise
    
    async def get_website_stats(
        self,
        website_id: str,
        start_at: int,
        end_at: int,
        unit: str = "day"
    ) -> Any:
        """获取网站统计数据"""
        params = {
            "startAt": start_at,
            "endAt": end_at,
            "unit": unit
        }
        return await self._request(
            "GET", 
            f"websites/{website_id}/stats",
            params=params
        )
    
    async def get_pageviews(
        self,
        website_id: str,
        start_at: int,
        end_at: int,
        unit: str = "day",
        url: Optional[str] = None
    ) -> Dict[Any, Any]:
        """获取页面浏览数据"""
        params = {
            "startAt": start_at,
            "endAt": end_at,
            "unit": unit
        }
        if url:
            params["url"] = url
            
        return await self._request(
            "GET",
            f"websites/{website_id}/pageviews",
            params=params
        )
    
    async def get_active_users(self, website_id: str) -> int:
        """获取活跃用户数 (实时)"""
        result = await self._request(
            "GET",
            f"websites/{website_id}/active"
        )
        return result.get("x", 0)
        
    async def get_events(
        self,
        website_id: str,
        start_at: int,
        end_at: int,
        event_name: Optional[str] = None
    ) -> List[Dict[Any, Any]]:
        """获取事件数据"""
        params = {
            "startAt": start_at,
            "endAt": end_at
        }
        if event_name:
            params["eventName"] = event_name
            
        result = await self._request(
            "GET",
            f"websites/{website_id}/events",
            params=params
        )
        return result.get("events", [])
    
    async def get_sessions(
        self,
        website_id: str,
        start_at: int,
        end_at: int,
        metrics: List[str]
    ) -> Dict[Any, Any]:
        """获取会话指标"""
        params = {
            "startAt": start_at,
            "endAt": end_at,
            "metrics": ",".join(metrics)
        }
        
        return await self._request(
            "GET",
            f"websites/{website_id}/sessions",
            params=params
        )
    
    async def get_metrics(
        self,
        website_id: str,
        start_at: int,
        end_at: int,
        metric_type: str,
        limit: int = 10
    ) -> List[Dict[Any, Any]]:
        """获取指定类型的指标数据 (url, referrer, browser, device, country, etc.)"""
        params = {
            "startAt": start_at,
            "endAt": end_at,
            "type": metric_type,
            "limit": limit
        }
        
        result = await self._request(
            "GET",
            f"websites/{website_id}/metrics",
            params=params
        )
        return result if isinstance(result, list) else result.get("data", [])

    async def get_top_pages(self, website_id: str, start_at: int, end_at: int, limit: int = 10) -> List[Dict[Any, Any]]:
        """获取热门页面"""
        return await self.get_metrics(website_id, start_at, end_at, "url", limit)
    
    async def get_referrers(self, website_id: str, start_at: int, end_at: int, limit: int = 10) -> List[Dict[Any, Any]]:
        """获取引荐来源"""
        return await self.get_metrics(website_id, start_at, end_at, "referrer", limit)

    async def get_top_browsers(self, website_id: str, start_at: int, end_at: int, limit: int = 5) -> List[Dict[Any, Any]]:
        """获取热门浏览器"""
        return await self.get_metrics(website_id, start_at, end_at, "browser", limit)

    async def get_top_countries(self, website_id: str, start_at: int, end_at: int, limit: int = 5) -> List[Dict[Any, Any]]:
        """获取热门国家/地区"""
        return await self.get_metrics(website_id, start_at, end_at, "country", limit)

    async def get_top_os(self, website_id: str, start_at: int, end_at: int, limit: int = 5) -> List[Dict[Any, Any]]:
        """获取热门操作系统"""
        return await self.get_metrics(website_id, start_at, end_at, "os", limit)

    async def get_top_devices(self, website_id: str, start_at: int, end_at: int, limit: int = 5) -> List[Dict[Any, Any]]:
        """获取热门设备"""
        return await self.get_metrics(website_id, start_at, end_at, "device", limit)


__all__ = ["UmamiClient"]
