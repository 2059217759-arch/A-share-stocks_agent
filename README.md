# A 股股票助手

基于 LangGraph 多 Agent 架构的 A 股综合分析工具。支持**自然语言对话式交互**，自动识别用户意图（个股分析 / 大盘分析 / 板块分析 / 快速查询），调度相应 Agent 组合完成任务。同时保留 CLI 模式用于数据管理和单股分析。

## 架构设计

### 对话模式架构

```mermaid
graph TB
    subgraph 入口层
        WEB[Web: streamlit 对话界面]
        CLI[CLI: main.py]
    end

    subgraph Planner 路由层
        PLANNER[Planner Agent<br/>意图分类 + 实体提取]
        ROUTER{Intent Router}
    end

    subgraph 个股分析
        TECH[tech_agent<br/>技术面]
        FUND[fund_agent<br/>基本面]
        SENT[sentiment_agent<br/>舆情]
        SYNTH[synthesizer<br/>综合研判]
    end

    subgraph 大盘 / 板块分析
        MARKET[market_agent<br/>Browser 抓取财经解盘]
        SECTOR[sector_agent<br/>Browser 抓取板块行情]
    end

    subgraph 快速查询
        QUICK[quick_fact<br/>API 工具直接查]
    end

    WEB --> PLANNER
    CLI --> TECH & FUND & SENT & SYNTH
    PLANNER --> ROUTER
    ROUTER -->|stock_analysis| TECH & FUND & SENT
    TECH & FUND & SENT --> SYNTH
    ROUTER -->|market_overview| MARKET
    ROUTER -->|sector_analysis| SECTOR
    ROUTER -->|quick_fact| QUICK

    style PLANNER fill:#E91E63,color:#fff
    style TECH fill:#4CAF50,color:#fff
    style FUND fill:#2196F3,color:#fff
    style SENT fill:#FF9800,color:#fff
    style SYNTH fill:#9C27B0,color:#fff
    style MARKET fill:#00BCD4,color:#fff
    style SECTOR fill:#00BCD4,color:#fff
    style QUICK fill:#607D8B,color:#fff
```

### 意图分类与 Agent 组合

| 意图 | 用户示例 | Agent 组合 | 回复格式 |
|------|---------|-----------|---------|
| `stock_analysis` | "茅台怎么样"、"分析 000001" | tech + fund + sentiment → synthesizer | K 线图 + 信号卡片 + 4 Tab 分析报告 |
| `market_overview` | "今天大盘走势"、"市场情绪如何" | market_agent（Browser 抓取） | 简洁文本总结 |
| `sector_analysis` | "新能源板块"、"银行股表现" | sector_agent（Browser 抓取） | 简洁文本总结 |
| `quick_fact` | "茅台 PE 多少"、"000001 代码" | LLM + API 工具直接回答 | 简洁文本 |

### Skill 与 Tool 的分层设计

本项目遵循一个核心设计原则：

> **这一步是否存在真正的"决策"？**
> - 没有决策（固定流程，每次都执行）→ **Skill**：纯 Python 流水线，零 LLM 参与
> - 有决策（根据用户意图选择不同能力）→ **Tool**：暴露给 LLM，由 Agent 决定是否调用

| 分析维度 | 数据获取流程 | 有决策空间？ | 实现方式 | LLM 调用次数 |
|----------|-------------|:-----------:|----------|:-----------:|
| 技术面 | fetch → DB → 指标计算 → 信号生成 | ❌ | **Skill** + 单轮 LLM 分析 | 1 次 |
| 基本面 | fetch → DB → 格式化 | ❌ | **Skill** + 单轮 LLM 分析 | 1 次 |
| 舆情面 | 用 browser 还是 API？访问哪个网站？看几篇？ | ✅ | ReAct **Tool** 循环（带防循环机制） | 2-4 次 |
| 大盘 | 访问东方财富还是新浪？提取哪些信息？ | ✅ | ReAct **Tool** 循环（带防循环机制） | 1-2 次 |
| 板块 | 行业板块还是概念板块？关注哪些股票？ | ✅ | ReAct **Tool** 循环（带防循环机制） | 1-2 次 |
| 意图路由 | 用户想做什么？涉及哪些实体？ | ✅ | **Planner** 单轮分类 | 1 次 |

### ReAct 循环与防循环机制

舆情分析、大盘分析、板块分析这三个 Agent 使用 **ReAct（Reasoning + Acting）循环**——LLM 自主决定调用哪些工具、调用多少次、何时输出最终结论。为避免 LLM 陷入"无限探索工具"的死循环，项目实现了 **三层防循环机制**：

