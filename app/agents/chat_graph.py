"""Chat Query Orchestrator — Planner 路由 + Agent 编排"""

from app.db import get_session, StockBasic
from app.mcp import cleanup_mcp
from .planner import plan_query
from .graph import run_analysis
from .market_agents import run_market_agent, run_sector_agent, run_quick_fact


def _lookup_stock_code(name_or_code: str) -> str | None:
    """通过股票名称或代码查找 6 位代码。支持模糊匹配。"""
    code = name_or_code.strip()
    if code.isdigit() and len(code) == 6:
        with next(get_session()) as s:
            stock = s.query(StockBasic).filter(StockBasic.code == code).first()
        return code if stock else None

    with next(get_session()) as s:
        stocks = s.query(StockBasic.code, StockBasic.name).all()

    for sc in stocks:
        if sc.name == code:
            return sc.code
    for sc in stocks:
        if code in sc.name:
            return sc.code
    if code.isdigit():
        padded = code.zfill(6)
        with next(get_session()) as s:
            stock = s.query(StockBasic).filter(StockBasic.code == padded).first()
        return padded if stock else None

    return None


async def run_chat_query(query: str) -> dict:
    """处理用户自由文本查询，规划并执行分析。

    Returns:
        {
            "plan": {...},
            "intent": str,
            "stock_analyses": [{"code", "name", "tech_analysis", ...}],
            "market_overview": str,
            "sector_analysis": str,
            "quick_fact": str,
            "error": str,
        }
    """
    result: dict = {
        "plan": {},
        "intent": "",
        "stock_analyses": [],
        "market_overview": "",
        "sector_analysis": "",
        "quick_fact": "",
        "error": "",
    }

    try:
        # 1. Planner 意图分类
        plan = await plan_query(query)
        result["plan"] = plan
        result["intent"] = plan.get("intent", "quick_fact")

        # 2. 解析股票代码
        stock_entities = plan.get("entities", {}).get("stocks", [])
        resolved_stocks = []
        for s in stock_entities:
            name = s.get("name", "") or s.get("code", "")
            code = s.get("code", "")
            if code and code.isdigit() and len(code) == 6:
                resolved_code = _lookup_stock_code(code)
            elif name:
                resolved_code = _lookup_stock_code(name)
            else:
                continue
            if resolved_code:
                resolved_stocks.append({"code": resolved_code, "name": name or resolved_code})
            else:
                resolved_stocks.append({"code": "", "name": name, "not_found": True})

        # 3. 按意图路由执行
        intent = result["intent"]

        if intent == "stock_analysis":
            if not resolved_stocks:
                for word in query.replace("？", "").replace("?", "").split():
                    code = _lookup_stock_code(word)
                    if code:
                        resolved_stocks.append({"code": code, "name": word})
                        break

            if not resolved_stocks:
                result["error"] = '未能识别出股票名称或代码，请提供具体的股票信息（如「茅台」、「000001」）'
                return result

            for stock in resolved_stocks:
                if stock.get("not_found"):
                    result["stock_analyses"].append({
                        "code": "", "name": stock["name"],
                        "error": f"未在数据库中找到「{stock['name']}」，请先执行 sync-stocks",
                    })
                    continue

                try:
                    analysis = await run_analysis(stock["code"])
                    result["stock_analyses"].append({
                        "code": stock["code"],
                        "name": analysis.get("name", stock["name"]),
                        "tech_analysis": analysis.get("tech_analysis", ""),
                        "fund_analysis": analysis.get("fund_analysis", ""),
                        "sentiment_analysis": analysis.get("sentiment_analysis", ""),
                        "final_report": analysis.get("final_report", ""),
                        "error": analysis.get("error", ""),
                    })
                except Exception as e:
                    result["stock_analyses"].append({
                        "code": stock["code"], "name": stock["name"], "error": str(e),
                    })

        elif intent == "market_overview":
            try:
                result["market_overview"] = await run_market_agent()
            except Exception as e:
                result["error"] = f"大盘分析失败: {e}"

        elif intent == "sector_analysis":
            sectors = plan.get("entities", {}).get("sectors", [])
            try:
                result["sector_analysis"] = await run_sector_agent(sectors)
            except Exception as e:
                result["error"] = f"板块分析失败: {e}"

        elif intent == "quick_fact":
            try:
                result["quick_fact"] = await run_quick_fact(plan.get("rewritten_query", query))
            except Exception as e:
                result["error"] = f"查询失败: {e}"

        else:
            result["error"] = f"未知意图类型: {intent}"

    except Exception as e:
        result["error"] = f"处理失败: {e}"
    finally:
        await cleanup_mcp()

    return result
