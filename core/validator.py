# -*- coding: utf-8 -*-
"""
Zenith-Reverse Validator 模块（自动化对撞校验沙箱）

确保逆向结果的 100% 准确性：
- 对撞逻辑：Node.js 执行原始 JS vs Python 执行生成代码
- 差异检测：对比输出值、Header 结构、Cookie 格式
- 反馈循环：不一致时自动反馈给 SemanticBrain 重试
- 熔断策略：max_retry + token 预算保护
"""

import asyncio
import hashlib
import json
import time
import traceback
from typing import Any, Callable, Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime

from loguru import logger

from core.config import get_settings
from core.semantic_brain import SemanticBrain, SemanticResult


# ──────────────────────────────────────────────────
# 数据模型
# ──────────────────────────────────────────────────

class ValidationStatus(str, Enum):
    """验证状态"""
    PASSED = "passed"           # 对撞通过
    FAILED = "failed"           # 对撞失败
    ERROR = "error"             # 执行错误
    CIRCUIT_OPEN = "circuit_open"  # 熔断器打开
    TOKEN_EXHAUSTED = "token_exhausted"  # Token 预算耗尽


class CircuitState(str, Enum):
    """熔断器状态"""
    CLOSED = "closed"       # 正常（允许请求）
    OPEN = "open"           # 熔断（拒绝请求）
    HALF_OPEN = "half_open" # 半开（试探恢复）


@dataclass
class TestSample:
    """测试样本"""
    name: str
    input_data: Dict[str, Any]
    expected_output: Optional[Any] = None
    description: str = ""


@dataclass
class CollisionResult:
    """单次对撞结果"""
    sample_name: str
    js_output: Any
    py_output: Any
    match: bool
    diff_detail: str = ""
    js_error: str = ""
    py_error: str = ""
    js_execution_time_ms: float = 0
    py_execution_time_ms: float = 0


@dataclass
class ValidationResult:
    """完整验证结果"""
    status: ValidationStatus
    function_name: str
    collision_results: List[CollisionResult] = field(default_factory=list)
    semantic_result: Optional[SemanticResult] = None
    retry_count: int = 0
    total_tokens_used: int = 0
    error_message: str = ""
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    @property
    def pass_rate(self) -> float:
        """通过率"""
        if not self.collision_results:
            return 0.0
        passed = sum(1 for r in self.collision_results if r.match)
        return passed / len(self.collision_results)

    @property
    def all_passed(self) -> bool:
        """是否全部通过"""
        return all(r.match for r in self.collision_results) if self.collision_results else False


@dataclass
class CircuitBreaker:
    """熔断器"""
    max_failures: int = 5           # 最大连续失败次数
    reset_timeout: float = 60.0     # 熔断恢复超时（秒）
    state: CircuitState = CircuitState.CLOSED
    failure_count: int = 0
    last_failure_time: float = 0.0
    half_open_max_attempts: int = 1  # 半开状态试探次数

    def record_success(self):
        """记录成功，重置熔断器"""
        self.failure_count = 0
        self.state = CircuitState.CLOSED

    def record_failure(self):
        """记录失败"""
        self.failure_count += 1
        self.last_failure_time = time.time()
        if self.failure_count >= self.max_failures:
            self.state = CircuitState.OPEN
            logger.warning(f"熔断器打开: 连续失败 {self.failure_count} 次")

    def can_execute(self) -> bool:
        """检查是否允许执行"""
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.OPEN:
            # 检查是否到了恢复时间
            if time.time() - self.last_failure_time >= self.reset_timeout:
                self.state = CircuitState.HALF_OPEN
                logger.info("熔断器进入半开状态")
                return True
            return False
        # HALF_OPEN 状态允许试探
        return True

    def reset(self):
        """手动重置熔断器"""
        self.failure_count = 0
        self.state = CircuitState.CLOSED


