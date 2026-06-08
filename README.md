# A 股股票助手

基于 LangGraph 多 Agent 架构的 A 股综合分析工具，支持技术面、基本面、舆情三维度并行分析，提供 CLI 命令行和 Streamlit Web 两种使用方式。

## 项目结构

```
.
├── main.py                  # CLI 入口
├── config.yaml              # 全局配置（MySQL、LLM、技术指标参数）
├── requirements.txt         # Python 依赖
├── app/
│   ├── agents/              # LangGraph 多 Agent 编排
│   │   ├── graph.py         # 图定义、节点、综合研判
│   │   ├── tools.py         # Agent 工具（数据拉取 + 格式化）
│   │   └── prompts.py       # System prompts
│   ├── analysis/            # 技术分析
│   │   └── indicators.py    # MA / MACD / RSI 计算与信号摘要
│   ├── data/                # 数据获取
│   │   └── fetcher.py       # AkShare 封装（日线、财务、新闻、人气排名）
│   ├── db/                  # 数据持久化
│   │   ├── models.py        # SQLAlchemy 表模型
│   │   └── connection.py    # MySQL 连接与会话管理
│   ├── llm/                 # LLM 客户端
│   │   └── _client.py       # OpenAI 兼容客户端（DeepSeek）
│   └── ui/                  # Web 前端
│       └── app.py           # Streamlit 仪表盘
└── .env                     # API Key（不入库）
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
# 建库建表
python main.py setup

# 同步全 A 股列表
python main.py sync-stocks
```

### 4. 启动

**CLI 模式：**

```bash
# 拉取日线数据
python main.py fetch 000001

# 查询本地日线
python main.py query 000001

# 多 Agent 综合分析
python main.py agent 000001
```

**Web 模式：**

```bash
streamlit run app/ui/app.py
```

浏览器访问 `http://localhost:8501`，选择股票后点击"开始分析"即可。

## 功能说明

### 三个分析 Agent

| Agent | 功能 | 数据来源 |
|-------|------|---------|
| 技术面 | 趋势、均线、MACD、RSI 分析 | 日线行情（腾讯数据源） |
| 基本面 | 盈利、成长性、财务健康度 | 财务指标（东方财富） |
| 舆情 | 新闻情绪、人气排名、千股千评 | 东方财富 |

三个 Agent 通过 LangGraph 并行执行，最终汇总为一份综合研判报告。

### 数据自动更新

日线数据会按最新交易日新鲜度自动判断是否需要拉取。首次分析某只股票时自动全量拉取，后续仅增量追加缺失的交易日数据。写入使用 UPSERT 保证幂等。

## 免责声明

⚠️ 本工具所有分析结果由 AI 生成，仅供参考，不构成投资建议。股票投资有风险，入市需谨慎。
