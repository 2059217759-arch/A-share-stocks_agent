"""日志过滤器 — 模块级别控制 + 上下文注入。"""

import logging
from ._context import LogContext


class ModuleLevelFilter(logging.Filter):
    """按模块名（logger name）控制日志级别。

    每个 handler 可以分别配置 `module_levels` 映射，
    比如控制台用 INFO，但文件用 DEBUG。
    同时支持为特定模块单独调整级别。
    """

    def __init__(self, handler_level: int, module_levels: dict | None = None):
        super().__init__()
        self.handler_level = handler_level
        self._module_levels: dict[str, int] = {}
        if module_levels:
            for name, lvl in module_levels.items():
                self._module_levels[name] = _parse_level(lvl)

    def filter(self, record: logging.LogRecord) -> bool:
        # 检查 handler 级别
        if record.levelno < self.handler_level:
            return False

        # 检查模块级别（最长前缀匹配）
        effective_level = self.handler_level
        for prefix, lvl in sorted(self._module_levels.items(), key=lambda x: -len(x[0])):
            if record.name == prefix or record.name.startswith(prefix + "."):
                effective_level = lvl
                break

        return record.levelno >= effective_level


class ContextFilter(logging.Filter):
    """将 LogContext 中的值注入 record，供 formatter 使用。

    虽然 formatter 可以直接读取 LogContext.get()，
    但注入到 record 更符合 logging 框架的设计惯例。
    当前 formatter 直接读取 LogContext，此 filter 保留备用。
    """

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = LogContext.get()
        for k, v in ctx.items():
            setattr(record, k, v)
        return True


def _parse_level(level: str | int) -> int:
    """将级别字符串转为 int。"""
    if isinstance(level, int):
        return level
    return getattr(logging, level.upper(), logging.INFO)
