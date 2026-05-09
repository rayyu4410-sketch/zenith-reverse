# -*- coding: utf-8 -*-
"""
Zenith-Reverse Validator 模块测试

测试对撞校验引擎的各项功能。
"""

import pytest
import sys
import os
import time
from unittest.mock import AsyncMock, patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.validator import (
    Validator,
    ValidationStatus,
    ValidationResult,
    CollisionResult,
    TestSample,
    CircuitBreaker,
    CircuitState,
    TokenBudget,
    validate_reverse_result,
)
from core.semantic_brain import SemanticResult


# ──────────────────────────────────────────────────
# 数据模型测试
# ──────────────────────────────────────────────────

class TestValidationStatus:
    """验证状态枚举测试"""

    def test_values(self):
        assert ValidationStatus.PASSED == "passed"
        assert ValidationStatus.FAILED == "failed"
        assert ValidationStatus.ERROR == "error"
        assert ValidationStatus.CIRCUIT_OPEN == "circuit_open"
        assert ValidationStatus.TOKEN_EXHAUSTED == "token_exhausted"


class TestTestSample:
    """测试样本测试"""

    def test_creation(self):
        sample = TestSample(
            name="test1",
            input_data={"key": "value"},
            expected_output="result",
            description="测试样本",
        )
        assert sample.name == "test1"
        assert sample.input_data == {"key": "value"}
        assert sample.expected_output == "result"


class TestCollisionResult:
    """对撞结果测试"""

    def test_match_result(self):
        result = CollisionResult(
            sample_name="test",
            js_output="hello",
            py_output="hello",
            match=True,
        )
        assert result.match is True
        assert result.diff_detail == ""

    def test_mismatch_result(self):
        result = CollisionResult(
            sample_name="test",
            js_output="hello",
            py_output="world",
            match=False,
            diff_detail="值不匹配",
        )
        assert result.match is False
        assert "不匹配" in result.diff_detail


class TestValidationResult:
    """验证结果测试"""

    def test_pass_rate(self):
        result = ValidationResult(
            status=ValidationStatus.PASSED,
            function_name="test",
            collision_results=[
                CollisionResult("s1", "a", "a", True),
                CollisionResult("s2", "b", "b", True),
                CollisionResult("s3", "c", "d", False),
            ],
        )
        assert result.pass_rate == pytest.approx(2 / 3)
        assert result.all_passed is False

    def test_all_passed(self):
        result = ValidationResult(
            status=ValidationStatus.PASSED,
            function_name="test",
            collision_results=[
                CollisionResult("s1", "a", "a", True),
                CollisionResult("s2", "b", "b", True),
            ],
        )
        assert result.all_passed is True

    def test_empty_results(self):
        result = ValidationResult(
            status=ValidationStatus.FAILED,
            function_name="test",
        )
        assert result.pass_rate == 0.0
        assert result.all_passed is False


# ──────────────────────────────────────────────────
# 熔断器测试
# ──────────────────────────────────────────────────

class TestCircuitBreaker:
    """熔断器测试"""

    def test_initial_state(self):
        cb = CircuitBreaker()
        assert cb.state == CircuitState.CLOSED
        assert cb.failure_count == 0
        assert cb.can_execute() is True

    def test_record_failure(self):
        cb = CircuitBreaker(max_failures=3)
        cb.record_failure()
        assert cb.failure_count == 1
        assert cb.state == CircuitState.CLOSED
        assert cb.can_execute() is True

    def test_circuit_opens(self):
        cb = CircuitBreaker(max_failures=3)
        for _ in range(3):
            cb.record_failure()
        assert cb.state == CircuitState.OPEN
        assert cb.can_execute() is False

    def test_circuit_recovery(self):
        cb = CircuitBreaker(max_failures=2, reset_timeout=0.1)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == CircuitState.OPEN

        # 等待恢复时间
        time.sleep(0.15)
        assert cb.can_execute() is True
        assert cb.state == CircuitState.HALF_OPEN

    def test_success_resets(self):
        cb = CircuitBreaker(max_failures=3)
        cb.record_failure()
        cb.record_failure()
        cb.record_success()
        assert cb.failure_count == 0
        assert cb.state == CircuitState.CLOSED

    def test_manual_reset(self):
        cb = CircuitBreaker(max_failures=1)
        cb.record_failure()
        assert cb.state == CircuitState.OPEN
        cb.reset()
        assert cb.state == CircuitState.CLOSED
        assert cb.failure_count == 0


