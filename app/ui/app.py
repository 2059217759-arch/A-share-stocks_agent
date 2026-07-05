"""股票助手 Streamlit 前端 — 对话式多 Agent 分析"""

import asyncio
import sys
from pathlib import Path

# 确保项目根目录在 sys.path 中
_project_root = Path(__file__).resolve().parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

import streamlit as st
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd

from app.db import get_session, StockBasic, init_db
from app.analysis import summarize
from app.agents import run_chat_query
from app.skills import TechnicalSkill

st.set_page_config(
    page_title="A 股股票助手",
    page_icon="📈",
    layout="wide",
)

init_db()

# ═══════════════════════════════════════════════════════════════
#  Session state
# ═══════════════════════════════════════════════════════════════

if "chat_history" not in st.session_state:
    st.session_state["chat_history"] = []


# ═══════════════════════════════════════════════════════════════
#  Helpers — 图表
# ═══════════════════════════════════════════════════════════════

def _load_chart_data(code: str):
    """加载日线数据并计算技术指标。"""
    return TechnicalSkill().get_dataframe(code)


def _build_candlestick_chart(df: pd.DataFrame, stock_name: str) -> go.Figure:
    """构建 K 线 + 均线 + 布林带 + MACD + KDJ 三面板图表。"""
    fig = make_subplots(
        rows=3, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.5, 0.25, 0.25],
        subplot_titles=(f"{stock_name} 日线走势", "MACD", "KDJ"),
    )

    # 上窗：K 线 + 均线 + 布林带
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

    for bb_col, color in [("bb_upper", "#9C27B0"), ("bb_middle", "#9C27B0"), ("bb_lower", "#9C27B0")]:
        if bb_col in df.columns:
            dash_style = "dot" if bb_col == "bb_middle" else "dash"
            fig.add_trace(
                go.Scatter(
                    x=df["trade_date"], y=df[bb_col],
                    mode="lines", name=bb_col.replace("bb_", "BB ").upper(),
                    line=dict(width=1, color=color, dash=dash_style),
                    opacity=0.6,
                ),
                row=1, col=1,
            )

    # 中窗：MACD
    if "macd" in df.columns and "macd_signal" in df.columns:
        macd_hist = df.get("macd_hist", df["macd"] - df["macd_signal"])
        fig.add_trace(
            go.Bar(
                x=df["trade_date"], y=macd_hist,
                name="MACD 柱",
                marker=dict(color=[
                    "#ef5350" if v >= 0 else "#26a69a" for v in macd_hist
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

    # 下窗：KDJ
    for kdj_col, color, width in [("kdj_k", "#FF9800", 1.5), ("kdj_d", "#2196F3", 1.5), ("kdj_j", "#9C27B0", 1)]:
        if kdj_col in df.columns:
            fig.add_trace(
                go.Scatter(
                    x=df["trade_date"], y=df[kdj_col],
                    mode="lines", name=kdj_col.upper(),
                    line=dict(width=width, color=color),
                ),
                row=3, col=1,
            )

    for level, color in [(80, "#ef5350"), (20, "#26a69a")]:
        fig.add_hline(
            y=level, line_dash="dot", line_color=color,
            opacity=0.4, row=3, col=1,
        )

    fig.update_layout(
        height=800,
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
    """渲染技术指标信号卡片（5 列）。"""
    cols = st.columns(5)
    icon_map = {"偏多": "🟢", "偏空": "🔴", "超买": "🟠", "超卖": "🔵", "中性": "⚪"}
    for i, sig in enumerate(signals[:5]):
        icon = icon_map.get(sig.get("signal", ""), "")
        with cols[i]:
            st.metric(
                label=f"{sig.get('type', '')} 信号",
                value=f"{icon} {sig.get('signal', '')}",
                delta=sig.get("detail", ""),
            )


# ═══════════════════════════════════════════════════════════════
#  Helpers — 聊天渲染
# ═══════════════════════════════════════════════════════════════

def _process_and_render(query: str):
    """执行 chat query 并把结果渲染到当前 chat_message 中。"""
    with st.spinner("🤔 AI 正在分析您的问题..."):
        result = asyncio.run(run_chat_query(query))
    _render_result(result)
    return result


def _render_result(result: dict):
    """根据意图类型渲染分析结果。"""
    if result.get("error"):
        st.error(f"❌ {result['error']}")
        return

    intent = result.get("intent", "")
    plan = result.get("plan", {})

    # Planner 解读（折叠，方便调试）
    intent_labels = {
        "stock_analysis": "📊 个股分析",
        "market_overview": "📈 大盘分析",
        "sector_analysis": "🏭 板块分析",
        "quick_fact": "💡 快速查询",
    }
    with st.expander(f"🔍 意图识别：{intent_labels.get(intent, intent)}", expanded=False):
        st.json(plan)

    # ── 个股分析：完整图表 + tabs ──
    stock_analyses = result.get("stock_analyses", [])
    if stock_analyses:
        for sa in stock_analyses:
            if sa.get("error") and not sa.get("tech_analysis"):
                st.error(f"❌ {sa.get('name', sa.get('code', ''))} 分析失败: {sa['error']}")
                continue

            code = sa.get("code", "")
            name = sa.get("name", "")
            st.markdown(f"### 📊 {name}（{code}）")

            # K 线图 + 信号卡片
            if code:
                chart_df = _load_chart_data(code)
                if chart_df is not None:
                    summary = summarize(chart_df)
                    signals = summary.get("signals", [])
                    _render_signal_cards(signals)
                    st.plotly_chart(_build_candlestick_chart(chart_df, name), use_container_width=True)
                else:
                    st.warning("暂无日线数据，无法展示行情图表。请先执行 `fetch` 拉取数据。")

            # 分析 tabs
            tabs = st.tabs(["技术面分析", "基本面分析", "舆情分析", "综合研判"])
            sections = [
                ("tech_analysis", "技术面分析"),
                ("fund_analysis", "基本面分析"),
                ("sentiment_analysis", "舆情分析"),
            ]
            for idx, (key, label) in enumerate(sections):
                with tabs[idx]:
                    content = sa.get(key, "")
                    if content:
                        st.markdown(content)
                    else:
                        st.info(f"{label}未返回结果")
            with tabs[3]:
                final = sa.get("final_report", "")
                if final:
                    st.markdown("### 综合研判报告")
                    st.markdown(final)
                else:
                    st.info("无法生成综合报告")

    # ── 大盘分析：文本 ──
    if result.get("market_overview"):
        st.markdown("### 📈 大盘分析")
        st.markdown(result["market_overview"])

    # ── 板块分析：文本 ──
    if result.get("sector_analysis"):
        st.markdown("### 🏭 板块分析")
        st.markdown(result["sector_analysis"])

    # ── 快速查询：文本 ──
    if result.get("quick_fact"):
        st.markdown("### 💡 查询结果")
        st.markdown(result["quick_fact"])

    st.caption("⚠️ 以上内容由 AI Agent 生成，仅供参考，不构成投资建议。")


# ═══════════════════════════════════════════════════════════════
#  Sidebar
# ═══════════════════════════════════════════════════════════════

st.sidebar.title("📈 A 股股票助手")
st.sidebar.caption("💬 对话式多 Agent 分析")

st.sidebar.divider()
st.sidebar.subheader("快捷入口")

# 快捷按钮 → 通过 pending_query 触发
if st.sidebar.button("📈 今日大盘", use_container_width=True):
    st.session_state["pending_query"] = "今天大盘走势怎么样"
    st.rerun()
if st.sidebar.button("🔥 热门板块", use_container_width=True):
    st.session_state["pending_query"] = "今天有哪些热门板块在涨"
    st.rerun()

st.sidebar.divider()

if st.sidebar.button("🗑️ 清空对话", use_container_width=True):
    st.session_state["chat_history"] = []
    st.rerun()

st.sidebar.divider()
st.sidebar.caption("数据来源: AkShare + 东方财富")
st.sidebar.caption("AI 模型: DeepSeek")


# ═══════════════════════════════════════════════════════════════
#  Main — 对话界面
# ═══════════════════════════════════════════════════════════════

st.title("💬 A 股股票助手")
st.caption("输入股票名称、代码或任何投资问题，AI 自动识别意图并调度分析 Agent")

# 渲染聊天历史
for msg in st.session_state["chat_history"]:
    if msg["role"] == "user":
        st.chat_message("user").write(msg["content"])
    else:
        with st.chat_message("assistant"):
            _render_result(msg["result"])

# 处理快捷入口触发的查询
if st.session_state.get("pending_query"):
    query = st.session_state["pending_query"]
    st.session_state["pending_query"] = None

    st.chat_message("user").write(query)
    st.session_state["chat_history"].append({"role": "user", "content": query})

    with st.chat_message("assistant"):
        result = _process_and_render(query)
    st.session_state["chat_history"].append({"role": "assistant", "content": "", "result": result})

# 正常聊天输入
query = st.chat_input("例如：今天茅台怎么样？大盘走势如何？新能源板块表现？")
if query:
    st.chat_message("user").write(query)
    st.session_state["chat_history"].append({"role": "user", "content": query})

    with st.chat_message("assistant"):
        result = _process_and_render(query)
    st.session_state["chat_history"].append({"role": "assistant", "content": "", "result": result})
