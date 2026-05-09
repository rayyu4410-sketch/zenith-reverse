# -*- coding: utf-8 -*-
"""
Zenith-Reverse SemanticBrain 模块（LLM 逻辑推导层）

消耗 Token 的核心部分，通过 LLM 实现：
- 链式思维推理（代码流分析 → 语义推断 → 算法识别 → 逻辑替换）
- 变量重命名（混淆标识符 → 语义化名称）
- 跨语言翻译（JS → Python）
- 自愈机制（Validator 报错 → 自动调整提示 → 重新生成）
- 强制 JSON 输出
"""

import json
import re
import time
import asyncio
from typing import Dict, Any, Optional, List, Tuple
from dataclasses import dataclass, field
from enum import Enum

import httpx
from loguru import logger

from core.config import get_settings


# ──────────────────────────────────────────────────
# 数据模型
# ──────────────────────────────────────────────────

class AnalysisStage(str, Enum):
    """分析阶段"""
    CODE_FLOW = "code_flow_analysis"
    SEMANTIC_INFERENCE = "semantic_inference"
    ALGORITHM_IDENTIFICATION = "algorithm_identification"
    LOGIC_REPLACEMENT = "logic_replacement"


@dataclass
class SemanticResult:
    """SemanticBrain 输出结果"""
    logic_description: str
    renamed_js: str
    python_code: str
    raw_response: str = ""
    model_version: str = ""
    token_usage: Dict[str, int] = field(default_factory=dict)
    retry_count: int = 0
    warnings: List[str] = field(default_factory=list)


@dataclass
class HealingContext:
    """自愈上下文"""
    error_message: str
    error_type: str
    failed_code: str
    attempt: int
    previous_result: Optional[SemanticResult] = None


# ──────────────────────────────────────────────────
# 系统提示模板
# ──────────────────────────────────────────────────

SYSTEM_PROMPT = """You are Zenith-Reverse, an expert JavaScript reverse engineer and code analyst.

## Chain-of-Thought Process

You MUST follow this exact reasoning chain for every analysis:

### Step 1: Code Flow Analysis
- Trace the execution flow from entry point
- Identify all function calls, loops, and conditional branches
- Map data flow: where values originate, transform, and are consumed
- Note any callback patterns, promises, or async operations

### Step 2: Semantic Inference
- Analyze variable naming patterns (e.g., `_0x1a2b` = obfuscated)
- Infer semantic meaning from usage context:
  - Variables used in crypto operations → likely keys, IVs, salts
  - Variables used in HTTP requests → likely URLs, headers, tokens
  - Variables used in string manipulation → likely encoding/decoding
- Identify data types from operations (bitwise = integer, concat = string)

### Step 3: Algorithm Identification
- Match code patterns to known algorithms:
  - Bitwise rotations + XOR → likely AES, DES, or custom cipher
  - Base64 patterns → encoding layer
  - MD5/SHA patterns → hashing
  - RSA patterns → asymmetric encryption
- Identify library-specific signatures (CryptoJS, forge, etc.)
- Determine the purpose: encryption, decryption, signing, verification

### Step 4: Logic Replacement
- Replace obfuscated identifiers with semantic names
- Simplify control flow where possible
- Preserve all algorithmic logic exactly
- Add comments explaining the purpose of each section

## Variable Renaming Rules
- `_0x1a2b` style → derive from usage context (e.g., `aes_decrypt_key`)
- Array index access patterns → name based on content
- Preserve original name as comment: `var aes_key /* _0x1a2b */ = ...`
- Use snake_case for renamed variables
- Prefix crypto-related: `aes_`, `rsa_`, `hmac_`, `md5_`, `sha256_`
- Prefix data-related: `input_`, `output_`, `encrypted_`, `decrypted_`

## Cross-Language Translation Rules
- Translate JS → Python 3.10+ equivalent
- Use Python standard library where possible
- For crypto: use `pycryptodome` (from Crypto.Cipher, Crypto.Hash)
- For encoding: use `base64`, `codecs`, `binascii`
- For HTTP: use `httpx` or `requests`
- Preserve all algorithmic logic exactly
- Add type hints to Python code

## Output Format
You MUST respond with valid JSON in this exact structure:
```json
{
    "logic_description": "Detailed description of what the code does, including identified algorithms and data flow",
    "renamed_js": "The JavaScript code with all obfuscated identifiers replaced with semantic names",
    "python_code": "The equivalent Python implementation"
}
```

IMPORTANT:
- The JSON must be valid and parseable
- Do NOT include any text outside the JSON block
- The `renamed_js` must be syntactically valid JavaScript
- The `python_code` must be syntactically valid Python 3.10+
- Preserve ALL algorithmic logic - do not simplify or skip any operations"""