```
┌─────────────────────────────────────────────────────────┐
│ 第 1 层：MCP 工具白名单                                   │
│ app/mcp/__init__.py                                     │
│                                                         │
│ Playwright MCP 返回 20+ 个 browser 工具                  │
│   → 只保留 browser_navigate / browser_snapshot /         │
│     browser_click 这 3 个真正需要的                      │
│   → browser_tabs、browser_wait_for 等全部过滤             │
│   → LLM 看不到就不会去调                                 │
├─────────────────────────────────────────────────────────┤
│ 第 2 层：ReAct 强制收束                                   │
│ app/agents/graph.py:_run_agent_async()                   │
│                                                         │
│ 以 max_iter=4 为例：                                     │
│   第 1 轮：正常 ReAct，可调工具                           │
│   第 2 轮：正常 ReAct，可调工具                           │
│   第 3 轮：注入强制收束提示 → "立即输出最终报告"            │
│   第 4 轮：去掉 tools 参数，LLM 只能输出纯文本             │
│                                                         │
│ 到达 max_iter 后还会做最后一次无工具兜底调用，             │
│ 而非直接返回"分析超时"                                    │
├─────────────────────────────────────────────────────────┤
│ 第 3 层：Prompt 硬约束                                    │
│ app/agents/market_prompts.py / prompts.py                │
│                                                         │
│ 大盘/板块：⚠️ 你最多只能调用 2 次工具！                    │
│ 舆情分析：⚠️ 你最多只能调用 4 次工具！                    │
└─────────────────────────────────────────────────────────┘
```

三层互相配合：**Prompt 约束是第一道防线，MCP 白名单减少诱惑源，ReAct 收束机制是最后的保险**。即使 LLM 忽略了 prompt 约束，倒数第 2 轮的注入提示和最后一轮的去工具化也会强制其输出结论。

### LangGraph 执行流程（个股分析）

```mermaid
sequenceDiagram
    participant User
    participant Planner
    participant Entry
    participant TechAgent
    participant FundAgent
    participant SentAgent
    participant Synth

    User->>Planner: "茅台怎么样"
    Planner->>Planner: 意图分类 → stock_analysis<br/>实体提取 → 贵州茅台(600519)
    Planner->>Entry: 派发个股分析任务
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
    Synth-->>User: 完整报告 + K 线图
```

## 项目结构

```
.
├── main.py                     # CLI 入口（setup / sync-stocks / fetch / query / agent / fav-*）
├── config.yaml                 # 全局配置（MySQL、LLM、技术指标参数）
├── requirements.txt            # Python 依赖
├── .env                        # API Key（不入库）
├── app/
│   ├── config.py               # 全局配置单例（日志在 import 时自动初始化）
│   ├── logging/                # 分层日志系统
│   │   ├── __init__.py          # 公开 API：setup_logging() / get_logger() / LogContext
│   │   ├── _config.py           # 日志配置加载（从 config.yaml 读取 + 默认值）
│   │   ├── _context.py          # LogContext（threading.local 注入股票代码等上下文）
│   │   ├── _formatters.py       # ColoredConsoleFormatter + FileFormatter
│   │   ├── _filters.py          # ModuleLevelFilter（分模块级别控制）
│   │   └── _handlers.py         # Handler 工厂（控制台 / 轮转文件 / 错误文件）
│   ├── agents/                 # LangGraph 多 Agent 编排
│   │   ├── graph.py            # 个股分析图 + ReAct 循环（含防循环机制）
│   │   ├── chat_graph.py       # 对话编排器（Planner → 路由 → Agent 组合）
│   │   ├── planner.py          # Planner Agent（意图分类 + 实体提取）
│   │   ├── planner_prompts.py  # Planner system prompt
│   │   ├── market_agents.py    # 大盘 / 板块 / 快速查询 Agent
│   │   ├── market_prompts.py   # 大盘 / 板块 / 快速查询 prompt
│   │   ├── tools.py            # Agent 工具——供 LLM function calling
│   │   └── prompts.py          # 个股分析 prompts（tech / fund / sentiment / synth）
│   ├── skills/                 # 确定性业务流水线（零 LLM 参与）
│   │   ├── technical.py        # TechnicalSkill：fetch → DB → indicators → signals
│   │   └── fundamental.py      # FundamentalSkill：fetch → DB → format
│   ├── analysis/               # 技术分析计算
│   │   └── indicators.py       # MA / MACD / RSI / BB / KDJ 计算、信号摘要
│   ├── data/                   # 数据获取
│   │   └── fetcher.py          # AkShare 封装（日线、财务、新闻、人气排名、实时行情）
│   ├── db/                     # 数据持久化
│   │   ├── models.py           # SQLAlchemy 表模型
│   │   └── connection.py       # MySQL 连接、会话管理、建库建表
│   ├── mcp/                    # MCP 客户端
│   │   └── __init__.py         # Playwright MCP 浏览器工具（持久 session + 工具白名单）
│   ├── llm/                    # LLM 客户端
│   │   └── _client.py          # OpenAI 兼容客户端（DeepSeek）
│   ├── favorites/              # 收藏夹（CLI 使用）
│   │   └── __init__.py         # 收藏/取消/列表 CRUD
│   └── ui/                     # Web 前端
│       └── app.py              # Streamlit 对话界面（纯 chat 模式）
```

