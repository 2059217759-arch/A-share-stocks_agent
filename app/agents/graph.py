"""LangGraph 多 Agent 股票分析图"""

import asyncio
import json
import time
import logging
from typing import Annotated, TypedDict

from openai import (
    RateLimitError,
    APITimeoutError,
    APIConnectionError,
    InternalServerError,
)
from langgraph.graph import StateGraph, END
from langgraph.types import Send
from langchain_core.utils.function_calling import convert_to_openai_function

from app.llm._client import build_client, llm_model
from app.mcp import get_sentiment_browser_tools, cleanup_mcp
from app.skills import TechnicalSkill, FundamentalSkill
from .tools import (
    get_stock_info,
    get_stock_news,
    get_stock_hot_rank,
    get_stock_comment,
)
from .prompts import TECH_PROMPT, FUND_PROMPT, SENT_PROMPT, SYNTH_PROMPT

logger = logging.getLogger(__name__)

# LLM 可重试异常类型
_RETRYABLE = (RateLimitError, APITimeoutError, APIConnectionError, InternalServerError)


# ═══════════════════════════════════════════════════════════════
#  State
# ═══════════════════════════════════════════════════════════════

class AgentState(TypedDict):
    code: str
    name: str
    tech_analysis: Annotated[str, lambda x, y: y or x]
    fund_analysis: Annotated[str, lambda x, y: y or x]
    sentiment_analysis: Annotated[str, lambda x, y: y or x]
    final_report: str
    error: str


# ═══════════════════════════════════════════════════════════════
#  Tool sets
# ═══════════════════════════════════════════════════════════════

# 只有舆情 Agent 需要 ReAct 工具——它需要根据用户意图决策调用哪些能力
SENT_TOOLS = [get_stock_news, get_stock_hot_rank, get_stock_comment, get_stock_info]


# ═══════════════════════════════════════════════════════════════
#  LLM 调用辅助（含指数退避重试）
# ═══════════════════════════════════════════════════════════════

_MAX_RETRIES = 3
_RETRY_BASE_DELAY = 1.0  # 秒


def _retry_create(client, model, messages, max_tokens, temperature=0.3):
    """同步 LLM 调用，带指数退避重试（3 次）。"""
    last_exc = None
    for attempt in range(_MAX_RETRIES):
        try:
            return client.chat.completions.create(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )
        except _RETRYABLE as e:
            last_exc = e
            delay = _RETRY_BASE_DELAY * (2 ** attempt)
            logger.warning(
                "LLM 调用失败 (attempt %d/%d)，%s 后重试: %s",
                attempt + 1, _MAX_RETRIES, f"{delay:.1f}s", e,
            )
            if attempt < _MAX_RETRIES - 1:
                time.sleep(delay)
    raise last_exc  # type: ignore[misc]


async def _retry_create_async(client, model, messages, max_tokens, temperature=0.3,
                               tools=None):
    """异步 LLM 调用，带指数退避重试（3 次）。"""
    last_exc = None
    kwargs = {"temperature": temperature, "max_tokens": max_tokens}
    if tools:
        kwargs["tools"] = tools

    for attempt in range(_MAX_RETRIES):
        try:
            return await asyncio.to_thread(
                client.chat.completions.create,
                model=model,
                messages=messages,
                **kwargs,
            )
        except _RETRYABLE as e:
            last_exc = e
            delay = _RETRY_BASE_DELAY * (2 ** attempt)
            logger.warning(
                "LLM 异步调用失败 (attempt %d/%d)，%s 后重试: %s",
                attempt + 1, _MAX_RETRIES, f"{delay:.1f}s", e,
            )
            if attempt < _MAX_RETRIES - 1:
                await asyncio.sleep(delay)
    raise last_exc  # type: ignore[misc]


# ═══════════════════════════════════════════════════════════════
#  Single-turn LLM call (for tech / fund —— 确定性流程)
# ═══════════════════════════════════════════════════════════════

def _llm_chat(system_prompt: str, user_message: str, max_tokens: int = 800) -> str:
    """单轮 LLM 调用——不涉及 tool calling，纯文本分析。"""
    client = build_client()
    model = llm_model()
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]

    try:
        resp = _retry_create(client, model, messages, max_tokens)
    except Exception as e:
        return f"LLM 调用失败（已重试 {_MAX_RETRIES} 次）: {e}"

    return resp.choices[0].message.content or ""


