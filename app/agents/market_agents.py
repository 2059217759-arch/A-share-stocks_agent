"""Market / Sector / Quick Fact — ReAct Agent 实现

大盘分析、板块分析、快速查询都通过 ReAct Agent + 工具完成。
大盘和板块分析依赖 MCP Browser 工具从财经网站抓取现成结论，
快速查询依赖 akshare API 工具直接查数据。
"""

from app.mcp import get_sentiment_browser_tools
from .graph import _run_agent_async
from .tools import (
    get_stock_info,
    get_stock_news,
    get_stock_hot_rank,
    get_stock_comment,
)
from .market_prompts import MARKET_PROMPT, SECTOR_PROMPT, QUICK_FACT_PROMPT


async def run_market_agent() -> str:
    """大盘分析 Agent —— 用 Browser 抓取财经网站的现成解盘结论。"""
    try:
        mcp_tools = await get_sentiment_browser_tools()
    except Exception as e:
        mcp_tools = []
        print(f"[market] MCP 工具加载失败: {e}")

    if not mcp_tools:
        return "⚠️ 浏览器工具不可用，无法获取大盘实时数据。请检查 MCP Playwright 是否正常启动。"

    user_msg = (
        "请分析今天 A 股大盘的走势。\n"
        "建议访问东方财富或新浪财经首页，获取以下信息：\n"
        "1. 上证指数、深证成指、创业板指的涨跌幅\n"
        "2. 两市成交量和资金动向\n"
        "3. 热点板块和领涨方向\n"
        "4. 市场情绪判断\n\n"
        "请抓取页面内容后提炼总结。"
    )

    return await _run_agent_async(MARKET_PROMPT, mcp_tools, user_msg, max_iter=4)


async def run_sector_agent(sectors: list[str]) -> str:
    """板块分析 Agent —— 用 Browser 抓取板块行情页面。"""
    try:
        mcp_tools = await get_sentiment_browser_tools()
    except Exception as e:
        mcp_tools = []
        print(f"[sector] MCP 工具加载失败: {e}")

    if not mcp_tools:
        return "⚠️ 浏览器工具不可用，无法获取板块实时数据。请检查 MCP Playwright 是否正常启动。"

    sector_names = "、".join(sectors) if sectors else "当前热门板块"
    user_msg = (
        f"请分析 A 股 {sector_names} 板块的今日表现。\n"
        f"建议访问东方财富板块行情页面：\n"
        f"  - https://quote.eastmoney.com/center/boardlist.html#industry_board（行业板块）\n"
        f"  - https://quote.eastmoney.com/center/boardlist.html#concept_board（概念板块）\n\n"
        f"请抓取页面内容后提炼总结，重点关注 {sector_names} 相关的板块涨跌和领涨股。"
    )

    return await _run_agent_async(SECTOR_PROMPT, mcp_tools, user_msg, max_iter=4)


async def run_quick_fact(query: str) -> str:
    """快速事实查询 —— LLM + API 工具直接回答。"""
    tools = [get_stock_info, get_stock_news, get_stock_hot_rank, get_stock_comment]
    return await _run_agent_async(QUICK_FACT_PROMPT, tools, query, max_iter=3)
