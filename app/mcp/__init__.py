"""MCP 客户端管理——连接 Playwright MCP server，为 agent 提供 browser 工具。

关键：使用单个持久 ClientSession，确保所有 browser 工具调用共享同一个浏览器实例。
"""

import asyncio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from langchain_mcp_adapters.tools import load_mcp_tools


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
        if self._tools is not None:
            return self._tools

        async with self._lock: # 这边开始上锁，初始化流程
            if self._tools is not None:
                return self._tools

            server_params = StdioServerParameters(
                command="npx",
                args=["-y", "@playwright/mcp"],
            )

            # stdio_client 返回一个 async context manager
            self._stdio_ctx = stdio_client(server_params)
            
            # __aenter__()：这是异步上下文管理器的魔术方法，相当于 async with 语句块开始时
            # 要执行的初始化代码（例如：在这里启动子进程、建立标准输入/输出的管道连接）。
            # 因为 __aenter__ 是一个协程（Coroutine），所以必须用 await 等待它执行完毕。
            # 返回值解包：该方法通常会返回两个流对象，分别赋值给 self._read 和 self._write：
            # self._read：用于读取服务器发来的消息（通常是服务器的 stdout）。
            # self._write：用于向服务器发送消息（通常是写入服务器的 stdin）。
            self._read, self._write = await self._stdio_ctx.__aenter__()

            self._session_ctx = ClientSession(self._read, self._write)
            self._session = await self._session_ctx.__aenter__()
            await self._session.initialize()

            self._tools = await load_mcp_tools(self._session)
            return list(self._tools)

    async def close(self):
        if self._tools is None:
            return
        try:
            if hasattr(self, '_session_ctx'):
                await self._session_ctx.__aexit__(None, None, None)
        except Exception:
            pass
        try:
            if hasattr(self, '_stdio_ctx'):
                await self._stdio_ctx.__aexit__(None, None, None)
        except Exception:
            pass
        self._tools = None


_session = _MCPBrowserSession()


async def get_sentiment_browser_tools():
    """获取共享同一浏览器 session 的 Playwright MCP 工具列表。

    首次调用时启动 npx @playwright/mcp 子进程并建立持久连接，
    后续调用复用已有 session。
    """
    return await _session.get_tools()


async def cleanup_mcp():
    """关闭 MCP 连接，释放浏览器和子进程资源。"""
    await _session.close()
