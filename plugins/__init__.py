# -*- coding: utf-8 -*-
"""
Zenith-Reverse 插件模块

提供可扩展的处理器插件系统，支持动态加载和注册。
"""

from typing import Dict, Type, Any
from abc import ABC, abstractmethod


class BasePlugin(ABC):
    """插件基类，所有处理器插件必须继承此类。"""

    name: str = "base_plugin"
    version: str = "0.1.0"
    description: str = "基础插件"

    @abstractmethod
    async def process(self, data: Any) -> Any:
        """处理输入数据并返回结果。

        Args:
            data: 输入数据。

        Returns:
            处理后的数据。
        """
        ...

    def validate(self, data: Any) -> bool:
        """验证输入数据是否符合要求。

        Args:
            data: 待验证的数据。

        Returns:
            数据是否有效。
        """
        return True


# 插件注册表
_plugin_registry: Dict[str, Type[BasePlugin]] = {}


def register_plugin(plugin_class: Type[BasePlugin]) -> Type[BasePlugin]:
    """注册插件到全局注册表。

    Args:
        plugin_class: 插件类。

    Returns:
        插件类本身（支持装饰器用法）。
    """
    _plugin_registry[plugin_class.name] = plugin_class
    return plugin_class


def get_plugin(name: str) -> Type[BasePlugin] | None:
    """根据名称获取已注册的插件。

    Args:
        name: 插件名称。

    Returns:
        插件类，未找到则返回 None。
    """
    return _plugin_registry.get(name)


def list_plugins() -> Dict[str, Type[BasePlugin]]:
    """列出所有已注册的插件。

    Returns:
        插件注册表的副本。
    """
    return dict(_plugin_registry)
