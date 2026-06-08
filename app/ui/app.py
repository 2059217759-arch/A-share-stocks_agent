"""股票助手 Streamlit 前端 — 多 Agent 分析仪表盘"""

import sys
from pathlib import Path

# 确保项目根目录在 sys.path 中，避免从非项目目录启动时报 import 错误
_project_root = Path(__file__).resolve().parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
from datetime import date

from app.db import get_session, StockBasic, StockDaily
from app.data import fetch_daily_kline
from app.analysis import compute_indicators, summarize
from app.agents import run_analysis

st.set_page_config(
    page_title="A 股股票助手",
    page_icon="📈",
    layout="wide",
)


# ═══════════════════════════════════════════════════════════════
#  Helpers
# ═══════════════════════════════════════════════════════════════

@st.cache_data(show_spinner=False, ttl=300)
def _load_stock_list() -> list[dict]:
    """从本地库加载股票列表用于下拉选择。"""
    with next(get_session()) as s:
        rows = s.query(StockBasic.code, StockBasic.name).order_by(StockBasic.code).all()
    return [{"code": r.code, "name": r.name} for r in rows]


def _load_chart_data(code: str):
    """加载日线数据并计算技术指标，用于绘图。数据过期时自动增量拉取。"""
    from sqlalchemy.dialects.mysql import insert as mysql_insert
    from sqlalchemy import func

    with next(get_session()) as s:
        latest_date = s.query(func.max(StockDaily.trade_date)).filter(
            StockDaily.code == code
        ).scalar()

    is_weekday = date.today().weekday() < 5
    needs_fetch = (latest_date is None) or (is_weekday and latest_date < date.today())

    if needs_fetch:
        df = fetch_daily_kline(code, 120)
        if latest_date is None and df.empty:
            return None
        if not df.empty:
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

    with next(get_session()) as s:
        rows = (
            s.query(StockDaily)
            .filter(StockDaily.code == code)
            .order_by(StockDaily.trade_date.asc())
            .all()
        )
    if not rows:
        return None

    df = pd.DataFrame([{
        "trade_date": r.trade_date,
        "open": r.open,
        "high": r.high,
        "low": r.low,
        "close": r.close,
        "amount": r.amount,
    } for r in rows])

    df = compute_indicators(df)
    return df


def _build_candlestick_chart(df: pd.DataFrame, stock_name: str) -> go.Figure:
    """构建 K 线 + 均线 + MACD 双面板图表。"""
    fig = make_subplots(
        rows=2, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.04,
        row_heights=[0.7, 0.3],
        subplot_titles=(f"{stock_name} 日线走势", "MACD"),
    )

    # --- 上窗：K 线 + 均线 ---
    fig.add_trace(
        go.Candlestick(
            x=df["trade_date"],
            open=df["open"], high=df["high"],
            low=df["low"], close=df["close"],
            name="K 线",
            increasing_line_color="#ef5350",
            decreasing_line_color="#26a69a",
        ),
        row=1, col=1,
    )
    for ma, color in [("ma_5", "#FF9800"), ("ma_20", "#2196F3")]:
        if ma in df.columns:
            fig.add_trace(
                go.Scatter(
                    x=df["trade_date"], y=df[ma],
                    mode="lines", name=ma.upper(),
                    line=dict(width=1.2, color=color),
                ),
                row=1, col=1,
            )

    # --- 下窗：MACD ---
    if "macd" in df.columns and "macd_signal" in df.columns:
        fig.add_trace(
            go.Bar(
                x=df["trade_date"], y=df.get("macd_hist", df["macd"] - df["macd_signal"]),
                name="MACD 柱",
                marker=dict(color=[
                    "#ef5350" if v >= 0 else "#26a69a"
                    for v in (df.get("macd_hist", df["macd"] - df["macd_signal"]))
                ]),
            ),
            row=2, col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=df["trade_date"], y=df["macd"],
                mode="lines", name="MACD",
                line=dict(width=1.2, color="#FF9800"),
            ),
            row=2, col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=df["trade_date"], y=df["macd_signal"],
                mode="lines", name="Signal",
                line=dict(width=1.2, color="#2196F3"),
            ),
            row=2, col=1,
        )

    fig.update_layout(
        height=600,
        template="plotly_dark",
        hovermode="x unified",
        showlegend=False,
        margin=dict(l=0, r=0, t=30, b=0),
        xaxis_rangeslider_visible=False,
    )
    fig.update_xaxes(showgrid=True, gridwidth=0.5, gridcolor="#333")
    fig.update_yaxes(showgrid=True, gridwidth=0.5, gridcolor="#333", fixedrange=False)
    return fig


