/**
 * Zenith-Reverse Node.js 沙箱服务
 * 
 * 提供安全的 JavaScript 代码执行环境
 */

const express = require('express');
const { VM, VMScript } = require('vm2');
const winston = require('winston');

// 配置日志
const logger = winston.createLogger({
  level: process.env.LOG_LEVEL || 'info',
  format: winston.format.combine(
    winston.format.timestamp(),
    winston.format.json()
  ),
  transports: [
    new winston.transports.Console({
      format: winston.format.combine(
        winston.format.colorize(),
        winston.format.simple()
      )
    })
  ]
});

const app = express();
app.use(express.json({ limit: '10mb' }));

const PORT = process.env.PORT || 3000;
const DEFAULT_TIMEOUT = parseInt(process.env.SANDBOX_TIMEOUT) || 30000;
const DEFAULT_MAX_MEMORY = parseInt(process.env.MAX_MEMORY) || 512;

/**
 * 在沙箱中执行 JavaScript 代码
 * 
 * @param {string} code - 要执行的代码
 * @param {Object} context - 上下文变量
 * @param {number} timeout - 超时时间（毫秒）
 * @param {number} maxMemory - 最大内存（MB）
 * @returns {Object} 执行结果
 */
function executeInSandbox(code, context = {}, timeout = DEFAULT_TIMEOUT, maxMemory = DEFAULT_MAX_MEMORY) {
  const startTime = Date.now();
  let memoryUsed = 0;

  try {
    // 创建安全的沙箱环境
    const sandbox = {
      console: {
        log: (...args) => logger.info('Sandbox log:', args),
        error: (...args) => logger.error('Sandbox error:', args),
        warn: (...args) => logger.warn('Sandbox warn:', args),
      },
      // 注入上下文变量
      ...context,
      // 提供基础工具函数
      JSON: JSON,
      Math: Math,
      Date: Date,
      parseInt: parseInt,
      parseFloat: parseFloat,
      isNaN: isNaN,
      isFinite: isFinite,
      encodeURIComponent: encodeURIComponent,
      decodeURIComponent: decodeURIComponent,
      btoa: (str) => Buffer.from(str).toString('base64'),
      atob: (b64) => Buffer.from(b64, 'base64').toString('utf8'),
    };

    // 创建 VM 实例
    const vm = new VM({
      timeout: timeout,
      sandbox: sandbox,
      eval: false,
      wasm: false,
      fixAsync: true,
    });

    // 编译并执行代码
    const script = new VMScript(code);
    const result = vm.run(script);

    memoryUsed = process.memoryUsage().heapUsed;
    const executionTime = Date.now() - startTime;

    logger.info(`代码执行成功 | 耗时: ${executionTime}ms`);

    return {
      success: true,
      result: result,
      error: null,
      execution_time: executionTime,
      memory_used: memoryUsed,
    };

  } catch (error) {
    const executionTime = Date.now() - startTime;

    logger.error(`代码执行失败: ${error.message}`);

    return {
      success: false,
      result: null,
      error: error.message,
      execution_time: executionTime,
      memory_used: memoryUsed,
    };
  }
}

// 健康检查端点
app.get('/health', (req, res) => {
  res.json({
    status: 'ok',
    service: 'zenith-node-sandbox',
    version: '0.1.0',
    uptime: process.uptime(),
    memory: process.memoryUsage(),
  });
});

// 执行代码端点
app.post('/execute', (req, res) => {
  const { code, context, entry_point, max_memory } = req.body;

  if (!code) {
    return res.status(400).json({
      success: false,
      result: null,
      error: '代码不能为空',
      execution_time: 0,
      memory_used: 0,
    });
  }

  // 如果指定了入口函数，包装代码
  let execCode = code;
  if (entry_point && entry_point !== 'main') {
    execCode = `
      ${code}
      if (typeof ${entry_point} === 'function') {
        ${entry_point}();
      }
    `;
  }

  const result = executeInSandbox(
    execCode,
    context,
    DEFAULT_TIMEOUT,
    max_memory || DEFAULT_MAX_MEMORY
  );

  const statusCode = result.success ? 200 : 500;
  res.status(statusCode).json(result);
});

// 获取沙箱信息
app.get('/info', (req, res) => {
  res.json({
    service: 'zenith-node-sandbox',
    version: '0.1.0',
    node_version: process.version,
    default_timeout: DEFAULT_TIMEOUT,
    max_memory: DEFAULT_MAX_MEMORY,
    platform: process.platform,
    arch: process.arch,
  });
});

// 启动服务器
app.listen(PORT, '0.0.0.0', () => {
  logger.info(`Zenith-Reverse 沙箱服务启动 | 端口: ${PORT}`);
  logger.info(`超时设置: ${DEFAULT_TIMEOUT}ms | 内存限制: ${DEFAULT_MAX_MEMORY}MB`);
});

// 优雅关闭
process.on('SIGTERM', () => {
  logger.info('收到 SIGTERM 信号，正在关闭...');
  process.exit(0);
});

process.on('SIGINT', () => {
  logger.info('收到 SIGINT 信号，正在关闭...');
  process.exit(0);
});
