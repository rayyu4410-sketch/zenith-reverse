# -*- coding: utf-8 -*-
"""
Zenith-Reverse 完整流水线演示

展示如何使用 PreProcessor -> SemanticBrain -> Validator 三层架构
来逆向分析一段混淆的 JavaScript 代码。

运行方式:
    python examples/full_pipeline_demo.py

注意: SemanticBrain 需要配置 LLM API 密钥才能运行。
      PreProcessor 和 Validator 可以独立运行（不需要 API）。
"""

import asyncio
import json
import sys
import os
import io

# 修复 Windows 终端编码问题
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# 添加项目根目录到路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.preprocessor import preprocess_js, PreprocessResult
from core.semantic_brain import SemanticBrain, SemanticResult
from core.validator import Validator, TestSample, ValidationResult


# ═══════════════════════════════════════════════════
# 第1步: 准备一段混淆的 JavaScript 代码
# ═══════════════════════════════════════════════════

OBFUSCATED_JS = r"""
// 这是一段典型的混淆JS代码（模拟加密函数）
var _0x1a2b = [0x48, 0x65, 0x6c, 0x6c, 0x6f];  // "Hello" 的 ASCII 码
var _0x3c4d = "\x57\x6f\x72\x6c\x64";           // "World" 的 Unicode 转义

(function() {
    console.log("IIFE executed");
})();

if (false) {
    console.log("This is dead code");
}

function _0x5e6f(_0x7a8b) {
    var _0x9c0d = "";
    for (var _0xef01 = 0; _0xef01 < _0x7a8b.length; _0xef01++) {
        var _0x2345 = _0x7a8b.charCodeAt(_0xef01);
        var _0x6789 = _0x2345 ^ 0x42;  // XOR 加密，密钥 0x42
        _0x9c0d += String.fromCharCode(_0x6789);
    }
    return _0x9c0d;
}

function _0xabcd(_0xef01) {
    var _0x1234 = 1 << 4;  // 常量折叠: 16
    var _0x5678 = _0xef01 * _0x1234;
    if (_0x5678 > 100) {
        return _0x5678 + _0x1a2b[0];
    } else if (_0x5678 < 0) {
        return 0;
    } else {
        return _0x5678;
    }
}
"""


# ═══════════════════════════════════════════════════
# 第2步: PreProcessor - AST 静态预处理
# ═══════════════════════════════════════════════════

def demo_preprocessor():
    """演示 PreProcessor 模块的使用"""
    print("=" * 60)
    print("第1步: PreProcessor (AST 静态预处理)")
    print("=" * 60)

    # 调用预处理
    result: PreprocessResult = preprocess_js(OBFUSCATED_JS)

    print("\n📋 原始代码:")
    print("-" * 40)
    print(OBFUSCATED_JS[:200] + "...")

    print("\n✨ 净化后的代码:")
    print("-" * 40)
    print(result.optimized_code)

    print("\n📊 优化统计:")
    print("-" * 40)
    for key, value in result.stats.items():
        print(f"  {key}: {value}")

    print("\n⚠️ 高复杂度函数清单:")
    print("-" * 40)
    if result.high_complexity_functions:
        for func in result.high_complexity_functions:
            print(f"  函数: {func.name}")
            print(f"  行号: {func.line}")
            print(f"  圈复杂度: {func.cyclomatic_complexity}")
            print(f"  等级: {func.level.value}")
            print()
    else:
        print("  无高复杂度函数")

    if result.warnings:
        print("\n⚠️ 警告:")
        for w in result.warnings:
            print(f"  - {w}")

    return result


# ═══════════════════════════════════════════════════
# 第3步: SemanticBrain - LLM 语义分析（需要 API 密钥）
# ═══════════════════════════════════════════════════