# ──────────────────────────────────────────────────
# Token 预算测试
# ──────────────────────────────────────────────────

class TestTokenBudget:
    """Token 预算测试"""

    def test_initial_state(self):
        budget = TokenBudget(max_tokens=1000)
        assert budget.remaining == 1000
        assert budget.is_exhausted is False

    def test_consume(self):
        budget = TokenBudget(max_tokens=1000)
        assert budget.consume(500) is True
        assert budget.remaining == 500
        assert budget.used_tokens == 500

    def test_exhaustion(self):
        budget = TokenBudget(max_tokens=100)
        assert budget.consume(80) is True  # 触发 80% 警告
        assert budget.consume(30) is False  # 超出预算
        assert budget.is_exhausted is False  # 未消耗成功

    def test_exact_exhaustion(self):
        budget = TokenBudget(max_tokens=100)
        assert budget.consume(100) is True
        assert budget.is_exhausted is True
        assert budget.remaining == 0

    def test_over_consume(self):
        budget = TokenBudget(max_tokens=100)
        assert budget.consume(200) is False
        assert budget.used_tokens == 0  # 未消耗


# ──────────────────────────────────────────────────
# Validator 初始化测试
# ──────────────────────────────────────────────────

class TestValidatorInit:
    """Validator 初始化测试"""

    def test_default_init(self):
        v = Validator()
        assert v.max_retries == 3
        assert v.comparison_mode == "strict"
        assert v.node_sandbox is None
        assert v.semantic_brain is None

    def test_custom_init(self):
        v = Validator(
            max_retries=5,
            max_token_budget=50000,
            comparison_mode="loose",
        )
        assert v.max_retries == 5
        assert v.token_budget.max_tokens == 50000
        assert v.comparison_mode == "loose"

    def test_initial_stats(self):
        v = Validator()
        stats = v.get_stats()
        assert stats["cached_functions"] == 0
        assert stats["token_budget"]["used"] == 0
        assert stats["circuit_breaker"]["state"] == "closed"


# ──────────────────────────────────────────────────
# 差异检测测试
# ──────────────────────────────────────────────────

class TestComparison:
    """差异检测测试"""

    def setup_method(self):
        self.validator = Validator()

    def test_strict_match(self):
        match, diff = self.validator._strict_compare("hello", "hello")
        assert match is True
        assert diff == ""

    def test_strict_type_mismatch(self):
        match, diff = self.validator._strict_compare("1", 1)
        assert match is False
        assert "类型不匹配" in diff

    def test_strict_value_mismatch(self):
        match, diff = self.validator._strict_compare("hello", "world")
        assert match is False
        assert "值不匹配" in diff

    def test_loose_match(self):
        v = Validator(comparison_mode="loose")
        match, diff = v._loose_compare(1, "1")
        assert match is True

    def test_loose_mismatch(self):
        v = Validator(comparison_mode="loose")
        match, diff = v._loose_compare("hello", "world")
        assert match is False

    def test_semantic_numeric_close(self):
        v = Validator(comparison_mode="semantic")
        match, diff = v._semantic_compare(1.0, 1.00000000001)
        assert match is True

    def test_semantic_numeric_far(self):
        v = Validator(comparison_mode="semantic")
        match, diff = v._semantic_compare(1.0, 2.0)
        assert match is False

    def test_semantic_string_whitespace(self):
        v = Validator(comparison_mode="semantic")
        match, diff = v._semantic_compare("hello", "  hello  ")
        assert match is True

    def test_compare_errors_equivalent(self):
        assert Validator._compare_errors("TypeError: bad", "TypeError: wrong") is True

    def test_compare_errors_different(self):
        assert Validator._compare_errors("TypeError: bad", "ValueError: wrong") is False


