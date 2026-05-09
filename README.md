# Zenith-Reverse

JS 逆向工程平台 —— 通过 AST 静态分析 + LLM 语义推导 + 自动对撞校验，实现 JavaScript 混淆代码的自动化逆向。

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置环境变量

```bash
cp .env.example .env
# 编辑 .env，填入你的 LLM API 密钥
# MODEL_API_KEY=sk-xxxxxxxxxxxx
```

### 3. 运行演示

```bash
python examples/full_pipeline_demo.py
```

### 4. 运行测试

```bash
python -m pytest tests/ -v
```

## 项目架构

```
JSplantform/
├── core/
│   ├── preprocessor.py      # 第1层: AST 静态预处理
│   ├── semantic_brain.py    # 第2层: LLM 语义推导
│   ├── validator.py         # 第3层: 自动对撞校验
│   ├── config.py            # 配置管理
│   ├── logger.py            # 日志系统
│   └── main.py              # FastAPI 入口
├── sandbox/
│   ├── node_sandbox.py      # Node.js 沙箱执行器
│   └── server.js            # Node.js 沙箱服务
├── tests/
│   ├── test_preprocessor.py # 34 个测试
│   ├── test_semantic_brain.py # 38 个测试
│   └── test_validator.py    # 62 个测试
├── examples/
│   └── full_pipeline_demo.py # 完整流水线演示
└── requirements.txt
```

## 三层架构详解

### 第1层: PreProcessor (AST 静态预处理)

**作用**: 在调用 LLM 之前，先用 AST 分析"清洗"代码，减少 LLM 的 Token 消耗。

**功能**:
- 常量折叠: `1 << 2` → `4`
- 字符串还原: `\x48\x65\x6c\x6c\x6f` → `Hello`
- IIFE 移除: 删除 `(function(){})()`
- 死代码移除: 删除 `if(false){...}`
- 圈复杂度分析: 输出高复杂度函数清单

**使用方法**:

```python
from core.preprocessor import preprocess_js

js_code = """
var a = 1 << 2;
var str = "\\x48\\x65\\x6c\\x6c\\x6f";
(function() { console.log("IIFE"); })();
if (false) { console.log("dead"); }
"""

result = preprocess_js(js_code)

print(result.optimized_code)           # 净化后的代码
print(result.stats)                    # 优化统计
print(result.high_complexity_functions) # 高复杂度函数清单
```

### 第2层: SemanticBrain (LLM 语义推导)

**作用**: 调用 LLM 分析代码语义，重命名混淆变量，翻译为 Python。

**功能**:
- 链式思维推理: 代码流分析 → 语义推断 → 算法识别 → 逻辑替换
- 变量重命名: `_0x1a2b` → `aes_decrypt_key`
- 跨语言翻译: JS → Python (pycryptodome)
- 自愈机制: 验证失败时自动调整提示重试
- JSON 输出: `{logic_description, renamed_js, python_code}`

**使用方法**:

```python
import asyncio
from core.semantic_brain import SemanticBrain

async def main():
    brain = SemanticBrain(
        api_key="sk-xxxxxxxxxxxx",  # 你的 API 密钥
        model_version="gpt-4",
        max_retries=3,
    )

    # 完整分析（重命名 + 翻译）
    result = await brain.analyze(
        js_code="var _0x1a2b = function(x) { return x ^ 0x42; }",
        context={"constant_folded": 5},
    )

    print(result.logic_description)  # 逻辑描述
    print(result.renamed_js)         # 重命名后的 JS
    print(result.python_code)        # Python 翻译
    print(result.token_usage)        # Token 使用量

    # 仅重命名
    result = await brain.rename_identifiers(js_code="...")

    # 仅翻译
    result = await brain.translate_to_python(js_code="...")

asyncio.run(main())
```

### 第3层: Validator (自动对撞校验)

**作用**: 同时在 JS 和 Python 环境执行相同输入，对比输出确保 100% 准确。

**功能**:
- 对撞逻辑: Node.js 执行原始 JS vs Python 执行生成代码
- 差异检测: strict/loose/semantic 三种比较模式
- 反馈循环: 不一致时自动反馈给 SemanticBrain 重试
- 熔断策略: 连续失败后熔断，防止死循环
- Token 预算: 防止单个函数消耗过多 Token
- 结果缓存: 已验证通过的函数不再重复校验

**使用方法**:

```python
import asyncio
from core.validator import Validator, TestSample
from core.semantic_brain import SemanticResult

async def main():
    # 准备 SemanticBrain 的结果
    semantic_result = SemanticResult(
        logic_description="XOR encryption",
        renamed_js="function xor_encrypt(data) { ... }",
        python_code="def xor_encrypt(data): return ''.join(chr(ord(c) ^ 0x42) for c in data)",
    )

    # 创建测试样本
    samples = [
        TestSample(name="test1", input_data={"input": "Hello"}),
        TestSample(name="test2", input_data={"input": "World"}),
    ]

    # 创建 Validator
    validator = Validator(
        max_retries=3,           # 最大重试次数
        max_token_budget=100000, # Token 预算上限
        comparison_mode="strict", # 比较模式
    )

    # 执行验证
    result = await validator.validate(
        original_js="function _0x1a2b(_0x3c4d) { ... }",
        semantic_result=semantic_result,
        test_samples=samples,
        function_name="xor_encrypt",
    )

    print(result.status)        # passed / failed / circuit_open
    print(result.pass_rate)     # 通过率
    print(result.retry_count)   # 重试次数

    # 或者自动生成测试样本
    result = await validator.validate_with_auto_samples(
        original_js="...",
        semantic_result=semantic_result,
        function_name="my_func",
    )

asyncio.run(main())
```

## 完整流水线

```python
import asyncio
from core.preprocessor import preprocess_js
from core.semantic_brain import SemanticBrain
from core.validator import Validator, TestSample

async def reverse_engineer(js_code: str):
    # 第1步: 预处理
    preprocess_result = preprocess_js(js_code)

    # 第2步: LLM 分析
    brain = SemanticBrain()
    semantic_result = await brain.analyze(
        js_code=preprocess_result.optimized_code,
        context=preprocess_result.stats,
        high_complexity_functions=[
            {"name": f.name, "line": f.line,
             "cyclomatic_complexity": f.cyclomatic_complexity,
             "level": f.level.value}
            for f in preprocess_result.high_complexity_functions
        ],
    )

    # 第3步: 对撞校验
    validator = Validator()
    validation_result = await validator.validate_with_auto_samples(
        original_js=preprocess_result.optimized_code,
        semantic_result=semantic_result,
        function_name="target_func",
    )

    if validation_result.all_passed:
        print("逆向成功!")
        print(semantic_result.python_code)
    else:
        print(f"验证失败: {validation_result.error_message}")

asyncio.run(reverse_engineer("your obfuscated JS code here"))
```

## 配置说明

在 `.env` 文件中配置:

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `MODEL_API_ENDPOINT` | LLM API 端点 | `https://api.openai.com/v1` |
| `MODEL_API_KEY` | API 密钥 | (必填) |
| `DEFAULT_MODEL_VERSION` | 模型版本 | `gpt-4` |
| `NODE_SERVICE_URL` | Node.js 沙箱地址 | `http://localhost:3000` |
| `SANDBOX_TIMEOUT` | 沙箱超时(ms) | `30000` |
| `LOG_LEVEL` | 日志级别 | `INFO` |