# ═══════════════════════════════════════════════════════════════
#  ReAct loop (only for sentiment —— 需要 LLM 决策)
# ═══════════════════════════════════════════════════════════════

_FORCE_CONCLUDE_PROMPT = (
    "\n\n⚠️ 你已经调用了足够多的工具，现在必须立即基于已获取的数据输出最终分析报告。"
    "不要再调用任何工具，直接输出完整的分析结论。"
)


async def _run_agent_async(system_prompt: str, tools: list, user_message: str,
                           max_iter: int = 5) -> str:
    """ReAct 循环（异步版）：供舆情/market/sector agent 使用，支持 MCP 异步工具。

    内置防循环机制：
    - 倒数第 2 轮注入强制收束提示，要求 LLM 输出结论
    - 最后一轮去掉 tools，强制 LLM 生成纯文本回答
    - 到达 max_iter 时做最后一次无工具尝试，而非直接返回超时
    """
    client = build_client()
    model = llm_model()

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_message},
    ]
    tool_map = {t.name: t for t in tools}
    tool_schemas = [
        {"type": "function", "function": convert_to_openai_function(t)}
        for t in tools
    ]

    logger.info(
        "[ReAct] 开始 ReAct 循环，共 %d 个工具可用: %s，最大 %d 轮",
        len(tools), [t.name for t in tools], max_iter,
    )

    for i in range(max_iter):
        # ── 强制收束：倒数第 2 轮注入终止提示 ──
        if i == max_iter - 2:
            logger.info("[ReAct] 第 %d 轮注入强制收束提示", i + 1)
            messages.append({
                "role": "user",
                "content": _FORCE_CONCLUDE_PROMPT,
            })

        # ── 最后一轮：去掉 tools，强制纯文本输出 ──
        current_tools = None if i == max_iter - 1 else tool_schemas
        if current_tools is None:
            logger.info("[ReAct] 最后一轮去掉 tools，强制 LLM 输出文本结论")

        logger.debug("[ReAct] 第 %d/%d 轮 LLM 推理...", i + 1, max_iter)
        t_start = time.time()
        try:
            resp = await _retry_create_async(
                client, model, messages, max_tokens=800, tools=current_tools,
            )
        except Exception as e:
            logger.error("[ReAct] LLM 调用最终失败: %s", e)
            return f"LLM 调用失败（已重试 {_MAX_RETRIES} 次）: {e}"

        msg = resp.choices[0].message
        elapsed = time.time() - t_start

        if msg.tool_calls:
            logger.info(
                "[ReAct] 第 %d 轮 LLM 决定调用 %d 个工具 (%.1fs): %s",
                i + 1, len(msg.tool_calls), elapsed,
                [tc.function.name for tc in msg.tool_calls],
            )
            messages.append(msg)

            for tc in msg.tool_calls:
                fn_name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    args = {}
                    logger.warning("[ReAct] 工具 %s 参数解析失败，使用空参数", fn_name)

                logger.debug("[ReAct] 调用工具 %s，参数: %s", fn_name, args)
                t_tool = time.time()
                if fn_name in tool_map:
                    try:
                        result = await tool_map[fn_name].ainvoke(args)
                        tool_elapsed = time.time() - t_tool
                        # 截断过长结果用于日志
                        result_preview = str(result)[:200]
                        logger.info(
                            "[ReAct] 工具 %s 执行成功 (%.1fs)，结果预览: %s",
                            fn_name, tool_elapsed, result_preview,
                        )
                    except Exception as e:
                        tool_elapsed = time.time() - t_tool
                        logger.error(
                            "[ReAct] 工具 %s 执行失败 (%.1fs): %s",
                            fn_name, tool_elapsed, e,
                        )
                        result = json.dumps({"error": str(e)}, ensure_ascii=False)
                else:
                    logger.warning("[ReAct] 未知工具: %s", fn_name)
                    result = json.dumps({"error": f"未知工具: {fn_name}"}, ensure_ascii=False)

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })
        else:
            logger.info(
                "[ReAct] 第 %d 轮 LLM 生成最终回答 (%.1fs)，停止循环",
                i + 1, elapsed,
            )
            return msg.content or ""

    # ── 兜底：到达 max_iter 后做最后一次无工具调用 ──
    logger.warning("[ReAct] 达到最大推理轮次 %d，尝试最后一次无工具收束", max_iter)
    try:
        resp = await _retry_create_async(
            client, model, messages, max_tokens=800, tools=None,
        )
        content = resp.choices[0].message.content
        if content:
            return content
    except Exception as e:
        logger.error("[ReAct] 兜底收束也失败: %s", e)

    return "分析超时（达到最大推理轮次，且无法生成有效结论）"