# ──────────────────────────────────────────────────
# 结果提取测试
# ──────────────────────────────────────────────────

class TestResultExtraction:
    """结果提取工具测试"""

    def test_extract_output_dict(self):
        assert Validator._extract_output({"result": 42}) == 42

    def test_extract_output_none(self):
        assert Validator._extract_output({"result": None}) is None

    def test_extract_output_direct(self):
        assert Validator._extract_output(42) == 42

    def test_extract_error_dict(self):
        assert Validator._extract_error({"error": "fail"}) == "fail"

    def test_extract_error_empty(self):
        assert Validator._extract_error({"error": None}) == ""

    def test_extract_error_exception(self):
        err = ValueError("test error")
        assert "test error" in Validator._extract_error(err)

    def test_extract_time(self):
        assert Validator._extract_time({"execution_time": 100}) == 100


# ──────────────────────────────────────────────────
# Python 执行测试
# ──────────────────────────────────────────────────

class TestPythonExecution:
    """Python 代码执行测试"""

    def setup_method(self):
        self.validator = Validator()

    @pytest.mark.asyncio
    async def test_execute_simple_code(self):
        code = "result = 1 + 2"
        result = await self.validator._execute_python(code, {})
        assert result["success"] is True
        assert result["result"] == 3

    @pytest.mark.asyncio
    async def test_execute_with_input(self):
        code = "result = input_data['x'] * 2"
        result = await self.validator._execute_python(code, {"x": 5})
        assert result["success"] is True
        assert result["result"] == 10

    @pytest.mark.asyncio
    async def test_execute_with_main_function(self):
        code = """
def main(data):
    return data.get('input', '').upper()
"""
        result = await self.validator._execute_python(code, {"input": "hello"})
        assert result["success"] is True
        assert result["result"] == "HELLO"

    @pytest.mark.asyncio
    async def test_execute_syntax_error(self):
        code = "def test(:\n  pass"
        result = await self.validator._execute_python(code, {})
        assert result["success"] is False
        assert "SyntaxError" in result["error"]

    @pytest.mark.asyncio
    async def test_execute_runtime_error(self):
        code = "result = 1 / 0"
        result = await self.validator._execute_python(code, {})
        assert result["success"] is False
        assert "ZeroDivisionError" in result["error"]

    @pytest.mark.asyncio
    async def test_execution_time_recorded(self):
        code = "import time; time.sleep(0.01); result = 1"
        result = await self.validator._execute_python(code, {})
        assert result["success"] is True
        assert result["execution_time"] > 0


# ──────────────────────────────────────────────────
# 对撞测试（无沙箱模式）
# ──────────────────────────────────────────────────

class TestCollisionWithoutSandbox:
    """无沙箱模式下的对撞测试"""

    def setup_method(self):
        self.validator = Validator()  # 无 node_sandbox

    @pytest.mark.asyncio
    async def test_collision_both_succeed(self):
        js_code = "function main() { return 42; }"
        py_code = "result = 42"
        samples = [TestSample("test1", {"input": "test"})]

        # JS 无沙箱返回 None，Python 返回 42
        results = await self.validator._run_collisions(js_code, py_code, samples)
        assert len(results) == 1
        # 无沙箱时 JS 输出为 None，Python 输出为 42
        assert results[0].js_output is None
        assert results[0].py_output == 42

    @pytest.mark.asyncio
    async def test_collision_python_error(self):
        js_code = "function main() { return 1; }"
        py_code = "result = 1 / 0"
        samples = [TestSample("test1", {})]

        results = await self.validator._run_collisions(js_code, py_code, samples)
        assert len(results) == 1
        assert results[0].py_error != ""


