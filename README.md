# Personal Stock Research Assistant

一个使用 Python、Streamlit 与多数据源搭建的个人股票研究助手原型。（已中道崩殂）

> **Status: Archived / Paused**
>
> 本项目于 **2026-08-13** 暂停继续开发。
>
> 当前阶段对应：
>
> `Market Overview v1 + Zijin Mining Asset Research prototype`

---

## 1. 项目背景

这个项目最初来自一个很具体的个人需求：

在观察和持有股票时，经常需要分别查看：

- 股价与历史位置
- 成交量
- A/H 股表现
- 黄金、铜等相关资产
- 市场指数
- 公司公告与新闻
- 支撑 / 压力区间
- 市场环境

这些信息分散在不同的软件和网页中，很难形成统一的研究界面。

因此，本项目尝试使用：

- Python
- Streamlit
- Git / GitHub
- VS Code
- OpenAI Codex

搭建一个个人股票研究助手，将市场数据、相关资产、公司事件和简单规则分析整合进同一个工作流。

项目以 **紫金矿业 A 股（601899）** 作为第一只完整测试标的。

---

## 2. 当前产品结构

网站当前包含两个独立页面：

### Market Overview

用于快速查看核心市场、内部结构和跨资产环境。

#### Market State

覆盖：

- 沪深300
- 恒生指数
- S&P 500
- Nasdaq 100

展示：

- 当前值
- 1D
- 5D
- 20D
- 3M
- YTD
- 距52周高点
- 最新数据日期

#### Market Structure

通过相对 benchmark 的表现观察不同市场内部结构。

**美国**

Benchmark：S&P 500

- Nasdaq 100
- Russell 2000

**中国**

Benchmark：沪深300

- 中证500
- 中证1000
- 科创50

**香港**

Benchmark：恒生指数

- 恒生科技
- 恒生中国企业指数

相对表现仅在比较资产和 benchmark 的收益截止日期一致时计算。

#### Cross-Asset Context

当前跟踪：

- US 10Y
- VIX
- 美元广义指数
- 黄金
- 铜
- WTI 原油

---

### Asset Research

目前主要服务于紫金矿业研究。

包括：

#### 行情

覆盖：

- 紫金矿业 A 股
- 紫金矿业 H 股

展示价格、涨跌幅、成交额、换手率等数据。

#### 当前判断

使用确定性规则组合：

- 价格变化
- 历史位置
- 成交量状态
- 相关资产
- 事件信息

输出：

- 价格状态
- 主要驱动
- 关键位置
- 当前动作
- 判断置信度
- 核心理由
- 重新评估条件

该模块是 rule-based deterministic analysis，并不是机器学习模型或自动交易系统。

#### 价格与成交量

展示：

- 历史收盘价
- 当前价格
- 第一支撑区
- 第一压力区
- 20D VWAP
- 历史成交量
- 当前盘中成交量
- 20D完整日均成交量

#### 历史状态

包括：

- 5D涨跌幅
- 20D涨跌幅
- 距20日高点
- 当前成交量
- 20D完整日均成交量
- 20日价格位置

#### 关键价格区间

包括：

- 第一压力区
- 第二压力区
- 第一支撑区
- 第二支撑区
- 20D VWAP

这些区间来自历史价格行为，只作为观察区域，不代表确定性的买卖点。

#### 相关资产

当前包括：

- 紫金 H 股
- 黄金
- 铜
- 沪深300

只有在收益计算截止日期一致时才进行相对表现比较。

#### 重大事件

整合：

- 公司公告
- 高相关度新闻
- 行业 / 政策事件

事件模块主要尝试回答：

1. 发生了什么？
2. 为什么这件事可能影响公司？

已验证事件会进入本地 persistent cache，减少新闻源波动导致历史事件随机消失的问题。

---

## 3. 主要数据源

项目采用多数据源，而不是依赖单一 API。

### A / H 股与亚洲指数

主要使用：

- Tencent quote
- AKShare

### 美国指数

S&P 500 / Nasdaq 100：

- AKShare US index / Sina chain

Russell 2000：

- FTSE Russell / LSEG official data

### Cross Asset

VIX：

- Cboe

US 10Y：

- U.S. Treasury

美元广义指数：

- Federal Reserve H.10

WTI：

- EIA

黄金 / 铜：

- AKShare foreign futures data

### 新闻与事件

Tavily 用于新闻发现。

新闻结果仍需要经过清洗、验证与缓存。

---

## 4. 重要数据规则

项目开发过程中形成了几项必须遵守的数据规则。

### Latest completed session

Market Overview 优先使用最新完整交易日，而不是直接混合不同市场的盘中数据。

### Relative performance

只有当：

`asset return endpoint date = benchmark return endpoint date`

时才计算相对表现。

否则显示时间口径不一致，不进行比较。

### Intraday volume

盘中成交量不能直接与完整交易日的20D平均成交量进行放量 / 缩量判断。

盘中可以展示：

- 当前成交量
- 20D完整日均成交量

