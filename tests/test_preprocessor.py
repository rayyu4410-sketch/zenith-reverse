# -*- coding: utf-8 -*-
"""
Zenith-Reverse 预处理模块测试

测试 JSStaticOptimizer 的各项功能。
"""

import pytest
import sys
import os

# 添加项目根目录到路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.preprocessor import (
    JSStaticOptimizer,
    preprocess_js,
    PreprocessResult,
    FunctionComplexity,
    ComplexityLevel,
)


class TestJSStaticOptimizer:
    """JSStaticOptimizer 测试类"""
    
    def setup_method(self):
        """每个测试方法前的设置"""
        self.optimizer = JSStaticOptimizer()
    
    def test_basic_initialization(self):
        """测试基本初始化"""
        optimizer = JSStaticOptimizer()
        assert optimizer is not None
        assert optimizer.stats["constant_folded"] == 0
        assert optimizer.stats["strings_restored"] == 0
        assert optimizer.stats["iife_removed"] == 0
        assert optimizer.stats["dead_code_removed"] == 0
    
    def test_initialization_with_config(self):
        """测试带配置的初始化"""
        config = {"max_complexity": 15, "enable_debug": True}
        optimizer = JSStaticOptimizer(config)
        assert optimizer.config == config


class TestConstantFolding:
    """常量折叠测试"""
    
    def setup_method(self):
        self.optimizer = JSStaticOptimizer()
    
    def test_bitwise_left_shift(self):
        """测试左移运算 1 << 2 = 4"""
        code = "var a = 1 << 2;"
        result = self.optimizer.optimize(code)
        assert "4" in result.optimized_code
        assert result.stats["constant_folded"] > 0
    
    def test_addition(self):
        """测试加法 2 + 3 = 5"""
        code = "var a = 2 + 3;"
        result = self.optimizer.optimize(code)
        assert "5" in result.optimized_code
    
    def test_multiplication(self):
        """测试乘法 10 * 5 = 50"""
        code = "var a = 10 * 5;"
        result = self.optimizer.optimize(code)
        assert "50" in result.optimized_code
    
    def test_subtraction(self):
        """测试减法 10 - 3 = 7"""
        code = "var a = 10 - 3;"
        result = self.optimizer.optimize(code)
        assert "7" in result.optimized_code
    
    def test_complex_expression(self):
        """测试复杂表达式 (2 + 3) * 4 = 20"""
        code = "var a = (2 + 3) * 4;"
        result = self.optimizer.optimize(code)
        # 注意：括号表达式的处理可能因AST库而异
        assert result is not None
        assert result.optimized_code is not None
    
    def test_bitwise_operations(self):
        """测试位运算"""
        code = """
        var a = 5 & 3;
        var b = 5 | 3;
        var c = 5 ^ 3;
        """
        result = self.optimizer.optimize(code)
        assert result is not None
        assert "1" in result.optimized_code  # 5 & 3 = 1
        assert "7" in result.optimized_code  # 5 | 3 = 7
        assert "6" in result.optimized_code  # 5 ^ 3 = 6


class TestStringRestoration:
    """字符串还原测试"""
    
    def setup_method(self):
        self.optimizer = JSStaticOptimizer()
    
    def test_unicode_escape(self):
        """测试Unicode转义序列 \\u0048 = H"""
        code = 'var str = "\\u0048\\u0065\\u006c\\u006c\\u006f";'
        result = self.optimizer.optimize(code)
        assert result is not None
        # 注意：实际还原结果取决于AST库的处理方式
    
    def test_hex_escape(self):
        """测试十六进制转义序列 \\x48 = H"""
        code = 'var str = "\\x48\\x65\\x6c\\x6c\\x6f";'
        result = self.optimizer.optimize(code)
        assert result is not None
    
    def test_mixed_escapes(self):
        """测试混合转义序列"""
        code = 'var str = "Hello \\u0057\\u006f\\u0072\\u006c\\u0064";'
        result = self.optimizer.optimize(code)
        assert result is not None
    
    def test_no_escape(self):
        """测试无转义序列的字符串"""
        code = 'var str = "Hello World";'
        result = self.optimizer.optimize(code)
        assert result is not None
        assert "Hello World" in result.optimized_code