# ──────────────────────────────────────────────────
# 反馈循环测试（Mock）
# ──────────────────────────────────────────────────

class TestFeedbackLoop:
    """反馈循环测试"""

    def setup_method(self):
        self.mock_brain = MagicMock()
        self.mock_brain.analyze = AsyncMock()
        self.validator = Validator(
            semantic_brain=self.mock_brain,
            max_retries=3,
        )

    @pytest.mark.asyncio
    async def test_feedback_message_building(self):
        failed = [
            CollisionResult("s1", "hello", "HELLO", False, diff_detail="大小写不同"),
            CollisionResult("s2", "abc", "xyz", False, diff_detail="值不同"),
        ]
        msg = Validator._build_feedback_message(failed, None)
        assert "Validation Feedback" in msg
        assert "s1" in msg
        assert "s2" in msg
        assert "大小写不同" in msg

    @pytest.mark.asyncio
    async def test_validate_passes_on_first_try(self):
        """第一次对撞就通过"""
        semantic_result = SemanticResult(
            logic_description="test",
            renamed_js="var x = 1;",
            python_code="result = 1",
        )
        samples = [TestSample("s1", {})]

        # Python 执行 result = 1 成功，JS 无沙箱返回 None
        # 两者不匹配，所以需要 mock 为都返回相同值
        with patch.object(self.validator, '_execute_js', new_callable=AsyncMock) as mock_js:
            mock_js.return_value = {"success": True, "result": 1, "error": None, "execution_time": 0}

            result = await self.validator.validate(
                "var x = 1;", semantic_result, samples, "testFunc"
            )

            assert result.status == ValidationStatus.PASSED
            assert result.retry_count == 0

    @pytest.mark.asyncio
    async def test_validate_fails_and_retries(self):
        """对撞失败后重试"""
        initial_result = SemanticResult(
            logic_description="test",
            renamed_js="var x = 1;",
            python_code="result = 'wrong'",
        )
        fixed_result = SemanticResult(
            logic_description="fixed",
            renamed_js="var x = 1;",
            python_code="result = 42",
        )
        samples = [TestSample("s1", {})]

        self.mock_brain.analyze.return_value = fixed_result

        with patch.object(self.validator, '_execute_js', new_callable=AsyncMock) as mock_js:
            mock_js.return_value = {"success": True, "result": 42, "error": None, "execution_time": 0}

            result = await self.validator.validate(
                "var x = 1;", initial_result, samples, "testFunc"
            )

            # 第一次 Python 返回 'wrong' != 42，失败
            # 反馈给 SemanticBrain 重试，第二次 Python 返回 42 == 42，通过
            assert result.status == ValidationStatus.PASSED
            assert result.retry_count == 1
            assert self.mock_brain.analyze.call_count == 1

    @pytest.mark.asyncio
    async def test_validate_all_retries_exhausted(self):
        """所有重试都失败"""
        semantic_result = SemanticResult(
            logic_description="test",
            renamed_js="var x = 1;",
            python_code="result = 'always_wrong'",
        )
        samples = [TestSample("s1", {})]

        # 每次重试都返回同样的错误代码
        self.mock_brain.analyze.return_value = semantic_result

        with patch.object(self.validator, '_execute_js', new_callable=AsyncMock) as mock_js:
            mock_js.return_value = {"success": True, "result": 42, "error": None, "execution_time": 0}

            result = await self.validator.validate(
                "var x = 1;", semantic_result, samples, "testFunc"
            )

            assert result.status == ValidationStatus.FAILED
            assert result.retry_count == 3


# ──────────────────────────────────────────────────
# 熔断策略集成测试
# ──────────────────────────────────────────────────

