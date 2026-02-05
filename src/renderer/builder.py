"""
卡片构建器

负责根据数据和模板构建飞书卡片消息。
"""

import json
from typing import Dict, Any, List, Optional
from pathlib import Path

from structlog import get_logger

from ..config.settings import ReportConfig

logger = get_logger(__name__)


class CardBuilder:
    """飞书卡片构建器
    
    支持多种模板和动态数据渲染。
    """
    
    def __init__(self, templates_dir: str = "templates"):
        self.templates_dir = Path(templates_dir)
        self._template_cache: Dict[str, Dict[Any, Any]] = {}
        
    def load_template(self, template_name: str) -> Dict[Any, Any]:
        """加载卡片模板"""
        if template_name in self._template_cache:
            return self._template_cache[template_name]
            
        template_path = self.templates_dir / f"{template_name}.json"
        
        # 如果特定模板不存在，尝试加载基础模板
        if not template_path.exists():
            base_template = {
                "msg_type": "interactive",
                "card": {
                    "config": {
                        "wide_screen_mode": True,
                        "enable_forward": True
                    },
                    "header": {
                        "title": {
                            "tag": "plain_text",
                            "content": "📊 Umami数据报告"
                        },
                        "template": "blue"
                    },
                    "elements": []
                }
            }
            logger.warning(
                "模板文件不存在，使用默认模板",
                template_name=template_name,
                path=str(template_path)
            )
            return base_template
        
        try:
            with open(template_path, "r", encoding="utf-8") as f:
                template = json.load(f)
                self._template_cache[template_name] = template
                return template
        except Exception as e:
            logger.exception(
                "加载模板失败",
                template_name=template_name,
                error=str(e)
            )
            raise
    
    def _render_text(self, text: str, variables: Dict[str, Any]) -> str:
        """渲染文本模板"""
        if not isinstance(text, str):
            return str(text)
            
        result = text
        for key, value in variables.items():
            placeholder = f"{{{{{key}}}}}"
            if isinstance(value, (list, dict)):
                value = json.dumps(value, ensure_ascii=False)
            result = result.replace(placeholder, str(value))
            
        return result
    
    def _process_template_section(
        self, section: Any, variables: Dict[str, Any]
    ) -> Any:
        """递归处理模板section"""
        if isinstance(section, dict):
            result = {}
            for key, value in section.items():
                if key == "content" and isinstance(value, str):
                    result[key] = self._render_text(value, variables)
                else:
                    result[key] = self._process_template_section(value, variables)
            return result
        elif isinstance(section, list):
            return [self._process_template_section(item, variables) for item in section]
        elif isinstance(section, str):
            return self._render_text(section, variables)
        else:
            return section
    
    async def build_card(
        self,
        template_name: str,
        data: Dict[str, Any],
        report_config: ReportConfig
    ) -> Dict[Any, Any]:
        """构建飞书卡片"""
        trace_id = data.get("trace_id", "unknown")
        log = logger.bind(trace_id=trace_id, report=report_config.name)
        
        # 加载基础模板
        template = self.load_template(template_name)
        
        # 准备模板variables
        variables = {
            "website_name": data.get("website_name", "网站"),
            "date_range": data.get("date_range", "即时统计"),
            "generated_at": data.get("generated_at", __import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')),
            **data
        }
        
        # 处理template
        card_data = self._process_template_section(template, variables)
        
        # 添加report元数据
        card_data["metadata"] = {
            "report_name": report_config.name,
            "report_type": report_config.type,
            "website_ids": report_config.website_ids,
            "metrics": report_config.metrics,
            "trace_id": trace_id
        }
        
        log.info(
            "卡片构建完成",
            template=template_name,
            metrics_count=len(data)
        )
        
        return card_data
    
    def build_metrics_sections(
        self, metrics_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """构建指标展示sections"""
        sections = []
        
        # PV/UV指标卡片
        if "pv" in metrics_data or "uv" in metrics_data:
            sections.append({
                "tag": "column_set",
                "flex_mode": "bisect",
                "columns": [
                    {
                        "tag": "column",
                        "elements": [
                            {
                                "tag": "div",
                                "text": {
                                    "tag": "lark_md",
                                    "content": f"**👀 浏览量(PV)**\n<font size=6>{metrics_data.get('pv', 0):,}</font>"
                                }
                            }
                        ]
                    },
                    {
                        "tag": "column", 
                        "elements": [
                            {
                                "tag": "div",
                                "text": {
                                    "tag": "lark_md",
                                    "content": f"**👥 访客数(UV)**\n<font size=6>{metrics_data.get('uv', 0):,}</font>"
                                }
                            }
                        ]
                    }
                ]
            })
        
        # 跳出率和平均停留时长
        if "bounce_rate" in metrics_data or "avg_duration" in metrics_data:
            sections.append({
                "tag": "column_set",
                "flex_mode": "bisect", 
                "columns": [
                    {
                        "tag": "column",
                        "elements": [
                            {
                                "tag": "div",
                                "text": {
                                    "tag": "lark_md",
                                    "content": f"**📈 跳出率**\n<font size=6>{metrics_data.get('bounce_rate', 0):.1f}%</font>"
                                }
                            }
                        ]
                    },
                    {
                        "tag": "column",
                        "elements": [
                            {
                                "tag": "div",
                                "text": {
                                    "tag": "lark_md", 
                                    "content": f"**⏱️ 平均停留**\n<font size=6>{metrics_data.get('avg_duration', 0):.0f}s</font>"
                                }
                            }
                        ]
                    }
                ]
            })
        
        return sections


__all__ = ["CardBuilder"]
