# -*- coding: utf-8 -*-
"""
Zenith-Reverse SemanticBrain 模块测试

测试 LLM 逻辑推导层的各项功能。
由于 LLM API 调用需要真实密钥，测试主要覆盖：
- 数据模型和初始化
- 消息构建
- 响应解析
- 输出验证
- 自愈机制（使用 mock）
"""

import pytest
import json
import sys
import os
from unittest.mock import AsyncMock, patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.semantic_brain import (
    SemanticBrain,
    SemanticResult,
    HealingContext,
    AnalysisStage,
    SYSTEM_PROMPT,
    HEALING_PROMPT_SUFFIX,
    analyze_js,
    rename_js_identifiers,
    translate_js_to_python,
)


# ──────────────────────────────────────────────────
# 数据模型测试
# ──────────────────────────────────────────────────

class TestSemanticResult:
    """SemanticResult 数据类测试"""

    def test_creation(self):
        result = SemanticResult(
            logic_description="test logic",
            renamed_js="var x = 1;",
            python_code="x = 1",
        )
        assert result.logic_description == "test logic"
        assert result.renamed_js == "var x = 1;"
        assert result.python_code == "x = 1"
        assert result.raw_response == ""
        assert result.model_version == ""
        assert result.token_usage == {}
        assert result.retry_count == 0
        assert result.warnings == []

    def test_full_creation(self):
        result = SemanticResult(
            logic_description="test",
            renamed_js="code",
            python_code="py",
            raw_response="raw",
            model_version="gpt-4",
            token_usage={"prompt": 100, "completion": 50, "total": 150},
            retry_count=2,
            warnings=["warning1"],
        )
        assert result.retry_count == 2
        assert len(result.warnings) == 1


class TestHealingContext:
    """HealingContext 数据类测试"""

    def test_creation(self):
        ctx = HealingContext(
            error_message="syntax error",
            error_type="validation_error",
            failed_code="bad code",
            attempt=1,
        )
        assert ctx.error_message == "syntax error"
        assert ctx.attempt == 1
        assert ctx.previous_result is None


class TestAnalysisStage:
    """AnalysisStage 枚举测试"""

    def test_values(self):
        assert AnalysisStage.CODE_FLOW == "code_flow_analysis"
        assert AnalysisStage.SEMANTIC_INFERENCE == "semantic_inference"
        assert AnalysisStage.ALGORITHM_IDENTIFICATION == "algorithm_identification"
        assert AnalysisStage.LOGIC_REPLACEMENT == "logic_replacement"


# ──────────────────────────────────────────────────
# SemanticBrain 初始化测试
# ──────────────────────────────────────────────────

class TestSemanticBrainInit:
    """SemanticBrain 初始化测试"""

    def test_default_init(self):
        brain = SemanticBrain()
        assert brain.max_retries == 3
        assert brain.timeout == 120.0
        assert brain._total_tokens == {"prompt": 0, "completion": 0, "total": 0}

    def test_custom_init(self):
        brain = SemanticBrain(
            api_endpoint="https://custom.api.com/v1",
            api_key="test-key",
            model_version="gpt-3.5-turbo",
            max_retries=5,
            timeout=60.0,
        )
        assert brain.api_endpoint == "https://custom.api.com/v1"
        assert brain.api_key == "test-key"
        assert brain.model_version == "gpt-3.5-turbo"
        assert brain.max_retries == 5
        assert brain.timeout == 60.0

    def test_token_usage_initial(self):
        brain = SemanticBrain()
        usage = brain.get_token_usage()
        assert usage == {"prompt": 0, "completion": 0, "total": 0}


# ──────────────────────────────────────────────────
# 系统提示测试
# ──────────────────────────────────────────────────

class TestSystemPrompt:
    """系统提示内容测试"""

    def test_contains_chain_of_thought(self):
        assert "Code Flow Analysis" in SYSTEM_PROMPT
        assert "Semantic Inference" in SYSTEM_PROMPT
        assert "Algorithm Identification" in SYSTEM_PROMPT
        assert "Logic Replacement" in SYSTEM_PROMPT

    def test_contains_renaming_rules(self):
        assert "snake_case" in SYSTEM_PROMPT
        assert "aes_" in SYSTEM_PROMPT
        assert "rsa_" in SYSTEM_PROMPT

    def test_contains_translation_rules(self):
        assert "pycryptodome" in SYSTEM_PROMPT
        assert "Python 3.10+" in SYSTEM_PROMPT

    def test_contains_json_format(self):
        assert "logic_description" in SYSTEM_PROMPT
        assert "renamed_js" in SYSTEM_PROMPT
        assert "python_code" in SYSTEM_PROMPT

    def test_healing_prompt_template(self):
        assert "{error_type}" in HEALING_PROMPT_SUFFIX
        assert "{error_message}" in HEALING_PROMPT_SUFFIX
        assert "{failed_code}" in HEALING_PROMPT_SUFFIX
        assert "{attempt}" in HEALING_PROMPT_SUFFIX