# ═══════════════════════════════════════════════════════════════
#  Agent nodes
# ═══════════════════════════════════════════════════════════════

def tech_agent_node(state: AgentState) -> dict:
    """技术分析 Agent —— Skill 执行确定性流水线 + LLM 撰写分析报告。"""
    skill = TechnicalSkill()
    data = skill.run(state["code"])

    if "error" in data:
        return {"tech_analysis": f"技术分析数据获取失败：{data['error']}"}

    msg = (
        f"请对股票 {state['name']}（代码 {state['code']}）进行技术面分析。\n\n"
        f"=== 技术指标数据 ===\n"
        f"{json.dumps(data, ensure_ascii=False, indent=2)}\n\n"
        f"请分析趋势、均线、MACD、RSI，最后给出综合判断。"
    )
    result = _llm_chat(TECH_PROMPT, msg)
    return {"tech_analysis": result}


def fund_agent_node(state: AgentState) -> dict:
    """基本面分析 Agent —— Skill 执行确定性流水线 + LLM 撰写分析报告。"""
    skill = FundamentalSkill()
    data = skill.run(state["code"])

    if "error" in data:
        return {"fund_analysis": f"基本面数据获取失败：{data['error']}"}

    msg = (
        f"请对股票 {state['name']}（代码 {state['code']}）进行基本面分析。\n\n"
        f"=== 财务指标数据 ===\n"
        f"{json.dumps(data, ensure_ascii=False, indent=2)}\n\n"
        f"注意结合行业特性判断指标水平，"
        f"从盈利能力、成长性、财务健康度三个角度分析，最后给出综合评级。"
    )
    result = _llm_chat(FUND_PROMPT, msg)
    return {"fund_analysis": result}


async def sentiment_agent_node(state: AgentState) -> dict:
    """舆情分析 Agent（异步，支持 Browser MCP + akshare 混合工具）。

    舆情分析需要 LLM 决策（用 browser 还是 API？访问哪个网站？点哪个链接？），
    因此保留 ReAct 循环。
    """
    try:
        mcp_tools = await get_sentiment_browser_tools()
    except Exception as e:
        mcp_tools = []
        logger.error(
            "[sentiment] MCP 工具加载时发生未预期异常（降级为纯 API 模式）: %s", e,
            exc_info=True,
        )

    sent_tools = SENT_TOOLS + mcp_tools
    has_browser = len(mcp_tools) > 0

    if has_browser:
        logger.info(
            "[sentiment] Browser 工具可用（%d 个），使用 MCP + API 混合模式分析 %s",
            len(mcp_tools), state["code"],
        )
    else:
        logger.warning(
            "[sentiment] Browser 工具不可用，降级为纯 API 模式分析 %s。"
            " 请检查: 1) npx 是否安装 2) 网络是否可达 3) 查看上方 [MCP] 日志了解详情",
            state["code"],
        )

    if has_browser:
        msg = (
            f"请对股票 {state['name']}（代码 {state['code']}）进行舆情分析。\n"
            f"你可以使用以下工具：\n"
            f"1. Browser 工具（browser_navigate / browser_snapshot 等）—— 直接从财经网站抓取最新新闻全文\n"
            f"2. get_stock_news —— 通过 API 获取近期新闻\n"
            f"3. get_stock_hot_rank —— 获取人气排名\n"
            f"4. get_stock_comment —— 获取千股千评得分\n"
            f"优先使用 browser_navigate 访问东方财富等财经网站获取更全面的新闻，"
            f"API 工具作为补充。请仔细阅读新闻正文，判断情绪偏向，"
            f"最后给出整体情绪判断（偏乐观/中性/偏悲观）并举关键新闻佐证。"
        )
    else:
        msg = (
            f"请对股票 {state['name']}（代码 {state['code']}）进行舆情分析。\n"
            f"需要调用以下工具获取数据：\n"
            f"1. get_stock_news —— 获取近期新闻全文\n"
            f"2. get_stock_hot_rank —— 获取人气排名\n"
            f"3. get_stock_comment —— 获取千股千评得分\n"
            f"请仔细阅读新闻正文内容，判断每篇的情绪偏向，"
            f"最后给出整体情绪判断（偏乐观/中性/偏悲观）并举关键新闻佐证。"
        )

    result = await _run_agent_async(SENT_PROMPT, sent_tools, msg)
    return {"sentiment_analysis": result}