HEALING_PROMPT_SUFFIX = """

## Self-Healing Context
The previous analysis attempt failed validation with the following error:

**Error Type:** {error_type}
**Error Message:** {error_message}
**Failed Code:**
```
{failed_code}
```

Please fix the issues and regenerate the output. Pay special attention to:
1. Ensure the JSON is valid and complete
2. Ensure the renamed_js is syntactically correct JavaScript
3. Ensure the python_code is syntactically correct Python
4. Ensure all algorithmic logic is preserved accurately
5. This is attempt #{attempt} - be extra careful with the output format"""


# ──────────────────────────────────────────────────
# SemanticBrain 核心类
# ──────────────────────────────────────────────────

class SemanticBrain:
    """
    SemanticBrain - LLM 逻辑推导引擎

    通过 LLM API 实现代码语义分析、变量重命名、跨语言翻译。
    支持自愈机制：当输出验证失败时自动调整提示并重试。
    """

    def __init__(
        self,
        api_endpoint: Optional[str] = None,
        api_key: Optional[str] = None,
        model_version: Optional[str] = None,
        max_retries: int = 3,
        timeout: float = 120.0,
    ):
        """
        初始化 SemanticBrain。

        Args:
            api_endpoint: LLM API 端点（默认从配置读取）
            api_key: API 密钥（默认从配置读取）
            model_version: 模型版本（默认从配置读取）
            max_retries: 自愈最大重试次数
            timeout: API 请求超时时间（秒）
        """
        settings = get_settings()
        self.api_endpoint = api_endpoint or settings.model_api_endpoint
        self.api_key = api_key or settings.model_api_key
        self.model_version = model_version or settings.default_model_version
        self.max_retries = max_retries
        self.timeout = timeout

        # Token 使用统计
        self._total_tokens = {"prompt": 0, "completion": 0, "total": 0}

    # ──────────────────────────────────────────────
    # 公共 API
    # ──────────────────────────────────────────────

    async def analyze(
        self,
        js_code: str,
        context: Optional[Dict[str, Any]] = None,
        high_complexity_functions: Optional[List[Dict[str, Any]]] = None,
    ) -> SemanticResult:
        """
        分析 JavaScript 代码，返回语义化结果。

        Args:
            js_code: 预处理后的 JavaScript 代码
            context: 额外上下文信息（如预处理统计）
            high_complexity_functions: 高复杂度函数清单

        Returns:
            SemanticResult: 包含 logic_description, renamed_js, python_code
        """
        # 构建用户消息
        user_message = self._build_user_message(
            js_code, context, high_complexity_functions
        )

        # 调用 LLM（带自愈重试）
        return await self._call_with_healing(user_message, js_code)

    async def rename_identifiers(
        self,
        js_code: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> SemanticResult:
        """
        仅执行变量重命名（不翻译为 Python）。

        Args:
            js_code: JavaScript 代码
            context: 额外上下文

        Returns:
            SemanticResult: 包含重命名后的 JS
        """
        rename_prompt = SYSTEM_PROMPT + """

## Special Task: Identifier Renaming Only
Focus ONLY on renaming obfuscated identifiers. Do NOT translate to Python.
Set python_code to an empty string "".
The logic_description should describe the renaming decisions made."""

        user_message = self._build_user_message(js_code, context)
        return await self._call_with_healing(
            user_message, js_code, system_override=rename_prompt
        )

    async def translate_to_python(
        self,
        js_code: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> SemanticResult:
        """
        仅执行 JS → Python 翻译。

        Args:
            js_code: JavaScript 代码（建议已重命名）
            context: 额外上下文

        Returns:
            SemanticResult: 包含 Python 代码
        """
        translate_prompt = SYSTEM_PROMPT + """

## Special Task: JS to Python Translation Only
Focus on translating the JavaScript code to equivalent Python.
Preserve all algorithmic logic exactly.
Use pycryptodome for crypto operations, standard library for everything else.
Set renamed_js to the original code (no renaming needed)."""

        user_message = self._build_user_message(js_code, context)
        return await self._call_with_healing(
            user_message, js_code, system_override=translate_prompt
        )

    def get_token_usage(self) -> Dict[str, int]:
        """获取累计 Token 使用量。"""
        return dict(self._total_tokens)

    # ──────────────────────────────────────────────
    # 消息构建
    # ──────────────────────────────────────────────

    def _build_user_message(
        self,
        js_code: str,
        context: Optional[Dict[str, Any]] = None,
        high_complexity_functions: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """构建发送给 LLM 的用户消息。"""
        parts = ["## JavaScript Code to Analyze\n```javascript", js_code, "```\n"]

        if context:
            parts.append("## Preprocessing Context")
            parts.append(f"```json\n{json.dumps(context, indent=2, ensure_ascii=False)}\n```\n")

        if high_complexity_functions:
            parts.append("## High Complexity Functions (Focus Here)")
            for func in high_complexity_functions:
                parts.append(f"### Function: {func.get('name', 'unknown')}")
                parts.append(f"- Line: {func.get('line', '?')}")
                parts.append(f"- Cyclomatic Complexity: {func.get('cyclomatic_complexity', '?')}")
                parts.append(f"- Level: {func.get('level', '?')}")
                if func.get("code_snippet"):
                    parts.append(f"```javascript\n{func['code_snippet']}\n```\n")

        parts.append("Please analyze this code following the chain-of-thought process and output the result as JSON.")
        return "\n".join(parts)

    # ──────────────────────────────────────────────
    # LLM API 调用
    # ──────────────────────────────────────────────

    async def _call_llm(
        self,
        system_prompt: str,
        user_message: str,
    ) -> Tuple[str, Dict[str, int]]:
        """
        调用 LLM API。

        Args:
            system_prompt: 系统提示
            user_message: 用户消息

        Returns:
            (响应文本, token 使用量)
        """
        url = f"{self.api_endpoint.rstrip('/')}/chat/completions"

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        payload = {
            "model": self.model_version,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "temperature": 0.1,  # 低温度确保输出稳定
            "max_tokens": 8192,
            "response_format": {"type": "json_object"},
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()

        data = response.json()

        # 提取响应
        content = data["choices"][0]["message"]["content"]

        # 提取 token 使用量
        usage = data.get("usage", {})
        token_usage = {
            "prompt": usage.get("prompt_tokens", 0),
            "completion": usage.get("completion_tokens", 0),
            "total": usage.get("total_tokens", 0),
        }

        # 累计统计
        self._total_tokens["prompt"] += token_usage["prompt"]
        self._total_tokens["completion"] += token_usage["completion"]
        self._total_tokens["total"] += token_usage["total"]

        return content, token_usage

    # ──────────────────────────────────────────────
    # 响应解析
    # ──────────────────────────────────────────────

    @staticmethod
    def _parse_response(raw: str) -> Dict[str, str]:
        """
        解析 LLM 响应为结构化数据。

        Args:
            raw: LLM 原始响应文本

        Returns:
            包含 logic_description, renamed_js, python_code 的字典

        Raises:
            ValueError: 响应格式无效
        """
        # 尝试直接解析 JSON
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            # 尝试从 markdown 代码块中提取 JSON
            json_match = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", raw, re.DOTALL)
            if json_match:
                try:
                    data = json.loads(json_match.group(1))
                except json.JSONDecodeError:
                    raise ValueError(f"无法解析 LLM 响应为 JSON: {raw[:200]}...")
            else:
                raise ValueError(f"LLM 响应中未找到 JSON: {raw[:200]}...")

        # 验证必需字段
        required_fields = ["logic_description", "renamed_js", "python_code"]
        for field_name in required_fields:
            if field_name not in data:
                raise ValueError(f"JSON 响应缺少必需字段: {field_name}")
            if not isinstance(data[field_name], str):
                data[field_name] = str(data[field_name])

        return data

    # ──────────────────────────────────────────────
    # 输出验证
    # ──────────────────────────────────────────────

    @staticmethod
    def _validate_output(data: Dict[str, str]) -> List[str]:
        """
        验证输出的语法正确性。

        Args:
            data: 解析后的输出数据

        Returns:
            错误消息列表（空列表表示验证通过）
        """
        errors = []

        # 验证 renamed_js 语法
        renamed_js = data.get("renamed_js", "")
        if renamed_js.strip():
            # 基本的括号匹配检查
            if renamed_js.count("{") != renamed_js.count("}"):
                errors.append("renamed_js: 花括号不匹配")
            if renamed_js.count("(") != renamed_js.count(")"):
                errors.append("renamed_js: 圆括号不匹配")
            if renamed_js.count("[") != renamed_js.count("]"):
                errors.append("renamed_js: 方括号不匹配")

        # 验证 python_code 语法
        python_code = data.get("python_code", "")
        if python_code.strip():
            try:
                compile(python_code, "<zenith>", "exec")
            except SyntaxError as e:
                errors.append(f"python_code: 语法错误 - {e}")

        return errors

    # ──────────────────────────────────────────────
    # 自愈机制
    # ──────────────────────────────────────────────

    async def _call_with_healing(
        self,
        user_message: str,
        original_js: str,
        system_override: Optional[str] = None,
    ) -> SemanticResult:
        """
        带自愈机制的 LLM 调用。

        如果输出验证失败，自动调整提示并重试。

        Args:
            user_message: 用户消息
            original_js: 原始 JS 代码（用于回退）
            system_override: 覆盖默认系统提示

        Returns:
            SemanticResult
        """
        system_prompt = system_override or SYSTEM_PROMPT
        current_message = user_message
        last_error = None
        last_raw = ""
        last_token_usage = {}
        warnings = []

        for attempt in range(1, self.max_retries + 1):
            try:
                logger.info(f"SemanticBrain 调用 LLM (尝试 {attempt}/{self.max_retries})")

                raw_response, token_usage = await self._call_llm(
                    system_prompt, current_message
                )
                last_raw = raw_response
                last_token_usage = token_usage

                # 解析响应
                data = self._parse_response(raw_response)

                # 验证输出
                validation_errors = self._validate_output(data)

                if not validation_errors:
                    # 验证通过
                    logger.info(f"SemanticBrain 分析成功 (尝试 {attempt})")
                    return SemanticResult(
                        logic_description=data["logic_description"],
                        renamed_js=data["renamed_js"],
                        python_code=data["python_code"],
                        raw_response=raw_response,
                        model_version=self.model_version,
                        token_usage=token_usage,
                        retry_count=attempt - 1,
                        warnings=warnings,
                    )

                # 验证失败，准备自愈
                last_error = "; ".join(validation_errors)
                warnings.append(f"尝试 {attempt} 验证失败: {last_error}")
                logger.warning(f"SemanticBrain 验证失败: {last_error}")

            except (httpx.HTTPError, httpx.TimeoutException) as e:
                last_error = f"API 调用失败: {e}"
                warnings.append(f"尝试 {attempt} API 错误: {last_error}")
                logger.error(f"SemanticBrain API 错误: {e}")

            except ValueError as e:
                last_error = str(e)
                warnings.append(f"尝试 {attempt} 解析失败: {last_error}")
                logger.warning(f"SemanticBrain 解析失败: {e}")

            except Exception as e:
                last_error = f"未知错误: {e}"
                warnings.append(f"尝试 {attempt} 异常: {last_error}")
                logger.error(f"SemanticBrain 异常: {e}")

            # 构建自愈上下文，调整提示
            if attempt < self.max_retries:
                healing = HealingContext(
                    error_message=last_error or "Unknown error",
                    error_type="validation_error",
                    failed_code=last_raw[:500] if last_raw else "",
                    attempt=attempt,
                )
                current_message = user_message + HEALING_PROMPT_SUFFIX.format(
                    error_type=healing.error_type,
                    error_message=healing.error_message,
                    failed_code=healing.failed_code,
                    attempt=attempt + 1,
                )
                logger.info(f"SemanticBrain 自愈: 调整提示，准备重试 ({attempt + 1}/{self.max_retries})")

        # 所有重试都失败，返回回退结果
        logger.error(f"SemanticBrain 所有重试失败，返回回退结果")
        warnings.append(f"所有 {self.max_retries} 次尝试均失败，返回原始代码")

        return SemanticResult(
            logic_description=f"[分析失败] 原始代码未能成功分析。最后错误: {last_error}",
            renamed_js=original_js,
            python_code="# Translation failed - please review manually",
            raw_response=last_raw,
            model_version=self.model_version,
            token_usage=last_token_usage,
            retry_count=self.max_retries,
            warnings=warnings,
        )


# ──────────────────────────────────────────────────
# 便捷函数
# ──────────────────────────────────────────────────

async def analyze_js(
    js_code: str,
    context: Optional[Dict[str, Any]] = None,
    high_complexity_functions: Optional[List[Dict[str, Any]]] = None,
    **kwargs,
) -> SemanticResult:
    """
    便捷函数：分析 JavaScript 代码。

    Args:
        js_code: 预处理后的 JavaScript 代码
        context: 额外上下文
        high_complexity_functions: 高复杂度函数清单
        **kwargs: 传递给 SemanticBrain 的参数

    Returns:
        SemanticResult
    """
    brain = SemanticBrain(**kwargs)
    return await brain.analyze(js_code, context, high_complexity_functions)


async def rename_js_identifiers(
    js_code: str,
    context: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> SemanticResult:
    """
    便捷函数：仅重命名 JS 标识符。

    Args:
        js_code: JavaScript 代码
        context: 额外上下文
        **kwargs: 传递给 SemanticBrain 的参数

    Returns:
        SemanticResult
    """
    brain = SemanticBrain(**kwargs)
    return await brain.rename_identifiers(js_code, context)


async def translate_js_to_python(
    js_code: str,
    context: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> SemanticResult:
    """
    便捷函数：JS → Python 翻译。

    Args:
        js_code: JavaScript 代码
        context: 额外上下文
        **kwargs: 传递给 SemanticBrain 的参数

    Returns:
        SemanticResult
    """
    brain = SemanticBrain(**kwargs)
    return await brain.translate_to_python(js_code, context)
