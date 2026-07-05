#!/usr/bin/env python3
"""股票助手 v2 — 多 Agent 架构"""

import argparse
import asyncio
import time
import pandas as pd
from app.db import (
    get_session, init_db, setup_mysql_user,
    StockBasic, StockDaily, StockFinancialIndicator,
)
from app.data import (
    fetch_daily_kline, fetch_stock_list, fetch_realtime_spot,
    fetch_financial_indicators,
)
from app.analysis import compute_indicators, summarize
from app.agents import run_analysis
from app.favorites import add_favorite, remove_favorite, list_favorites
from sqlalchemy.dialects.mysql import insert as mysql_insert


def cmd_setup():
    """首次运行：建库建表"""
    setup_mysql_user()
    init_db()


def cmd_sync_stocks():
    """同步全 A 股列表到本地库"""
    print("[sync] 拉取全 A 股列表...")
    df = fetch_stock_list()
    with next(get_session()) as s:
        for _, row in df.iterrows():
            s.merge(StockBasic(code=row["code"], name=row["name"]))
        s.commit()
    print(f"[sync] 已同步 {len(df)} 只股票")


def cmd_fetch(symbol: str, days: int = None):
    """拉取单只股票日线并存入 MySQL"""
    print(f"[fetch] 拉取 {symbol} 近 {days or '默认'} 天日线...")
    df = fetch_daily_kline(symbol, days)

    if df.empty:
        print(f"[fetch] {symbol} 没有返回数据")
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
    print(f"[fetch] {symbol} 已存入 {len(df)} 条日线数据")


def cmd_query(symbol: str, days: int = 30):
    """查询本地库中的日线数据"""
    with next(get_session()) as s:
        rows = (
            s.query(StockDaily)
            .filter(StockDaily.code == symbol)
            .order_by(StockDaily.trade_date.desc())
            .limit(days)
            .all()
        )
    if not rows:
        print(f"[query] {symbol} 本地无数据，请先 fetch")
        return

    print(f"\n{symbol} 最近 {len(rows)} 个交易日:\n")
    print(f"{'日期':>12s}  {'开盘':>8s}  {'收盘':>8s}  {'最高':>8s}  {'最低':>8s}  {'涨跌幅':>8s}  {'成交量':>12s}")
    print("-" * 80)
    for r in reversed(rows):
        print(f"{str(r.trade_date):>12s}  {r.open:>8.2f}  {r.close:>8.2f}  "
              f"{r.high:>8.2f}  {r.low:>8.2f}  {r.pct_change or 0:>+7.2f}%  {r.volume or 0:>12,}")


def cmd_spot():
    """查看实时行情快照（前 20 条）"""
    df = fetch_realtime_spot()
    if df.empty:
        print("[spot] 无法获取实时行情，请稍后重试")
        return
    print(df.head(20).to_string())


async def cmd_agent(symbol: str):
    """多 Agent 综合分析（技术面 + 基本面 + 舆情）"""
    print(f"\n{'=' * 60}")
    print(f" A 股多 Agent 综合分析 — {symbol}")
    print(f"{'=' * 60}")
    print("[agent] 调度中：技术分析 / 基本面 / 舆情 三个 Agent 并行执行...\n")

    result = await run_analysis(symbol)

    if result.get("error"):
        print(f"[agent] 错误: {result['error']}")
        return

    # 输出三个 Agent 的独立分析
    sections = [
        ("技术面分析 Agent", "tech_analysis"),
        ("基本面分析 Agent", "fund_analysis"),
        ("舆情分析 Agent", "sentiment_analysis"),
    ]
    for label, key in sections:
        print("=" * 60)
        print(f" {label}")
        print("=" * 60)
        print(result.get(key, "无输出"))
        print()

    # 输出综合研判
    print("=" * 60)
    print(" 综合研判报告")
    print("=" * 60)
    print(result.get("final_report", "无法生成综合报告"))
    print("=" * 60)
    print("⚠️ 以上内容由 AI Agent 生成，仅供参考，不构成投资建议")


def cmd_fav_add(symbol: str):
    """CLI 收藏股票"""
    code = symbol.strip().zfill(6)
    if add_favorite(code):
        print(f"[fav] 已收藏 {code}")
    else:
        print(f"[fav] {code} 收藏失败（不存在或已在收藏夹中）")


def cmd_fav_rm(symbol: str):
    """CLI 取消收藏"""
    code = symbol.strip().zfill(6)
    if remove_favorite(code):
        print(f"[fav] 已取消收藏 {code}")
    else:
        print(f"[fav] {code} 不在收藏夹中")


def cmd_fav_list():
    """CLI 列出收藏"""
    favs = list_favorites()
    if not favs:
        print("[fav] 收藏夹为空")
        return
    print(f"\n收藏夹（共 {len(favs)} 只）:\n")
    for f in favs:
        print(f"  {f['code']} — {f['name']}")


def main():
    parser = argparse.ArgumentParser(description="A 股股票助手 v2")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("setup", help="首次运行：建库建表")
    sub.add_parser("sync-stocks", help="同步全 A 股列表")

    p_fetch = sub.add_parser("fetch", help="拉取股票日线")
    p_fetch.add_argument("symbol", help="股票代码，如 000001")
    p_fetch.add_argument("-d", "--days", type=int, default=None)

    p_query = sub.add_parser("query", help="查询本地日线")
    p_query.add_argument("symbol", help="股票代码")
    p_query.add_argument("-d", "--days", type=int, default=30)

    sub.add_parser("spot", help="查看实时行情快照")

    p_agent = sub.add_parser("agent", help="多 Agent 综合分析（技术面+基本面+舆情）")
    p_agent.add_argument("symbol", help="股票代码，如 000001")

    p_fav_add = sub.add_parser("fav-add", help="收藏股票")
    p_fav_add.add_argument("symbol", help="股票代码，如 000001")

    p_fav_rm = sub.add_parser("fav-rm", help="取消收藏")
    p_fav_rm.add_argument("symbol", help="股票代码，如 000001")

    sub.add_parser("fav-list", help="列出所有收藏")

    args = parser.parse_args()

    if args.cmd == "setup":
        cmd_setup()
    elif args.cmd == "sync-stocks":
        cmd_sync_stocks()
    elif args.cmd == "fetch":
        cmd_fetch(args.symbol, args.days)
    elif args.cmd == "query":
        cmd_query(args.symbol, args.days)
    elif args.cmd == "spot":
        cmd_spot()
    elif args.cmd == "agent":
        asyncio.run(cmd_agent(args.symbol))
    elif args.cmd == "fav-add":
        cmd_fav_add(args.symbol)
    elif args.cmd == "fav-rm":
        cmd_fav_rm(args.symbol)
    elif args.cmd == "fav-list":
        cmd_fav_list()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