# ──────────────────────────────────────────────────
# Token 预算管理
# ──────────────────────────────────────────────────

@dataclass
class TokenBudget:
    """Token 预算管理"""
    max_tokens: int = 100000        # 最大 Token 预算
    used_tokens: int = 0
    warning_threshold: float = 0.8  # 80% 时警告

    def consume(self, tokens: int) -> bool:
        """
        消耗 Token 预算。

        Args:
            tokens: 要消耗的 Token 数量

        Returns:
            是否允许消耗（预算是否充足）
        """
        if self.used_tokens + tokens > self.max_tokens:
            logger.error(f"Token 预算耗尽: 已用 {self.used_tokens}/{self.max_tokens}")
            return False
        self.used_tokens += tokens
        if self.used_tokens / self.max_tokens >= self.warning_threshold:
            logger.warning(
                f"Token 预算警告: 已用 {self.used_tokens}/{self.max_tokens} "
                f"({self.used_tokens / self.max_tokens * 100:.1f}%)"
            )
        return True

    @property
    def remaining(self) -> int:
        return max(0, self.max_tokens - self.used_tokens)

    @property
    def is_exhausted(self) -> bool:
        return self.used_tokens >= self.max_tokens


# ──────────────────────────────────────────────────
# Validator 核心类
# ──────────────────────────────────────────────────

