# A 股股票助手

基于 LangGraph 多 Agent 架构的 A 股综合分析工具。支持技术面、基本面、舆情三个维度并行分析，通过 CLI 命令行和 Streamlit Web 两种方式使用。

## 架构设计

### 整体架构

```mermaid
graph TB
    subgraph 入口层
        CLI[CLI: main.py]
        WEB[Web: streamlit]
    end

    subgraph LangGraph 编排层
        ENTRY[entry 节点]
        FAN_OUT{fan-out 并行派发}
        TECH[tech_agent<br/>技术面 Agent]
        FUND[fund_agent<br/>基本面 Agent]
        SENT[sentiment_agent<br/>舆情 Agent]
        SYNTH[synthesizer<br/>综合研判]
    end

    subgraph Skill 层 ─ 确定性流水线
        TSKILL[TechnicalSkill<br/>fetch → DB → MA/MACD/RSI → signals]
        FSKILL[FundamentalSkill<br/>fetch → DB → format]
    end

    subgraph Tool 层 ─ LLM 可决策调用
        SNEWS[get_stock_news]
        SHOT[get_stock_hot_rank]
        SCOMM[get_stock_comment]
        SINFO[get_stock_info]
    end

    subgraph MCP 层 ─ 浏览器
        BROWSER[Playwright MCP<br/>browser_navigate / snapshot / click]
    end

    subgraph 数据层
        AK[AkShare<br/>数据拉取]
        DB[(MySQL<br/>本地持久化)]
        INDICATORS[indicators.py<br/>MA / MACD / RSI 计算]
    end

    subgraph LLM 层
        DEEPSEEK[DeepSeek API]
    end

    CLI --> ENTRY
    WEB --> ENTRY
    ENTRY --> FAN_OUT
    FAN_OUT --> TECH
    FAN_OUT --> FUND
    FAN_OUT --> SENT
    TECH --> TSKILL --> INDICATORS --> AK & DB
    TECH --> DEEPSEEK
    FUND --> FSKILL --> AK & DB
    FUND --> DEEPSEEK
    SENT --> SNEWS & SHOT & SCOMM & SINFO & BROWSER
    SENT --> DEEPSEEK
    TECH --> SYNTH
    FUND --> SYNTH
    SENT --> SYNTH
    SYNTH --> DEEPSEEK

    style TECH fill:#4CAF50,color:#fff
    style FUND fill:#2196F3,color:#fff
    style SENT fill:#FF9800,color:#fff
    style SYNTH fill:#9C27B0,color:#fff
    style TSKILL fill:#81C784,color:#fff
    style FSKILL fill:#64B5F6,color:#fff
```

### Skill 与 Tool 的分层设计

本项目遵循一个核心设计原则：

> **这一步是否存在真正的"决策"？**
> - 没有决策（固定流程，每次都执行）→ **Skill**：纯 Python 流水线，零 LLM 参与
> - 有决策（根据用户意图选择不同能力）→ **Tool**：暴露给 LLM，由 Agent 决定是否调用

| 分析维度 | 数据获取流程 | 有决策空间？ | 实现方式 | LLM 调用次数 |
|----------|-------------|:-----------:|----------|:-----------:|
| 技术面 | fetch → DB → 指标计算 → 信号生成 | ❌ | **Skill** + 单轮 LLM 分析 | 1 次 |
| 基本面 | fetch → DB → 格式化 | ❌ | **Skill** + 单轮 LLM 分析 | 1 次 |
| 舆情面 | 用 browser 还是 API？访问哪个网站？看几篇？ | ✅ | ReAct **Tool** 循环 | 2-3 次 |

以技术面为例，无论用户问"分析平安银行"还是"看一下比亚迪走势"，流程始终是固定的：

```
输入股票代码 → 检查/更新本地K线 → 读取DB → 计算MA/MACD/RSI → 生成信号 → 返回结构化数据
```

这些步骤无需 LLM 参与决策——`TechnicalSkill` 将其封装为确定性流水线，LLM 只负责最后一步：读取信号数据并撰写自然语言分析报告。

### LangGraph 执行流程

```mermaid
sequenceDiagram
    participant User
    participant Entry
    participant TechAgent
    participant FundAgent
    participant SentAgent
    participant Synth

    User->>Entry: 输入股票代码
    Entry->>Entry: get_stock_info 查名称
    par 三个 Agent 并行执行
        Entry->>TechAgent: fan-out
        TechAgent->>TechAgent: TechnicalSkill.run() 确定性流水线
        TechAgent->>TechAgent: LLM 单轮分析（无 tool calling）
        TechAgent-->>Synth: 技术面报告
    and
        Entry->>FundAgent: fan-out
        FundAgent->>FundAgent: FundamentalSkill.run() 确定性流水线
        FundAgent->>FundAgent: LLM 单轮分析（无 tool calling）
        FundAgent-->>Synth: 基本面报告
    and
        Entry->>SentAgent: fan-out
        SentAgent->>SentAgent: ReAct 循环（MCP browser + API tools）
        SentAgent-->>Synth: 舆情报告
    end
    Synth->>Synth: LLM 综合研判
    Synth-->>User: 最终报告
```

