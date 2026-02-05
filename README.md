# 📊 Umami Lark Reporter

> **自动化、美观且可靠的 Umami 数据分析助手**

`Umami Lark Reporter` 是一个基于 Python 开发的自动化报表系统。它能定期从 [Umami Cloud](https://umami.is/) 或自建 Umami 实例中提取网站流量数据，进行多维度的环比分析，并向飞书（Lark）群聊推送排版精美的互动卡片。

---

## 🏗️ 系统架构

系统设计遵循模块化与高可用原则，核心流程如下：

```mermaid
graph TD
    A[APScheduler] -->|触发任务| B(ReportScheduler)
    B --> C{多网站循环}
    C -->|Website ID| D[UmamiClient]
    D -->|限频抓取 API| E[Umami Cloud/Server]
    D -->|结果缓存| F[(Redis)]
    E -->|原始 JSON| D
    D -->|标准指标| G[Renderer / CardBuilder]
    G -->|同比/环比分析| G
    G -->|模板填充| H[LarkPusher]
    H -->|Trace ID 追踪| I[飞书 Webhook]
    H -->|失败捕获| J[AlertPusher]
    J -->|发送告警| K[运维通知群]
```

### 核心组件说明：
- **调度引擎**: 支持高精度 Cron 表达式，内置任务持久化与补漏运行（Misfire Handling）。
- **稳压抓取**: 针对官方 API 频率限制，内置信号量限流机制（2.5 次/秒），彻底告警 429 报错。
- **分析引擎**: 自动计算 PV/UV 环比波动，支持 Top 5 页面、来源、浏览器、OS、设备及地域分布。
- **全链路追踪**: 每一个报告都有唯一的 Trace ID，实现从触发到推送的闭环日志审计。

---

## ✨ 核心特性

- **🚀 零配置快速启动**: 支持 Docker Compose 一键部署，内置 Redis 自动集群。
- **🎨 极佳视觉体验**: 针对飞书卡片深度定制，采用三栏式排版，核心指标一目了然。
- **🌡️ 同环比分析**: 自动展示当前周期对比历史周期的涨跌趋势，辅助决策。
- **🌍 完整维度支持**:
    - **核心维度**: PV, UV, Visits, Bounce Rate, Avg Duration.
    - **技术细节**: Top Browsers, Top OS, Top Devices.
    - **内容分析**: Top Pages, Top Referrers.
    - **地理分布**: Top Countries.
- **🛡️ 生产级可靠性**:
    - 基于 `tenacity` 的指数退避重试。
    - 针对 API 的限速策略。
    - 推送异常实时告警。
    - 彩色结构化日志展示。

---

## 🚀 快速部署

### 1. 环境依赖
- Docker & Docker Compose
- **或者** Python 3.11+ (本项使用 [uv](https://github.com/astral-sh/uv) 管理)

### 2. 获取 Umami API 信息
1. 进入 Umami 设置 -> Profile。
2. 复制 **Website ID**。
3. 在 Settings -> API 中创建一个新的 **API Key**。

### 3. 配置 Webhook
在飞书群聊中：添加群机器人 -> 自定义机器人 -> 获取 **Webhook URL**。

### 4. 容器化部署 (推荐)
```bash
# 复制并配置环境变量
cp .env.example .env
vi .env  # 填入 UMAMI_API_KEY, LARK_DAILY_HOOK 等

# 启动系统
docker compose up -d --build
```

---

## ⚙️ 详细配置参考 (`config.yaml`)

| 配置项 | 说明 | 示例值 |
| :--- | :--- | :--- |
| `system.timezone` | 报表统计时区 | `Asia/Shanghai` |
| `umami.base_url` | API 地址 (云端或私有) | `https://api.umami.is/v1` |
| `umami.api_key` | Umami 密钥 (建议用环境变量) | `${env:UMAMI_API_KEY}` |
| `reports[].type` | 报表类型 | `daily`, `weekly`, `monthly` |
| `reports[].cron` | 定时表达式 | `0 9 * * *` (每天 9 点) |
| `reports[].website_ids` | 统计的网站 ID 列表 | `["uuid-1", "uuid-2"]` |
| `monitoring.alert_webhook` | 系统级报错推送地址 | `${env:ALERT_WEBHOOK}` |

---

## 🛠️ 高级进阶

### 手动即时触发
如果不想等待定时任务，可以通过管理接口强制触发：
```bash
# 触发周报生成
curl http://localhost:8080/trigger/weekly_report
```

### 全链路追踪日志
启动后，控制台将输出美化后的彩色日志。通过 `trace_id` 可以查看特定任务的生命周期：
```text
2026-02-05 15:32:47 [info] 手动触发报告执行 name=weekly_report trace_id=ec128f4a
2026-02-05 15:32:58 [info] 卡片构建完成 metrics_count=30 trace_id=ec128f4a
2026-02-05 15:32:59 [info] 消息发送成功 size=2763 trace_id=ec128f4a
```

---

## ❓ 常见问题 (FAQ)

**Q: 为什么卡片显示“暂无数据”？**
A: 请检查该 Website ID 是否有流量，或 Umami API Key 权限是否覆盖了该网站。

**Q: 触发了 429 Too Many Requests 怎么办？**
A: 本系统已预设限速器，若仍触发说明 Umami 降低了额度。请调大 `fetcher/client.py` 中的 `sleep` 时间（默认 0.4s）。

**Q: 如何修改卡片样式？**
A: 请编辑 `templates/` 下的 JSON 文件。你可以通过 [飞书卡片搭建工具](https://open.feishu.cn/tool/cardbuilder) 调试好样式后替换。

---

## 🤝 贡献与反馈

欢迎提交 Issue 或 Pull Request！我们追求极致的代码整洁与用户体验。

**保密提醒**: 严禁将包含真实 API Key 的 `.env` 提交至公开仓库！

---

## 许可证
[MIT License](LICENSE)