## 快速开始

### 1. 环境准备

```bash
pip install -r requirements.txt
```

确保安装了 Playwright MCP 依赖（大盘和板块分析需要浏览器）：

```bash
npx playwright install chromium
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

**Web 对话模式（推荐）：**

```bash
streamlit run app/ui/app.py
```

浏览器访问 `http://localhost:8501`，直接在对话框输入自然语言问题：

| 输入示例 | 系统行为 |
|---------|---------|
| "今天茅台怎么样" | Planner 识别为个股分析 → 展示 K 线图 + 技术/基本面/舆情/综合研判 |
| "今天大盘走势怎么样" | Planner 识别为大盘分析 → Browser 抓取财经解盘 → 文本总结 |
| "新能源板块表现如何" | Planner 识别为板块分析 → Browser 抓取板块行情 → 文本总结 |
| "茅台 PE 多少" | Planner 识别为快速查询 → API 工具查数据 → 简洁回答 |

侧边栏提供「今日大盘」「热门板块」快捷入口，一键触发对应分析。

**CLI 模式（数据管理 + 单股分析）：**

```bash
# 拉取日线数据
python main.py fetch 000001

# 查询本地日线
python main.py query 000001

# 多 Agent 综合分析（技术面 + 基本面 + 舆情）
python main.py agent 000001

# 查看实时行情快照
python main.py spot

# 收藏管理
python main.py fav-add 000001
python main.py fav-list
python main.py fav-rm 000001
```

## 配置说明

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| `logging.console.level` | 控制台日志最低级别 | INFO |
| `logging.file.level` | 文件日志最低级别（全量） | DEBUG |
| `logging.file.path` | 主日志文件路径 | logs/app.log |
| `logging.file.max_bytes` | 单文件最大字节数 | 10485760 (10MB) |
| `logging.file.backup_count` | 保留的备份文件数 | 5 |
| `logging.error_file.path` | 错误日志文件路径 | logs/error.log |
| `logging.module_levels.*` | 按模块名单独调整日志级别 | 见 config.yaml |
| `data.default_days` | 日线数据默认拉取天数 | 60 |
| `analysis.ma_periods` | 均线周期列表 | [5, 10, 20, 60] |
| `analysis.macd_fast` | MACD 快线周期 | 12 |
| `analysis.macd_slow` | MACD 慢线周期 | 26 |
| `analysis.macd_signal` | MACD 信号线周期 | 9 |
| `analysis.rsi_period` | RSI 计算周期 | 14 |
| `analysis.bb_period` | 布林带中轨周期 | 20 |
| `analysis.bb_std` | 布林带标准差倍数 | 2 |
| `analysis.kdj_n` | KDJ RSV 计算周期 | 9 |
| `analysis.kdj_k` | KDJ K 值平滑周期 | 3 |
| `analysis.kdj_d` | KDJ D 值平滑周期 | 3 |
| `llm.provider` | LLM 提供商 | deepseek |
| `llm.model` | 模型名称 | deepseek-v4-pro |

## 数据自动更新

日线数据和财务数据均按需增量更新：

- **日线数据**：工作日时检查最新交易日是否为今天，若不是则自动拉取缺失数据
- **财务数据**：本地不足 4 期时自动从东方财富拉取
- 写入使用 MySQL `ON DUPLICATE KEY UPDATE`（UPSERT），保证幂等

## 日志系统

项目使用分层日志架构，支持 **控制台彩色输出** + **文件持久轮转** 双通道：

### 通道说明

| 通道 | 级别 | 格式 | 用途 |
|------|------|------|------|
| 控制台 | INFO | ANSI 彩色，简洁 | 开发调试 |
| `logs/app.log` | DEBUG | 纯文本 + 时间戳 + 源码位置 | 全量排查 |
| `logs/error.log` | ERROR | 纯文本 + traceback | 快速定位故障 |

### 使用方式

```python
from app.logging import get_logger, LogContext

logger = get_logger(__name__)

# 普通日志
logger.info("开始拉取日线数据")

# 注入请求上下文（股票代码自动附加到日志行）
with LogContext(stock_code="000001"):
    logger.info("正在分析")  # → [000001]: 正在分析
```

### 分包级别控制

在 `config.yaml` 的 `logging.module_levels` 中按模块名配置不同级别，例如：

```yaml
logging:
  module_levels:
    app.agents: DEBUG      # Agent 调度逻辑需要详细日志
    app.db: WARNING        # SQL 细节太啰嗦
    urllib3: WARNING       # 第三方库噪音抑制
```

- 日志文件自动轮转（10MB × 5 备份，`logs/error.log` 为 10MB × 3）
- 初始化幂等，`import app.config` 时自动配置完成
- 模块首次 import 即生效，无需显式调用 `setup_logging()`