class TestCircuitBreakerIntegration:
    """熔断策略集成测试"""

    def setup_method(self):
        # max_retries=1 使每次 validate 只尝试一次，便于精确控制失败次数
        self.validator = Validator(
            max_retries=1,
            circuit_breaker_max_failures=2,
            circuit_breaker_reset_timeout=0.1,
        )

    @pytest.mark.asyncio
    async def test_circuit_opens_after_failures(self):
        """连续失败后熔断器打开"""
        semantic_result = SemanticResult(
            logic_description="test",
            renamed_js="code",
            python_code="result = 'wrong'",
        )
        samples = [TestSample("s1", {})]

        with patch.object(self.validator, '_execute_js', new_callable=AsyncMock) as mock_js:
            mock_js.return_value = {"success": True, "result": 42, "error": None, "execution_time": 0}

            # 第一次失败
            await self.validator.validate("code", semantic_result, samples, "f1")
            assert self.validator.circuit_breaker.failure_count == 1
            assert self.validator.circuit_breaker.state == CircuitState.CLOSED

            # 第二次失败，触发熔断
            await self.validator.validate("code", semantic_result, samples, "f2")
            assert self.validator.circuit_breaker.failure_count == 2
            assert self.validator.circuit_breaker.state == CircuitState.OPEN

            # 第三次被熔断器拒绝
            result = await self.validator.validate("code", semantic_result, samples, "f3")
            assert result.status == ValidationStatus.CIRCUIT_OPEN

    @pytest.mark.asyncio
    async def test_circuit_recovery(self):
        """熔断器恢复"""
        self.validator.circuit_breaker.state = CircuitState.OPEN
        self.validator.circuit_breaker.last_failure_time = time.time()

        # 等待恢复
        time.sleep(0.15)
        assert self.validator.circuit_breaker.can_execute() is True
        assert self.validator.circuit_breaker.state == CircuitState.HALF_OPEN


# ──────────────────────────────────────────────────
# Token 预算集成测试
# ──────────────────────────────────────────────────

class TestTokenBudgetIntegration:
    """Token 预算集成测试"""

    @pytest.mark.asyncio
    async def test_token_exhaustion_blocks_validation(self):
        """Token 耗尽后阻止验证"""
        validator = Validator(max_token_budget=0)  # 预算为 0
        semantic_result = SemanticResult(
            logic_description="test",
            renamed_js="code",
            python_code="result = 1",
        )

        result = await validator.validate("code", semantic_result, [], "f1")
        assert result.status == ValidationStatus.TOKEN_EXHAUSTED


# ──────────────────────────────────────────────────
# 缓存测试
# ──────────────────────────────────────────────────

class TestCache:
    """缓存测试"""

    @pytest.mark.asyncio
    async def test_cache_hit(self):
        """缓存命中"""
        validator = Validator()
        semantic_result = SemanticResult(
            logic_description="test",
            renamed_js="var x = 1;",
            python_code="result = 42",
        )
        samples = [TestSample("s1", {})]

        with patch.object(validator, '_execute_js', new_callable=AsyncMock) as mock_js:
            mock_js.return_value = {"success": True, "result": 42, "error": None, "execution_time": 0}

            # 第一次验证
            result1 = await validator.validate("var x = 1;", semantic_result, samples, "f1")
            assert result1.status == ValidationStatus.PASSED

            # 第二次应该命中缓存
            result2 = await validator.validate("var x = 1;", semantic_result, samples, "f1")
            assert result2.status == ValidationStatus.PASSED
            # JS 只执行了一次（缓存命中时不执行）
            assert mock_js.call_count == 1

    def test_cache_clear(self):
        validator = Validator()
        validator._verified_cache["key"] = ValidationResult(
            status=ValidationStatus.PASSED, function_name="test"
        )
        assert len(validator.get_cache()) == 1
        validator.clear_cache()
        assert len(validator.get_cache()) == 0


