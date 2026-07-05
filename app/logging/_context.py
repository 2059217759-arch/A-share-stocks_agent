"""请求级日志上下文 — 基于 threading.local() 实现。

用于在单次分析请求链路中自动注入 stock_code 等上下文信息。
"""

import threading

_local = threading.local()


class LogContext:
    """线程级日志上下文管理器。

    Usage:
        # 方式 1: context manager（推荐）
        with LogContext(stock_code="000001"):
            logger.info("开始分析")

        # 方式 2: 手动控制
        LogContext.set(stock_code="000001")
        logger.info("开始分析")
        LogContext.clear()

    输出:
        10:30:45 [INFO] module [000001]: 开始分析
    """

    @classmethod
    def set(cls, **kwargs) -> None:
        """设置当前线程的日志上下文。重复调用会合并（新值覆盖旧值）。"""
        ctx = getattr(_local, "log_context", None)
        if ctx is None:
            ctx = {}
        ctx.update(kwargs)
        _local.log_context = ctx

    @classmethod
    def clear(cls) -> None:
        """清除当前线程的全部上下文。"""
        _local.log_context = None

    @classmethod
    def get(cls) -> dict:
        """获取当前线程的上下文字典（可能为空）。"""
        return getattr(_local, "log_context", None) or {}

    # ── context manager 协议 ──────────────────────────────────

    def __init__(self, **kwargs):
        self._kwargs = kwargs

    def __enter__(self):
        LogContext.set(**self._kwargs)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        LogContext.clear()
        return False
