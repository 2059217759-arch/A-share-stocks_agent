"""数据获取模块——基于 AkShare"""

import time
import logging
import akshare as ak
import pandas as pd
from datetime import datetime, timedelta
from app.config import get_config

logger = logging.getLogger(__name__)


# ── 舆情全量数据缓存（避免每次过滤单只股票都拉全市场）─────────────

_cache: dict[str, tuple[float, "pd.DataFrame"]] = {}
_CACHE_TTL = 300  # 秒


def _cached_full_fetch(key: str, fetch_fn) -> "pd.DataFrame":
    """TTL 缓存包装：同一 key 在 _CACHE_TTL 秒内命中缓存，否则重新拉取。"""
    now = time.time()
    if key in _cache:
        ts, df = _cache[key]
        if now - ts < _CACHE_TTL:
            return df
    df = fetch_fn()
    if not df.empty:
        _cache[key] = (now, df)
    return df


def _to_tx_symbol(symbol: str) -> str:
    """将 6 位代码转为腾讯格式：sz000001 / sh600000"""
    if symbol.startswith(("0", "3", "2")):
        return f"sz{symbol}"
    elif symbol.startswith(("6", "9")):
        return f"sh{symbol}"
    else:
        return f"sz{symbol}"


def fetch_daily_kline(symbol: str, days: int = None) -> pd.DataFrame:
    """拉取单只股票历史日线数据（腾讯数据源）。

    Args:
        symbol: 股票代码，如 '000001'（6 位数字）
        days: 拉取近 N 个交易日，默认取 config 中的 default_days

    Returns:
        DataFrame，字段: code, trade_date, open, high, low, close, amount
    """
    if days is None:
        days = get_config()["data"]["default_days"]

    end_date = datetime.now().strftime("%Y%m%d")
    start_date = (datetime.now() - timedelta(days=days * 2)).strftime("%Y%m%d")

    raw = ak.stock_zh_a_hist_tx(
        symbol=_to_tx_symbol(symbol),
        start_date=start_date,
        end_date=end_date,
    )

    if raw.empty:
        return pd.DataFrame()

    df = raw.rename(columns={
        "date": "trade_date",
        "open": "open",
        "close": "close",
        "high": "high",
        "low": "low",
        "amount": "amount",
    })

    df["code"] = symbol
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date

    keep_cols = ["code", "trade_date", "open", "high", "low", "close", "amount"]
    available = [c for c in keep_cols if c in df.columns]
    return df[available].tail(days)


def fetch_stock_list() -> pd.DataFrame:
    """获取全 A 股列表。

    Returns:
        DataFrame，字段: code, name, industry
    """
    raw = ak.stock_info_a_code_name()
    df = pd.DataFrame(raw)
    df.columns = ["code", "name"]
    df["code"] = df["code"].astype(str).str.zfill(6)
    return df


def _to_em_symbol(symbol: str) -> str:
    """将 6 位代码转为东方财富格式：SZ000001 / SH600000"""
    if symbol.startswith(("0", "3", "2")):
        return f"SZ{symbol}"
    elif symbol.startswith(("6", "9")):
        return f"SH{symbol}"
    else:
        return f"SZ{symbol}"


def _to_em_dot_symbol(symbol: str) -> str:
    """将 6 位代码转为东方财富点格式：000001.SZ / 600000.SH"""
    if symbol.startswith(("0", "3", "2")):
        return f"{symbol}.SZ"
    elif symbol.startswith(("6", "9")):
        return f"{symbol}.SH"
    else:
        return f"{symbol}.SZ"

# 财务指标字段映射（东方财富原字段 -> 统一字段名）
_COLUMN_MAP = {
    "REPORT_DATE": "report_date",
    "REPORT_TYPE": "report_type",
    "EPSJB": "eps",
    "BPS": "bps",
    "ROEJQ": "roe",
    "TOTALOPERATEREVE": "revenue",
    "TOTALOPERATEREVETZ": "revenue_yoy",
    "PARENTNETPROFIT": "net_profit",
    "PARENTNETPROFITTZ": "net_profit_yoy",
    "XSMLL": "gross_margin",
    "XSJLL": "net_margin",
    "ZCFZL": "debt_ratio",
}


