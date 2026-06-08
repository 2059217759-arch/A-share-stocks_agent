"""技术指标计算——MA / MACD / RSI"""

import yaml
import pandas as pd
import numpy as np
from pathlib import Path

_config_path = Path(__file__).parent.parent.parent / "config.yaml"


def _load_config():
    with open(_config_path) as f:
        return yaml.safe_load(f)


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """在日线数据上追加 MA、MACD、RSI 列。

    df 需包含列: close
    返回带以下新列的 DataFrame:
        ma_5, ma_10, ma_20, ma_60
        macd, macd_signal, macd_hist
        rsi
    """
    cfg = _load_config()["analysis"]
    
    # 创建一个排序后的 新DataFrame表，reset_index表示重置索引，
    # drop=True表示丢弃原来的索引列
    df = df.sort_values("trade_date").reset_index(drop=True).copy()
    close = df["close"].astype(float)

    # --- MA ---
    for p in cfg["ma_periods"]:
        # 创建一个新列，并计算移动平均值,close.rolling(window=p)表示对
        # close列进行滚动计算，window=p表示窗口大小为p，
        df[f"ma_{p}"] = close.rolling(window=p).mean()

    # --- MACD ---
    ema_fast = close.ewm(span=cfg["macd_fast"], adjust=False).mean()
    ema_slow = close.ewm(span=cfg["macd_slow"], adjust=False).mean()
    # 快线，短期与长期趋势之间的差距。正值表示短期趋势强于长期
    df["macd"] = ema_fast - ema_slow
    # 慢线
    df["macd_signal"] = df["macd"].ewm(span=cfg["macd_signal"], adjust=False).mean()
    # MACD柱，快线与慢线之间的差距。正值表示多头动能，负值表示空头动能
    df["macd_hist"] = df["macd"] - df["macd_signal"]

    # --- RSI ---
    period = cfg["rsi_period"]
    delta = close.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = (-delta).where(delta < 0, 0.0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    df["rsi"] = 100.0 - (100.0 / (1.0 + rs))

    return df


def summarize(df: pd.DataFrame) -> dict:
    """根据最新一行指标数据，生成解读摘要。

    Returns:
        {"latest": {...}, "signals": [...]}
    """
    latest = df.iloc[-1]
    signals = []

    # 均线趋势
    if not pd.isna(latest.get("ma_5")) and not pd.isna(latest.get("ma_20")):
        if latest["ma_5"] > latest["ma_20"]:
            signals.append({"type": "MA", "signal": "偏多", "detail": "MA5 上穿 MA20，短期均线多头排列"})
        else:
            signals.append({"type": "MA", "signal": "偏空", "detail": "MA5 在 MA20 下方，短期均线空头排列"})

    # MACD
    if not pd.isna(latest.get("macd_hist")):
        hist = latest["macd_hist"]
        if hist > 0:
            signals.append({"type": "MACD", "signal": "偏多", "detail": f"MACD 柱为正 ({hist:.4f})，多头动能"})
        else:
            signals.append({"type": "MACD", "signal": "偏空", "detail": f"MACD 柱为负 ({hist:.4f})，空头动能"})

    # RSI
    if not pd.isna(latest.get("rsi")):
        rsi = latest["rsi"]
        if rsi > 70:
            signals.append({"type": "RSI", "signal": "超买", "detail": f"RSI={rsi:.1f}，处于超买区域"})
        elif rsi < 30:
            signals.append({"type": "RSI", "signal": "超卖", "detail": f"RSI={rsi:.1f}，处于超卖区域"})
        else:
            signals.append({"type": "RSI", "signal": "中性", "detail": f"RSI={rsi:.1f}，处于中性区域"})

    return {
        "latest": {k: (round(v, 4) if isinstance(v, float) and not pd.isna(v) else v)
                   for k, v in latest.items()},
        "signals": signals,
    }
