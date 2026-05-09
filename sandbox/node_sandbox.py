# -*- coding: utf-8 -*-
"""
Zenith-Reverse Node.js 沙箱模块

提供安全的 JavaScript 执行环境，支持：
- 代码隔离执行
- 内存限制
- 执行超时控制
- 结果序列化返回
"""

import asyncio
import json
from typing import Any, Dict, Optional

import httpx
from loguru import logger

from core.config import get_settings


class NodeSandbox:
    """Node.js 沙箱执行器。

    通过 HTTP 与 Node.js 容器通信，在隔离环境中执行 JavaScript 代码。

    Attributes:
        base_url: Node.js 服务地址。
        timeout: 执行超时时间（秒）。
        max_memory: 最大内存限制（MB）。
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        timeout: Optional[int] = None,
        max_memory: Optional[int] = None,
    ) -> None:
        """初始化沙箱执行器。

        Args:
            base_url: Node.js 服务地址，默认从配置读取。
            timeout: 执行超时时间（毫秒），默认从配置读取。
            max_memory: 最大内存限制（MB），默认从配置读取。
        """
        settings = get_settings()
        self.base_url: str = base_url or settings.node_service_url
        self.timeout: int = (timeout or settings.sandbox_timeout) / 1000  # 转换为秒
        self.max_memory: int = max_memory or settings.max_memory
        self._client: Optional[httpx.AsyncClient] = None

    async def _get_client(self) -> httpx.AsyncClient:
        """获取或创建 HTTP 客户端。

        Returns:
            httpx.AsyncClient 实例。
        """
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(self.timeout),
            )
        return self._client

    async def execute(
        self,
        code: str,
        context: Optional[Dict[str, Any]] = None,
        entry_point: str = "main",
    ) -> Dict[str, Any]:
        """在沙箱中执行 JavaScript 代码。

        Args:
            code: 要执行的 JavaScript 代码。
            context: 传递给代码的上下文变量。
            entry_point: 入口函数名称。

        Returns:
            执行结果字典，包含：
                - success: 是否成功
                - result: 执行结果
                - error: 错误信息（如果失败）
                - execution_time: 执行时间（毫秒）
                - memory_used: 使用的内存（字节）
        """
        client = await self._get_client()

        payload = {
            "code": code,
            "context": context or {},
            "entry_point": entry_point,
            "max_memory": self.max_memory,
        }

        try:
            logger.info(
                "开始沙箱执行 | 代码长度: {code_len} | 入口: {entry_point}",
                code_len=len(code),
                entry_point=entry_point,
            )

            response = await client.post("/execute", json=payload)
            response.raise_for_status()

            result: Dict[str, Any] = response.json()

            logger.info(
                "沙箱执行完成 | 成功: {success} | 耗时: {exec_time}ms",
                success=result.get("success", False),
                exec_time=result.get("execution_time", 0),
            )

            return result

        except httpx.TimeoutException:
            logger.error("沙箱执行超时 | 超时时间: {timeout}s", timeout=self.timeout)
            return {
                "success": False,
                "result": None,
                "error": f"执行超时 ({self.timeout}s)",
                "execution_time": self.timeout * 1000,
                "memory_used": 0,
            }

        except httpx.HTTPStatusError as e:
            logger.error(
                "沙箱服务返回错误 | 状态码: {status_code}",
                status_code=e.response.status_code,
            )
            return {
                "success": False,
                "result": None,
                "error": f"服务错误: {e.response.status_code}",
                "execution_time": 0,
                "memory_used": 0,
            }

        except Exception as e:
            logger.error("沙箱执行异常: {error}", error=str(e))
            return {
                "success": False,
                "result": None,
                "error": str(e),
                "execution_time": 0,
                "memory_used": 0,
            }

    async def health_check(self) -> bool:
        """检查沙箱服务健康状态。

        Returns:
            服务是否健康。
        """
        try:
            client = await self._get_client()
            response = await client.get("/health")
            return response.status_code == 200
        except Exception as e:
            logger.warning("沙箱健康检查失败: {error}", error=str(e))
            return False

    async def close(self) -> None:
        """关闭 HTTP 客户端连接。"""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            logger.debug("沙箱 HTTP 客户端已关闭")

    async def __aenter__(self) -> "NodeSandbox":
        """异步上下文管理器入口。"""
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """异步上下文管理器出口。"""
        await self.close()
