# -*- coding: utf-8 -*-
"""
Zenith-Reverse 初始化检查脚本

检查项目运行所需的所有环境变量和 Docker 容器是否已正确配置。
运行方式: python init_check.py
"""

import os
import sys
import subprocess
from typing import List, Tuple
from pathlib import Path

# ANSI 颜色代码
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
BLUE = "\033[94m"
RESET = "\033[0m"
BOLD = "\033[1m"


def print_header(title: str) -> None:
    """打印带格式的标题。

    Args:
        title: 标题文本。
    """
    print(f"\n{BLUE}{BOLD}{'=' * 60}")
    print(f"  {title}")
    print(f"{'=' * 60}{RESET}\n")


def print_success(message: str) -> None:
    """打印成功消息。

    Args:
        message: 消息文本。
    """
    print(f"  {GREEN}✓ {message}{RESET}")


def print_error(message: str) -> None:
    """打印错误消息。

    Args:
        message: 消息文本。
    """
    print(f"  {RED}✗ {message}{RESET}")


def print_warning(message: str) -> None:
    """打印警告消息。

    Args:
        message: 消息文本。
    """
    print(f"  {YELLOW}⚠ {message}{RESET}")


def print_info(message: str) -> None:
    """打印信息消息。

    Args:
        message: 消息文本。
    """
    print(f"  {BLUE}ℹ {message}{RESET}")


def check_python_version() -> bool:
    """检查 Python 版本。

    Returns:
        Python 版本是否满足要求 (>= 3.10)。
    """
    print_header("Python 版本检查")

    version = sys.version_info
    version_str = f"{version.major}.{version.minor}.{version.micro}"
    print_info(f"当前 Python 版本: {version_str}")

    if version.major == 3 and version.minor >= 10:
        print_success("Python 版本满足要求 (>= 3.10)")
        return True
    else:
        print_error(f"Python 版本不满足要求，需要 >= 3.10，当前为 {version_str}")
        return False


def check_required_packages() -> Tuple[List[str], List[str]]:
    """检查必需的 Python 包是否已安装。

    Returns:
        (已安装的包列表, 缺失的包列表)
    """
    print_header("Python 依赖包检查")

    required_packages = [
        "httpx",
        "loguru",
        "pydantic",
        "pydantic_settings",
        "dotenv",
        "pyjsparser",
    ]

    installed: List[str] = []
    missing: List[str] = []

    for package in required_packages:
        try:
            __import__(package)
            print_success(f"{package} 已安装")
            installed.append(package)
        except ImportError:
            print_error(f"{package} 未安装")
            missing.append(package)

    return installed, missing


def check_env_file() -> bool:
    """检查 .env 文件是否存在。

    Returns:
        .env 文件是否存在。
    """
    print_header("环境变量文件检查")

    env_path = Path(".env")
    env_example_path = Path(".env.example")

    if env_path.exists():
        print_success(".env 文件存在")

        # 检查关键环境变量
        required_vars = [
            "APP_ENV",
            "LOG_LEVEL",
            "API_KEY",
            "JWT_SECRET_KEY",
        ]

        from dotenv import load_dotenv
        load_dotenv()

        all_set = True
        for var in required_vars:
            value = os.getenv(var)
            if value and value != "change-me-in-production" and value != "your-api-key-here":
                print_success(f"{var} 已配置")
            else:
                print_warning(f"{var} 未配置或使用默认值")
                all_set = False

        return all_set

    elif env_example_path.exists():
        print_warning(".env 文件不存在，但 .env.example 存在")
        print_info("请执行: copy .env.example .env 并填入实际配置")
        return False

    else:
        print_error(".env.example 文件不存在")
        return False


