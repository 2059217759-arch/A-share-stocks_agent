"""技术指标计算——MA / MACD / RSI / BB / KDJ"""

import pandas as pd
import numpy as np
from app.config import get_config


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """在日线数据上追加 MA、MACD、RSI、BB、KDJ 列。

    df 需包含列: close, high, low
    返回带以下新列的 DataFrame:
        ma_5, ma_10, ma_20, ma_60
        macd, macd_signal, macd_hist
        rsi
        bb_upper, bb_middle, bb_lower
        kdj_k, kdj_d, kdj_j
    """
    cfg = get_config()["analysis"]
    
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

    # --- 布林带 (Bollinger Bands) ---
    bb_mid = close.rolling(window=cfg["bb_period"]).mean()
    bb_std = close.rolling(window=cfg["bb_period"]).std()
    df["bb_middle"] = bb_mid
    df["bb_upper"] = bb_mid + cfg["bb_std"] * bb_std
    df["bb_lower"] = bb_mid - cfg["bb_std"] * bb_std

    # --- KDJ ---
    n, k_period, d_period = cfg["kdj_n"], cfg["kdj_k"], cfg["kdj_d"]
    high_n = df["high"].rolling(window=n).max()
    low_n = df["low"].rolling(window=n).min()
    rsv = ((close - low_n) / (high_n - low_n).replace(0, np.nan)) * 100
    rsv = rsv.fillna(50)  # 初始值取 50（中性）
    # 逐日递推 K/D 值
    k_vals = []
    d_vals = []
    prev_k, prev_d = 50.0, 50.0
    for r in rsv:
        cur_k = prev_k * (k_period - 1) / k_period + r / k_period if not pd.isna(r) else prev_k
        cur_d = prev_d * (d_period - 1) / d_period + cur_k / d_period
        k_vals.append(cur_k)
        d_vals.append(cur_d)
        prev_k, prev_d = cur_k, cur_d
    df["kdj_k"] = k_vals
    df["kdj_d"] = d_vals
    df["kdj_j"] = [3 * k - 2 * d for k, d in zip(k_vals, d_vals)]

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

    # 布林带
    close_val = latest.get("close")
    bb_upper = latest.get("bb_upper")
    bb_lower = latest.get("bb_lower")
    if (not pd.isna(close_val) and not pd.isna(bb_upper) and not pd.isna(bb_lower)):
        if close_val > bb_upper:
            signals.append({"type": "BB", "signal": "偏多", "detail": f"收盘价 {close_val:.2f} 突破布林上轨，强势"})
        elif close_val < bb_lower:
            signals.append({"type": "BB", "signal": "偏空", "detail": f"收盘价 {close_val:.2f} 跌破布林下轨，弱势"})
        else:
            signals.append({"type": "BB", "signal": "中性", "detail": "价格在布林带内运行"})

    # KDJ
    k = latest.get("kdj_k")
    d = latest.get("kdj_d")
    if not pd.isna(k) and not pd.isna(d):
        prev = df.iloc[-2] if len(df) >= 2 else None
        prev_k = prev.get("kdj_k") if prev is not None else None
        prev_d = prev.get("kdj_d") if prev is not None else None
        if k > 80:
            signals.append({"type": "KDJ", "signal": "超买", "detail": f"K={k:.1f}，处于超买区域"})
        elif k < 20:
            signals.append({"type": "KDJ", "signal": "超卖", "detail": f"K={k:.1f}，处于超卖区域"})
        elif (not pd.isna(prev_k) and not pd.isna(prev_d)
              and prev_k <= prev_d and k > d and k < 40):
            signals.append({"type": "KDJ", "signal": "偏多", "detail": f"K 上穿 D 金叉 (K={k:.1f})，短期看多"})
        elif (not pd.isna(prev_k) and not pd.isna(prev_d)
              and prev_k >= prev_d and k < d and k > 60):
            signals.append({"type": "KDJ", "signal": "偏空", "detail": f"K 下穿 D 死叉 (K={k:.1f})，短期看空"})
        else:
            signals.append({"type": "KDJ", "signal": "中性", "detail": f"K={k:.1f} D={d:.1f}，中性区域"})

    return {
        "latest": {k: (round(v, 4) if isinstance(v, float) and not pd.isna(v) else v)
                   for k, v in latest.items()},
        "signals": signals,
    }
