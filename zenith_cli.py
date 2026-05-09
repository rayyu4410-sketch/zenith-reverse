# -*- coding: utf-8 -*-
"""
Zenith-Reverse 命令行工具

使用方法:
    python zenith_cli.py <js文件路径> [--mode preprocess|full] [--output 输出目录]

示例:
    # 仅预处理（不需要 API 密钥，立即可用）
    python zenith_cli.py target.js --mode preprocess

    # 完整逆向（需要配置 MODEL_API_KEY）
    python zenith_cli.py target.js --mode full

    # 指定输出目录
    python zenith_cli.py target.js --mode preprocess --output ./output
"""

import argparse
import asyncio
import json
import os
import sys
import io

# 修复 Windows 终端编码
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# 添加项目根目录
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.preprocessor import preprocess_js
from core.semantic_brain import SemanticBrain, SemanticResult
from core.validator import Validator, TestSample


def print_banner():
    print("=" * 60)
    print("  Zenith-Reverse - JS 逆向工程工具")
    print("=" * 60)


def read_js_file(filepath: str) -> str:
    """读取 JS 文件"""
    if not os.path.exists(filepath):
        print(f"[错误] 文件不存在: {filepath}")
        sys.exit(1)

    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        code = f.read()

    if not code.strip():
        print(f"[错误] 文件为空: {filepath}")
        sys.exit(1)

    print(f"[信息] 已读取文件: {filepath} ({len(code)} 字符)")
    return code


