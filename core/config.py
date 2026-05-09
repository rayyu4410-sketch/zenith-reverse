# -*- coding: utf-8 -*-
"""
Zenith-Reverse 配置管理模块

使用 Pydantic 进行配置验证和管理，支持环境变量和 .env 文件加载。
"""

from typing import List, Optional
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    """应用配置类。

    所有配置项均可通过环境变量或 .env 文件进行设置。
    环境变量名称与字段名称对应（大写形式）。

    Attributes:
        app_env: 应用运行环境。
        log_level: 日志级别。
        log_file_path: 日志文件路径。
        api_host: API 服务监听地址。
        api_port: API 服务端口。
        api_key: API 认证密钥。
        node_service_url: Node.js 沙箱服务地址。
        sandbox_timeout: 沙箱执行超时时间（毫秒）。
        max_memory: 沙箱最大内存限制（MB）。
        model_api_endpoint: AI 模型 API 端点。
        model_api_key: AI 模型 API 密钥。
        default_model_version: 默认模型版本。
        jwt_secret_key: JWT 签名密钥。
        jwt_expire_minutes: JWT 过期时间（分钟）。
        cors_origins: CORS 允许的源列表。
    """

    # 基础配置
    app_env: str = Field(
        default="development",
        description="应用运行环境: development, staging, production"
    )
    log_level: str = Field(
        default="INFO",
        description="日志级别: DEBUG, INFO, WARNING, ERROR, CRITICAL"
    )
    log_file_path: str = Field(
        default="./logs/zenith.log",
        description="日志文件路径"
    )

    # API 配置
    api_host: str = Field(
        default="0.0.0.0",
        description="API 服务监听地址"
    )
    api_port: int = Field(
        default=8000,
        description="API 服务端口"
    )
    api_key: str = Field(
        default="",
        description="API 认证密钥"
    )

    # Node.js 沙箱配置
    node_service_url: str = Field(
        default="http://localhost:3000",
        description="Node.js 沙箱服务地址"
    )
    sandbox_timeout: int = Field(
        default=30000,
        description="沙箱执行超时时间（毫秒）"
    )
    max_memory: int = Field(
        default=512,
        description="沙箱最大内存限制（MB）"
    )

    # 模型配置
    model_api_endpoint: str = Field(
        default="https://api.openai.com/v1",
        description="AI 模型 API 端点"
    )
    model_api_key: str = Field(
        default="",
        description="AI 模型 API 密钥"
    )
    default_model_version: str = Field(
        default="gpt-4",
        description="默认模型版本"
    )

    # 安全配置
    jwt_secret_key: str = Field(
        default="change-me-in-production",
        description="JWT 签名密钥"
    )
    jwt_expire_minutes: int = Field(
        default=60,
        description="JWT 过期时间（分钟）"
    )
    cors_origins: List[str] = Field(
        default=["http://localhost:3000", "http://localhost:8000"],
        description="CORS 允许的源列表"
    )

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        """验证日志级别是否有效。

        Args:
            v: 日志级别字符串。

        Returns:
            大写形式的日志级别。

        Raises:
            ValueError: 日志级别无效时抛出。
        """
        valid_levels = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        v_upper = v.upper()
        if v_upper not in valid_levels:
            raise ValueError(f"无效的日志级别: {v}，有效值为: {valid_levels}")
        return v_upper

    @field_validator("app_env")
    @classmethod
    def validate_app_env(cls, v: str) -> str:
        """验证应用环境是否有效。

        Args:
            v: 环境名称字符串。

        Returns:
            小写形式的环境名称。

        Raises:
            ValueError: 环境名称无效时抛出。
        """
        valid_envs = {"development", "staging", "production"}
        v_lower = v.lower()
        if v_lower not in valid_envs:
            raise ValueError(f"无效的应用环境: {v}，有效值为: {valid_envs}")
        return v_lower

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
    }


@lru_cache()
def get_settings() -> Settings:
    """获取应用配置单例。

    使用 lru_cache 确保配置只加载一次。

    Returns:
        Settings 实例。
    """
    return Settings()