def fetch_financial_indicators(symbol: str) -> pd.DataFrame:
    """拉取单只股票核心财务指标（东方财富）。

    Args:
        symbol: 6 位股票代码，如 '000001'

    Returns:
        DataFrame，包含 code/report_date/eps/bps/roe/revenue/debt_ratio 等
        拉取失败返回空 DataFrame
    """
    try:
        # 获取东方财富财务数据
        raw = ak.stock_financial_analysis_indicator_em(
            symbol=_to_em_dot_symbol(symbol) # 东方财富代码格式，如 000001.SZ
        )
    except Exception as e:
        logger.warning(f"[fundamental] {symbol} 财务指标拉取失败: {e}")
        return pd.DataFrame()

    if raw.empty:
        return pd.DataFrame()

    df = raw.rename(columns=_COLUMN_MAP) # 将东方的字段映射为内部字段名
    df["code"] = symbol # 添加股票代码列，因为东方财富数据没有股票代码列
    df["report_date"] = pd.to_datetime(df["report_date"], errors="coerce").apply(
        lambda x: x.date() if not pd.isna(x) else None
    )

    keep = [c for c in _COLUMN_MAP.values() if c in df.columns]
    return df[["code", "report_date"] + keep]


def fetch_sentiment_news(symbol: str) -> pd.DataFrame:
    """拉取个股最新新闻（东方财富）。

    Returns:
        DataFrame，包含 title/publish_time/source 等
    """
    try:
        raw = ak.stock_news_em(symbol=symbol)
    except Exception as e:
        logger.warning(f"[sentiment] {symbol} 新闻拉取失败: {e}")
        return pd.DataFrame()
    if raw.empty:
        return pd.DataFrame()
    df = raw.copy()
    df["code"] = symbol
    return df


def fetch_sentiment_comment(symbol: str) -> dict | None:
    """从千股千评中查找指定股票的评语（全市场数据带 5 分钟缓存）。

    Returns:
        {"score": float, "comment": str} 或 None
    """
    try:
        df = _cached_full_fetch("stock_comment_em", ak.stock_comment_em)
    except Exception as e:
        logger.warning(f"[sentiment] 千股千评拉取失败: {e}")
        return None
    if df.empty:
        return None
    row = df[df["代码"] == symbol]
    if row.empty:
        return None
    r = row.iloc[0]
    return {
        "score": float(r.get("综合得分", 0)) if not pd.isna(r.get("综合得分")) else 0.0,
        "comment": str(r.get("名称", "")) if not pd.isna(r.get("名称")) else "",
    }


def fetch_sentiment_hot_rank(symbol: str) -> dict | None:
    """查询个股在东方财富人气榜的排名（全市场数据带 5 分钟缓存）。

    Returns:
        {"rank": int, "total": int} 或 None
    """
    try:
        df = _cached_full_fetch("stock_hot_rank_em", ak.stock_hot_rank_em)
    except Exception as e:
        logger.warning(f"[sentiment] 人气榜拉取失败: {e}")
        return None
    if df.empty:
        return None
    row = df[df["代码"].str.upper() == _to_em_symbol(symbol).upper()]
    if row.empty:
        return None
    r = row.iloc[0]
    return {
        "rank": int(r["当前排名"]),
        "total": len(df),
    }


def fetch_realtime_spot() -> pd.DataFrame:
    """获取 A 股全市场实时行情快照。优先新浪，失败降级到东方财富。

    Returns:
        DataFrame，包含最新价、涨跌幅、成交量等；失败返回空 DataFrame
    """
    try:
        return ak.stock_zh_a_spot()
    except Exception as e:
        logger.warning(f"[spot] 新浪数据源失败 ({e})，尝试东方财富...")
    try:
        return ak.stock_zh_a_spot_em()
    except Exception as e:
        logger.error(f"[spot] 东方财富也失败了 ({e})")
    return pd.DataFrame()
