"""Agent 工具——供 LLM 通过 function calling 调用。

注意：这里只保留需要 LLM 决策的工具。
确定性流程（技术面、基本面）已抽取到 app/skills/ 模块。
"""

import json

from langchain_core.tools import tool

from app.db import get_session, StockBasic
from app.data import (
    fetch_sentiment_news, fetch_sentiment_comment, fetch_sentiment_hot_rank,
)


def _to_json(obj) -> str:
    """Helper: 将 Python 对象转为 JSON string（处理 NaN）。"""
    return json.dumps(obj, ensure_ascii=False, default=str)


# ═══════════════════════════════════════════════════════════════
#  共享工具
# ═══════════════════════════════════════════════════════════════

@tool
def get_stock_info(code: str) -> str:
    """查询股票基础信息（名称、行业、总股本等）。
    Args:
        code: 6位股票代码，如 '000001'
    """
    with next(get_session()) as s:
        stock = s.query(StockBasic).filter(StockBasic.code == code).first()
    if not stock:
        return _to_json({"error": f"未找到股票 {code}，请先执行 sync-stocks"})
    return _to_json({
        "code": stock.code,
        "name": stock.name,
        "industry": stock.industry,
    })


# ═══════════════════════════════════════════════════════════════
#  舆情 Agent 工具（有决策空间——LLM 需判断是否调用）
# ═══════════════════════════════════════════════════════════════

@tool
def get_stock_news(code: str) -> str:
    """获取个股最新新闻，包含完整正文内容（每篇截取前300字）。
    用于分析当前市场情绪和舆论倾向。
    Args:
        code: 6位股票代码，如 '000001'
    """
    df = fetch_sentiment_news(code)
    if df.empty:
        return _to_json({"news": [], "message": "暂无相关新闻"})

    news_list = []
    for _, row in df.head(10).iterrows():
        content = str(row.get("新闻内容", "") or "")
        news_list.append({
            "title": str(row.get("新闻标题", "")),
            "content": content[:300],
            "time": str(row.get("发布时间", "")),
            "source": str(row.get("文章来源", "")),
        })

    return _to_json({"news": news_list, "total": len(df)})


@tool
def get_stock_hot_rank(code: str) -> str:
    """查询个股在东方财富全市场人气榜的当前排名。
    排名越靠前表示市场关注度越高。
    Args:
        code: 6位股票代码，如 '000001'
    """
    result = fetch_sentiment_hot_rank(code)
    if result is None:
        return _to_json({"message": "未查到人气排名"})
    return _to_json(result)


@tool
def get_stock_comment(code: str) -> str:
    """查询东方财富千股千评综合得分。得分区间 0-100，越高越好。
    Args:
        code: 6位股票代码，如 '000001'
    """
    result = fetch_sentiment_comment(code)
    if result is None:
        return _to_json({"message": "未查到千股千评"})
    return _to_json(result)
