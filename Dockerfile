# Umami Reporter Dockerfile
# 
# 单阶段构建，简化依赖管理

FROM python:3.11-slim

# 设置工作目录
WORKDIR /app

# 创建非root用户
RUN adduser --disabled-password --gecos '' umami

# 安装依赖
RUN apt-get update && apt-get install -y \
    curl \
    netcat-openbsd \
    && rm -rf /var/lib/apt/lists/*

# 安装uv
RUN curl -LsSf https://astral.sh/uv/0.5.7/install.sh | sh
ENV PATH="/root/.local/bin:/root/.cargo/bin:${PATH}"

# 复制项目文件
COPY pyproject.toml uv.lock README.md config.yaml ./
COPY src/ ./src/
COPY templates/ ./templates/

# 安装项目依赖
RUN uv sync --no-cache --no-dev

# 复制配置文件示例
COPY .env.example /app/

# 设置环境变量
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# 切换用户并设置权限
RUN chown -R umami:umami /app
USER umami

# 健康检查
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

# 暴露端口（用于健康检查）
EXPOSE 8080

# 入口点
COPY --chmod=+x docker-entrypoint.sh /usr/local/bin/
ENTRYPOINT ["docker-entrypoint.sh"]

# 默认命令
CMD ["/app/.venv/bin/python", "-m", "src.main"]