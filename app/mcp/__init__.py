"""MCP 客户端管理——连接 Playwright MCP server，为 agent 提供 browser 工具。

关键：使用单个持久 ClientSession，确保所有 browser 工具调用共享同一个浏览器实例。
"""

import asyncio
import glob
import logging
import os
import shutil
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from langchain_mcp_adapters.tools import load_mcp_tools

logger = logging.getLogger(__name__)


def _find_chromium_executable() -> str | None:
    """查找 Playwright 安装的 Chromium 可执行文件路径。"""
    # Playwright 默认缓存目录
    cache_dirs = [
        os.path.expanduser("~/.cache/ms-playwright"),
        "/root/.cache/ms-playwright",
    ]
    for cache_dir in cache_dirs:
        pattern = os.path.join(cache_dir, "chromium-*", "chrome-linux64", "chrome")
        matches = sorted(glob.glob(pattern), reverse=True)  # 取最新版本
        if matches:
            logger.info(f"[MCP] 找到 Chromium: {matches[0]}")
            return matches[0]
    return None


class _MCPBrowserSession:
    """管理 Playwright MCP 的持久连接。

    使用单例模式，所有 browser 工具共享同一个 MCP session，保证：
    - browser_navigate 打开的页面在 browser_snapshot 中可见
    - 浏览器子进程在分析完成后才关闭
    """

    def __init__(self):
        self._tools: list | None = None
        self._lock = asyncio.Lock()

    # 作为初学者，再次写一下，async代表这是个协程，即异步函数，里面必然有
    # await，遇到await会把cpu交给同线程的其他事件（函数）
    async def get_tools(self):
        # 快速路径：已初始化，直接返回缓存
        if self._tools is not None:
            logger.debug(f"[MCP] 返回缓存的 {len(self._tools)} 个 browser 工具")
            return self._tools

        async with self._lock:
            # 双重检查
            if self._tools is not None:
                logger.debug(f"[MCP] 返回缓存的 {len(self._tools)} 个 browser 工具")
                return self._tools

            # ── 检查 npx 是否可用 ──
            npx_path = shutil.which("npx")
            if npx_path is None:
                logger.error(
                    "[MCP] npx 未找到！请确保 Node.js 已安装且 npx 在 PATH 中。"
                    " Browser 工具将不可用，舆情分析降级为纯 API 模式。"
                )
                self._tools = []
                return []

            # ── 查找 Chromium 可执行文件 ──
            chromium_path = _find_chromium_executable()
            if chromium_path is None:
                logger.error(
                    "[MCP] 未找到 Playwright Chromium，请运行: npx playwright install chromium"
                )
                self._tools = []
                return []

            logger.info(f"[MCP] 正在启动 Playwright MCP server (npx={npx_path}, browser={chromium_path})...")

            server_params = StdioServerParameters(
                command="npx",
                args=["-y", "@playwright/mcp", "--browser", "chrome", "--executable-path", chromium_path],
            )

            # stdio_client 返回一个 async context manager
            self._stdio_ctx = stdio_client(server_params)

            try:
                self._read, self._write = await asyncio.wait_for(
                    self._stdio_ctx.__aenter__(),
                    timeout=30.0,
                )
            except asyncio.TimeoutError:
                logger.error(
                    "[MCP] 启动 Playwright MCP 子进程超时（30s）。"
                    " 请检查网络连接或 npx 缓存，Browser 工具将不可用。"
                )
                self._tools = []
                return []
            except Exception as e:
                logger.error(
                    f"[MCP] 启动 Playwright MCP 子进程失败: {e}。"
                    " Browser 工具将不可用，舆情分析降级为纯 API 模式。"
                )
                self._tools = []
                return []

            try:
                self._session_ctx = ClientSession(self._read, self._write)
                self._session = await asyncio.wait_for(
                    self._session_ctx.__aenter__(),
                    timeout=15.0,
                )
                await asyncio.wait_for(
                    self._session.initialize(),
                    timeout=15.0,
                )
            except asyncio.TimeoutError:
                logger.error(
                    "[MCP] 初始化 MCP session 超时（15s）。"
                    " Browser 工具将不可用，舆情分析降级为纯 API 模式。"
                )
                self._tools = []
                return []
            except Exception as e:
                logger.error(
                    f"[MCP] 初始化 MCP session 失败: {e}。"
                    " Browser 工具将不可用，舆情分析降级为纯 API 模式。"
                )
                self._tools = []
                return []

            try:
                self._tools = await asyncio.wait_for(
                    load_mcp_tools(self._session),
                    timeout=15.0,
                )
            except asyncio.TimeoutError:
                logger.error(
                    "[MCP] 加载 MCP 工具列表超时（15s）。"
                    " Browser 工具将不可用，舆情分析降级为纯 API 模式。"
                )
                self._tools = []
                return []
            except Exception as e:
                logger.error(
                    f"[MCP] 加载 MCP 工具列表失败: {e}。"
                    " Browser 工具将不可用，舆情分析降级为纯 API 模式。"
                )
                self._tools = []
                return []

            tool_names = [t.name for t in self._tools]
            logger.info(
                f"[MCP] Playwright MCP server 启动成功，"
                f" 加载了 {len(self._tools)} 个 browser 工具: {tool_names}"
            )
            if len(self._tools) == 0:
                logger.warning(
                    "[MCP] MCP server 启动成功但返回了 0 个工具！"
                    " 可能是 @playwright/mcp 版本问题，舆情分析将降级为纯 API 模式。"
                )

            return list(self._tools)

    async def close(self):
        if self._tools is None:
            return
        logger.info("[MCP] 正在关闭 Playwright MCP server...")

        # 先关闭 session
        if hasattr(self, '_session_ctx'):
            try:
                await self._session_ctx.__aexit__(None, None, None)
            except Exception as e:
                logger.debug(f"[MCP] 关闭 session 时忽略异常: {e}")

        # 再关闭 stdio（先关 write 端避免死锁）
        if hasattr(self, '_write') and self._write is not None:
            try:
                self._write.close()
            except Exception:
                pass
        if hasattr(self, '_stdio_ctx'):
            try:
                await self._stdio_ctx.__aexit__(None, None, None)
            except Exception as e:
                logger.debug(f"[MCP] 关闭 stdio 时忽略异常: {e}")

        self._tools = None
        logger.info("[MCP] Playwright MCP server 已关闭")


