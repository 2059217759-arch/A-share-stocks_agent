"""Agent 工具——数据拉取与格式化，供 LLM 通过 function calling 调用"""

import json
import time
from datetime import date
import pandas as pd
from langchain_core.tools import tool
from sqlalchemy import func

from app.db import get_session, StockBasic, StockDaily, StockFinancialIndicator
from app.data import (
    fetch_daily_kline, fetch_financial_indicators,
    fetch_sentiment_news, fetch_sentiment_comment, fetch_sentiment_hot_rank,
)
from app.analysis import compute_indicators, summarize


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
#  技术分析 Agent 工具
# ═══════════════════════════════════════════════════════════════

@tool
def get_stock_daily_data(code: str, days: int = 60) -> str:
    """获取股票日线行情并计算 MA/MACD/RSI 技术指标。
    返回最近交易日的指标数据和主要信号，供技术分析使用。
    Args:
        code: 6位股票代码，如 '000001'
        days: 拉取近 N 个交易日，默认 60
    """
    # 检查本地数据是否需要更新
    with next(get_session()) as s:
        latest_date = s.query(func.max(StockDaily.trade_date)).filter(
            StockDaily.code == code
        ).scalar()

    is_weekday = date.today().weekday() < 5
    needs_fetch = (latest_date is None) or (is_weekday and latest_date < date.today())

    if needs_fetch:
        df = fetch_daily_kline(code, days * 2)
        if latest_date is None and df.empty:
            return _to_json({"error": f"无法拉取 {code} 日线数据"})
        if not df.empty:
            from sqlalchemy.dialects.mysql import insert as mysql_insert
            with next(get_session()) as s:
                for _, row in df.iterrows():
                    row_dict = row.to_dict()
                    for k, v in row_dict.items():
                        if isinstance(v, float) and pd.isna(v):
                            row_dict[k] = None
                    stmt = mysql_insert(StockDaily).values(**row_dict).on_duplicate_key_update(
                        open=row_dict.get("open"),
                        high=row_dict.get("high"),
                        low=row_dict.get("low"),
                        close=row_dict.get("close"),
                        volume=row_dict.get("volume"),
                        amount=row_dict.get("amount"),
                        amplitude=row_dict.get("amplitude"),
                        pct_change=row_dict.get("pct_change"),
                        change=row_dict.get("change"),
                        turnover=row_dict.get("turnover"),
                    )
                    s.execute(stmt)
                s.commit()

    # 获取本地日线数据
    with next(get_session()) as s:
        rows = (
            s.query(StockDaily)
            .filter(StockDaily.code == code)
            .order_by(StockDaily.trade_date.asc())
            .all()
        )
    if not rows:
        return _to_json({"error": f"{code} 无本地日线数据"})

    # 转换为 DataFrame
    df = pd.DataFrame([{
        "trade_date": str(r.trade_date),
        "open": r.open,
        "high": r.high,
        "low": r.low,
        "close": r.close,
        "amount": r.amount,
    } for r in rows])
    # 计算技术指标和信号
    df = compute_indicators(df)
    # 提取分析结果和信号
    result = summarize(df)

    # 最近 10 天指标
    recent = df.tail(10)[["trade_date", "close", "ma_5", "ma_20", "macd", "macd_signal", "rsi"]].to_dict("records")
    for r in recent:
        for k in r:
            if isinstance(r[k], float) and pd.isna(r[k]):
                r[k] = None
            elif isinstance(r[k], float):
                r[k] = round(r[k], 4)

    return _to_json({
        "latest_close": float(df["close"].iloc[-1]),
        "date_range": f"{df['trade_date'].iloc[0]} ~ {df['trade_date'].iloc[-1]}",
        "signals": result["signals"],
        "recent_10_days": recent,
    })


# ═══════════════════════════════════════════════════════════════
#  基本面 Agent 工具
# ═══════════════════════════════════════════════════════════════

@tool
def get_financial_data(code: str) -> str:
    """获取股票核心财务指标（ROE、毛利率、营收增速、净利润增速、负债率、EPS、BPS 等），
    覆盖多期报告期数据，供趋势分析和基本面判断使用。
    Args:
        code: 6位股票代码，如 '000001'
    """
    with next(get_session()) as s:
        count = s.query(StockFinancialIndicator).filter(
            StockFinancialIndicator.code == code
        ).count()
    if count < 4:
        df = fetch_financial_indicators(code)
        if df.empty:
            return _to_json({"error": f"无法拉取 {code} 财务指标"})
        now_ts = int(time.time())
        from sqlalchemy.dialects.mysql import insert as mysql_insert
        with next(get_session()) as s:
            for _, row in df.iterrows():
                d = row.to_dict()
                for k, v in d.items():
                    if isinstance(v, float) and pd.isna(v):
                        d[k] = None
                d["fetch_time"] = now_ts
                stmt = mysql_insert(StockFinancialIndicator).values(**d).on_duplicate_key_update(
                    report_type=d.get("report_type"),
                    eps=d.get("eps"), bps=d.get("bps"), roe=d.get("roe"),
                    gross_margin=d.get("gross_margin"), net_margin=d.get("net_margin"),
                    revenue=d.get("revenue"), revenue_yoy=d.get("revenue_yoy"),
                    net_profit=d.get("net_profit"), net_profit_yoy=d.get("net_profit_yoy"),
                    debt_ratio=d.get("debt_ratio"),
                    fetch_time=now_ts,
                )
                s.execute(stmt)
            s.commit()

    with next(get_session()) as s:
        rows = (
            s.query(StockFinancialIndicator)
            .filter(StockFinancialIndicator.code == code)
            .order_by(StockFinancialIndicator.report_date.asc())
            .all()
        )

    if not rows:
        return _to_json({"error": f"{code} 无财务数据"})

    # 只返回最近 6 期，避免 token 过多
    recent = rows[-6:]
    indicators = []
    for r in recent:
        indicators.append({
            "report_date": str(r.report_date),
            "report_type": r.report_type or "",
            "eps": r.eps,
            "bps": r.bps,
            "roe": r.roe,
            "gross_margin": r.gross_margin,
            "net_margin": r.net_margin,
            "revenue_yoy": r.revenue_yoy,
            "net_profit_yoy": r.net_profit_yoy,
            "debt_ratio": r.debt_ratio,
        })

    return _to_json({
        "periods_total": len(rows),
        "latest_periods": indicators,
    })


# ═══════════════════════════════════════════════════════════════
#  舆情 Agent 工具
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