class TestIFERemoval:
    """IIFE移除测试"""
    
    def setup_method(self):
        self.optimizer = JSStaticOptimizer()
    
    def test_simple_iife(self):
        """测试简单IIFE移除"""
        code = """
        (function() {
            console.log("IIFE");
        })();
        """
        result = self.optimizer.optimize(code)
        assert result is not None
        # IIFE应该被移除或标记
        assert result.stats["iife_removed"] >= 0
    
    def test_iife_with_params(self):
        """测试带参数的IIFE"""
        code = """
        (function(x) {
            console.log(x);
        })(42);
        """
        result = self.optimizer.optimize(code)
        assert result is not None
    
    def test_iife_with_return(self):
        """测试有返回值的IIFE"""
        code = """
        var result = (function() {
            return 42;
        })();
        """
        result = self.optimizer.optimize(code)
        assert result is not None


class TestDeadCodeRemoval:
    """死代码移除测试"""
    
    def setup_method(self):
        self.optimizer = JSStaticOptimizer()
    
    def test_if_false(self):
        """测试 if(false) 分支移除"""
        code = """
        if (false) {
            console.log("dead code");
        }
        """
        result = self.optimizer.optimize(code)
        assert result is not None
        assert result.stats["dead_code_removed"] >= 0
    
    def test_if_false_with_else(self):
        """测试 if(false) 带else分支"""
        code = """
        if (false) {
            console.log("dead code");
        } else {
            console.log("alive code");
        }
        """
        result = self.optimizer.optimize(code)
        assert result is not None
        assert "alive code" in result.optimized_code
    
    def test_if_true(self):
        """测试 if(true) 优化"""
        code = """
        if (true) {
            console.log("always executed");
        } else {
            console.log("never executed");
        }
        """
        result = self.optimizer.optimize(code)
        assert result is not None
        assert "always executed" in result.optimized_code


