"""基本面分析 Skill——确定性流水线，不需要 LLM 参与决策。

流程：
  ① 检查本地财务数据条数
  ② 如不足，拉取远程财务指标并写入 DB
  ③ 从 DB 读取最近 6 期 → 格式化
  ④ 返回结构化结果
"""

import json
import time

import pandas as pd
from sqlalchemy.dialects.mysql import insert as mysql_insert

from app.db import get_session, StockFinancialIndicator
from app.data import fetch_financial_indicators


def _to_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


class FundamentalSkill:
    """基本面分析技能。

    封装了从数据拉取到格式化输出的完整流水线。
    LLM 只需读取结果并撰写分析报告。

    Usage:
        skill = FundamentalSkill()
        result = skill.run("000001")
        # result 是 dict，可直接注入 LLM prompt
    """

    def run(self, code: str) -> dict:
        """执行基本面分析的完整流水线。

        Args:
            code: 6 位股票代码，如 '000001'

        Returns:
            {
                "periods_total": int,
                "latest_periods": [
                    {"report_date": ..., "eps": ..., "roe": ..., ...},
                    ...
                ],
            }
        """
        self._ensure_data_fresh(code)
        return self._load_and_format(code)

    # ── private helpers ──────────────────────────────────────────

    def _ensure_data_fresh(self, code: str) -> None:
        """如果本地财务数据不足 4 期，则从远程拉取。"""
        with next(get_session()) as s:
            count = s.query(StockFinancialIndicator).filter(
                StockFinancialIndicator.code == code
            ).count()

        if count >= 4:
            return

        df = fetch_financial_indicators(code)
        if df.empty:
            return

        now_ts = int(time.time())
        with next(get_session()) as s:
            for _, row in df.iterrows():
                d = row.to_dict()
                for k, v in d.items():
                    if isinstance(v, float) and pd.isna(v):
                        d[k] = None
                d["fetch_time"] = now_ts
                stmt = (
                    mysql_insert(StockFinancialIndicator)
                    .values(**d)
                    .on_duplicate_key_update(
                        report_type=d.get("report_type"),
                        eps=d.get("eps"),
                        bps=d.get("bps"),
                        roe=d.get("roe"),
                        gross_margin=d.get("gross_margin"),
                        net_margin=d.get("net_margin"),
                        revenue=d.get("revenue"),
                        revenue_yoy=d.get("revenue_yoy"),
                        net_profit=d.get("net_profit"),
                        net_profit_yoy=d.get("net_profit_yoy"),
                        debt_ratio=d.get("debt_ratio"),
                        fetch_time=now_ts,
                    )
                )
                s.execute(stmt)
            s.commit()

    def _load_and_format(self, code: str) -> dict:
        """从 DB 读取最近 6 期财务数据并格式化。"""
        with next(get_session()) as s:
            rows = (
                s.query(StockFinancialIndicator)
                .filter(StockFinancialIndicator.code == code)
                .order_by(StockFinancialIndicator.report_date.asc())
                .all()
            )

        if not rows:
            return {"error": f"{code} 无财务数据"}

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

        return {
            "periods_total": len(rows),
            "latest_periods": indicators,
        }
