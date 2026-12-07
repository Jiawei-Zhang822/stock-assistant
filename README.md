# Stock Assistant

A personal equity research dashboard built with Python and Streamlit.  
**Status:** Archived prototype — 13 August 2026.  
**Local demonstration:** Relaunched on 7 December 2026.

## Motivation

I started this project to explore equity research and financial data analysis while learning Python and AI-assisted development. Researching an individual stock often involves repeatedly checking price history, related assets, market indices, company announcements and news across multiple sources. I wanted to bring those inputs into a single research workflow.

Zijin Mining (601899.SH / 02899.HK) served as the initial case study. My longer-term idea was to build company-specific research profiles: commodity prices, production and costs for resource companies, and growth, margins, capital expenditure and changing expectations for technology companies.

## Implemented features

### Market Overview

- **Market State:** CSI 300, Hang Seng Index, S&P 500 and Nasdaq 100, with historical returns, distance from the 52-week high and latest observation dates.
- **Market Structure:** Relative performance of major equity indices in mainland China, Hong Kong and the United States.
- **Cross-Asset Context:** US 10-year Treasury yield, VIX, broad US dollar index, gold, copper and WTI crude oil.

### Asset Research

- A-share and H-share market information for Zijin Mining.
- Historical prices, volume, price ranges and 20-day VWAP.
- Related-asset performance and benchmark comparisons.
- Company announcements and relevant news, with event classification, filtering and local caching.
- A rule-based interpretation of price conditions, possible drivers and reassessment conditions. These outputs are exploratory heuristics, not validated investment signals.

## Screenshots

These screenshots were captured from the locally running prototype on 7 December 2026. They illustrate the interface and data-handling logic; displayed values have not been independently verified and are not a live quote service. The original Chinese-language interface is preserved.

### Market Overview — Market State

![Market State: four major equity indices and historical returns](screenshots/market-state.png)

### Asset Research — Price and Volume

![Zijin Mining: historical price, volume, VWAP and trading statistics](screenshots/price-volume.png)

<details>
<summary>More screenshots: Market Structure and Cross-Asset Context</summary>

![Market Structure: benchmark-relative returns and date-alignment checks](screenshots/market-structure.png)

![Cross-Asset Context: rates, volatility, currency and commodities, with unavailable gold data explicitly marked](screenshots/cross-asset-context.png)

</details>

<details>
<summary>More screenshots: Asset Research overview and related assets</summary>

![Asset Research: quote, market status and exploratory rule-based interpretation](screenshots/asset-research.png)

![Key price ranges, related assets and event information](screenshots/related-assets.png)

</details>

## Financial data methodology

Working with real financial data raised several issues that are easy to overlook when reading market websites:

| Issue | Approach implemented in the prototype |
| --- | --- |
| Cross-market date alignment | Compare relative returns only when the return endpoint dates match. |
| Trading-session consistency | Prefer completed daily sessions for the market overview. Do not compare intraday volume directly against full-session average volume to infer volume expansion or contraction. |
| Provider failures | Use multiple providers and local cache fallback where supported. |
| Data freshness | Distinguish fresh, stale and unavailable data; display observation dates and avoid presenting stale values as current. |
| News quality | Filter, deduplicate and clean news items; cache verified events to maintain continuity. |

Data adapters include Tencent quotes, AKShare, yfinance and publicly accessible market-data endpoints from sources such as Cboe, the US Treasury, the Federal Reserve, EIA and FTSE Russell/LSEG. External news discovery uses Tavily when configured. Availability and redistribution rights depend on the individual provider.

## Implementation and development workflow

- **Stack:** Python, pandas, Streamlit, Git and GitHub.
- **AI-assisted development:** I defined the research requirements, analytical rules and acceptance criteria, using GPT for planning and review and Codex for code implementation. I iterated through debugging, tests and browser-based acceptance checks.
- **Project structure:** Separate modules for market data, market overview, historical prices, related assets, event processing, price levels and rule-based analysis.
- **Testing:** The repository includes a market overview test suite covering data processing and provider behavior.

```text
app.py                  Streamlit interface
main.py                 Command-line research entry point
stock_assistant/        Data retrieval, processing and research modules
tests/                  Market overview tests
requirements.txt        Project dependencies
.env.example            Optional news API configuration template
```

## Run locally

The following commands reflect the archived project's setup. Use a virtual environment (Python 3.10+), and run from the repository root.

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.port 8502
```

Open `http://localhost:8502` in a browser if it does not open automatically.

For external news discovery, copy `.env.example` to `.env` and configure your own `TAVILY_API_KEY`. Do not commit the `.env` file. The core market pages do not require a Tavily key, but external market data access depends on network availability and provider endpoints.

To run the market overview test suite:

```bash
python -m unittest discover -s tests
```

Depending on the environment, Excel parsing may also require `xlrd` and `openpyxl`, and Windows may require `tzdata`. On 7 December 2026, both core pages were successfully relaunched locally after installing dependencies in a new Python 3.13.2 virtual environment. Some external observations remained unavailable or had different observation dates, as shown in the screenshots. This was a demonstration of the two pages, not a comprehensive test of every provider or feature.

## Research reflection and project status

The prototype can organize what happened in markets and around a company. However, deciding whether an equity offers an attractive expected return requires further analysis of earnings expectations, what is already reflected in market prices, valuation, and risk.

I paused further development on 13 August 2026 to reconsider the underlying investment research framework rather than continue adding indicators or unvalidated decision rules. If I resume the project, I would first focus on reliable, company-specific information and research workflows, alongside developing a stronger foundation in financial statement analysis and valuation.

The repository preserves the Market Overview v1 and Zijin Mining Asset Research prototype as a record of this exploration.

## Disclaimer

This is a personal learning and research prototype, not a trading system or investment recommendation. Data may be delayed, incomplete or unavailable.