# ──────────────────────────────────────────────────
# 消息构建测试
# ──────────────────────────────────────────────────

class TestMessageBuilding:
    """消息构建测试"""

    def setup_method(self):
        self.brain = SemanticBrain()

    def test_basic_message(self):
        msg = self.brain._build_user_message("var x = 1;")
        assert "var x = 1;" in msg
        assert "```javascript" in msg
        assert "```" in msg

    def test_message_with_context(self):
        context = {"constant_folded": 5, "strings_restored": 3}
        msg = self.brain._build_user_message("code", context=context)
        assert "Preprocessing Context" in msg
        assert "constant_folded" in msg

    def test_message_with_complex_functions(self):
        functions = [
            {
                "name": "complexFunc",
                "line": 10,
                "cyclomatic_complexity": 15,
                "level": "high",
                "code_snippet": "function complexFunc() { ... }",
            }
        ]
        msg = self.brain._build_user_message("code", high_complexity_functions=functions)
        assert "High Complexity Functions" in msg
        assert "complexFunc" in msg
        assert "15" in msg

    def test_message_without_optional(self):
        msg = self.brain._build_user_message("code")
        assert "Preprocessing Context" not in msg
        assert "High Complexity Functions" not in msg


# ──────────────────────────────────────────────────
# 响应解析测试
# ──────────────────────────────────────────────────

class TestResponseParsing:
    """响应解析测试"""

    def test_parse_valid_json(self):
        raw = json.dumps({
            "logic_description": "This code encrypts data",
            "renamed_js": "var encrypted_data = aes_encrypt(input);",
            "python_code": "encrypted_data = aes_encrypt(input_data)",
        })
        result = SemanticBrain._parse_response(raw)
        assert result["logic_description"] == "This code encrypts data"
        assert "aes_encrypt" in result["renamed_js"]

    def test_parse_json_in_codeblock(self):
        raw = """Here is the analysis:
```json
{
    "logic_description": "test",
    "renamed_js": "var x = 1;",
    "python_code": "x = 1"
}
```"""
        result = SemanticBrain._parse_response(raw)
        assert result["logic_description"] == "test"

    def test_parse_invalid_json(self):
        with pytest.raises(ValueError, match="JSON"):
            SemanticBrain._parse_response("not json at all")

    def test_parse_missing_field(self):
        raw = json.dumps({"logic_description": "test"})
        with pytest.raises(ValueError, match="缺少必需字段"):
            SemanticBrain._parse_response(raw)

    def test_parse_non_string_fields(self):
        raw = json.dumps({
            "logic_description": 123,
            "renamed_js": True,
            "python_code": None,
        })
        result = SemanticBrain._parse_response(raw)
        assert isinstance(result["logic_description"], str)
        assert isinstance(result["renamed_js"], str)


# ──────────────────────────────────────────────────
# 输出验证测试
# ──────────────────────────────────────────────────

class TestOutputValidation:
    """输出验证测试"""

    def test_valid_output(self):
        data = {
            "logic_description": "test",
            "renamed_js": "var x = 1;",
            "python_code": "x = 1",
        }
        errors = SemanticBrain._validate_output(data)
        assert errors == []

    def test_unmatched_braces_js(self):
        data = {
            "logic_description": "test",
            "renamed_js": "function test() {",
            "python_code": "pass",
        }
        errors = SemanticBrain._validate_output(data)
        assert any("花括号" in e for e in errors)

    def test_unmatched_parens_js(self):
        data = {
            "logic_description": "test",
            "renamed_js": "var x = (1 + 2;",
            "python_code": "pass",
        }
        errors = SemanticBrain._validate_output(data)
        assert any("圆括号" in e for e in errors)

    def test_invalid_python_syntax(self):
        data = {
            "logic_description": "test",
            "renamed_js": "var x = 1;",
            "python_code": "def test(:\n  pass",
        }
        errors = SemanticBrain._validate_output(data)
        assert any("python_code" in e for e in errors)

    def test_valid_python(self):
        data = {
            "logic_description": "test",
            "renamed_js": "var x = 1;",
            "python_code": "def test():\n    pass",
        }
        errors = SemanticBrain._validate_output(data)
        assert errors == []

    def test_empty_renamed_js(self):
        data = {
            "logic_description": "test",
            "renamed_js": "",
            "python_code": "x = 1",
        }
        errors = SemanticBrain._validate_output(data)
        assert errors == []

    def test_empty_python_code(self):
        data = {
            "logic_description": "test",
            "renamed_js": "var x = 1;",
            "python_code": "",
        }
        errors = SemanticBrain._validate_output(data)
        assert errors == []


