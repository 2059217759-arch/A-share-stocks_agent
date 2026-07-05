"""技术面分析 Skill——确定性流水线，不需要 LLM 参与决策。

流程：
  ① 检查本地数据是否需要更新
  ② 如有必要，拉取远程 K 线并写入 DB
  ③ 从 DB 读取日线 → DataFrame
  ④ 计算 MA / MACD / RSI
  ⑤ 生成技术信号摘要
  ⑥ 返回结构化结果
"""

import json
import time
from datetime import date

import pandas as pd
from sqlalchemy import func
from sqlalchemy.dialects.mysql import insert as mysql_insert

from app.db import get_session, StockDaily
from app.data import fetch_daily_kline
from app.analysis import compute_indicators, summarize


def _to_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


class TechnicalSkill:
    """技术面分析技能。

    封装了从数据拉取到指标计算再到信号生成的完整流水线。
    LLM 不需要参与这些确定性步骤——它只需要读取结果并撰写分析报告。

    Usage:
        skill = TechnicalSkill()
        result = skill.run("000001")           # dict，注入 LLM prompt
        df = skill.get_dataframe("000001")     # DataFrame，用于绘图
    """

    def get_dataframe(self, code: str, days: int = 120) -> "pd.DataFrame | None":
        """获取完整的带技术指标的 DataFrame，用于图表展示。

        Args:
            code: 6 位股票代码
            days: 拉取近 N 个交易日，默认 120

        Returns:
            含 MA/MACD/RSI 列的完整 DataFrame；无数据返回 None
        """
        self._ensure_data_fresh(code, days)
        df = self._load_from_db(code)
        if df.empty:
            return None
        return compute_indicators(df)

    def run(self, code: str, days: int = 60) -> dict:
        """执行技术面分析的完整流水线。

        Args:
            code: 6 位股票代码，如 '000001'
            days: 拉取近 N 个交易日，默认 60

        Returns:
            {
                "latest_close": float,
                "date_range": str,
                "signals": [{"type": "MA", "signal": "偏多", "detail": "..."}, ...],
                "recent_10_days": [{"trade_date": ..., "close": ..., ...}, ...],
            }
        """
        self._ensure_data_fresh(code, days)
        df = self._load_from_db(code)
        if df.empty:
            return {"error": f"{code} 无本地日线数据"}

        df = compute_indicators(df)
        result = summarize(df)

        recent = df.tail(10)[
            ["trade_date", "close", "ma_5", "ma_20", "macd", "macd_signal", "rsi",
             "bb_upper", "bb_middle", "bb_lower", "kdj_k", "kdj_d", "kdj_j"]
        ].to_dict("records")
        for r in recent:
            for k in r:
                if isinstance(r[k], float) and pd.isna(r[k]):
                    r[k] = None
                elif isinstance(r[k], float):
                    r[k] = round(r[k], 4)

        return {
            "latest_close": float(df["close"].iloc[-1]),
            "date_range": f"{df['trade_date'].iloc[0]} ~ {df['trade_date'].iloc[-1]}",
            "signals": result["signals"],
            "recent_10_days": recent,
        }

    # ── private helpers ──────────────────────────────────────────

    def _ensure_data_fresh(self, code: str, days: int) -> None:
        """检查本地数据是否为最新；如果不是则拉取并写入 DB。"""
        with next(get_session()) as s:
            latest_date = s.query(func.max(StockDaily.trade_date)).filter(
                StockDaily.code == code
            ).scalar()

        is_weekday = date.today().weekday() < 5
        needs_fetch = (latest_date is None) or (is_weekday and latest_date < date.today())

        if not needs_fetch:
            return

        df = fetch_daily_kline(code, days * 2)
        if df.empty:
            return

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

    def _load_from_db(self, code: str) -> pd.DataFrame:
        """从本地 DB 读取日线数据并转为 DataFrame。"""
        with next(get_session()) as s:
            rows = (
                s.query(StockDaily)
                .filter(StockDaily.code == code)
                .order_by(StockDaily.trade_date.asc())
                .all()
            )

        if not rows:
            return pd.DataFrame()

        return pd.DataFrame([
            {
                "trade_date": str(r.trade_date),
                "open": r.open,
                "high": r.high,
                "low": r.low,
                "close": r.close,
                "amount": r.amount,
            }
            for r in rows
        ])