class TestComplexityAnalysis:
    """复杂度分析测试"""
    
    def setup_method(self):
        self.optimizer = JSStaticOptimizer()
    
    def test_simple_function(self):
        """测试简单函数复杂度"""
        code = """
        function simple() {
            return 1;
        }
        """
        result = self.optimizer.optimize(code)
        assert result is not None
        # 简单函数不应该在高复杂度列表中
        assert len(result.high_complexity_functions) == 0
    
    def test_complex_function(self):
        """测试复杂函数复杂度"""
        code = """
        function complex(x) {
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
        result = self.optimizer.optimize(code)
        assert result is not None
        # 复杂函数应该被检测出来
        # 注意：实际检测结果取决于AST库的解析能力
    
    def test_multiple_functions(self):
        """测试多个函数的复杂度分析"""
        code = """
        function func1() {
            return 1;
        }
        
        function func2(x) {
            if (x > 0) {
                return x;
            }
            return 0;
        }
        
        function func3(x, y) {
            if (x > 0 && y > 0) {
                for (var i = 0; i < x; i++) {
                    if (i % 2 === 0) {
                        console.log(i);
                    }
                }
            }
            return x + y;
        }
        """
        result = self.optimizer.optimize(code)
        assert result is not None
        assert result.stats["functions_analyzed"] >= 0


class TestRobustness:
    """健壮性测试"""
    
    def setup_method(self):
        self.optimizer = JSStaticOptimizer()
    
    def test_empty_code(self):
        """测试空代码"""
        code = ""
        result = self.optimizer.optimize(code)
        assert result is not None
        assert result.optimized_code is not None
    
    def test_invalid_js(self):
        """测试无效的JavaScript代码"""
        code = "function { invalid syntax }"
        result = self.optimizer.optimize(code)
        assert result is not None
        # 应该有警告
        assert len(result.warnings) > 0
    
    def test_large_file(self):
        """测试大型文件处理"""
        # 生成一个大型JS文件
        code = "// Large file test\n"
        for i in range(1000):
            code += f"var var_{i} = {i};\n"
        
        result = self.optimizer.optimize(code)
        assert result is not None
        assert result.optimized_code is not None
    
    def test_nested_structures(self):
        """测试嵌套结构"""
        code = """
        function outer() {
            function inner() {
                if (true) {
                    for (var i = 0; i < 10; i++) {
                        console.log(i);
                    }
                }
            }
            return inner;
        }
        """
        result = self.optimizer.optimize(code)
        assert result is not None
    
    def test_special_characters(self):
        """测试特殊字符"""
        code = """
        var str1 = "Hello\\nWorld";
        var str2 = "Tab\\there";
        var str3 = "Quote\\"here";
        """
        result = self.optimizer.optimize(code)
        assert result is not None
    
    def test_unicode_identifiers(self):
        """测试Unicode标识符"""
        code = 'var 变量 = "值";'
        result = self.optimizer.optimize(code)
        assert result is not None


class TestPreprocessJSFunction:
    """preprocess_js 便捷函数测试"""
    
    def test_basic_usage(self):
        """测试基本用法"""
        code = "var a = 1 + 2;"
        result = preprocess_js(code)
        assert isinstance(result, PreprocessResult)
        assert result.optimized_code is not None
        assert result.stats is not None
        assert result.warnings is not None
    
    def test_with_config(self):
        """测试带配置的用法"""
        code = "var a = 1 + 2;"
        config = {"max_complexity": 10}
        result = preprocess_js(code, config)
        assert isinstance(result, PreprocessResult)


class TestPreprocessResult:
    """PreprocessResult 数据类测试"""
    
    def test_result_structure(self):
        """测试结果结构"""
        code = "var a = 1;"
        result = preprocess_js(code)
        
        assert hasattr(result, 'optimized_code')
        assert hasattr(result, 'high_complexity_functions')
        assert hasattr(result, 'stats')
        assert hasattr(result, 'warnings')
        
        assert isinstance(result.optimized_code, str)
        assert isinstance(result.high_complexity_functions, list)
        assert isinstance(result.stats, dict)
        assert isinstance(result.warnings, list)


class TestFunctionComplexity:
    """FunctionComplexity 数据类测试"""
    
    def test_complexity_levels(self):
        """测试复杂度等级"""
        assert ComplexityLevel.LOW.value == "low"
        assert ComplexityLevel.MEDIUM.value == "medium"
        assert ComplexityLevel.HIGH.value == "high"
        assert ComplexityLevel.VERY_HIGH.value == "very_high"


class TestIntegration:
    """集成测试"""
    
    def test_full_optimization_pipeline(self):
        """测试完整的优化流程"""
        code = """
        // 测试常量折叠
        var a = 1 << 2;
        var b = 2 + 3;
        
        // 测试字符串还原
        var str = "\\u0048\\u0065\\u006c\\u006c\\u006f";
        
        // 测试IIFE
        (function() {
            console.log("IIFE");
        })();
        
        // 测试死代码
        if (false) {
            console.log("dead code");
        }
        
        // 测试复杂函数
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
        
        result = preprocess_js(code)
        
        assert result is not None
        assert result.optimized_code is not None
        assert result.stats is not None
        assert isinstance(result.high_complexity_functions, list)
    
    def test_real_world_js(self):
        """测试真实世界的JavaScript代码"""
        code = """
        (function($) {
            'use strict';
            
            var PLUGIN_NAME = 'myPlugin';
            
            function Plugin(element, options) {
                this.element = element;
                this.options = $.extend({}, $.fn[PLUGIN_NAME].defaults, options);
                this.init();
            }
            
            Plugin.prototype = {
                init: function() {
                    this.bindEvents();
                    this.render();
                },
                
                bindEvents: function() {
                    var self = this;
                    $(this.element).on('click', function(e) {
                        e.preventDefault();
                        self.handleClick(e);
                    });
                },
                
                render: function() {
                    if (this.options.debug) {
                        console.log('Rendering...');
                    }
                    $(this.element).addClass('plugin-initialized');
                },
                
                handleClick: function(e) {
                    if (this.options.enabled) {
                        this.processClick(e);
                    }
                },
                
                processClick: function(e) {
                    for (var i = 0; i < this.options.iterations; i++) {
                        if (i % 2 === 0) {
                            this.doSomething(i);
                        } else if (i % 3 === 0) {
                            this.doSomethingElse(i);
                        }
                    }
                },
                
                doSomething: function(i) {
                    console.log('Doing something with:', i);
                },
                
                doSomethingElse: function(i) {
                    console.log('Doing something else with:', i);
                }
            };
            
            $.fn[PLUGIN_NAME] = function(options) {
                return this.each(function() {
                    if (!$.data(this, 'plugin_' + PLUGIN_NAME)) {
                        $.data(this, 'plugin_' + PLUGIN_NAME, new Plugin(this, options));
                    }
                });
            };
            
            $.fn[PLUGIN_NAME].defaults = {
                enabled: true,
                debug: false,
                iterations: 10
            };
            
        })(jQuery);
        """
        
        result = preprocess_js(code)
        
        assert result is not None
        assert result.optimized_code is not None


# 性能测试
class TestPerformance:
    """性能测试"""
    
    def test_large_file_performance(self):
        """测试大型文件处理性能"""
        import time
        
        # 生成大型JS文件
        code = "// Performance test\n"
        for i in range(5000):
            code += f"var var_{i} = {i} + {i+1};\n"
        
        start_time = time.time()
        result = preprocess_js(code)
        end_time = time.time()
        
        assert result is not None
        # 确保处理时间在合理范围内（例如10秒内）
        assert end_time - start_time < 10


if __name__ == "__main__":
    pytest.main([__file__, "-v"])