# -*- coding: utf-8 -*-
"""
Zenith-Reverse 日志管理模块

基于 loguru 实现的全局日志系统，支持：
- 自动记录 API 请求的 Token 消耗
- 记录配置运行信息
- 记录模型版本
- 记录响应状态码
- 结构化日志输出
- 日志文件轮转
"""

import sys
import time
from typing import Any, Callable, Dict, Optional
from functools import wraps

from loguru import logger
from core.config import get_settings


def setup_logger() -> None:
    """初始化全局日志系统。

    配置 loguru 日志器，添加控制台和文件输出处理器。
    日志格式包含时间戳、级别、模块、函数、行号和消息。
    """
    settings = get_settings()

    # 移除默认处理器
    logger.remove()

    # 控制台输出 - 彩色格式
    logger.add(
        sys.stdout,
        format=(
            "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
            "<level>{message}</level>"
        ),
        level=settings.log_level,
        colorize=True,
        backtrace=True,
        diagnose=True,
    )

    # 文件输出 - JSON 格式，支持轮转
    logger.add(
        settings.log_file_path,
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {name}:{function}:{line} | {message}",
        level=settings.log_level,
        rotation="10 MB",  # 每 10MB 轮转一次
        retention="30 days",  # 保留 30 天
        compression="zip",  # 压缩旧日志
        encoding="utf-8",
        enqueue=True,  # 线程安全
    )

    # API 请求专用日志
    logger.add(
        "./logs/api_requests.log",
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {extra[request_id]} | {message}",
        level="INFO",
        rotation="50 MB",
        retention="90 days",
        compression="zip",
        encoding="utf-8",
        filter=lambda record: "api_request" in record["extra"],
        enqueue=True,
    )

    # 模型调用专用日志
    logger.add(
        "./logs/model_calls.log",
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {extra[model_version]} | {message}",
        level="INFO",
        rotation="20 MB",
        retention="60 days",
        compression="zip",
        encoding="utf-8",
        filter=lambda record: "model_call" in record["extra"],
        enqueue=True,
    )

    logger.info("日志系统初始化完成", log_level=settings.log_level)


def log_api_request(
    request_id: str,
    method: str,
    path: str,
    status_code: int,
    token_consumed: int,
    model_version: str,
    response_time_ms: float,
    extra_data: Optional[Dict[str, Any]] = None,
) -> None:
    """记录 API 请求详情。

    自动记录每次 API 请求的关键信息，包括 Token 消耗、
    模型版本和响应状态码。

    Args:
        request_id: 请求唯一标识。
        method: HTTP 方法。
        path: 请求路径。
        status_code: 响应状态码。
        token_consumed: 消耗的 Token 数量。
        model_version: 使用的模型版本。
        response_time_ms: 响应时间（毫秒）。
        extra_data: 附加数据。
    """
    log_data = {
        "request_id": request_id,
        "method": method,
        "path": path,
        "status_code": status_code,
        "token_consumed": token_consumed,
        "model_version": model_version,
        "response_time_ms": round(response_time_ms, 2),
    }

    if extra_data:
        log_data.update(extra_data)

    # 根据状态码选择日志级别
    if status_code >= 500:
        log_level = "ERROR"
    elif status_code >= 400:
        log_level = "WARNING"
    else:
        log_level = "INFO"

    logger.bind(api_request=True, request_id=request_id).log(
        log_level,
        "API请求: {method} {path} | 状态: {status_code} | "
        "Token: {token_consumed} | 模型: {model_version} | "
        "耗时: {response_time_ms}ms",
        **log_data,
    )


def log_model_call(
    model_version: str,
    input_tokens: int,
    output_tokens: int,
    total_tokens: int,
    latency_ms: float,
    success: bool,
    error_message: Optional[str] = None,
) -> None:
    """记录模型调用详情。

    Args:
        model_version: 模型版本。
        input_tokens: 输入 Token 数。
        output_tokens: 输出 Token 数。
        total_tokens: 总 Token 数。
        latency_ms: 延迟（毫秒）。
        success: 是否成功。
        error_message: 错误信息（如果失败）。
    """
    log_data = {
        "model_version": model_version,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "latency_ms": round(latency_ms, 2),
        "success": success,
    }

    if error_message:
        log_data["error_message"] = error_message

    if success:
        logger.bind(model_call=True, model_version=model_version).info(
            "模型调用成功: {model_version} | 输入: {input_tokens} | "
            "输出: {output_tokens} | 总计: {total_tokens} | "
            "延迟: {latency_ms}ms",
            **log_data,
        )
    else:
        logger.bind(model_call=True, model_version=model_version).error(
            "模型调用失败: {model_version} | 错误: {error_message} | "
            "延迟: {latency_ms}ms",
            **log_data,
        )


def log_config_change(
    config_key: str,
    old_value: Any,
    new_value: Any,
    changed_by: str = "system",
) -> None:
    """记录配置变更。

    Args:
        config_key: 配置项名称。
        old_value: 旧值。
        new_value: 新值。
        changed_by: 变更者。
    """
    logger.warning(
        "配置变更: {config_key} | {old_value} -> {new_value} | 操作者: {changed_by}",
        config_key=config_key,
        old_value=old_value,
        new_value=new_value,
        changed_by=changed_by,
    )


def log_execution_time(func: Callable) -> Callable:
    """装饰器：记录函数执行时间。

    Args:
        func: 被装饰的函数。

    Returns:
        装饰后的函数。
    """
    @wraps(func)
    async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
        start_time = time.perf_counter()
        try:
            result = await func(*args, **kwargs)
            elapsed = (time.perf_counter() - start_time) * 1000
            logger.debug(
                "函数 {func_name} 执行完成，耗时: {elapsed:.2f}ms",
                func_name=func.__name__,
                elapsed=elapsed,
            )
            return result
        except Exception as e:
            elapsed = (time.perf_counter() - start_time) * 1000
            logger.error(
                "函数 {func_name} 执行失败，耗时: {elapsed:.2f}ms，错误: {error}",
                func_name=func.__name__,
                elapsed=elapsed,
                error=str(e),
            )
            raise

    @wraps(func)
    def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
        start_time = time.perf_counter()
        try:
            result = func(*args, **kwargs)
            elapsed = (time.perf_counter() - start_time) * 1000
            logger.debug(
                "函数 {func_name} 执行完成，耗时: {elapsed:.2f}ms",
                func_name=func.__name__,
                elapsed=elapsed,
            )
            return result
        except Exception as e:
            elapsed = (time.perf_counter() - start_time) * 1000
            logger.error(
                "函数 {func_name} 执行失败，耗时: {elapsed:.2f}ms，错误: {error}",
                func_name=func.__name__,
                elapsed=elapsed,
                error=str(e),
            )
            raise

    import asyncio
    if asyncio.iscoroutinefunction(func):
        return async_wrapper
    return sync_wrapper


# 初始化日志系统
setup_logger()
