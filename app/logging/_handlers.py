"""Handler 工厂函数 — 按配置创建各通道 handler。"""

import logging
from logging.handlers import RotatingFileHandler

from ._formatters import ColoredConsoleFormatter, FileFormatter
from ._filters import ModuleLevelFilter


def create_console_handler(cfg: dict) -> logging.Handler | None:
    """创建控制台 handler（彩色输出）。

    Args:
        cfg: logging 配置段

    Returns:
        StreamHandler 或 None（如果 disabled）
    """
    console_cfg = cfg.get("console", {})
    if not console_cfg.get("enabled", True):
        return None

    level = _parse_level(console_cfg.get("level", "INFO"))
    handler = logging.StreamHandler()
    handler.setLevel(logging.DEBUG)  # handler 不截断，由 filter 控制
    handler.setFormatter(ColoredConsoleFormatter())
    handler.addFilter(
        ModuleLevelFilter(level, cfg.get("module_levels", {}))
    )
    return handler


def create_file_handler(cfg: dict) -> logging.Handler | None:
    """创建主文件 handler（全量 DEBUG 日志，带轮转）。

    Args:
        cfg: logging 配置段

    Returns:
        RotatingFileHandler 或 None（如果 disabled）
    """
    file_cfg = cfg.get("file", {})
    if not file_cfg.get("enabled", True):
        return None

    level = _parse_level(file_cfg.get("level", "DEBUG"))
    handler = RotatingFileHandler(
        filename=file_cfg["path"],
        maxBytes=file_cfg.get("max_bytes", 10 * 1024 * 1024),
        backupCount=file_cfg.get("backup_count", 5),
        encoding="utf-8",
    )
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(FileFormatter())
    handler.addFilter(
        ModuleLevelFilter(level, cfg.get("module_levels", {}))
    )
    return handler


def create_error_file_handler(cfg: dict) -> logging.Handler | None:
    """创建错误文件 handler（仅 ERROR+，带轮转）。

    Args:
        cfg: logging 配置段

    Returns:
        RotatingFileHandler 或 None（如果 disabled）
    """
    err_cfg = cfg.get("error_file", {})
    if not err_cfg.get("enabled", True):
        return None

    handler = RotatingFileHandler(
        filename=err_cfg["path"],
        maxBytes=err_cfg.get("max_bytes", 10 * 1024 * 1024),
        backupCount=err_cfg.get("backup_count", 3),
        encoding="utf-8",
    )
    handler.setLevel(logging.ERROR)
    handler.setFormatter(FileFormatter())
    # 错误文件不需要 ModuleLevelFilter——ERROR 本来就稀有
    return handler


def _parse_level(level: str | int) -> int:
    """将级别字符串转为 int。"""
    if isinstance(level, int):
        return level
    return getattr(logging, level.upper(), logging.INFO)