def check_docker() -> bool:
    """检查 Docker 是否可用。

    Returns:
        Docker 是否可用。
    """
    print_header("Docker 环境检查")

    # 检查 Docker 是否安装
    try:
        result = subprocess.run(
            ["docker", "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            version = result.stdout.strip()
            print_success(f"Docker 已安装: {version}")
        else:
            print_error("Docker 命令执行失败")
            return False
    except FileNotFoundError:
        print_error("Docker 未安装")
        return False
    except subprocess.TimeoutExpired:
        print_error("Docker 命令超时")
        return False

    # 检查 Docker Compose 是否可用
    try:
        result = subprocess.run(
            ["docker", "compose", "version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            version = result.stdout.strip()
            print_success(f"Docker Compose 已安装: {version}")
        else:
            # 尝试旧版本 docker-compose
            result = subprocess.run(
                ["docker-compose", "--version"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode == 0:
                version = result.stdout.strip()
                print_success(f"Docker Compose 已安装: {version}")
            else:
                print_error("Docker Compose 未安装")
                return False
    except (FileNotFoundError, subprocess.TimeoutExpired):
        print_error("Docker Compose 未安装")
        return False

    # 检查 Docker 守护进程是否运行
    try:
        result = subprocess.run(
            ["docker", "info"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            print_success("Docker 守护进程正在运行")
            return True
        else:
            print_error("Docker 守护进程未运行")
            return False
    except subprocess.TimeoutExpired:
        print_error("Docker 守护进程检查超时")
        return False


def check_docker_containers() -> bool:
    """检查 Docker 容器状态。

    Returns:
        所有必需容器是否正在运行。
    """
    print_header("Docker 容器状态检查")

    required_containers = ["zenith-python", "zenith-node"]

    try:
        result = subprocess.run(
            ["docker", "ps", "--format", "{{.Names}}"],
            capture_output=True,
            text=True,
            timeout=10,
        )

        if result.returncode != 0:
            print_error("无法获取容器列表")
            return False

        running_containers = result.stdout.strip().split("\n") if result.stdout.strip() else []

        all_running = True
        for container in required_containers:
            if container in running_containers:
                print_success(f"容器 {container} 正在运行")
            else:
                print_warning(f"容器 {container} 未运行")
                all_running = False

        return all_running

    except subprocess.TimeoutExpired:
        print_error("容器状态检查超时")
        return False


def check_project_structure() -> bool:
    """检查项目目录结构。

    Returns:
        项目目录结构是否完整。
    """
    print_header("项目目录结构检查")

    required_dirs = ["core", "plugins", "sandbox", "logs", "tests"]
    required_files = [
        "docker-compose.yaml",
        "requirements.txt",
        ".env.example",
        ".gitignore",
        "init_check.py",
    ]

    all_ok = True

    for dir_name in required_dirs:
        if Path(dir_name).is_dir():
            print_success(f"目录 {dir_name}/ 存在")
        else:
            print_error(f"目录 {dir_name}/ 不存在")
            all_ok = False

    for file_name in required_files:
        if Path(file_name).is_file():
            print_success(f"文件 {file_name} 存在")
        else:
            print_error(f"文件 {file_name} 不存在")
            all_ok = False

    return all_ok


def main() -> None:
    """主检查流程。"""
    print(f"\n{BOLD}{BLUE}")
    print("  ╔══════════════════════════════════════════════════════════╗")
    print("  ║           Zenith-Reverse 初始化检查工具                  ║")
    print("  ╚══════════════════════════════════════════════════════════╝")
    print(f"{RESET}")

    results: List[Tuple[str, bool]] = []

    # 执行所有检查
    results.append(("Python 版本", check_python_version()))

    installed, missing = check_required_packages()
    results.append(("Python 依赖包", len(missing) == 0))

    results.append(("环境变量文件", check_env_file()))
    results.append(("Docker 环境", check_docker()))
    results.append(("Docker 容器", check_docker_containers()))
    results.append(("项目目录结构", check_project_structure()))

    # 打印总结
    print_header("检查总结")

    all_passed = True
    for name, passed in results:
        if passed:
            print_success(f"{name}: 通过")
        else:
            print_error(f"{name}: 未通过")
            all_passed = False

    print()
    if all_passed:
        print(f"  {GREEN}{BOLD}✓ 所有检查通过！项目已准备就绪。{RESET}")
    else:
        print(f"  {RED}{BOLD}✗ 部分检查未通过，请根据上述提示进行修复。{RESET}")

        if missing:
            print(f"\n  {YELLOW}安装缺失的依赖包:{RESET}")
            print(f"  pip install {' '.join(missing)}")

    print()


if __name__ == "__main__":
    main()