def _render_signal_cards(signals: list[dict]):
    """渲染技术指标信号卡片（3 列）。"""
    cols = st.columns(3)
    icon_map = {"偏多": "🟢", "偏空": "🔴", "超买": "🟠", "超卖": "🔵", "中性": "⚪"}
    for i, sig in enumerate(signals[:3]):
        icon = icon_map.get(sig.get("signal", ""), "")
        with cols[i]:
            st.metric(
                label=f"{sig.get('type', '')} 信号",
                value=f"{icon} {sig.get('signal', '')}",
                delta=sig.get("detail", ""),
            )


# ═══════════════════════════════════════════════════════════════
#  Sidebar
# ═══════════════════════════════════════════════════════════════

st.sidebar.title("A 股股票助手")
st.sidebar.caption("多 Agent 综合分析")

# 加载股票列表
stock_list = _load_stock_list()
if not stock_list:
    st.sidebar.warning("本地暂无股票数据，请先执行 sync-stocks 和 fetch")
    st.stop()

# 构建 代码 - 名称 映射
code_to_name = {s["code"]: s["name"] for s in stock_list}
options = [f"{s['code']} — {s['name']}" for s in stock_list]

selected = st.sidebar.selectbox(
    "选择股票",
    options=options,
    index=None,
    placeholder="输入代码或名称搜索...",
)

# 解析选中的代码
selected_code = selected.split(" — ")[0] if selected else None

st.sidebar.divider()

analyze_btn = st.sidebar.button("开始分析", type="primary", use_container_width=True,
                                disabled=not selected_code)

st.sidebar.divider()
st.sidebar.caption("数据来源: AkShare + 东方财富")
st.sidebar.caption("AI 模型: DeepSeek")


# ═══════════════════════════════════════════════════════════════
#  Main
# ═══════════════════════════════════════════════════════════════

if not selected_code:
    st.title("A 股股票助手")
    st.markdown("""
    ### 使用说明
    1. 在左侧边栏选择一只股票
    2. 点击 **开始分析** 按钮
    3. AI Agent 将并行调度三个分析模块（技术面 / 基本面 / 舆情），生成综合研判报告

    ⚠️ 所有分析结果由 AI 生成，仅供参考，不构成投资建议。
    """)
    st.stop()

if not analyze_btn and "analysis_result" not in st.session_state:
    st.title(f"{selected_code} — {code_to_name.get(selected_code, '')}")
    st.info("点击左侧 **开始分析** 按钮启动多 Agent 分析")
    st.stop()

# 清除旧结果（用户切换股票后重新点击分析）
if analyze_btn:
    st.session_state.pop("analysis_result", None)

# 执行分析
if "analysis_result" not in st.session_state:
    with st.spinner("AI Agent 正在分析中，请稍候...\n\n技术面 / 基本面 / 舆情三个 Agent 并行运行"):
        result = run_analysis(selected_code)
    st.session_state["analysis_result"] = result

result = st.session_state["analysis_result"]

# --- 报错处理 ---
if result.get("error"):
    st.error(f"分析失败: {result['error']}")
    st.stop()


stock_name = result.get("name", code_to_name.get(selected_code, selected_code))

# ═══════════════════════════════════════════════════════════════
#  Header
# ═══════════════════════════════════════════════════════════════

st.title(f"{stock_name}")
st.caption(f"代码: {selected_code}")

# ═══════════════════════════════════════════════════════════════
#  Chart + Signals
# ═══════════════════════════════════════════════════════════════

chart_df = _load_chart_data(selected_code)
if chart_df is not None:
    summary = summarize(chart_df)
    signals = summary.get("signals", [])
    _render_signal_cards(signals)
    st.plotly_chart(_build_candlestick_chart(chart_df, stock_name), use_container_width=True)
else:
    st.warning("暂无日线数据，无法展示行情图表。请先执行 `fetch` 拉取数据。")

# ═══════════════════════════════════════════════════════════════
#  Analysis Tabs
# ═══════════════════════════════════════════════════════════════

tabs = st.tabs(["技术面分析", "基本面分析", "舆情分析", "综合研判"])

sections = [
    ("tech_analysis", "技术面分析 Agent"),
    ("fund_analysis", "基本面分析 Agent"),
    ("sentiment_analysis", "舆情分析 Agent"),
]

for idx, (key, label) in enumerate(sections):
    with tabs[idx]:
        content = result.get(key, "")
        if content:
            st.markdown(content)
        else:
            st.info(f"{label}未返回结果")

with tabs[3]:
    final = result.get("final_report", "")
    if final:
        st.markdown("### 综合研判报告")
        st.markdown(final)
    else:
        st.info("无法生成综合报告")

st.divider()
st.caption("⚠️ 以上内容由 AI Agent 生成，仅供参考，不构成投资建议。股票投资有风险，入市需谨慎。")
