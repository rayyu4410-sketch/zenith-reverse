# -*- coding: utf-8 -*-
"""
Zenith-Reverse 主入口模块

提供 FastAPI 应用的创建和路由配置。
"""

from typing import Dict, Any
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from core.config import get_settings
from core.logger import setup_logger, log_api_request
from sandbox.node_sandbox import NodeSandbox


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理。

    Args:
        app: FastAPI 应用实例。
    """
    # 启动时执行
    setup_logger()
    logger.info("Zenith-Reverse 服务启动中...")

    # 初始化沙箱连接
    sandbox = NodeSandbox()
    app.state.sandbox = sandbox

    # 检查沙箱健康状态
    is_healthy = await sandbox.health_check()
    if is_healthy:
        logger.info("Node.js 沙箱服务连接成功")
    else:
        logger.warning("Node.js 沙箱服务未就绪，部分功能可能不可用")

    yield

    # 关闭时执行
    await sandbox.close()
    logger.info("Zenith-Reverse 服务已关闭")


def create_app() -> FastAPI:
    """创建 FastAPI 应用实例。

    Returns:
        配置好的 FastAPI 应用。
    """
    settings = get_settings()

    app = FastAPI(
        title="Zenith-Reverse",
        description="JS 逆向工程平台 API",
        version="0.1.0",
        lifespan=lifespan,
    )

    # 配置 CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # 注册路由
    @app.get("/")
    async def root() -> Dict[str, str]:
        """根路径。

        Returns:
            欢迎消息。
        """
        return {"message": "Welcome to Zenith-Reverse API", "version": "0.1.0"}

    @app.get("/health")
    async def health_check() -> Dict[str, Any]:
        """健康检查端点。

        Returns:
            服务健康状态。
        """
        sandbox: NodeSandbox = app.state.sandbox
        sandbox_healthy = await sandbox.health_check()

        return {
            "status": "healthy" if sandbox_healthy else "degraded",
            "python_service": "ok",
            "node_sandbox": "ok" if sandbox_healthy else "unavailable",
        }

    @app.post("/api/v1/execute")
    async def execute_js(request: Request) -> Dict[str, Any]:
        """执行 JavaScript 代码。

        Args:
            request: HTTP 请求对象。

        Returns:
            执行结果。
        """
        import time
        import uuid

        start_time = time.perf_counter()
        request_id = str(uuid.uuid4())

        body = await request.json()
        code = body.get("code", "")
        context = body.get("context", {})

        sandbox: NodeSandbox = app.state.sandbox
        result = await sandbox.execute(code=code, context=context)

        elapsed_ms = (time.perf_counter() - start_time) * 1000

        # 记录 API 请求日志
        log_api_request(
            request_id=request_id,
            method="POST",
            path="/api/v1/execute",
            status_code=200 if result.get("success") else 500,
            token_consumed=len(code) // 4,  # 粗略估算 Token 数
            model_version="node-sandbox",
            response_time_ms=elapsed_ms,
        )

        return {
            "request_id": request_id,
            **result,
        }

    return app


# 创建应用实例
app = create_app()
