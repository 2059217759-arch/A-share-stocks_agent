# 股票助手 Changelog

## v1.0.0 (2026-06-04)

### 新增
- 多 Agent 股票分析架构（LangGraph），技术面 / 基本面 / 舆情三个 Agent 并行执行
- CLI 命令行入口（main.py），支持 setup / sync-stocks / fetch / query / spot / agent 子命令
- MySQL 本地数据存储（stock_basic / stock_daily / stock_financial_indicator 三张表）
- 技术指标计算（MA 均线 / MACD / RSI）及信号摘要
- AkShare + 东方财富数据源（日线、财务指标、新闻、千股千评、人气排名）
- DeepSeek LLM 集成（OpenAI 兼容 API）
- Streamlit Web 前端（股票选择、K 线图表、信号卡片、分页分析报告）
- 日线数据自动拉取与增量更新（按最新交易日新鲜度判断）
- YAML 全局配置 + dotenv 密钥管理