# ──────────────────────────────────────────────────
# 自愈机制测试（Mock）
# ──────────────────────────────────────────────────

class TestHealingMechanism:
    """自愈机制测试"""

    def setup_method(self):
        self.brain = SemanticBrain(
            api_key="test-key",
            max_retries=3,
        )

    @pytest.mark.asyncio
    async def test_success_on_first_try(self):
        """第一次尝试就成功"""
        valid_response = json.dumps({
            "logic_description": "test logic",
            "renamed_js": "var x = 1;",
            "python_code": "x = 1",
        })

        with patch.object(self.brain, '_call_llm', new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = (valid_response, {"prompt": 10, "completion": 5, "total": 15})

            result = await self.brain._call_with_healing("test message", "var x = 1;")

            assert result.logic_description == "test logic"
            assert result.retry_count == 0
            assert mock_llm.call_count == 1

    @pytest.mark.asyncio
    async def test_healing_on_validation_failure(self):
        """验证失败后自愈成功"""
        invalid_response = json.dumps({
            "logic_description": "test",
            "renamed_js": "function test() {",  # 括号不匹配
            "python_code": "pass",
        })
        valid_response = json.dumps({
            "logic_description": "fixed logic",
            "renamed_js": "function test() {}",
            "python_code": "def test(): pass",
        })

        with patch.object(self.brain, '_call_llm', new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = [
                (invalid_response, {"prompt": 10, "completion": 5, "total": 15}),
                (valid_response, {"prompt": 10, "completion": 5, "total": 15}),
            ]

            result = await self.brain._call_with_healing("test message", "code")

            assert result.logic_description == "fixed logic"
            assert result.retry_count == 1
            assert mock_llm.call_count == 2
            assert len(result.warnings) > 0

    @pytest.mark.asyncio
    async def test_all_retries_exhausted(self):
        """所有重试都失败"""
        invalid_response = json.dumps({
            "logic_description": "test",
            "renamed_js": "function test() {",
            "python_code": "pass",
        })

        with patch.object(self.brain, '_call_llm', new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = (invalid_response, {"prompt": 10, "completion": 5, "total": 15})

            result = await self.brain._call_with_healing("test message", "original code")

            assert result.retry_count == 3
            assert result.renamed_js == "original code"  # 回退到原始代码
            assert "分析失败" in result.logic_description
            assert mock_llm.call_count == 3

    @pytest.mark.asyncio
    async def test_api_error_healing(self):
        """API 错误后自愈"""
        import httpx

        valid_response = json.dumps({
            "logic_description": "ok",
            "renamed_js": "var x = 1;",
            "python_code": "x = 1",
        })

        with patch.object(self.brain, '_call_llm', new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = [
                httpx.ConnectError("Connection failed"),
                (valid_response, {"prompt": 10, "completion": 5, "total": 15}),
            ]

            result = await self.brain._call_with_healing("test", "code")

            assert result.logic_description == "ok"
            assert mock_llm.call_count == 2

    @pytest.mark.asyncio
    async def test_healing_context_built(self):
        """验证自愈上下文包含错误信息"""
        invalid_response = json.dumps({
            "logic_description": "test",
            "renamed_js": "function test() {",
            "python_code": "pass",
        })
        valid_response = json.dumps({
            "logic_description": "ok",
            "renamed_js": "function test() {}",
            "python_code": "def test(): pass",
        })

        with patch.object(self.brain, '_call_llm', new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = [
                (invalid_response, {"prompt": 10, "completion": 5, "total": 15}),
                (valid_response, {"prompt": 10, "completion": 5, "total": 15}),
            ]

            await self.brain._call_with_healing("original message", "code")

            # 第二次调用的消息应该包含自愈上下文
            second_call_args = mock_llm.call_args_list[1]
            second_message = second_call_args[0][1]  # user_message 参数
            assert "Self-Healing Context" in second_message
            assert "attempt #2" in second_message


# ──────────────────────────────────────────────────
# Token 统计测试
# ──────────────────────────────────────────────────

class TestTokenTracking:
    """Token 使用统计测试"""

    def setup_method(self):
        self.brain = SemanticBrain(api_key="test-key")

    @pytest.mark.asyncio
    async def test_token_accumulation(self):
        """Token 累计统计 - 验证每次调用返回正确的 token_usage"""
        valid_response = json.dumps({
            "logic_description": "test",
            "renamed_js": "var x = 1;",
            "python_code": "x = 1",
        })

        with patch.object(self.brain, '_call_llm', new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = (valid_response, {"prompt": 100, "completion": 50, "total": 150})

            result1 = await self.brain._call_with_healing("msg", "code")
            result2 = await self.brain._call_with_healing("msg", "code")

            # 验证每次调用返回的 token_usage 正确
            assert result1.token_usage["prompt"] == 100
            assert result1.token_usage["total"] == 150
            assert result2.token_usage["prompt"] == 100
            assert result2.token_usage["total"] == 150


# ──────────────────────────────────────────────────
# 便捷函数测试
# ──────────────────────────────────────────────────

class TestConvenienceFunctions:
    """便捷函数测试"""

    @pytest.mark.asyncio
    async def test_analyze_js_function(self):
        valid_response = json.dumps({
            "logic_description": "test",
            "renamed_js": "var x = 1;",
            "python_code": "x = 1",
        })

        with patch.object(SemanticBrain, '_call_llm', new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = (valid_response, {"prompt": 10, "completion": 5, "total": 15})

            result = await analyze_js("var x = 1;", api_key="test-key")
            assert isinstance(result, SemanticResult)

    @pytest.mark.asyncio
    async def test_rename_function(self):
        valid_response = json.dumps({
            "logic_description": "renamed",
            "renamed_js": "var data = 1;",
            "python_code": "",
        })

        with patch.object(SemanticBrain, '_call_llm', new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = (valid_response, {"prompt": 10, "completion": 5, "total": 15})

            result = await rename_js_identifiers("var _0x1a2b = 1;", api_key="test-key")
            assert isinstance(result, SemanticResult)

    @pytest.mark.asyncio
    async def test_translate_function(self):
        valid_response = json.dumps({
            "logic_description": "translated",
            "renamed_js": "var x = 1;",
            "python_code": "x = 1",
        })

        with patch.object(SemanticBrain, '_call_llm', new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = (valid_response, {"prompt": 10, "completion": 5, "total": 15})

            result = await translate_js_to_python("var x = 1;", api_key="test-key")
            assert isinstance(result, SemanticResult)


# ──────────────────────────────────────────────────
# 集成测试
# ──────────────────────────────────────────────────

class TestIntegration:
    """集成测试"""

    def test_brain_with_preprocessor_result(self):
        """测试 SemanticBrain 与 PreProcessor 结果的集成"""
        from core.preprocessor import preprocess_js

        js_code = """
        var _0x1a2b = "\\x48\\x65\\x6c\\x6c\\x6f";
        var _0x3c4d = 1 << 2;
        (function() { console.log("IIFE"); })();
        if (false) { console.log("dead"); }
        function _0x5e6f(x) {
            if (x > 0) {
                for (var i = 0; i < x; i++) {
                    if (i % 2 === 0) console.log(i);
                }
            }
            return x;
        }
        """

        # 预处理
        preprocess_result = preprocess_js(js_code)

        # 验证预处理结果可以传递给 SemanticBrain
        brain = SemanticBrain(api_key="test-key")
        msg = brain._build_user_message(
            preprocess_result.optimized_code,
            context=preprocess_result.stats,
            high_complexity_functions=[
                {
                    "name": f.name,
                    "line": f.line,
                    "cyclomatic_complexity": f.cyclomatic_complexity,
                    "level": f.level.value,
                    "code_snippet": f.code_snippet,
                }
                for f in preprocess_result.high_complexity_functions
            ],
        )

        assert "```javascript" in msg
        assert "Preprocessing Context" in msg


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