但不据此产生放量 / 缩量结论。

### Freshness

数据状态区分：

- fresh
- stale
- unavailable

旧缓存可以用于故障回退，但不能被伪装成最新数据。

---

## 5. Cache

Market Overview 使用本地 persistent cache：

`.cache/market_overview_cache_v1.json`

主要用于：

- 冷启动快速加载
- provider失败时 fallback
- 减少重复下载历史数据

整体思路：

```text
Persistent cache
        ↓
Snapshot
        ↓
Session cache
        ↓
UI
```

普通页面加载优先 cache-first，用户主动刷新时再请求 live provider。

---

## 6. 项目结构

```text
stock-assistant/
│
├── app.py
├── main.py
├── requirements.txt
├── README.md
├── .env.example
├── .gitignore
│
├── stock_assistant/
│   ├── analysis.py
│   ├── assets.py
│   ├── comparison.py
│   ├── data_source_status.py
│   ├── events.py
│   ├── history.py
│   ├── market_data.py
│   ├── market_overview.py
│   ├── market_status.py
│   ├── price_levels.py
│   ├── profiles.py
│   └── related_assets.py
│
└── tests/
    └── test_market_overview.py
```

---

## 7. 本地运行

安装依赖：

```bash
pip install -r requirements.txt
```

在项目根目录运行：

```bash
python -m streamlit run app.py --server.port 8502
```

然后访问：

```text
http://localhost:8502
```

部分数据源和新闻功能需要 `.env` 中的 API key。

真实 API key 不应提交到 GitHub。

---

## 8. 当前局限

这个项目仍然只是个人研究原型。

### 数据实时性

不同 provider 的更新时间和稳定性不同，可能存在：

- 发布延迟
- provider timeout
- 网络限制
- stale cache

因此使用任何数据时都需要同时检查数据日期。

### 当前判断并不是投资模型

当前判断无法可靠回答：

- 股票是否被低估
- 某项信息是否已经被市场 price in
- 盈利预期未来如何变化
- 当前价格是否提供足够 expected return
- 应建立多少仓位
- 什么情况下应该退出

因此不应将其视为交易信号。

### 基本面研究能力有限

当前系统主要整合：

- 价格
- 相关资产
- 市场环境
- 新闻与事件

尚未真正建立：

```text
Company Thesis
→ Earnings Forecast
→ Expectation Change
→ Valuation
→ Expected Return
→ Position Sizing
```

这一完整投资决策链。

### 多资产扩展尚未完成

原计划采用：

```text
Common Core
+
Market Layer
+
Business / Industry Profile
```

支持不同类型资产和公司。

目前主要仍以紫金矿业和资源股作为 prototype。

---

## 9. 为什么暂停开发

项目进行到当前阶段后，一个重要问题逐渐变得清楚：

> **信息整合本身并不会自动产生投资判断。**

网站可以越来越完整地回答：

- 今天价格发生了什么？
- 相关资产发生了什么？
- 公司发生了什么事件？
- 当前价格位于什么历史位置？

但这些信息距离真正的投资决策仍缺少关键中间环节：

```text
发现变化
↓
提出研究问题
↓
建立投资假设
↓
验证 / 证伪
↓
判断市场预期
↓
估值与 Expected Return
↓
仓位与风险管理
```

在没有形成稳定的个人投资研究与决策框架之前，继续增加指标、图表和自动判断，很容易得到一个：

> 信息越来越多，但无法真正支持决策

的系统。

因此项目于 **2026-08-13** 暂停继续开发。

如果未来重新启动，优先研究的方向将不再是增加数据，而是：

- Investment Thesis
- What Changed?
- Expectations
- Valuation
- Decision Journal
- Research / Decision Review

---

## 10. 项目收获

虽然项目暂停，但开发过程中完成了大量实际练习。

### Python / Data

- Python项目结构
- pandas / time series
- 多数据源 normalization
- API / HTTP request
- fallback
- persistent cache
- freshness
- date alignment
- Streamlit

### Software Workflow

- VS Code
- Git
- GitHub
- commit
- tag
- debugging
- regression checking

### AI Collaboration

通过 GPT + Codex 实践：

```text
问题定义
→ Prompt设计
→ Codex实现
→ git diff
→ tests
→ 浏览器真实验收
→ regression修复
```

### Investment Research

项目最终暴露出一个比技术问题更重要的问题：

> 一个真正有价值的投资工具，必须建立在明确的研究与决策流程之上。

这将成为未来学习投资和重新启动项目时的起点。

---

## 11. Archive

项目封存日期：

**2026-08-13**

阶段：

`Market Overview v1 + Zijin Mining Asset Research prototype`

项目当前保留作为：

- Python / Streamlit 学习成果
- AI-assisted development 实践
- 金融数据工程练习
- 未来投资研究系统 prototype

---

## Disclaimer

本项目仅用于个人学习、研究和软件开发练习。

项目中的任何分析、价格区间、事件判断或规则输出均不构成投资建议，也不应作为自动交易信号使用。
