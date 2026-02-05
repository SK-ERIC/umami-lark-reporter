"""
飞书消息推送器

封装飞书webhook API，支持卡片消息推送和错误处理。
"""

import asyncio
import base64
import hmac
import hashlib
import time
from typing import List, Optional, Dict, Any

import httpx
from structlog import get_logger
from tenacity import retry, stop_after_attempt, wait_fixed


logger = get_logger(__name__)


def verify_lark_signature(timestamp: str, sign: str, secret: str, body: str) -> bool:
    """验证飞书webhook签名"""
    if not secret:
        return True
        
    string_to_sign = f"{timestamp}\n{secret}"
    h = hmac.new(
        string_to_sign.encode('utf-8'),
        body.encode('utf-8'),
        digestmod=hashlib.sha256
    )
    generated_sign = base64.b64encode(h.digest()).decode('utf-8')
    return generated_sign == sign


class LarkPusher:
    """飞书消息推送器
    
    支持单个和批量消息推送，包含错误处理和重试机制。
    """
    
    def __init__(self, webhook_url: str, secret: Optional[str] = None, timeout: int = 10):
        self.webhook = webhook_url
        self.secret = secret
        self.timeout = timeout
        self._session: Optional[httpx.AsyncClient] = None
        
    async def __aenter__(self):
        """异步上下文管理器入口"""
        self._session = httpx.AsyncClient(timeout=self.timeout)
        return self
        
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """异步上下文管理器退出"""
        if self._session:
            await self._session.aclose()
    
    @property
    def session(self) -> httpx.AsyncClient:
        """获取HTTP会话"""
        if self._session is None:
            raise RuntimeError("Pusher not initialized. Use async with context.")
        return self._session
    
    def _generate_signature(self, body: str) -> Dict[str, str]:
        """生成签名headers"""
        if not self.secret:
            return {}
            
        timestamp = str(int(time.time()))
        string_to_sign = f"{timestamp}\n{self.secret}"
        h = hmac.new(
            string_to_sign.encode('utf-8'),
            body.encode('utf-8'),
            digestmod=hashlib.sha256
        )
        sign = h.hexdigest()
        
        return {
            "X-Lark-Request-Timestamp": timestamp,
            "X-Lark-Request-Signature": sign
        }
    
    @retry(
        stop=stop_after_attempt(3),
        wait=wait_fixed(2),
        reraise=True
    )
    async def send_card(self, card_data: Dict[Any, Any], log=None) -> bool:
        """发送卡片消息"""
        if not log:
            log = logger
            
        headers = {
            "Content-Type": "application/json"
        }
        
        # 添加签名（如果配置了密钥）
        import json
        body = json.dumps(card_data, ensure_ascii=False)
        if self.secret:
            sign_headers = self._generate_signature(body)
            headers.update(sign_headers)
        
        try:
            response = await self.session.post(
                self.webhook,
                headers=headers,
                content=body
            )
            
            if response.status_code == 200:
                result = response.json()
                if result.get("code") == 0 or result.get("StatusCode") == 0:
                    log.info(
                        "消息发送成功",
                        webhook=self.webhook,
                        size=len(body)
                    )
                    return True
                else:
                    error_msg = f"飞书返回错误: code={result.get('code')}, msg={result.get('msg')}"
                    log.error("消息发送失败", code=result.get("code"), msg=result.get("msg"))
                    raise Exception(error_msg)
            else:
                error_msg = f"HTTP请求失败: {response.status_code}, {response.text}"
                log.error("HTTP请求失败", status_code=response.status_code, response=response.text)
                raise Exception(error_msg)
                
        except httpx.RequestError as e:
            log.error("请求错误", error=str(e))
            raise
        except Exception as e:
            log.exception(
                "发送消息时发生异常",
                error=str(e),
                card_data=str(card_data)[:500]
            )
            raise
    
    async def send_batch(
        self, 
        card_data: Dict[Any, Any], 
        targets: List[str],
        max_concurrent: int = 5
    ) -> Dict[str, bool]:
        """批量发送到多个webhook"""
        semaphore = asyncio.Semaphore(max_concurrent)
        
        async def send_to_target(target_url: str) -> tuple[str, bool]:
            async with semaphore:
                pusher = LarkPusher(target_url, self.secret, self.timeout)
                async with pusher:
                    return target_url, await pusher.send_card(card_data)
        
        tasks = [send_to_target(target) for target in targets]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # 处理结果
        result_dict = {}
        for result in results:
            if isinstance(result, Exception):
                logger.exception("批量发送异常", error=str(result))
            else:
                url, success = result
                result_dict[url] = success
                
        success_count = sum(result_dict.values())
        logger.info(
            "批量发送完成",
            total=len(targets),
            success=success_count,
            failed=len(targets) - success_count
        )
        
        return result_dict
    
    async def test_webhook(self) -> bool:
        """测试webhook连接"""
        test_message = {
            "msg_type": "text",
            "content": {
                "text": "🤖 Umami Reporter - Webhook测试消息"
            }
        }
        
        try:
            return await self.send_card(test_message)
        except Exception as e:
            logger.warning("Webhook测试失败", error=str(e))
            return False


__all__ = ["LarkPusher", "verify_lark_signature"]
