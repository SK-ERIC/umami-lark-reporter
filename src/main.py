#!/usr/bin/env python3
"""
Umami Reporter CLI - 命令行入口点
"""

import asyncio
import logging
import sys
from pathlib import Path

import structlog
import uvloop
from omegaconf import OmegaConf

from .config.settings import Settings
from .scheduler.reporter import ReportScheduler

# 配置结构化日志
logging.basicConfig(
    format="%(message)s",
    stream=sys.stdout,
    level=logging.INFO,
)

structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="%Y-%m-%d %H:%M:%S"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.dev.ConsoleRenderer(colors=True)
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    wrapper_class=structlog.stdlib.BoundLogger,
    cache_logger_on_first_use=True,
)

# 强制将标准日志也重定向到 structlog
import logging
handler = logging.StreamHandler(sys.stdout)
root_logger = logging.getLogger()
for h in root_logger.handlers[:]:
    root_logger.removeHandler(h)
root_logger.addHandler(handler)
root_logger.setLevel(logging.INFO)
# 禁用 httpx 的 verbose 日志，只保留基本的
logging.getLogger("httpx").setLevel(logging.WARNING)

logger = structlog.get_logger()


async def async_main():
    """异步主函数入口点"""
    try:
        # 加载配置
        config_path = Path("config.yaml")
        if not config_path.exists():
            logger.error("配置文件不存在", config_path=str(config_path))
            sys.exit(1)
            
        # 注册环境变量解析器 (支持 ${env:VAR} 语法)
        try:
            import os
            OmegaConf.register_new_resolver("env", lambda x: os.getenv(x, ""), replace=True)
        except:
            pass
            
        raw_config = OmegaConf.load(config_path)
        # 解析环境变量并转换为字典
        config_dict = OmegaConf.to_container(raw_config, resolve=True)
        settings = Settings.model_validate(config_dict)
        
        logger.info("Umami Reporter 启动", version="0.1.0")
        
        # 创建调度器
        scheduler = ReportScheduler(settings)
        
        # 注册所有启用的报告任务
        for report_config in settings.reports:
            if report_config.enabled:
                scheduler.register_report(report_config)
        
        # 启动调度器
        await scheduler.start()
        
        # 启动简易 HTTP 服务器用于健康检查和手动触发
        async def handle_http(reader, writer):
            data = await reader.read(1024)
            message = data.decode()
            path = "/"
            if message:
                lines = message.splitlines()
                if lines:
                    request_line = lines[0]
                    parts = request_line.split()
                    if len(parts) >= 2:
                        path = parts[1]

            status_code = "200 OK"
            response_body = '{"status": "ok"}'
            
            if path.startswith("/trigger/"):
                report_name = path.replace("/trigger/", "")
                success = await scheduler.trigger_now(report_name)
                if success:
                    response_body = f'{{"status": "triggered", "report": "{report_name}"}}'
                else:
                    response_body = f'{{"status": "error", "message": "Report {report_name} not found"}}'
                    status_code = "404 Not Found"
            elif path == "/health":
                response_body = '{"status": "healthy"}'
            else:
                response_body = '{"status": "not_found"}'
                status_code = "404 Not Found"

            response = (
                f"HTTP/1.1 {status_code}\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(response_body)}\r\n"
                f"Connection: close\r\n"
                f"\r\n"
                f"{response_body}"
            )
            writer.write(response.encode())
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle_http, "0.0.0.0", 8080)
        logger.info("HTTP 服务启动", port=8080)
        
        # 保持运行，等待信号
        stop_event = asyncio.Event()
        
        # 处理信号
        loop = asyncio.get_running_loop()
        if sys.platform != "win32":
            import signal
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, stop_event.set)
        
        try:
            await stop_event.wait()
        except KeyboardInterrupt:
            logger.info("收到中断信号")
        finally:
            server.close()
            await server.wait_closed()
            await scheduler.shutdown()
            logger.info("Umami Reporter 已关闭")
            
    except Exception as e:
        logger.exception("启动失败", error=str(e))
        sys.exit(1)


def main():
    """主程序入口"""
    if sys.platform != "win32":
        uvloop.install()
    
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
