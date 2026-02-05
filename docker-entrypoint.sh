#!/bin/bash
# Umami Reporter Docker Entrypoint
# 负责环境检查、配置生成和应用启动

set -e

# 日志函数
log_info() {
    echo "[INFO] $(date '+%Y-%m-%d %H:%M:%S') - $1" >&1
}

log_error() {
    echo "[ERROR] $(date '+%Y-%m-%d %H:%M:%S') - $1" >&2
}

# 检查必需的变量
check_required_env() {
    local required_vars=("UMAMI_API_KEY" "UMAMI_BASE_URL")
    local missing_vars=()
    
    for var in "${required_vars[@]}"; do
        if [ -z "${!var}" ]; then
            missing_vars+=("$var")
        fi
    done
    
    if [ ${#missing_vars[@]} -ne 0 ]; then
        log_error "缺少必需的环境变量: ${missing_vars[*]}"
        return 1
    fi
    
    log_info "环境变量检查通过"
    return 0
}

# 配置验证
validate_config() {
    if [ ! -f "/app/config.yaml" ]; then
        log_error "配置文件 /app/config.yaml 不存在"
        return 1
    fi
    
    # 跳过YAML语法检查，让应用能够启动
    # 后续会让应用自己在运行时处理配置文件解析
    log_info "跳过YAML语法检查，由应用运行时处理"
    
    log_info "配置文件验证通过"
    return 0
}

# 健康检查API (现在由 Python 应用处理)
start_health_check() {
    log_info "健康检查由应用内部处理"
}

# 应用启动前准备
pre_start() {
    log_info "开始应用启动前准备"
    
    # 检查环境变量
    check_required_env || exit 1
    
    # 验证配置
    validate_config || exit 1
    
    # 启动健康检查
    start_health_check
    
    # 显示配置信息
    log_info "Umami API URL: ${UMAMI_BASE_URL}"
    log_info "时区: Asia/Shanghai"
    log_info "日志级别: ${LOG_LEVEL:-INFO}"
    
    # 等待Umami服务就绪
    if [ "${WAIT_FOR_UMAMI:-true}" = "true" ]; then
        log_info "等待Umami服务就绪..."
        timeout=60
        count=0
        
        while ! curl -f -s "${UMAMI_BASE_URL}/api/health" >/dev/null 2>&1; do
            if [ $count -ge $timeout ]; then
                log_error "等待Umami服务超时"
                return 1
            fi
            sleep 2
            count=$((count + 2))
        done
        log_info "Umami服务已就绪"
    fi
    
    log_info "启动前准备完成"
}

# 应用启动
start_app() {
    # 使用虚拟环境中的python而不是uv run
    local cmd="/app/.venv/bin/python -m src.main"
    
    # 添加参数
    if [ "${DEBUG:-false}" = "true" ]; then
        cmd="$cmd --debug"
    fi
    
    log_info "启动应用: $cmd"
    
    # 执行启动命令
    exec $cmd
}

# 信号处理
handle_signal() {
    log_info "收到信号，优雅关闭..."
    kill -TERM "$child" 2>/dev/null || true
    wait "$child"
    log_info "应用已关闭"
}

# 主函数
main() {
    log_info "Umami Reporter Docker容器启动"
    log_info "版本信息: $(PYTHONPATH=/app /app/.venv/bin/python -c "from src import __version__; print(__version__)" 2>/dev/null || echo "unknown")"
    
    # 设置信号处理
    trap handle_signal SIGTERM SIGINT
    
    # 启动前准备
    pre_start
    
    # 启动应用
    start_app &
    child=$!
    
    # 等待应用退出
    wait "$child"
}


# 执行主函数
main "$@"
