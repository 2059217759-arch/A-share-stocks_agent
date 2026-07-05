"""日志格式化器 — 控制台彩色 + 文件纯文本。"""

import logging
from datetime import datetime
from ._context import LogContext


# ═══════════════════════════════════════════════════════════════
#  ANSI 颜色码
# ═══════════════════════════════════════════════════════════════

COLORS = {
    "DEBUG": "\033[36m",       # cyan
    "INFO": "\033[32m",        # green
    "WARNING": "\033[33m",     # yellow
    "ERROR": "\033[31m",       # red
    "CRITICAL": "\033[41m",    # red background
}
RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"

# 级别缩写的固定宽度（中文环境下 CRITICAL 太宽，用缩写）
LEVEL_ABBR = {
    "DEBUG": "DEBG",
    "INFO": "INFO",
    "WARNING": "WARN",
    "ERROR": "ERRO",
    "CRITICAL": "CRIT",
}


# ═══════════════════════════════════════════════════════════════
#  Console formatter — 彩色、简洁
# ═══════════════════════════════════════════════════════════════

class ColoredConsoleFormatter(logging.Formatter):
    """控制台彩色格式化器。

    格式: HH:MM:SS [LEVEL] name [context]: message
    异常堆栈自动附加在 message 后。
    """

    def format(self, record: logging.LogRecord) -> str:
        # 时间
        ts = datetime.fromtimestamp(record.created).strftime("%H:%M:%S")

        # 颜色
        color = COLORS.get(record.levelname, "")
        level_abbr = LEVEL_ABBR.get(record.levelname, record.levelname)

        # 模块名（取最后两段，如 app.agents.graph → agents.graph）
        name_parts = record.name.split(".")
        short_name = ".".join(name_parts[-2:]) if len(name_parts) >= 2 else record.name

        # 上下文
        ctx = LogContext.get()
        ctx_str = ""
        if ctx:
            stock = ctx.get("stock_code", "")
            if stock:
                ctx_str = f" [{stock}]"

        # 组装
        base = f"{DIM}{ts}{RESET} {color}{BOLD}[{level_abbr}]{RESET} {DIM}{short_name}{RESET}{ctx_str}: {record.getMessage()}"

        # 异常信息
        if record.exc_info and record.exc_info[0]:
            base += "\n" + self.formatException(record.exc_info)

        # stack_info
        if record.stack_info:
            base += "\n" + self.formatStack(record.stack_info)

        return base


# ═══════════════════════════════════════════════════════════════
#  File formatter — 纯文本，包含完整时间戳和源码位置
# ═══════════════════════════════════════════════════════════════

class FileFormatter(logging.Formatter):
    """文件格式化器（纯文本，无颜色）。

    格式: YYYY-MM-DD HH:MM:SS.mmm [LEVEL] name (path:line) [context]: message
    """

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created).strftime("%Y-%m-%d %H:%M:%S")
        ms = f"{int(record.msecs):03d}"

        # 源码位置
        location = f"{record.pathname}:{record.lineno}" if record.pathname else ""

        # 上下文
        ctx = LogContext.get()
        ctx_parts = []
        if ctx.get("stock_code"):
            ctx_parts.append(f"stock={ctx['stock_code']}")
        ctx_str = f" [{' | '.join(ctx_parts)}]" if ctx_parts else ""

        base = (
            f"{ts}.{ms} [{record.levelname:<5s}] {record.name}"
            f" ({location}){ctx_str}: {record.getMessage()}"
        )

        if record.exc_info and record.exc_info[0]:
            base += "\n" + self.formatException(record.exc_info)
        if record.stack_info:
            base += "\n" + self.formatStack(record.stack_info)

        return base