_session = _MCPBrowserSession()

# 只暴露分析任务真正需要的 browser 工具
# 完整列表参考: https://github.com/microsoft/playwright-mcp
_BROWSER_TOOL_ALLOWLIST = {
    "browser_navigate",
    "browser_snapshot",
    "browser_click",
}


def _filter_tools(tools: list) -> list:
    """过滤 MCP 工具，仅保留白名单中的工具。

    去掉 browser_tabs / browser_wait_for / browser_type 等多余工具，
    防止 LLM 在 ReAct 循环中被过多工具分散注意力。
    """
    filtered = [t for t in tools if t.name in _BROWSER_TOOL_ALLOWLIST]
    removed = [t.name for t in tools if t.name not in _BROWSER_TOOL_ALLOWLIST]
    if removed:
        logger.info("[MCP] 过滤掉 %d 个非必要工具: %s", len(removed), removed)
    logger.info("[MCP] 保留 %d 个 browser 工具: %s", len(filtered), [t.name for t in filtered])
    return filtered


async def get_sentiment_browser_tools():
    """获取共享同一浏览器 session 的 Playwright MCP 工具列表。

    首次调用时启动 npx @playwright/mcp 子进程并建立持久连接，
    后续调用复用已有 session。

    只返回白名单中的工具（browser_navigate / browser_snapshot / browser_click），
    避免 LLM 在 ReAct 循环中被过多工具分散注意力。
    """
    tools = await _session.get_tools()
    return _filter_tools(tools)


async def cleanup_mcp():
    """关闭 MCP 连接，释放浏览器和子进程资源。"""
    await _session.close()