async def demo_semantic_brain(preprocess_result: PreprocessResult):
    """演示 SemanticBrain 模块的使用"""
    print("\n" + "=" * 60)
    print("第2步: SemanticBrain (LLM 语义分析)")
    print("=" * 60)

    # 检查 API 密钥
    from core.config import get_settings
    settings = get_settings()

    if not settings.model_api_key or settings.model_api_key == "your-model-api-key":
        print("\n⚠️ 未配置 LLM API 密钥，跳过 SemanticBrain 演示")
        print("   请在 .env 文件中设置 MODEL_API_KEY")
        print("   示例: MODEL_API_KEY=sk-xxxxxxxxxxxx")

        # 返回模拟结果用于演示 Validator
        return SemanticResult(
            logic_description="[模拟] XOR加密函数，密钥0x42，用于字符串混淆",
            renamed_js=preprocess_result.optimized_code,
            python_code="""
def xor_encrypt_decrypt(input_str: str, key: int = 0x42) -> str:
    \"\"\"XOR 加密/解密函数\"\"\"
    result = ""
    for char in input_str:
        char_code = ord(char)
        xored = char_code ^ key
        result += chr(xored)
    return result

def calculate_value(x: int) -> int:
    \"\"\"计算函数\"\"\"
    multiplier = 16  # 原始: 1 << 4
    value = x * multiplier
    if value > 100:
        return value + 72  # 0x48 = 72 (Hello[0])
    elif value < 0:
        return 0
    else:
        return value
""",
        )

    # 创建 SemanticBrain 实例
    brain = SemanticBrain()

    # 构建高复杂度函数信息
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

    print("\n🤖 正在调用 LLM 分析...")
    print("   (这可能需要 10-30 秒)")

    # 调用分析
    result: SemanticResult = await brain.analyze(
        js_code=preprocess_result.optimized_code,
        context=preprocess_result.stats,
        high_complexity_functions=high_complexity,
    )

    print("\n📝 逻辑描述:")
    print("-" * 40)
    print(result.logic_description)

    print("\n🔄 重命名后的 JS:")
    print("-" * 40)
    print(result.renamed_js[:500])

    print("\n🐍 Python 翻译:")
    print("-" * 40)
    print(result.python_code)

    print(f"\n📊 Token 使用: {result.token_usage}")
    print(f"🔄 重试次数: {result.retry_count}")

    if result.warnings:
        print("\n⚠️ 警告:")
        for w in result.warnings:
            print(f"  - {w}")

    return result


# ═══════════════════════════════════════════════════
# 第4步: Validator - 对撞校验
# ═══════════════════════════════════════════════════

async def demo_validator(
    original_js: str,
    semantic_result: SemanticResult,
):
    """演示 Validator 模块的使用"""
    print("\n" + "=" * 60)
    print("第3步: Validator (对撞校验)")
    print("=" * 60)

    # 创建测试样本
    test_samples = [
        TestSample(
            name="test_hello",
            input_data={"input": "Hello"},
            description="测试 Hello 字符串",
        ),
        TestSample(
            name="test_world",
            input_data={"input": "World"},
            description="测试 World 字符串",
        ),
        TestSample(
            name="test_number",
            input_data={"input": 10},
            description="测试数值输入",
        ),
    ]

    # 创建 Validator（无 Node.js 沙箱，仅测试 Python 端）
    validator = Validator(
        max_retries=2,
        comparison_mode="strict",
    )

    print("\n🔍 正在执行对撞校验...")
    print(f"   测试样本数: {len(test_samples)}")

    # 执行验证
    result: ValidationResult = await validator.validate(
        original_js=original_js,
        semantic_result=semantic_result,
        test_samples=test_samples,
        function_name="xor_encrypt",
    )

    print(f"\n📊 验证结果:")
    print("-" * 40)
    print(f"  状态: {result.status.value}")
    print(f"  通过率: {result.pass_rate * 100:.1f}%")
    print(f"  重试次数: {result.retry_count}")
    print(f"  Token 消耗: {result.total_tokens_used}")

    if result.collision_results:
        print(f"\n📋 对撞详情:")
        for cr in result.collision_results:
            status = "✓" if cr.match else "✗"
            print(f"  {status} {cr.sample_name}: JS={repr(cr.js_output)} vs Py={repr(cr.py_output)}")
            if cr.diff_detail:
                print(f"    差异: {cr.diff_detail}")

    # 显示统计
    stats = validator.get_stats()
    print(f"\n📈 Validator 统计:")
    print(f"  缓存函数数: {stats['cached_functions']}")
    print(f"  熔断器状态: {stats['circuit_breaker']['state']}")

    return result


# ═══════════════════════════════════════════════════
# 主函数: 运行完整流水线
# ═══════════════════════════════════════════════════

async def main():
    """运行完整的逆向分析流水线"""
    print("╔══════════════════════════════════════════════════════════╗")
    print("║         Zenith-Reverse 完整流水线演示                    ║")
    print("╚══════════════════════════════════════════════════════════╝")

    # 第1步: 预处理
    preprocess_result = demo_preprocessor()

    # 第2步: LLM 语义分析
    semantic_result = await demo_semantic_brain(preprocess_result)

    # 第3步: 对撞校验
    validation_result = await demo_validator(
        original_js=preprocess_result.optimized_code,
        semantic_result=semantic_result,
    )

    # 总结
    print("\n" + "=" * 60)
    print("📊 流水线总结")
    print("=" * 60)
    print(f"  预处理: 优化了 {preprocess_result.stats['constant_folded']} 个常量, "
          f"还原了 {preprocess_result.stats['strings_restored']} 个字符串, "
          f"移除了 {preprocess_result.stats['iife_removed']} 个 IIFE, "
          f"删除了 {preprocess_result.stats['dead_code_removed']} 处死代码")
    print(f"  LLM分析: {semantic_result.logic_description[:80]}...")
    print(f"  对撞校验: {validation_result.status.value} (通过率 {validation_result.pass_rate * 100:.1f}%)")

    print("\n✅ 流水线演示完成!")


if __name__ == "__main__":
    asyncio.run(main())