# ──────────────────────────────────────────────────
# 自动样本生成测试
# ──────────────────────────────────────────────────

class TestAutoSampleGeneration:
    """自动样本生成测试"""

    def test_basic_samples(self):
        samples = Validator._generate_test_samples("function test() {}", "test", 5)
        assert len(samples) == 5
        names = [s.name for s in samples]
        assert "empty_input" in names
        assert "string_hello" in names

    def test_crypto_samples(self):
        code = "function encrypt(data, key) { return aes_encrypt(data, key); }"
        samples = Validator._generate_test_samples(code, "encrypt", 10)
        names = [s.name for s in samples]
        assert "crypto_key" in names

    def test_base64_samples(self):
        code = "function encode(data) { return base64_encode(data); }"
        samples = Validator._generate_test_samples(code, "encode", 10)
        names = [s.name for s in samples]
        assert "base64_encode" in names

    def test_limit_samples(self):
        samples = Validator._generate_test_samples("code", "f", 2)
        assert len(samples) == 2


# ──────────────────────────────────────────────────
# 便捷函数测试
# ──────────────────────────────────────────────────

class TestConvenienceFunction:
    """便捷函数测试"""

    @pytest.mark.asyncio
    async def test_validate_with_auto_samples(self):
        semantic_result = SemanticResult(
            logic_description="test",
            renamed_js="var x = 1;",
            python_code="result = 42",
        )

        with patch.object(Validator, '_execute_js', new_callable=AsyncMock) as mock_js:
            mock_js.return_value = {"success": True, "result": 42, "error": None, "execution_time": 0}

            result = await validate_reverse_result(
                "var x = 1;",
                semantic_result,
                function_name="test",
            )
            assert isinstance(result, ValidationResult)

    @pytest.mark.asyncio
    async def test_validate_with_custom_samples(self):
        semantic_result = SemanticResult(
            logic_description="test",
            renamed_js="var x = 1;",
            python_code="result = 42",
        )
        samples = [TestSample("s1", {})]

        with patch.object(Validator, '_execute_js', new_callable=AsyncMock) as mock_js:
            mock_js.return_value = {"success": True, "result": 42, "error": None, "execution_time": 0}

            result = await validate_reverse_result(
                "var x = 1;",
                semantic_result,
                test_samples=samples,
                function_name="test",
            )
            assert isinstance(result, ValidationResult)


# ──────────────────────────────────────────────────
# 集成测试
# ──────────────────────────────────────────────────

class TestFullPipeline:
    """完整流水线集成测试"""

    @pytest.mark.asyncio
    async def test_preprocessor_to_validator(self):
        """PreProcessor → SemanticBrain → Validator 完整流程"""
        from core.preprocessor import preprocess_js

        js_code = """
        var _0x1a2b = 1 << 2;
        function _0x3c4d(x) {
            if (x > 0) {
                return x * 2;
            }
            return 0;
        }
        """

        # 预处理
        preprocess_result = preprocess_js(js_code)
        assert preprocess_result.optimized_code is not None

        # 模拟 SemanticBrain 结果
        semantic_result = SemanticResult(
            logic_description="Bit shift and conditional multiplication",
            renamed_js=preprocess_result.optimized_code,
            python_code="result = input_data.get('x', 0) * 2 if input_data.get('x', 0) > 0 else 0",
        )

        # 验证
        validator = Validator()
        samples = [
            TestSample("positive", {"x": 5}),
            TestSample("zero", {"x": 0}),
            TestSample("negative", {"x": -1}),
        ]

        with patch.object(validator, '_execute_js', new_callable=AsyncMock) as mock_js:
            mock_js.return_value = {"success": True, "result": 10, "error": None, "execution_time": 0}

            result = await validator.validate(
                preprocess_result.optimized_code,
                semantic_result,
                samples,
                "multiplied_value",
            )

            assert result is not None
            assert result.function_name == "multiplied_value"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
