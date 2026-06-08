"""LangGraph 多 Agent 股票分析图"""

import json
from typing import Annotated, TypedDict

from langgraph.graph import StateGraph, END
from langgraph.types import Send
from langchain_core.utils.function_calling import convert_to_openai_function

from app.llm._client import build_client, llm_model
from .tools import (
    get_stock_info,
    get_stock_daily_data,
    get_financial_data,
    get_stock_news,
    get_stock_hot_rank,
    get_stock_comment,
)
from .prompts import TECH_PROMPT, FUND_PROMPT, SENT_PROMPT, SYNTH_PROMPT


# ═══════════════════════════════════════════════════════════════
#  State
# ═══════════════════════════════════════════════════════════════
# AgentState 定义了整个分析流程中需要传递和更新的状态字段。这是个全局模板
# 节点不能直接修改原来的 State，而是返回一个字典，告诉框架：“请把这几个字段更新为新值”。
# 当节点并行更新时，lambda x, y: y or x 告诉 LangGraph：“如果新传来的值 y 有内容，就用新的；否则保留旧的 x
class AgentState(TypedDict):
    code: str
    name: str
    tech_analysis: Annotated[str, lambda x, y: y or x]
    fund_analysis: Annotated[str, lambda x, y: y or x]
    sentiment_analysis: Annotated[str, lambda x, y: y or x]
    final_report: str
    error: str


# ═══════════════════════════════════════════════════════════════
#  Tool sets for each agent
# ═══════════════════════════════════════════════════════════════

TECH_TOOLS = [get_stock_daily_data, get_stock_info]
FUND_TOOLS = [get_financial_data, get_stock_info]
SENT_TOOLS = [get_stock_news, get_stock_hot_rank, get_stock_comment, get_stock_info]


# ═══════════════════════════════════════════════════════════════
#  ReAct loop (shared by all specialist agents)
# ═══════════════════════════════════════════════════════════════

def _run_agent(system_prompt: str, tools: list, user_message: str,
               max_iter: int = 5) -> str:
    """ReAct 循环：LLM 可以多次调用 tool 直至产出结论。"""
    client = build_client()
    model = llm_model()

    messages = [
        {"role": "system", "content": system_prompt}, # 系统提示
        {"role": "user", "content": user_message}, # 用户提示
    ]
    tool_map = {t.name: t for t in tools}
    tool_schemas = [
        # convert_to_openai_function(t)：这是 LangChain 的一个实用函数，它会自动提取工具 t 的以下信息：
        # 函数名 (name)
        # 函数描述 (description)
        # 参数定义 (parameters，包括类型、必填项等)，可以去官网对一下契合
        # 这里也体现出了langchain组件之多，在我们的rag项目中，我们是手写了_tool_schemas
        # 然后引入了bind_tools，生成一个带工具调用的模型对象自动集成了schemas
        {"type": "function", "function": convert_to_openai_function(t)}
        for t in tools
    ]

    # 注意与invoke区别
    for i in range(max_iter):
        resp = client.chat.completions.create(
            model=model,
            messages=messages,
            tools=tool_schemas,
            temperature=0.3,
            max_tokens=800,
        )
        # choice[]代表有多个候选回复
        msg = resp.choices[0].message 

        if msg.tool_calls:
            messages.append(msg)

            # 遍历llm回复的多个工具调用，包含tc.id (Tool Call ID)，
            # tc.function.name (函数名)，tc.function.arguments (参数字符串):
            for tc in msg.tool_calls:
                fn_name = tc.function.name
                try:
                    args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    args = {}
                
                if fn_name in tool_map: # 函数名在tool_map中
                    try:
                        # 调用tool_map中定义的函数
                        result = tool_map[fn_name].invoke(args)
                    except Exception as e:
                        result = json.dumps({"error": str(e)}, ensure_ascii=False)
                else:
                    result = json.dumps({"error": f"未知工具: {fn_name}"}, ensure_ascii=False)
                
                # 附加上消息，调用了什么工具，内容是什么
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })
        else:
            return msg.content or ""

    return "分析超时（达到最大推理轮次）"


# ═══════════════════════════════════════════════════════════════
#  Agent nodes
# ═══════════════════════════════════════════════════════════════

def tech_agent_node(state: AgentState) -> dict:
    """技术分析 Agent。"""
    msg = (
        f"请对股票 {state['name']}（代码 {state['code']}）进行技术面分析。\n"
        f"先调用 get_stock_daily_data 获取行情和指标数据，"
        f"然后分析趋势、均线、MACD、RSI，最后给出综合判断。"
    )
    result = _run_agent(TECH_PROMPT, TECH_TOOLS, msg)
    return {"tech_analysis": result}


def fund_agent_node(state: AgentState) -> dict:
    """基本面分析 Agent。"""
    msg = (
        f"请对股票 {state['name']}（代码 {state['code']}）进行基本面分析。\n"
        f"先调用 get_financial_data 获取财务指标，"
        f"注意结合行业特性（{state.get('industry', '')}）判断指标水平，"
        f"然后从盈利能力、成长性、财务健康度三个角度分析，最后给出综合评级。"
    )
    result = _run_agent(FUND_PROMPT, FUND_TOOLS, msg)
    return {"fund_analysis": result}


def sentiment_agent_node(state: AgentState) -> dict:
    """舆情分析 Agent。"""
    msg = (
        f"请对股票 {state['name']}（代码 {state['code']}）进行舆情分析。\n"
        f"需要调用以下工具获取数据：\n"
        f"1. get_stock_news —— 获取近期新闻全文\n"
        f"2. get_stock_hot_rank —— 获取人气排名\n"
        f"3. get_stock_comment —— 获取千股千评得分\n"
        f"请仔细阅读新闻正文内容，判断每篇的情绪偏向，"
        f"最后给出整体情绪判断（偏乐观/中性/偏悲观）并举关键新闻佐证。"
    )
    result = _run_agent(SENT_PROMPT, SENT_TOOLS, msg)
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

    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": SYNTH_PROMPT},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.3,
        max_tokens=1000,
    )
    return {"final_report": resp.choices[0].message.content}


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

    return builder.compile() # 返回编译后的图


# 模块级单例
_graph = None


def get_graph():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


def run_analysis(code: str) -> dict:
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
    # 先查股票名称
    info_result = get_stock_info.invoke({"code": code})
    try:
        info = json.loads(info_result)
    except json.JSONDecodeError:
        info = {}
    # 获取股票名称
    name = info.get("name", code) if isinstance(info, dict) else code
    industry = info.get("industry", "") if isinstance(info, dict) else ""

    # 构建初始状态
    initial_state: AgentState = {
        "code": code,
        "name": name,
        "tech_analysis": "",
        "fund_analysis": "",
        "sentiment_analysis": "",
        "final_report": "",
        "error": "",
    }

    graph = get_graph() # 出图
    result = graph.invoke(initial_state) # 执行，结果为最终状态的字典
    return dict(result)
