"""分层日志模块 — 公开 API。

Usage:
    # 应用启动时（只需调用一次，在 app/config.py 中自动完成）
    from app.logging import setup_logging
    setup_logging()

    # 各模块获取 logger
    from app.logging import get_logger
    logger = get_logger(__name__)

    # 注入请求上下文（如股票代码）
    from app.logging import LogContext
    with LogContext(stock_code="000001"):
        logger.info("开始分析")  # 日志自动包含 [000001]
"""

import logging
from ._config import load_log_config
from ._handlers import create_console_handler, create_file_handler, create_error_file_handler
from ._context import LogContext  # re-export

_setup_done = False


def setup_logging() -> None:
    """配置全局日志系统（幂等——重复调用不生效）。

    在 app/config.py 首次 import 时自动调用一次。
    应用进程内也可显式调用以重置（调试用）。
    """
    global _setup_done
    if _setup_done:
        return

    cfg = load_log_config()

    # ── 获取 root logger ──────────────────────────────────────
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)  # root 放行所有级别，靠 handler filter 控制

    # 清除已有的 basicConfig handler（如果有）
    for h in list(root.handlers):
        root.removeHandler(h)

    # ── 创建 handlers ─────────────────────────────────────────
    handlers = [
        create_console_handler(cfg),
        create_file_handler(cfg),
        create_error_file_handler(cfg),
    ]
    for h in handlers:
        if h is not None:
            root.addHandler(h)

    # ── 抑制第三方库日志噪音 ──────────────────────────────────
    module_levels = cfg.get("module_levels", {})
    for name, lvl in module_levels.items():
        # 只对非 app.* 的第三方模块设置级别
        if not name.startswith("app."):
            logging.getLogger(name).setLevel(_parse_level(lvl))

    _setup_done = True
    root.info("日志系统初始化完成")


def get_logger(name: str) -> logging.Logger:
    """获取 logger（确保日志系统已初始化）。

    Args:
        name: 通常传 __name__

    Returns:
        logging.Logger
    """
    if not _setup_done:
        setup_logging()
    return logging.getLogger(name)


def _parse_level(level: str | int) -> int:
    if isinstance(level, int):
        return level
    return getattr(logging, level.upper(), logging.INFO)