# ═══════════════════════════════════════════════════════════════
#  Orchestrator + Synthesizer
# ═══════════════════════════════════════════════════════════════

def _fan_out(state: AgentState) -> list[Send]:
    """路由函数：并行派发三个 specialist agent。"""
    return [
        Send("tech_agent", state),
        Send("fund_agent", state),
        Send("sentiment_agent", state),
    ]


def _entry_pass(state: AgentState) -> dict:
    """入口节点：仅透传 state，不做任何操作。"""
    return {}


def synthesizer(state: AgentState) -> dict:
    """综合研判节点：汇总三个 agent 输出，生成最终报告。"""
    client = build_client()
    model = llm_model()

    tech = state.get("tech_analysis", "无技术分析结果")
    fund = state.get("fund_analysis", "无基本面分析结果")
    sent = state.get("sentiment_analysis", "无舆情分析结果")

    user_msg = (
        f"股票: {state['name']} ({state['code']})\n\n"
        f"=== 技术面分析 ===\n{tech}\n\n"
        f"=== 基本面分析 ===\n{fund}\n\n"
        f"=== 舆情分析 ===\n{sent}\n\n"
        f"请综合以上三份报告，输出综合研判。"
    )

    try:
        resp = _retry_create(
            client, model,
            messages=[
                {"role": "system", "content": SYNTH_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            max_tokens=1000,
        )
        return {"final_report": resp.choices[0].message.content}
    except Exception as e:
        return {"final_report": f"综合研判生成失败（已重试 {_MAX_RETRIES} 次）: {e}"}


# ═══════════════════════════════════════════════════════════════
#  Build graph
# ═══════════════════════════════════════════════════════════════

def build_graph():
    """构建并编译 LangGraph 分析图。"""
    builder = StateGraph(AgentState)

    builder.add_node("entry", _entry_pass)
    builder.add_node("tech_agent", tech_agent_node)
    builder.add_node("fund_agent", fund_agent_node)
    builder.add_node("sentiment_agent", sentiment_agent_node)
    builder.add_node("synthesizer", synthesizer)

    builder.set_entry_point("entry")

    # entry -> fan_out -> 并行 [tech_agent, fund_agent, sentiment_agent]
    builder.add_conditional_edges("entry", _fan_out)

    # 三个 agent 汇聚到 synthesizer
    builder.add_edge("tech_agent", "synthesizer")
    builder.add_edge("fund_agent", "synthesizer")
    builder.add_edge("sentiment_agent", "synthesizer")

    builder.add_edge("synthesizer", END)

    return builder.compile()


# 模块级单例
_graph = None


def _get_graph():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


async def run_analysis(code: str) -> dict:
    """对外入口：传入股票代码，返回完整的分析结果。

    Returns:
        {
            "code": str,
            "name": str,
            "tech_analysis": str,
            "fund_analysis": str,
            "sentiment_analysis": str,
            "final_report": str,
        }
    """
    info_result = get_stock_info.invoke({"code": code})
    try:
        info = json.loads(info_result)
    except json.JSONDecodeError:
        info = {}
    name = info.get("name", code) if isinstance(info, dict) else code
    industry = info.get("industry", "") if isinstance(info, dict) else ""

    initial_state: AgentState = {
        "code": code,
        "name": name,
        "tech_analysis": "",
        "fund_analysis": "",
        "sentiment_analysis": "",
        "final_report": "",
        "error": "",
    }

    graph = _get_graph()
    try:
        result = await graph.ainvoke(initial_state)
    finally:
        await cleanup_mcp()
    return dict(result)