## 项目结构

```
.
├── main.py                     # CLI 入口（setup / sync-stocks / fetch / query / agent）
├── config.yaml                 # 全局配置（MySQL、LLM、技术指标参数）
├── requirements.txt            # Python 依赖
├── .env                        # API Key（不入库）
├── app/
│   ├── agents/                 # LangGraph 多 Agent 编排
│   │   ├── graph.py            # 图定义、节点、fan-out、综合研判
│   │   ├── tools.py            # Agent 工具——仅舆情相关（供 LLM function calling）
│   │   └── prompts.py          # System prompts（四个 Agent）
│   ├── skills/                 # 确定性业务流水线（零 LLM 参与）
│   │   ├── technical.py        # TechnicalSkill：fetch → DB → indicators → signals
│   │   └── fundamental.py      # FundamentalSkill：fetch → DB → format
│   ├── analysis/               # 技术分析计算
│   │   └── indicators.py       # MA / MACD / RSI 计算、信号摘要
│   ├── data/                   # 数据获取
│   │   └── fetcher.py          # AkShare 封装（日线、财务、新闻、人气排名、实时行情）
│   ├── db/                     # 数据持久化
│   │   ├── models.py           # SQLAlchemy 表模型（stock_basic / stock_daily / stock_financial_indicator）
│   │   └── connection.py       # MySQL 连接、会话管理、建库建表
│   ├── mcp/                    # MCP 客户端
│   │   └── __init__.py         # Playwright MCP 浏览器工具（持久 session 单例）
│   ├── llm/                    # LLM 客户端
│   │   └── _client.py          # OpenAI 兼容客户端（DeepSeek）
│   └── ui/                     # Web 前端
│       └── app.py              # Streamlit 仪表盘（K线图 + 技术指标 + 分析报告）
```

## 快速开始

### 1. 环境准备

```bash
pip install -r requirements.txt
```

### 2. 配置

编辑 `config.yaml`，填写 MySQL 连接信息：

```yaml
mysql:
  host: localhost
  port: 3306
  user: agent_user
  password: your_password
  database: stock_agent
```

创建 `.env` 文件，填写 DeepSeek API Key：

```
DEEPSEEK_API_KEY=your_api_key
```

### 3. 初始化

```bash
# 建库建表（首次运行执行一次即可）
python main.py setup

# 同步全 A 股列表到本地库
python main.py sync-stocks
```

### 4. 使用

**CLI 模式：**

```bash
# 拉取日线数据（首次分析前建议先拉取）
python main.py fetch 000001

# 查询本地日线
python main.py query 000001

# 多 Agent 综合分析（技术面 + 基本面 + 舆情，三个 Agent 并行执行）
python main.py agent 000001

# 查看实时行情快照
python main.py spot
```

**Web 模式：**

```bash
streamlit run app/ui/app.py
```

浏览器访问 `http://localhost:8501`，在侧边栏选择股票后点击"开始分析"。页面会展示：

- **K 线图**：含 MA5/MA20 均线叠加
- **MACD 图**：柱状图 + 快慢线
- **技术信号卡片**：MA / MACD / RSI 实时信号
- **分析报告**：技术面 / 基本面 / 舆情 / 综合研判（四个 Tab）

## 配置说明

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `data.default_days` | 日线数据默认拉取天数 | 60 |
| `analysis.ma_periods` | 均线周期列表 | [5, 10, 20, 60] |
| `analysis.macd_fast` | MACD 快线周期 | 12 |
| `analysis.macd_slow` | MACD 慢线周期 | 26 |
| `analysis.macd_signal` | MACD 信号线周期 | 9 |
| `analysis.rsi_period` | RSI 计算周期 | 14 |
| `llm.provider` | LLM 提供商 | deepseek |
| `llm.model` | 模型名称 | deepseek-chat |

## 数据自动更新

日线数据和财务数据均按需增量更新：

- **日线数据**：工作日时检查最新交易日是否为今天，若不是则自动拉取缺失数据
- **财务数据**：本地不足 4 期时自动从东方财富拉取
- 写入使用 MySQL `ON DUPLICATE KEY UPDATE`（UPSERT），保证幂等

## 免责声明

⚠️ 本工具所有分析结果由 AI 生成，仅供参考，不构成投资建议。股票投资有风险，入市需谨慎。