def save_output(output_dir: str, filename: str, content: str):
    """保存输出文件"""
    os.makedirs(output_dir, exist_ok=True)
    filepath = os.path.join(output_dir, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    print(f"[保存] {filepath}")


def mode_preprocess(js_code: str, output_dir: str):
    """
    模式1: 仅预处理

    不需要 API 密钥，立即可用。
    输出: 净化后的 JS + 高复杂度函数清单 + 统计报告
    """
    print("\n[步骤1] AST 静态预处理...")
    result = preprocess_js(js_code)

    # 打印统计
    print(f"\n[统计]")
    print(f"  常量折叠: {result.stats['constant_folded']} 处")
    print(f"  字符串还原: {result.stats['strings_restored']} 处")
    print(f"  IIFE 移除: {result.stats['iife_removed']} 处")
    print(f"  死代码移除: {result.stats['dead_code_removed']} 处")
    print(f"  分析函数数: {result.stats['functions_analyzed']}")

    # 打印高复杂度函数
    if result.high_complexity_functions:
        print(f"\n[高复杂度函数] ({len(result.high_complexity_functions)} 个)")
        for func in result.high_complexity_functions:
            print(f"  - {func.name} (行{func.line}, 复杂度{func.cyclomatic_complexity}, {func.level.value})")
    else:
        print("\n[高复杂度函数] 无")

    # 保存文件
    save_output(output_dir, "optimized.js", result.optimized_code)

    # 保存报告
    report = {
        "stats": result.stats,
        "high_complexity_functions": [
            {
                "name": f.name,
                "line": f.line,
                "cyclomatic_complexity": f.cyclomatic_complexity,
                "level": f.level.value,
            }
            for f in result.high_complexity_functions
        ],
        "warnings": result.warnings,
    }
    save_output(output_dir, "report.json", json.dumps(report, indent=2, ensure_ascii=False))

    if result.warnings:
        print(f"\n[警告]")
        for w in result.warnings:
            print(f"  - {w}")

    print(f"\n[完成] 预处理结果已保存到 {output_dir}/")
    print(f"  - optimized.js  (净化后的代码)")
    print(f"  - report.json   (分析报告)")
    print(f"\n[提示] 你可以将 optimized.js 中的高复杂度函数单独复制出来，")
    print(f"       粘贴给 ChatGPT/Claude 进行人工分析。")


async def mode_full(js_code: str, output_dir: str):
    """
    模式2: 完整逆向

    需要配置 MODEL_API_KEY。
    流程: 预处理 -> LLM分析 -> 对撞校验
    """
    # 检查 API 密钥
    from core.config import get_settings
    settings = get_settings()

    if not settings.model_api_key or settings.model_api_key in ("your-model-api-key", ""):
        print("\n[错误] 未配置 LLM API 密钥!")
        print("  请在 .env 文件中设置:")
        print("    MODEL_API_KEY=sk-xxxxxxxxxxxx")
        print("    MODEL_API_ENDPOINT=https://api.openai.com/v1")
        print("    DEFAULT_MODEL_VERSION=gpt-4")
        print("\n[提示] 如果你没有 API 密钥，可以使用 --mode preprocess 模式")
        print("       先预处理代码，然后手动将结果粘贴给 ChatGPT/Claude。")
        return

    # 第1步: 预处理
    print("\n[步骤1/3] AST 静态预处理...")
    preprocess_result = preprocess_js(js_code)
    print(f"  常量折叠: {preprocess_result.stats['constant_folded']}")
    print(f"  IIFE移除: {preprocess_result.stats['iife_removed']}")
    print(f"  死代码移除: {preprocess_result.stats['dead_code_removed']}")

    # 第2步: LLM 分析
    print("\n[步骤2/3] LLM 语义分析...")
    print("  (这可能需要 10-60 秒，请耐心等待...)")

    brain = SemanticBrain()
    high_complexity = [
        {
            "name": f.name,
            "line": f.line,
            "cyclomatic_complexity": f.cyclomatic_complexity,
            "level": f.level.value,
            "code_snippet": f.code_snippet,
        }
        for f in preprocess_result.high_complexity_functions
    ]

    semantic_result = await brain.analyze(
        js_code=preprocess_result.optimized_code,
        context=preprocess_result.stats,
        high_complexity_functions=high_complexity,
    )

    print(f"  逻辑描述: {semantic_result.logic_description[:100]}...")
    print(f"  Token 使用: {semantic_result.token_usage}")
    print(f"  重试次数: {semantic_result.retry_count}")

    # 第3步: 对撞校验
    print("\n[步骤3/3] 对撞校验...")
    validator = Validator(semantic_brain=brain)
    validation_result = await validator.validate_with_auto_samples(
        original_js=preprocess_result.optimized_code,
        semantic_result=semantic_result,
        function_name="main",
    )

    print(f"  状态: {validation_result.status.value}")
    print(f"  通过率: {validation_result.pass_rate * 100:.1f}%")

    # 保存所有结果
    save_output(output_dir, "optimized.js", preprocess_result.optimized_code)
    save_output(output_dir, "renamed.js", semantic_result.renamed_js)
    save_output(output_dir, "translated.py", semantic_result.python_code)
    save_output(output_dir, "logic_description.txt", semantic_result.logic_description)

    report = {
        "preprocess_stats": preprocess_result.stats,
        "logic_description": semantic_result.logic_description,
        "validation_status": validation_result.status.value,
        "validation_pass_rate": validation_result.pass_rate,
        "retry_count": validation_result.retry_count,
        "token_usage": semantic_result.token_usage,
        "high_complexity_functions": [
            {
                "name": f.name,
                "line": f.line,
                "cyclomatic_complexity": f.cyclomatic_complexity,
                "level": f.level.value,
            }
            for f in preprocess_result.high_complexity_functions
        ],
    }
    save_output(output_dir, "report.json", json.dumps(report, indent=2, ensure_ascii=False))

    print(f"\n[完成] 逆向结果已保存到 {output_dir}/")
    print(f"  - optimized.js          (净化后的 JS)")
    print(f"  - renamed.js            (重命名后的 JS)")
    print(f"  - translated.py         (Python 翻译)")
    print(f"  - logic_description.txt (逻辑描述)")
    print(f"  - report.json           (完整报告)")


def main():
    parser = argparse.ArgumentParser(
        description="Zenith-Reverse - JS 逆向工程工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  # 仅预处理（不需要 API 密钥）
  python zenith_cli.py target.js --mode preprocess

  # 完整逆向（需要 API 密钥）
  python zenith_cli.py target.js --mode full

  # 指定输出目录
  python zenith_cli.py target.js --mode preprocess --output ./my_output
        """,
    )

    parser.add_argument(
        "jsfile",
        help="要逆向的 JavaScript 文件路径",
    )
    parser.add_argument(
        "--mode",
        choices=["preprocess", "full"],
        default="preprocess",
        help="运行模式: preprocess=仅预处理, full=完整逆向 (默认: preprocess)",
    )
    parser.add_argument(
        "--output",
        default="./output",
        help="输出目录 (默认: ./output)",
    )

    args = parser.parse_args()

    print_banner()

    # 读取 JS 文件
    js_code = read_js_file(args.jsfile)

    # 根据模式执行
    if args.mode == "preprocess":
        mode_preprocess(js_code, args.output)
    elif args.mode == "full":
        asyncio.run(mode_full(js_code, args.output))


if __name__ == "__main__":
    main()
