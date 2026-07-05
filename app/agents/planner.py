"""Planner Agent — 意图分类 + 实体提取"""

import json
import re

from app.llm._client import build_client, llm_model
from .planner_prompts import PLANNER_PROMPT


async def plan_query(query: str) -> dict:
    """分析用户问题，返回结构化路由决策。"""
    client = build_client()
    model = llm_model()

    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": PLANNER_PROMPT},
            {"role": "user", "content": query},
        ],
        temperature=0.1,
        max_tokens=500,
    )

    raw = resp.choices[0].message.content or "{}"
    json_str = _extract_json(raw)

    try:
        plan = json.loads(json_str)
    except json.JSONDecodeError:
        return {
            "intent": "stock_analysis",
            "entities": {"stocks": [], "sectors": [], "timeframe": "today"},
            "rewritten_query": query,
            "raw_response": raw,
        }

    plan.setdefault("intent", "quick_fact")
    plan.setdefault("entities", {})
    plan["entities"].setdefault("stocks", [])
    plan["entities"].setdefault("sectors", [])
    plan["entities"].setdefault("timeframe", "today")
    plan.setdefault("rewritten_query", query)

    return plan


def _extract_json(text: str) -> str:
    """从 LLM 回复中提取 JSON 字符串，处理 markdown 代码块包裹。"""
    m = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
    if m:
        return m.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start:end + 1]
    return text
