# -*- coding: utf-8 -*-
"""
Zenith-Reverse 预处理模块 (PreProcessor)

在调用大模型前进行代码唤醒，通过AST静态分析优化JavaScript代码。
利用 pyjsparser 解析 JS 为 ESTree AST（字典结构），再通过 escodegen 生成代码。
"""

import re
import json
import copy
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum

# 尝试导入 JavaScript AST 解析库
try:
    import pyjsparser
    HAS_PYJSPARSER = True
except ImportError:
    HAS_PYJSPARSER = False

# 尝试导入代码生成库
try:
    import escodegen
    HAS_ESCODEGEN = True
except ImportError:
    HAS_ESCODEGEN = False


class ComplexityLevel(Enum):
    """复杂度等级"""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    VERY_HIGH = "very_high"


@dataclass
class FunctionComplexity:
    """函数复杂度信息"""
    name: str
    line: int
    cyclomatic_complexity: int
    level: ComplexityLevel
    code_snippet: str


@dataclass
class PreprocessResult:
    """预处理结果"""
    optimized_code: str
    high_complexity_functions: List[FunctionComplexity]
    stats: Dict[str, Any]
    warnings: List[str]


class JSStaticOptimizer:
    """
    JavaScript 静态优化器

    利用 ESTree AST（字典结构）实现代码优化和复杂度计算。
    pyjsparser 返回的 AST 节点均为 dict，通过 node["type"] 访问类型，
    通过 node.get("xxx") 访问子节点。
    """

    # ──────────────────────────────────────────────
    # 初始化
    # ──────────────────────────────────────────────
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self.config = config or {}
        self.warnings: List[str] = []
        self.stats: Dict[str, int] = {
            "constant_folded": 0,
            "strings_restored": 0,
            "iife_removed": 0,
            "dead_code_removed": 0,
            "functions_analyzed": 0,
        }

        if not HAS_PYJSPARSER:
            self.warnings.append("pyjsparser 未安装，将使用正则回退模式")
        if not HAS_ESCODEGEN:
            self.warnings.append("escodegen 未安装，代码生成功能受限")

    # ──────────────────────────────────────────────
    # 公共入口
    # ──────────────────────────────────────────────
    def optimize(self, js_code: str) -> PreprocessResult:
        """优化 JavaScript 代码，返回 PreprocessResult。"""
        self.warnings = []
        self.stats = {
            "constant_folded": 0,
            "strings_restored": 0,
            "iife_removed": 0,
            "dead_code_removed": 0,
            "functions_analyzed": 0,
        }

        if not HAS_PYJSPARSER:
            return self._fallback_optimize(js_code)

        try:
            ast_tree = pyjsparser.parse(js_code)
            optimized_ast = self._optimize_node(ast_tree)

            if HAS_ESCODEGEN:
                optimized_code = escodegen.generate(optimized_ast)
            else:
                optimized_code = self._generate_fallback(optimized_ast)

            high_complexity_functions = self._analyze_complexity(optimized_ast, optimized_code)

            return PreprocessResult(
                optimized_code=optimized_code,
                high_complexity_functions=high_complexity_functions,
                stats=self.stats,
                warnings=self.warnings,
            )
        except Exception as e:
            self.warnings.append(f"AST 解析失败: {e}")
            return self._fallback_optimize(js_code)

    # ──────────────────────────────────────────────
    # AST 递归优化（字典操作）
    # ──────────────────────────────────────────────
    def _optimize_node(self, node: Any) -> Any:
        """递归优化 AST 节点（字典结构）。"""
        if not isinstance(node, dict):
            return node

        ntype = node.get("type", "")

        # ---- Program / BlockStatement ----
        if ntype in ("Program", "BlockStatement"):
            node["body"] = self._optimize_body(node.get("body", []))
            return node

        # ---- VariableDeclaration ----
        if ntype == "VariableDeclaration":
            for decl in node.get("declarations", []):
                init = decl.get("init")
                if init is not None:
                    decl["init"] = self._optimize_node(init)
            return node

        # ---- ExpressionStatement ----
        if ntype == "ExpressionStatement":
            expr = node.get("expression")
            if expr is not None:
                if self._is_iife(expr):
                    self.stats["iife_removed"] += 1
                    return None  # 移除 IIFE
                node["expression"] = self._optimize_node(expr)
            return node

        # ---- BinaryExpression（常量折叠）----
        if ntype == "BinaryExpression":
            node["left"] = self._optimize_node(node.get("left"))
            node["right"] = self._optimize_node(node.get("right"))
            folded = self._try_fold_binary(node)
            if folded is not None:
                self.stats["constant_folded"] += 1
                return folded
            return node

        # ---- UnaryExpression（常量折叠）----
        if ntype == "UnaryExpression":
            node["argument"] = self._optimize_node(node.get("argument"))
            folded = self._try_fold_unary(node)
            if folded is not None:
                self.stats["constant_folded"] += 1
                return folded
            return node

        # ---- IfStatement（死代码移除）----
        if ntype == "IfStatement":
            node["test"] = self._optimize_node(node.get("test"))
            test = node.get("test")

            if self._is_falsy_literal(test):
                self.stats["dead_code_removed"] += 1
                alt = node.get("alternate")
                if alt is not None:
                    return self._optimize_node(alt)
                return None  # 整个 if 移除

            if self._is_truthy_literal(test):
                self.stats["dead_code_removed"] += 1
                cons = node.get("consequent")
                if cons is not None:
                    return self._optimize_node(cons)

            if node.get("consequent") is not None:
                node["consequent"] = self._optimize_node(node["consequent"])
            if node.get("alternate") is not None:
                node["alternate"] = self._optimize_node(node["alternate"])
            return node

        # ---- Literal（字符串还原）----
        if ntype == "Literal":
            val = node.get("value")
            if isinstance(val, str):
                restored = self._restore_string(val)
                if restored != val:
                    self.stats["strings_restored"] += 1
                    node["value"] = restored
            return node

        # ---- FunctionDeclaration / FunctionExpression ----
        if ntype in ("FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression"):
            body = node.get("body")
            if body is not None:
                node["body"] = self._optimize_node(body)
            return node

        # ---- ReturnStatement ----
        if ntype == "ReturnStatement":
            arg = node.get("argument")
            if arg is not None:
                node["argument"] = self._optimize_node(arg)
            return node

        # ---- CallExpression ----
        if ntype == "CallExpression":
            callee = node.get("callee")
            if callee is not None:
                node["callee"] = self._optimize_node(callee)
            node["arguments"] = [self._optimize_node(a) for a in node.get("arguments", [])]
            return node

        # ---- MemberExpression ----
        if ntype == "MemberExpression":
            node["object"] = self._optimize_node(node.get("object"))
            prop = node.get("property")
            if prop is not None:
                node["property"] = self._optimize_node(prop)
            return node

        # ---- AssignmentExpression ----
        if ntype == "AssignmentExpression":
            node["right"] = self._optimize_node(node.get("right"))
            return node

        # ---- 其他节点：递归处理所有 dict 子节点 ----
        for key, value in list(node.items()):
            if key == "type":
                continue
            if isinstance(value, dict):
                node[key] = self._optimize_node(value)
            elif isinstance(value, list):
                node[key] = self._optimize_list(value)
        return node

    def _optimize_body(self, body: list) -> list:
        """优化语句列表，过滤掉被移除的节点（None）。"""
        result = []
        for stmt in body:
            optimized = self._optimize_node(stmt)
            if optimized is not None:
                result.append(optimized)
        return result

    def _optimize_list(self, items: list) -> list:
        """优化列表中的每个节点。"""
        result = []
        for item in items:
            optimized = self._optimize_node(item)
            if optimized is not None:
                result.append(optimized)
        return result

    # ──────────────────────────────────────────────
    # 常量折叠
    # ──────────────────────────────────────────────
    def _try_fold_binary(self, node: dict) -> Optional[dict]:
        """尝试对二元表达式进行常量折叠，成功则返回 Literal 节点。"""
        left_val = self._get_literal_value(node.get("left"))
        right_val = self._get_literal_value(node.get("right"))
        if left_val is None or right_val is None:
            return None

        op = node.get("operator", "")
        try:
            result = self._eval_binary(op, left_val, right_val)
            if result is not None:
                return self._make_literal(result)
        except Exception:
            pass
        return None

    def _try_fold_unary(self, node: dict) -> Optional[dict]:
        """尝试对一元表达式进行常量折叠。"""
        arg_val = self._get_literal_value(node.get("argument"))
        if arg_val is None:
            return None

        op = node.get("operator", "")
        try:
            result = self._eval_unary(op, arg_val)
            if result is not None:
                return self._make_literal(result)
        except Exception:
            pass
        return None

    @staticmethod
    def _eval_binary(op: str, left: Any, right: Any) -> Any:
        """计算二元运算结果。"""
        ops = {
            "+": lambda a, b: a + b,
            "-": lambda a, b: a - b,
            "*": lambda a, b: a * b,
            "/": lambda a, b: a / b if b != 0 else None,
            "%": lambda a, b: a % b if b != 0 else None,
            "**": lambda a, b: a ** b,
            "<<": lambda a, b: int(a) << int(b),
            ">>": lambda a, b: int(a) >> int(b),
            ">>>": lambda a, b: int(a) >> int(b),
            "&": lambda a, b: int(a) & int(b),
            "|": lambda a, b: int(a) | int(b),
            "^": lambda a, b: int(a) ^ int(b),
            "==": lambda a, b: a == b,
            "===": lambda a, b: a == b,
            "!=": lambda a, b: a != b,
            "!==": lambda a, b: a != b,
            "<": lambda a, b: a < b,
            ">": lambda a, b: a > b,
            "<=": lambda a, b: a <= b,
            ">=": lambda a, b: a >= b,
        }
        fn = ops.get(op)
        return fn(left, right) if fn else None

    @staticmethod
    def _eval_unary(op: str, arg: Any) -> Any:
        """计算一元运算结果。"""
        ops = {
            "-": lambda a: -a,
            "+": lambda a: +a,
            "~": lambda a: ~int(a),
            "!": lambda a: not a,
        }
        fn = ops.get(op)
        return fn(arg) if fn else None

    # ──────────────────────────────────────────────
    # 字符串还原
    # ──────────────────────────────────────────────
    @staticmethod
    def _restore_string(s: str) -> str:
        """还原字符串中的 Unicode 编码和十六进制转义。"""
        result = s

        # \uXXXX
        def _uni(m):
            try:
                return chr(int(m.group(1), 16))
            except Exception:
                return m.group(0)
        result = re.sub(r"\\u([0-9a-fA-F]{4})", _uni, result)

        # \xXX
        def _hex(m):
            try:
                return chr(int(m.group(1), 16))
            except Exception:
                return m.group(0)
        result = re.sub(r"\\x([0-9a-fA-F]{2})", _hex, result)

        # \u{XXXXX}
        def _ucp(m):
            try:
                return chr(int(m.group(1), 16))
            except Exception:
                return m.group(0)
        result = re.sub(r"\\u\{([0-9a-fA-F]+)\}", _ucp, result)

        return result

    # ──────────────────────────────────────────────
    # IIFE 检测
    # ──────────────────────────────────────────────
    @staticmethod
    def _is_iife(expr: dict) -> bool:
        """检查表达式是否是 IIFE：(function(){})() """
        if not isinstance(expr, dict):
            return False
        if expr.get("type") != "CallExpression":
            return False
        callee = expr.get("callee", {})
        if isinstance(callee, dict) and callee.get("type") == "FunctionExpression":
            return True
        return False

    # ──────────────────────────────────────────────
    # 字面量工具
    # ──────────────────────────────────────────────
    @staticmethod
    def _get_literal_value(node: Any) -> Any:
        """如果节点是 Literal，返回其 Python 值；否则返回 None。"""
        if not isinstance(node, dict):
            return None
        if node.get("type") != "Literal":
            return None
        return node.get("value")

    @staticmethod
    def _is_falsy_literal(node: Any) -> bool:
        """判断节点是否为 falsy 字面量（false / 0 / '' / null）。"""
        if not isinstance(node, dict):
            return False
        if node.get("type") != "Literal":
            return False
        val = node.get("value")
        return val is False or val == 0 or val == "" or val is None

    @staticmethod
    def _is_truthy_literal(node: Any) -> bool:
        """判断节点是否为 truthy 字面量。"""
        if not isinstance(node, dict):
            return False
        if node.get("type") != "Literal":
            return False
        val = node.get("value")
        return val is True or (val is not None and val != 0 and val != "" and val is not False)

    @staticmethod
    def _make_literal(value: Any) -> dict:
        """创建一个 Literal AST 节点（字典）。"""
        if isinstance(value, bool):
            raw = "true" if value else "false"
        elif value is None:
            raw = "null"
        elif isinstance(value, str):
            raw = json.dumps(value, ensure_ascii=False)
        elif isinstance(value, float):
            raw = str(int(value)) if value == int(value) else str(value)
        else:
            raw = str(value)
        return {"type": "Literal", "value": value, "raw": raw}

    # ──────────────────────────────────────────────
    # 圈复杂度分析
    # ──────────────────────────────────────────────
    def _analyze_complexity(self, ast_tree: dict, code: str) -> List[FunctionComplexity]:
        """分析所有函数的圈复杂度，返回高复杂度函数列表。"""
        functions: List[FunctionComplexity] = []
        self._collect_functions(ast_tree, code, functions, depth=0)
        functions.sort(key=lambda f: f.cyclomatic_complexity, reverse=True)
        high = [f for f in functions if f.level in (ComplexityLevel.HIGH, ComplexityLevel.VERY_HIGH)]
        self.stats["functions_analyzed"] = len(functions)
        return high

    def _collect_functions(self, node: Any, code: str, out: list, depth: int = 0):
        """递归收集函数信息。"""
        if not isinstance(node, dict) or depth > 100:
            return

        ntype = node.get("type", "")
        if ntype in ("FunctionDeclaration", "FunctionExpression", "ArrowFunctionExpression"):
            cc = self._calc_cyclomatic(node)
            name = self._get_func_name(node)
            line = self._get_line(node)
            snippet = self._get_snippet(code, line)
            level = self._cc_level(cc)
            out.append(FunctionComplexity(
                name=name, line=line,
                cyclomatic_complexity=cc, level=level,
                code_snippet=snippet,
            ))

        # 递归子节点
        for key, value in node.items():
            if key == "type":
                continue
            if isinstance(value, dict):
                self._collect_functions(value, code, out, depth + 1)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        self._collect_functions(item, code, out, depth + 1)

    def _calc_cyclomatic(self, node: dict) -> int:
        """计算函数的圈复杂度。"""
        return 1 + self._count_branches(node)

    def _count_branches(self, node: Any) -> int:
        """统计分支结构数量。"""
        if not isinstance(node, dict):
            return 0
        count = 0
        ntype = node.get("type", "")
        if ntype == "IfStatement":
            count += 1
        elif ntype in ("ForStatement", "WhileStatement", "DoWhileStatement",
                        "ForInStatement", "ForOfStatement"):
            count += 1
        elif ntype == "SwitchCase":
            count += 1
        elif ntype == "ConditionalExpression":
            count += 1
        elif ntype == "LogicalExpression":
            if node.get("operator") in ("&&", "||"):
                count += 1
        elif ntype == "CatchClause":
            count += 1

        for key, value in node.items():
            if key == "type":
                continue
            if isinstance(value, dict):
                count += self._count_branches(value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        count += self._count_branches(item)
        return count

    @staticmethod
    def _get_func_name(node: dict) -> str:
        """获取函数名。"""
        fid = node.get("id")
        if isinstance(fid, dict) and fid.get("name"):
            return fid["name"]
        return "<anonymous>"

    @staticmethod
    def _get_line(node: dict) -> int:
        """获取节点起始行号。"""
        loc = node.get("loc")
        if isinstance(loc, dict):
            start = loc.get("start")
            if isinstance(start, dict):
                return start.get("line", 1)
        return 1

    @staticmethod
    def _get_snippet(code: str, line: int, ctx: int = 3) -> str:
        """获取代码片段。"""
        lines = code.split("\n")
        start = max(0, line - ctx - 1)
        end = min(len(lines), line + ctx)
        parts = []
        for i in range(start, end):
            prefix = ">>> " if i == line - 1 else "    "
            parts.append(f"{prefix}{i + 1}: {lines[i]}")
        return "\n".join(parts)

    @staticmethod
    def _cc_level(cc: int) -> ComplexityLevel:
        if cc <= 5:
            return ComplexityLevel.LOW
        elif cc <= 10:
            return ComplexityLevel.MEDIUM
        elif cc <= 20:
            return ComplexityLevel.HIGH
        else:
            return ComplexityLevel.VERY_HIGH

    # ──────────────────────────────────────────────
    # 正则回退模式（AST 库不可用时）
    # ──────────────────────────────────────────────
    def _fallback_optimize(self, js_code: str) -> PreprocessResult:
        """当 AST 库不可用时，使用正则表达式进行基本优化。"""
        code = js_code

        # 常量折叠：左移
        def _fold(m):
            self.stats["constant_folded"] += 1
            return str(int(m.group(1)) << int(m.group(2)))
        code = re.sub(r"(\d+)\s*<<\s*(\d+)", _fold, code)

        # 字符串还原
        def _uni(m):
            self.stats["strings_restored"] += 1
            try:
                return chr(int(m.group(1), 16))
            except Exception:
                return m.group(0)
        code = re.sub(r"\\u([0-9a-fA-F]{4})", _uni, code)

        # 死代码移除
        def _dead(m):
            self.stats["dead_code_removed"] += 1
            return ""
        code = re.sub(r"if\s*\(\s*false\s*\)\s*\{[^}]*\}", _dead, code)

        high_complexity = self._analyze_complexity_regex(code)

        return PreprocessResult(
            optimized_code=code,
            high_complexity_functions=high_complexity,
            stats=self.stats,
            warnings=self.warnings,
        )

    def _analyze_complexity_regex(self, code: str) -> List[FunctionComplexity]:
        """使用正则表达式分析函数复杂度。"""
        functions = []
        for m in re.finditer(r"function\s+(\w+)\s*\([^)]*\)\s*\{", code):
            name = m.group(1)
            line = code[: m.start()].count("\n") + 1
            body = self._extract_body(code, m.end())
            cc = 1 + len(re.findall(r"\b(if|else if|for|while|do|switch|case|catch|&&|\|\|)\b", body))
            level = self._cc_level(cc)
            if level in (ComplexityLevel.HIGH, ComplexityLevel.VERY_HIGH):
                functions.append(FunctionComplexity(
                    name=name, line=line,
                    cyclomatic_complexity=cc, level=level,
                    code_snippet=self._get_snippet(code, line),
                ))
        return functions

    @staticmethod
    def _extract_body(code: str, start: int) -> str:
        depth = 1
        pos = start
        while pos < len(code) and depth > 0:
            if code[pos] == "{":
                depth += 1
            elif code[pos] == "}":
                depth -= 1
            pos += 1
        return code[start:pos]

    @staticmethod
    def _generate_fallback(node: Any) -> str:
        if isinstance(node, dict):
            return json.dumps(node, indent=2, default=str)
        return str(node)


# ──────────────────────────────────────────────────
# 便捷函数
# ──────────────────────────────────────────────────
def preprocess_js(js_code: str, config: Optional[Dict[str, Any]] = None) -> PreprocessResult:
    """
    预处理 JavaScript 代码。

    Args:
        js_code: 原始 JavaScript 代码
        config: 可选配置参数

    Returns:
        PreprocessResult: 预处理结果
    """
    optimizer = JSStaticOptimizer(config)
    return optimizer.optimize(js_code)


# ──────────────────────────────────────────────────
# CLI 入口
# ──────────────────────────────────────────────────
if __name__ == "__main__":
    test_code = r"""
    // 常量折叠
    var a = 1 << 2;
    var b = 2 + 3;
    var c = 10 * 5;

    // 字符串还原
    var str1 = "\u0048\u0065\u006c\u006c\u006f";
    var str2 = "\x48\x65\x6c\x6c\x6f";

    // IIFE
    (function() {
        console.log("IIFE");
    })();

    // 死代码
    if (false) {
        console.log("dead code");
    }

    // 高复杂度函数
    function complexFunction(x) {
        if (x > 0) {
            for (var i = 0; i < x; i++) {
                if (i % 2 === 0) {
                    console.log(i);
                } else if (i % 3 === 0) {
                    console.log("divisible by 3");
                }
            }
        } else if (x < 0) {
            while (x < 0) {
                x++;
            }
        } else {
            switch(x) {
                case 0:
                    console.log("zero");
                    break;
                case 1:
                    console.log("one");
                    break;
                default:
                    console.log("other");
            }
        }
        return x;
    }
    """

    result = preprocess_js(test_code)

    print("=== 优化后的代码 ===")
    print(result.optimized_code)

    print("\n=== 统计信息 ===")
    for k, v in result.stats.items():
        print(f"  {k}: {v}")

    print("\n=== 高复杂度函数 ===")
    for f in result.high_complexity_functions:
        print(f"  函数: {f.name}  行号: {f.line}  复杂度: {f.cyclomatic_complexity}  等级: {f.level.value}")
        print(f"  代码片段:\n{f.code_snippet}")
        print("-" * 60)

    if result.warnings:
        print("\n=== 警告 ===")
        for w in result.warnings:
            print(f"  - {w}")