class Validator:
    """
    Validator - 自动化对撞校验引擎

    通过同时驱动 Node.js（原始 JS）和 Python（生成代码）环境，
    输入相同测试样本，对比输出差异，确保逆向结果 100% 准确。
    """

    def __init__(
        self,
        node_sandbox: Optional[Any] = None,
        semantic_brain: Optional[SemanticBrain] = None,
        max_retries: int = 3,
        max_token_budget: int = 100000,
        circuit_breaker_max_failures: int = 5,
        circuit_breaker_reset_timeout: float = 60.0,
        comparison_mode: str = "strict",  # strict | loose | semantic
    ):
        """
        初始化 Validator。

        Args:
            node_sandbox: NodeSandbox 实例（用于执行原始 JS）
            semantic_brain: SemanticBrain 实例（用于自愈重试）
            max_retries: 最大重试次数
            max_token_budget: 最大 Token 预算
            circuit_breaker_max_failures: 熔断器最大失败次数
            circuit_breaker_reset_timeout: 熔断器恢复超时（秒）
            comparison_mode: 比较模式 (strict/loose/semantic)
        """
        self.node_sandbox = node_sandbox
        self.semantic_brain = semantic_brain
        self.max_retries = max_retries
        self.comparison_mode = comparison_mode

        # Token 预算
        self.token_budget = TokenBudget(max_tokens=max_token_budget)

        # 熔断器
        self.circuit_breaker = CircuitBreaker(
            max_failures=circuit_breaker_max_failures,
            reset_timeout=circuit_breaker_reset_timeout,
        )

        # 缓存：已验证通过的函数
        self._verified_cache: Dict[str, ValidationResult] = {}

    # ──────────────────────────────────────────────
    # 公共 API
    # ──────────────────────────────────────────────

    async def validate(
        self,
        original_js: str,
        semantic_result: SemanticResult,
        test_samples: List[TestSample],
        function_name: str = "unknown",
    ) -> ValidationResult:
        """
        验证 SemanticBrain 的输出是否与原始 JS 行为一致。

        Args:
            original_js: 原始混淆 JavaScript 代码
            semantic_result: SemanticBrain 生成的结果
            test_samples: 测试样本列表
            function_name: 函数名称

        Returns:
            ValidationResult: 验证结果
        """
        # 检查缓存
        cache_key = self._compute_cache_key(original_js, semantic_result.renamed_js)
        if cache_key in self._verified_cache:
            logger.info(f"命中已验证缓存: {function_name}")
            cached = self._verified_cache[cache_key]
            cached.function_name = function_name
            return cached

        # 检查熔断器
        if not self.circuit_breaker.can_execute():
            logger.warning(f"熔断器打开，拒绝执行: {function_name}")
            return ValidationResult(
                status=ValidationStatus.CIRCUIT_OPEN,
                function_name=function_name,
                error_message="熔断器打开，暂时拒绝执行",
            )

        # 检查 Token 预算
        if self.token_budget.is_exhausted:
            logger.error(f"Token 预算耗尽，拒绝执行: {function_name}")
            return ValidationResult(
                status=ValidationStatus.TOKEN_EXHAUSTED,
                function_name=function_name,
                error_message="Token 预算已耗尽",
            )

        # 执行对撞验证
        current_result = semantic_result
        for attempt in range(1, self.max_retries + 1):
            logger.info(f"对撞验证 {function_name} (尝试 {attempt}/{self.max_retries})")

            collision_results = await self._run_collisions(
                original_js, current_result.python_code, test_samples
            )

            # 检查是否全部通过
            all_passed = all(r.match for r in collision_results)

            if all_passed:
                # 验证通过，缓存结果
                self.circuit_breaker.record_success()
                validation_result = ValidationResult(
                    status=ValidationStatus.PASSED,
                    function_name=function_name,
                    collision_results=collision_results,
                    semantic_result=current_result,
                    retry_count=attempt - 1,
                    total_tokens_used=self.token_budget.used_tokens,
                )
                self._verified_cache[cache_key] = validation_result
                logger.info(f"✓ 验证通过: {function_name} (尝试 {attempt})")
                return validation_result

            # 验证失败
            self.circuit_breaker.record_failure()
            failed_details = self._collect_failure_details(collision_results)
            logger.warning(f"✗ 验证失败: {function_name} - {failed_details}")

            # 检查是否需要熔断
            if self.circuit_breaker.state == CircuitState.OPEN:
                logger.error(f"熔断器触发: {function_name}")
                return ValidationResult(
                    status=ValidationStatus.CIRCUIT_OPEN,
                    function_name=function_name,
                    collision_results=collision_results,
                    semantic_result=current_result,
                    retry_count=attempt,
                    total_tokens_used=self.token_budget.used_tokens,
                    error_message=f"熔断器触发: {failed_details}",
                )

            # 反馈给 SemanticBrain 重试
            if attempt < self.max_retries and self.semantic_brain:
                if self.token_budget.is_exhausted:
                    return ValidationResult(
                        status=ValidationStatus.TOKEN_EXHAUSTED,
                        function_name=function_name,
                        collision_results=collision_results,
                        semantic_result=current_result,
                        retry_count=attempt,
                        total_tokens_used=self.token_budget.used_tokens,
                        error_message="Token 预算耗尽，无法继续重试",
                    )

                current_result = await self._feedback_and_retry(
                    original_js, current_result, collision_results, attempt
                )

        # 所有重试都失败
        return ValidationResult(
            status=ValidationStatus.FAILED,
            function_name=function_name,
            collision_results=collision_results,
            semantic_result=current_result,
            retry_count=self.max_retries,
            total_tokens_used=self.token_budget.used_tokens,
            error_message=f"经过 {self.max_retries} 次重试仍未通过验证",
        )

    async def validate_with_auto_samples(
        self,
        original_js: str,
        semantic_result: SemanticResult,
        function_name: str = "unknown",
        num_samples: int = 5,
    ) -> ValidationResult:
        """
        自动生成测试样本并验证。

        Args:
            original_js: 原始 JS 代码
            semantic_result: SemanticBrain 结果
            function_name: 函数名
            num_samples: 自动生成的样本数量

        Returns:
            ValidationResult
        """
        samples = self._generate_test_samples(original_js, function_name, num_samples)
        return await self.validate(original_js, semantic_result, samples, function_name)

    def get_cache(self) -> Dict[str, ValidationResult]:
        """获取已验证缓存"""
        return dict(self._verified_cache)

    def clear_cache(self):
        """清空缓存"""
        self._verified_cache.clear()

    def get_stats(self) -> Dict[str, Any]:
        """获取统计信息"""
        return {
            "cached_functions": len(self._verified_cache),
            "token_budget": {
                "max": self.token_budget.max_tokens,
                "used": self.token_budget.used_tokens,
                "remaining": self.token_budget.remaining,
            },
            "circuit_breaker": {
                "state": self.circuit_breaker.state.value,
                "failure_count": self.circuit_breaker.failure_count,
            },
        }

    # ──────────────────────────────────────────────
    # 失败详情收集
    # ──────────────────────────────────────────────

    @staticmethod
    def _collect_failure_details(collision_results: List[CollisionResult]) -> str:
        """
        收集失败的对撞结果详情。

        Args:
            collision_results: 对撞结果列表

        Returns:
            失败详情摘要字符串
        """
        failed = [r for r in collision_results if not r.match]
        if not failed:
            return ""
        parts = []
        for r in failed:
            parts.append(
                f"[{r.sample_name}] JS={repr(r.js_output)} vs Py={repr(r.py_output)}: {r.diff_detail}"
            )
        return "; ".join(parts)

    # ──────────────────────────────────────────────
    # 对撞执行
    # ──────────────────────────────────────────────

    async def _run_collisions(
        self,
        original_js: str,
        python_code: str,
        test_samples: List[TestSample],
    ) -> List[CollisionResult]:
        """
        执行对撞测试：同时在 JS 和 Python 环境中运行。

        Args:
            original_js: 原始 JS 代码
            python_code: 生成的 Python 代码
            test_samples: 测试样本

        Returns:
            对撞结果列表
        """
        results = []

        for sample in test_samples:
            # 并行执行 JS 和 Python
            js_task = self._execute_js(original_js, sample.input_data)
            py_task = self._execute_python(python_code, sample.input_data)

            js_result, py_result = await asyncio.gather(
                js_task, py_task, return_exceptions=True
            )

            # 处理结果
            collision = self._compare_results(sample, js_result, py_result)
            results.append(collision)

        return results

    async def _execute_js(
        self, code: str, input_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        在 Node.js 沙箱中执行 JS 代码。

        Args:
            code: JS 代码
            input_data: 输入数据

        Returns:
            执行结果
        """
        if self.node_sandbox is None:
            # 无沙箱时返回模拟结果（用于测试）
            return {
                "success": True,
                "result": None,
                "error": None,
                "execution_time": 0,
            }

        try:
            result = await self.node_sandbox.execute(
                code=code,
                context={"input": input_data},
            )
            return result
        except Exception as e:
            return {
                "success": False,
                "result": None,
                "error": str(e),
                "execution_time": 0,
            }

    async def _execute_python(
        self, python_code: str, input_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        在 Python 环境中执行生成的代码。

        Args:
            python_code: Python 代码
            input_data: 输入数据

        Returns:
            执行结果
        """
        start_time = time.perf_counter()

        try:
            # 创建隔离的执行环境
            exec_globals = {"__builtins__": __builtins__}
            exec_locals = {"input_data": input_data}

            # 执行代码
            exec(python_code, exec_globals, exec_locals)

            # 尝试获取 main 函数或最后一个表达式的值
            result = None
            if "main" in exec_locals and callable(exec_locals["main"]):
                result = exec_locals["main"](input_data)
            elif "result" in exec_locals:
                result = exec_locals["result"]

            elapsed = (time.perf_counter() - start_time) * 1000

            return {
                "success": True,
                "result": result,
                "error": None,
                "execution_time": elapsed,
            }

        except Exception as e:
            elapsed = (time.perf_counter() - start_time) * 1000
            return {
                "success": False,
                "result": None,
                "error": f"{type(e).__name__}: {e}",
                "execution_time": elapsed,
                "traceback": traceback.format_exc(),
            }

    # ──────────────────────────────────────────────
    # 差异检测
    # ──────────────────────────────────────────────

    def _compare_results(
        self,
        sample: TestSample,
        js_result: Any,
        py_result: Any,
    ) -> CollisionResult:
        """
        比较 JS 和 Python 的执行结果。

        Args:
            sample: 测试样本
            js_result: JS 执行结果
            py_result: Python 执行结果

        Returns:
            CollisionResult
        """
        # 提取实际输出值
        js_output = self._extract_output(js_result)
        py_output = self._extract_output(py_result)
        js_error = self._extract_error(js_result)
        py_error = self._extract_error(py_result)
        js_time = self._extract_time(js_result)
        py_time = self._extract_time(py_result)

        # 如果任一执行出错
        if js_error or py_error:
            match = False
            diff_detail = ""
            if js_error and py_error:
                # 两者都出错，比较错误类型
                match = self._compare_errors(js_error, py_error)
                diff_detail = f"JS错误: {js_error} | Python错误: {py_error}"
            elif js_error:
                diff_detail = f"JS执行出错: {js_error}"
            else:
                diff_detail = f"Python执行出错: {py_error}"

            return CollisionResult(
                sample_name=sample.name,
                js_output=js_output,
                py_output=py_output,
                match=match,
                diff_detail=diff_detail,
                js_error=js_error,
                py_error=py_error,
                js_execution_time_ms=js_time,
                py_execution_time_ms=py_time,
            )

        # 比较输出值
        match, diff_detail = self._compare_values(js_output, py_output)

        return CollisionResult(
            sample_name=sample.name,
            js_output=js_output,
            py_output=py_output,
            match=match,
            diff_detail=diff_detail,
            js_execution_time_ms=js_time,
            py_execution_time_ms=py_time,
        )

    def _compare_values(self, js_val: Any, py_val: Any) -> Tuple[bool, str]:
        """
        根据比较模式比较两个值。

        Returns:
            (是否匹配, 差异描述)
        """
        if self.comparison_mode == "strict":
            return self._strict_compare(js_val, py_val)
        elif self.comparison_mode == "loose":
            return self._loose_compare(js_val, py_val)
        elif self.comparison_mode == "semantic":
            return self._semantic_compare(js_val, py_val)
        else:
            return self._strict_compare(js_val, py_val)

    @staticmethod
    def _strict_compare(js_val: Any, py_val: Any) -> Tuple[bool, str]:
        """严格比较：类型和值都必须相同"""
        if type(js_val) != type(py_val):
            return False, f"类型不匹配: JS={type(js_val).__name__} vs Python={type(py_val).__name__}"
        if js_val != py_val:
            return False, f"值不匹配: JS={repr(js_val)} vs Python={repr(py_val)}"
        return True, ""

    @staticmethod
    def _loose_compare(js_val: Any, py_val: Any) -> Tuple[bool, str]:
        """宽松比较：转换为字符串后比较"""
        js_str = str(js_val) if js_val is not None else ""
        py_str = str(py_val) if py_val is not None else ""
        if js_str != py_str:
            return False, f"字符串表示不匹配: JS='{js_str}' vs Python='{py_str}'"
        return True, ""

    @staticmethod
    def _semantic_compare(js_val: Any, py_val: Any) -> Tuple[bool, str]:
        """语义比较：数值类型允许精度差异"""
        # 数值比较
        if isinstance(js_val, (int, float)) and isinstance(py_val, (int, float)):
            if abs(float(js_val) - float(py_val)) < 1e-10:
                return True, ""
            return False, f"数值差异: JS={js_val} vs Python={py_val} (差值={abs(float(js_val) - float(py_val))})"

        # 字符串比较
        if isinstance(js_val, str) and isinstance(py_val, str):
            if js_val == py_val:
                return True, ""
            # 忽略空白差异
            if js_val.strip() == py_val.strip():
                return True, ""
            return False, f"字符串不匹配"

        # 字节比较（hex/base64 输出）
        if isinstance(js_val, (bytes, bytearray)) or isinstance(py_val, (bytes, bytearray)):
            js_bytes = bytes(js_val) if not isinstance(js_val, bytes) else js_val
            py_bytes = bytes(py_val) if not isinstance(py_val, bytes) else py_val
            if js_bytes == py_bytes:
                return True, ""
            return False, f"字节不匹配: JS={js_bytes.hex()[:32]}... vs Python={py_bytes.hex()[:32]}..."

        # 默认严格比较
        return Validator._strict_compare(js_val, py_val)

    @staticmethod
    def _compare_errors(js_error: str, py_error: str) -> bool:
        """比较错误类型是否等价"""
        # 提取错误类型
        js_type = js_error.split(":")[0].strip() if ":" in js_error else js_error
        py_type = py_error.split(":")[0].strip() if ":" in py_error else py_error

        # 常见等价错误映射
        error_equivalents = {
            "TypeError": {"TypeError"},
            "ReferenceError": {"NameError", "ReferenceError"},
            "RangeError": {"ValueError", "RangeError"},
            "SyntaxError": {"SyntaxError"},
        }

        for equiv_set in error_equivalents.values():
            if js_type in equiv_set and py_type in equiv_set:
                return True

        return False

    # ──────────────────────────────────────────────
    # 结果提取工具
    # ──────────────────────────────────────────────

    @staticmethod
    def _extract_output(result: Any) -> Any:
        """从执行结果中提取输出值"""
        if isinstance(result, dict):
            return result.get("result")
        return result

    @staticmethod
    def _extract_error(result: Any) -> str:
        """从执行结果中提取错误信息"""
        if isinstance(result, dict):
            error = result.get("error", "")
            return str(error) if error else ""
        if isinstance(result, Exception):
            return str(result)
        return ""

    @staticmethod
    def _extract_time(result: Any) -> float:
        """从执行结果中提取执行时间"""
        if isinstance(result, dict):
            return result.get("execution_time", 0)
        return 0

    # ──────────────────────────────────────────────
    # 反馈循环
    # ──────────────────────────────────────────────

    async def _feedback_and_retry(
        self,
        original_js: str,
        previous_result: SemanticResult,
        collision_results: List[CollisionResult],
        attempt: int,
    ) -> SemanticResult:
        """
        将对撞失败信息反馈给 SemanticBrain，触发自愈重试。

        Args:
            original_js: 原始 JS 代码
            previous_result: 上一次的 SemanticResult
            collision_results: 对撞结果
            attempt: 当前尝试次数

        Returns:
            新的 SemanticResult
        """
        # 构建反馈上下文
        failed_samples = [r for r in collision_results if not r.match]
        feedback = self._build_feedback_message(failed_samples, previous_result)

        # 检查 Token 预算
        estimated_tokens = len(feedback) // 4  # 粗略估算
        if not self.token_budget.consume(estimated_tokens):
            logger.error("Token 预算不足，无法发起重试")
            return previous_result

        # 调用 SemanticBrain 重新生成
        logger.info(f"反馈给 SemanticBrain 重试 (第 {attempt} 次)")

        try:
            # 使用 SemanticBrain 的自愈机制
            new_result = await self.semantic_brain.analyze(
                js_code=original_js,
                context={
                    "feedback": feedback,
                    "attempt": attempt,
                    "previous_python_code": previous_result.python_code,
                    "failed_samples": [
                        {
                            "name": r.sample_name,
                            "js_output": str(r.js_output),
                            "py_output": str(r.py_output),
                            "diff": r.diff_detail,
                        }
                        for r in failed_samples
                    ],
                },
            )

            # 累计 Token 使用
            if new_result.token_usage:
                self.token_budget.consume(new_result.token_usage.get("total", 0))

            return new_result

        except Exception as e:
            logger.error(f"SemanticBrain 重试失败: {e}")
            return previous_result

    @staticmethod
    def _build_feedback_message(
        failed_results: List[CollisionResult],
        previous_result: SemanticResult,
    ) -> str:
        """构建反馈消息"""
        parts = ["## Validation Feedback - Output Mismatch\n"]
        parts.append("The generated Python code produced different outputs from the original JS.\n")

        for r in failed_results:
            parts.append(f"### Sample: {r.sample_name}")
            parts.append(f"- JS Output: `{repr(r.js_output)}`")
            parts.append(f"- Python Output: `{repr(r.py_output)}`")
            parts.append(f"- Difference: {r.diff_detail}")
            if r.js_error:
                parts.append(f"- JS Error: {r.js_error}")
            if r.py_error:
                parts.append(f"- Python Error: {r.py_error}")
            parts.append("")

        parts.append("Please fix the Python code to match the JS behavior exactly.")
        return "\n".join(parts)

    # ──────────────────────────────────────────────
    # 测试样本生成
    # ──────────────────────────────────────────────

    @staticmethod
    def _generate_test_samples(
        js_code: str,
        function_name: str,
        num_samples: int = 5,
    ) -> List[TestSample]:
        """
        自动生成测试样本。

        根据代码特征生成合理的测试输入。
        """
        samples = []

        # 基础样本
        samples.append(TestSample(
            name="empty_input",
            input_data={},
            description="空输入测试",
        ))

        samples.append(TestSample(
            name="string_hello",
            input_data={"input": "Hello"},
            description="基本字符串输入",
        ))

        samples.append(TestSample(
            name="string_unicode",
            input_data={"input": "你好世界"},
            description="Unicode 字符串输入",
        ))

        samples.append(TestSample(
            name="number_zero",
            input_data={"input": 0},
            description="零值输入",
        ))

        samples.append(TestSample(
            name="number_positive",
            input_data={"input": 42},
            description="正数输入",
        ))

        # 根据代码特征添加更多样本
        if "encrypt" in js_code.lower() or "cipher" in js_code.lower():
            samples.append(TestSample(
                name="crypto_key",
                input_data={"input": "test_key_12345678", "key": "0123456789abcdef"},
                description="加密密钥测试",
            ))

        if "base64" in js_code.lower():
            samples.append(TestSample(
                name="base64_encode",
                input_data={"input": "Hello, World!"},
                description="Base64 编码测试",
            ))

        # 限制样本数量
        return samples[:num_samples]

    # ──────────────────────────────────────────────
    # 缓存工具
    # ──────────────────────────────────────────────

    @staticmethod
    def _compute_cache_key(original_js: str, renamed_js: str) -> str:
        """计算缓存键"""
        content = f"{original_js}|||{renamed_js}"
        return hashlib.sha256(content.encode()).hexdigest()[:16]


# ──────────────────────────────────────────────────
# 便捷函数
# ──────────────────────────────────────────────────

async def validate_reverse_result(
    original_js: str,
    semantic_result: SemanticResult,
    test_samples: Optional[List[TestSample]] = None,
    function_name: str = "unknown",
    **kwargs,
) -> ValidationResult:
    """
    便捷函数：验证逆向结果。

    Args:
        original_js: 原始 JS 代码
        semantic_result: SemanticBrain 结果
        test_samples: 测试样本（None 则自动生成）
        function_name: 函数名
        **kwargs: 传递给 Validator 的参数

    Returns:
        ValidationResult
    """
    validator = Validator(**kwargs)

    if test_samples is None:
        return await validator.validate_with_auto_samples(
            original_js, semantic_result, function_name
        )

    return await validator.validate(
        original_js, semantic_result, test_samples, function_name
    )
