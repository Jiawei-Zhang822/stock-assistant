from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from io import BytesIO, StringIO
from pathlib import Path
from zoneinfo import ZoneInfo
import csv
import json
import xml.etree.ElementTree as ET

import akshare as ak
import pandas as pd
import requests


CACHE_SCHEMA_VERSION = 1
CACHE_PATH = Path(".cache") / "market_overview_cache_v1.json"
LIVE_REFRESH_MAX_WORKERS = 6
THREAD_UNSAFE_PROVIDERS = {
    "akshare_cn_index_tx",
    "akshare_hk_index_sina",
    "akshare_us_index_sina",
    "akshare_foreign_future",
}


@dataclass(frozen=True)
class MarketAssetConfig:
    asset_id: str
    display_name: str
    market: str
    category: str
    provider: str
    symbol: str
    frequency: str = "daily"


@dataclass
class DailyBar:
    asset_id: str
    date: str
    close: float
    provider: str
    open: float | None = None
    high: float | None = None
    low: float | None = None
    volume: float | None = None


@dataclass
class NormalizedDailySeries:
    asset_id: str
    display_name: str
    market: str
    category: str
    provider: str
    frequency: str
    latest_observation_date: str | None
    fetched_at: str
    freshness_status: str
    bars: list[DailyBar]
    success: bool
    note: str = ""


@dataclass
class ReturnMetrics:
    current: float | None
    one_day_pct: float | None
    five_day_pct: float | None
    twenty_day_pct: float | None
    three_month_pct: float | None
    ytd_pct: float | None
    distance_from_52w_high_pct: float | None
    latest_observation_date: str | None
    freshness_status: str
    provider: str
    note: str = ""


@dataclass
class YieldMetrics:
    current_yield_pct: float | None
    one_day_bp: float | None
    five_day_bp: float | None
    twenty_day_bp: float | None
    latest_observation_date: str | None
    freshness_status: str
    provider: str
    note: str = ""


@dataclass
class RelativeMetric:
    five_day_pp: float | None
    twenty_day_pp: float | None
    three_month_pp: float | None
    comparison_end_date: str | None
    date_aligned: bool
    reason: str = ""


@dataclass
class MarketStateItem:
    asset_id: str
    display_name: str
    metrics: ReturnMetrics


@dataclass
class MarketStructureMember:
    asset_id: str
    display_name: str
    metrics: ReturnMetrics
    relative_to_benchmark: RelativeMetric


@dataclass
class MarketStructureRegion:
    region: str
    benchmark_asset_id: str
    benchmark_name: str
    members: list[MarketStructureMember]


@dataclass
class CrossAssetItem:
    asset_id: str
    display_name: str
    metrics: ReturnMetrics | YieldMetrics


@dataclass
class MarketOverviewSnapshot:
    market_state: list[MarketStateItem]
    market_structure: list[MarketStructureRegion]
    cross_asset_context: list[CrossAssetItem]
    as_of: str
    fetched_at: str
    data_status: str
    series: dict[str, NormalizedDailySeries]


ASSET_CONFIGS = {
    "csi300": MarketAssetConfig("csi300", "沪深300", "China", "index", "akshare_cn_index_tx", "sh000300"),
    "csi500": MarketAssetConfig("csi500", "中证500", "China", "index", "akshare_cn_index_tx", "sh000905"),
    "csi1000": MarketAssetConfig("csi1000", "中证1000", "China", "index", "akshare_cn_index_tx", "sh000852"),
    "star50": MarketAssetConfig("star50", "科创50", "China", "index", "akshare_cn_index_tx", "sh000688"),
    "hsi": MarketAssetConfig("hsi", "恒生指数", "Hong Kong", "index", "akshare_hk_index_sina", "HSI"),
    "hstech": MarketAssetConfig("hstech", "恒生科技", "Hong Kong", "index", "akshare_hk_index_sina", "HSTECH"),
    "hscei": MarketAssetConfig("hscei", "恒生中国企业指数", "Hong Kong", "index", "akshare_hk_index_sina", "HSCEI"),
    "sp500": MarketAssetConfig("sp500", "S&P 500", "United States", "index", "akshare_us_index_sina", ".INX"),
    "nasdaq100": MarketAssetConfig("nasdaq100", "Nasdaq 100", "United States", "index", "akshare_us_index_sina", ".NDX"),
    "russell2000": MarketAssetConfig("russell2000", "Russell 2000", "United States", "index", "ftse_russell", "US2000"),
    "vix": MarketAssetConfig("vix", "VIX", "United States", "volatility", "cboe", "VIX"),
    "broad_dollar": MarketAssetConfig("broad_dollar", "美元广义指数", "United States", "currency", "federal_reserve", "JRXWTFB_N.B"),
    "oil": MarketAssetConfig("oil", "WTI原油现货", "United States", "commodity", "eia", "RWTC"),
    "gold": MarketAssetConfig("gold", "黄金", "Global", "commodity", "akshare_foreign_future", "XAU"),
    "copper": MarketAssetConfig("copper", "铜", "Global", "commodity", "akshare_foreign_future", "CAD"),
    "us10y": MarketAssetConfig("us10y", "US 10Y", "United States", "yield", "us_treasury", "BC_10YEAR"),
}

MARKET_STATE_IDS = ["csi300", "hsi", "sp500", "nasdaq100"]
CROSS_ASSET_IDS = ["us10y", "vix", "broad_dollar", "gold", "copper", "oil"]
MARKET_STRUCTURE_GROUPS = {
    "United States": ("sp500", ["sp500", "nasdaq100", "russell2000"]),
    "China": ("csi300", ["csi300", "csi500", "csi1000", "star50"]),
    "Hong Kong": ("hsi", ["hsi", "hstech", "hscei"]),
}


def get_market_overview_snapshot() -> MarketOverviewSnapshot:
    return get_market_overview_snapshot_live()


def get_market_overview_snapshot_live() -> MarketOverviewSnapshot:
    asset_ids = _required_asset_ids()
    fetched_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cache = _load_cache()
    series = _fetch_normalized_series_batch(asset_ids, cache, fetched_at)
    for item in series.values():
        if item.success and not item.note:
            _update_cache(cache, item)
    _save_cache(cache)
    return _build_snapshot(series, fetched_at)


def get_market_overview_snapshot_from_cache() -> MarketOverviewSnapshot:
    asset_ids = _required_asset_ids()
    cache = _load_cache()
    fetched_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    series = {}
    cached_count = 0
    for asset_id in asset_ids:
        config = ASSET_CONFIGS[asset_id]
        cached = _series_from_cache_for_display(config, cache, fetched_at)
        if cached is None:
            series[asset_id] = NormalizedDailySeries(
                asset_id=config.asset_id,
                display_name=config.display_name,
                market=config.market,
                category=config.category,
                provider=config.provider,
                frequency=config.frequency,
                latest_observation_date=None,
                fetched_at=fetched_at,
                freshness_status="unavailable",
                bars=[],
                success=False,
                note="本地缓存缺失",
            )
        else:
            cached_count += 1
            series[asset_id] = cached

    if cached_count == 0:
        raise ValueError("market overview persistent cache is empty")

    return _build_snapshot(series, fetched_at)


def get_market_overview_snapshot_cache_first() -> MarketOverviewSnapshot:
    try:
        return get_market_overview_snapshot_from_cache()
    except Exception:
        return get_market_overview_snapshot_live()


def _build_snapshot(series: dict[str, NormalizedDailySeries], fetched_at: str) -> MarketOverviewSnapshot:
    market_state = [
        MarketStateItem(asset_id, ASSET_CONFIGS[asset_id].display_name, calculate_return_metrics(series[asset_id]))
        for asset_id in MARKET_STATE_IDS
    ]
    market_structure = _build_market_structure(series)
    cross_asset_context = [
        CrossAssetItem(asset_id, ASSET_CONFIGS[asset_id].display_name, _cross_asset_metrics(asset_id, series[asset_id]))
        for asset_id in CROSS_ASSET_IDS
    ]
    available_dates = [
        item.latest_observation_date
        for item in series.values()
        if item.latest_observation_date is not None
    ]
    data_status = "available"
    if all(not item.success for item in series.values()):
        data_status = "unavailable"
    elif any(item.freshness_status != "fresh" for item in series.values()):
        data_status = "partial"

    return MarketOverviewSnapshot(
        market_state=market_state,
        market_structure=market_structure,
        cross_asset_context=cross_asset_context,
        as_of=max(available_dates) if available_dates else "暂无可靠数据",
        fetched_at=fetched_at,
        data_status=data_status,
        series=series,
    )


def get_normalized_series(config: MarketAssetConfig, lookback_days: int = 420) -> NormalizedDailySeries:
    fetched_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cache = _load_cache()
    series = _fetch_normalized_series(config, cache, fetched_at, lookback_days)
    if series.success and not series.note:
        _update_cache(cache, series)
        _save_cache(cache)
    return series


def _fetch_normalized_series(
    config: MarketAssetConfig,
    cache: dict,
    fetched_at: str,
    lookback_days: int = 420,
) -> NormalizedDailySeries:
    try:
        bars = _fetch_provider_bars(config, lookback_days)
        bars = _merge_bars([], bars)
        if not bars:
            raise ValueError("provider returned no rows")
        freshness = _freshness_status(config.market, bars[-1].date, config.provider)
        series = NormalizedDailySeries(
            asset_id=config.asset_id,
            display_name=config.display_name,
            market=config.market,
            category=config.category,
            provider=config.provider,
            frequency=config.frequency,
            latest_observation_date=bars[-1].date,
            fetched_at=fetched_at,
            freshness_status=freshness,
            bars=bars,
            success=True,
        )
        return series
    except Exception as error:
        cached = _series_from_cache(config, cache, fetched_at, str(error))
        if cached is not None:
            return cached
        return NormalizedDailySeries(
            asset_id=config.asset_id,
            display_name=config.display_name,
            market=config.market,
            category=config.category,
            provider=config.provider,
            frequency=config.frequency,
            latest_observation_date=None,
            fetched_at=fetched_at,
            freshness_status="unavailable",
            bars=[],
            success=False,
            note=_short_error(error),
        )


def _fetch_normalized_series_batch(
    asset_ids: list[str],
    cache: dict,
    fetched_at: str,
    lookback_days: int = 420,
) -> dict[str, NormalizedDailySeries]:
    series: dict[str, NormalizedDailySeries] = {}
    fetch_ids = []
    for asset_id in asset_ids:
        config = ASSET_CONFIGS[asset_id]
        cached = _series_from_cache_for_display(config, cache, fetched_at)
        if cached is not None and cached.freshness_status == "fresh":
            series[asset_id] = cached
        else:
            fetch_ids.append(asset_id)

    serial_ids = [
        asset_id
        for asset_id in fetch_ids
        if ASSET_CONFIGS[asset_id].provider in THREAD_UNSAFE_PROVIDERS
    ]
    parallel_ids = [asset_id for asset_id in fetch_ids if asset_id not in serial_ids]

    for asset_id in serial_ids:
        series[asset_id] = _fetch_normalized_series(ASSET_CONFIGS[asset_id], cache, fetched_at, lookback_days)

    if parallel_ids:
        max_workers = min(LIVE_REFRESH_MAX_WORKERS, len(parallel_ids))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(_fetch_normalized_series, ASSET_CONFIGS[asset_id], cache, fetched_at, lookback_days): asset_id
                for asset_id in parallel_ids
            }
            for future in as_completed(futures):
                asset_id = futures[future]
                series[asset_id] = future.result()

    return {asset_id: series[asset_id] for asset_id in asset_ids}



def calculate_return_metrics(series: NormalizedDailySeries) -> ReturnMetrics:
    if not series.success or not series.bars:
        return ReturnMetrics(None, None, None, None, None, None, None, None, series.freshness_status, series.provider, series.note)

    bars = series.bars
    latest = bars[-1]
    return ReturnMetrics(
        current=latest.close,
        one_day_pct=_pct_return(bars, 1),
        five_day_pct=_pct_return(bars, 5),
        twenty_day_pct=_pct_return(bars, 20),
        three_month_pct=_pct_return(bars, 63),
        ytd_pct=_ytd_return(bars),
        distance_from_52w_high_pct=_distance_from_52w_high(bars),
        latest_observation_date=latest.date,
        freshness_status=series.freshness_status,
        provider=series.provider,
        note=series.note,
    )


def calculate_yield_metrics(series: NormalizedDailySeries) -> YieldMetrics:
    if not series.success or not series.bars:
        return YieldMetrics(None, None, None, None, None, series.freshness_status, series.provider, series.note)

    bars = series.bars
    latest = bars[-1]
    return YieldMetrics(
        current_yield_pct=latest.close,
        one_day_bp=_bp_change(bars, 1),
        five_day_bp=_bp_change(bars, 5),
        twenty_day_bp=_bp_change(bars, 20),
        latest_observation_date=latest.date,
        freshness_status=series.freshness_status,
        provider=series.provider,
        note=series.note,
    )


def calculate_relative_performance(asset_metrics: ReturnMetrics, benchmark_metrics: ReturnMetrics) -> RelativeMetric:
    if asset_metrics.latest_observation_date is None or benchmark_metrics.latest_observation_date is None:
        return RelativeMetric(None, None, None, None, False, "unavailable")

    if asset_metrics.latest_observation_date != benchmark_metrics.latest_observation_date:
        return RelativeMetric(None, None, None, None, False, "date_mismatch")

    return RelativeMetric(
        five_day_pp=_diff(asset_metrics.five_day_pct, benchmark_metrics.five_day_pct),
        twenty_day_pp=_diff(asset_metrics.twenty_day_pct, benchmark_metrics.twenty_day_pct),
        three_month_pp=_diff(asset_metrics.three_month_pct, benchmark_metrics.three_month_pct),
        comparison_end_date=asset_metrics.latest_observation_date,
        date_aligned=True,
    )


def print_debug_snapshot(snapshot: MarketOverviewSnapshot | None = None) -> None:
    snapshot = snapshot or get_market_overview_snapshot()
    print("【Market State】")
    for item in snapshot.market_state:
        _print_return_line(item.display_name, item.metrics, include_long=True)

    print("\n【Market Structure】")
    for region in snapshot.market_structure:
        print(f"{region.region} benchmark={region.benchmark_name}")
        for member in region.members:
            rel = member.relative_to_benchmark
            print(
                f"  {member.display_name}: latest={member.metrics.latest_observation_date} "
                f"5D={_fmt_pct(member.metrics.five_day_pct)} 20D={_fmt_pct(member.metrics.twenty_day_pct)} "
                f"3M={_fmt_pct(member.metrics.three_month_pct)} | "
                f"rel5D={_fmt_pp(rel.five_day_pp)} rel20D={_fmt_pp(rel.twenty_day_pp)} "
                f"rel3M={_fmt_pp(rel.three_month_pp)} aligned={rel.date_aligned} reason={rel.reason}"
            )

    print("\n【Cross Asset】")
    for item in snapshot.cross_asset_context:
        metrics = item.metrics
        if isinstance(metrics, YieldMetrics):
            print(
                f"{item.display_name}: latest={metrics.latest_observation_date} current={_fmt_num(metrics.current_yield_pct)}% "
                f"1D={_fmt_bp(metrics.one_day_bp)} 5D={_fmt_bp(metrics.five_day_bp)} "
                f"20D={_fmt_bp(metrics.twenty_day_bp)} provider={metrics.provider} freshness={metrics.freshness_status}"
            )
        else:
            _print_return_line(item.display_name, metrics, include_long=False)


def _fetch_provider_bars(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    if config.provider == "akshare_cn_index_tx":
        return _fetch_cn_index(config, lookback_days)
    if config.provider == "akshare_hk_index_sina":
        return _fetch_hk_index(config, lookback_days)
    if config.provider == "akshare_us_index_sina":
        return _fetch_us_index_sina(config, lookback_days)
    if config.provider == "akshare_foreign_future":
        return _fetch_foreign_future(config, lookback_days)
    if config.provider == "yfinance":
        return _fetch_yfinance(config, lookback_days)
    if config.provider == "fred":
        return _fetch_fred(config, lookback_days)
    if config.provider == "ftse_russell":
        return _fetch_ftse_russell(config, lookback_days)
    if config.provider == "stooq":
        return _fetch_stooq(config, lookback_days)
    if config.provider == "eia":
        return _fetch_eia_wti(config, lookback_days)
    if config.provider == "cboe":
        return _fetch_cboe_vix(config, lookback_days)
    if config.provider == "us_treasury":
        return _fetch_us_treasury_10y(config, lookback_days)
    if config.provider == "federal_reserve":
        return _fetch_federal_reserve_h10(config, lookback_days)
    raise ValueError(f"unsupported provider: {config.provider}")


def _fetch_cn_index(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    df = _without_output(lambda: ak.stock_zh_index_daily_tx(symbol=config.symbol))
    return _normalize_frame(config, df.tail(lookback_days), "date", "close", "open", "high", "low", None)


def _fetch_hk_index(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    df = _without_output(lambda: ak.stock_hk_index_daily_sina(symbol=config.symbol))
    return _normalize_frame(config, df.tail(lookback_days), "date", "close", "open", "high", "low", "volume")


def _fetch_us_index_sina(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    df = _without_output(lambda: ak.index_us_stock_sina(symbol=config.symbol))
    return _normalize_frame(config, df.tail(lookback_days), "date", "close", "open", "high", "low", "volume")


def _fetch_foreign_future(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    df = _without_output(lambda: ak.futures_foreign_hist(symbol=config.symbol))
    return _normalize_frame(config, df.tail(lookback_days), "date", "close", "open", "high", "low", "volume")


def _fetch_yfinance(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    import yfinance as yf

    df = _without_output(
        lambda: yf.download(
            config.symbol,
            period="3y",
            interval="1d",
            progress=False,
            auto_adjust=False,
            threads=False,
            timeout=20,
        )
    )
    if df.empty:
        raise ValueError("yfinance returned empty data")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.reset_index().tail(lookback_days)
    return _normalize_frame(config, df, "Date", "Close", "Open", "High", "Low", "Volume")


def _fetch_fred(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={config.symbol}"
    response = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    text = _validated_csv_text(response, ["observation_date", config.symbol])
    rows = list(csv.DictReader(text.splitlines()))
    bars = []
    for row in rows[-lookback_days * 2:]:
        raw_value = row.get(config.symbol)
        if raw_value in (None, "", "."):
            continue
        bars.append(
            DailyBar(
                asset_id=config.asset_id,
                date=_date_text(row["observation_date"]),
                close=float(raw_value),
                provider=config.provider,
            )
        )
    return bars[-lookback_days:]


def _fetch_ftse_russell(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    if config.symbol != "US2000":
        raise ValueError(f"unsupported FTSE Russell symbol: {config.symbol}")
    historical_url, ytd_url = _ftse_russell_us2000_urls()
    historical_bars = _fetch_ftse_russell_csv(config, historical_url)
    ytd_bars = _fetch_ftse_russell_csv(config, ytd_url)
    return _merge_bars(historical_bars, ytd_bars)[-lookback_days:]


def _ftse_russell_us2000_urls() -> tuple[str, str]:
    metadata_url = (
        "https://www.lseg.com/content/lseg/en_us/ftse-russell/index-resources/russell-index-values/"
        "jcr:content/root/container/page_content_region/page-content-region/section/section-fw/"
        "data_table.russellindexvalues.json"
    )
    response = requests.get(metadata_url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    data = response.json().get("Data", [])
    for row in data:
        if row.get("index") == "Russell 2000®":
            historical_url = row.get("historical_url")
            ytd_url = row.get("ytd_url")
            if historical_url and ytd_url:
                return historical_url, ytd_url
    raise ValueError("FTSE Russell metadata did not include Russell 2000 URLs")


def _fetch_ftse_russell_csv(config: MarketAssetConfig, url: str) -> list[DailyBar]:
    response = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    text = _validated_csv_text(response, ["Index_Name", "Date", "Value_Without_Dividends__USD_"])
    rows = list(csv.DictReader(text.splitlines()))
    bars = []
    for row in rows:
        raw_value = row.get("Value_Without_Dividends__USD_")
        raw_date = row.get("Date")
        if not raw_value or not raw_date:
            continue
        date_value = datetime.strptime(raw_date, "%m/%d/%Y").date().isoformat()
        bars.append(DailyBar(config.asset_id, date_value, float(raw_value), config.provider))
    return _merge_bars([], bars)


def _fetch_stooq(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    url = f"https://stooq.com/q/d/l/?s={config.symbol.lower()}&i=d"
    response = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    text = _validated_csv_text(response, ["Date", "Close"])
    rows = list(csv.DictReader(text.splitlines()))
    bars = []
    for row in rows:
        close = _float_or_none(row.get("Close"))
        if close is None or not row.get("Date"):
            continue
        bars.append(
            DailyBar(
                asset_id=config.asset_id,
                date=_date_text(row["Date"]),
                close=close,
                provider=config.provider,
                open=_float_or_none(row.get("Open")),
                high=_float_or_none(row.get("High")),
                low=_float_or_none(row.get("Low")),
                volume=_float_or_none(row.get("Volume")),
            )
        )
    return _merge_bars([], bars)[-lookback_days:]


def _fetch_eia_wti(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    if config.symbol != "RWTC":
        raise ValueError(f"unsupported EIA symbol: {config.symbol}")
    url = "https://www.eia.gov/dnav/pet/hist_xls/RWTCd.xls"
    response = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    bars = _parse_eia_wti_excel(config, response.content)
    return bars[-lookback_days:]


def _fetch_cboe_vix(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    if config.symbol != "VIX":
        raise ValueError(f"unsupported Cboe symbol: {config.symbol}")
    url = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
    response = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    text = _validated_csv_text(response, ["DATE", "CLOSE"])
    rows = list(csv.DictReader(text.splitlines()))
    bars = []
    for row in rows:
        close = _float_or_none(row.get("CLOSE"))
        raw_date = row.get("DATE")
        if close is None or not raw_date:
            continue
        date_value = datetime.strptime(raw_date, "%m/%d/%Y").date().isoformat()
        bars.append(
            DailyBar(
                asset_id=config.asset_id,
                date=date_value,
                close=close,
                provider=config.provider,
                open=_float_or_none(row.get("OPEN")),
                high=_float_or_none(row.get("HIGH")),
                low=_float_or_none(row.get("LOW")),
            )
        )
    return _merge_bars([], bars)[-lookback_days:]


def _fetch_us_treasury_10y(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    if config.symbol != "BC_10YEAR":
        raise ValueError(f"unsupported Treasury symbol: {config.symbol}")
    current_year = datetime.now().year
    bars: list[DailyBar] = []
    for year in range(current_year - 2, current_year + 1):
        url = (
            "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
            f"?data=daily_treasury_yield_curve&field_tdr_date_value={year}"
        )
        response = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        response.raise_for_status()
        bars = _merge_bars(bars, _parse_treasury_yield_xml(config, response.content))
    return bars[-lookback_days:]


def _parse_treasury_yield_xml(config: MarketAssetConfig, content: bytes) -> list[DailyBar]:
    if not content:
        raise ValueError("provider returned empty response")
    if content.lstrip().startswith(b"<html") or content.lstrip().startswith(b"<!DOCTYPE html"):
        raise ValueError("provider returned HTML instead of XML")
    root = ET.fromstring(content)
    namespaces = {
        "atom": "http://www.w3.org/2005/Atom",
        "m": "http://schemas.microsoft.com/ado/2007/08/dataservices/metadata",
        "d": "http://schemas.microsoft.com/ado/2007/08/dataservices",
    }
    bars = []
    for entry in root.findall("atom:entry", namespaces):
        properties = entry.find("atom:content/m:properties", namespaces)
        if properties is None:
            continue
        date_text = _xml_child_text(properties, "d:NEW_DATE", namespaces)
        value_text = _xml_child_text(properties, "d:BC_10YEAR", namespaces)
        value = _float_or_none(value_text)
        if not date_text or value is None:
            continue
        bars.append(DailyBar(config.asset_id, _date_text(date_text), value, config.provider))
    if not bars:
        raise ValueError("Treasury XML missing 10-year tenor data")
    return _merge_bars([], bars)


def _fetch_federal_reserve_h10(config: MarketAssetConfig, lookback_days: int) -> list[DailyBar]:
    if config.symbol != "JRXWTFB_N.B":
        raise ValueError(f"unsupported Federal Reserve H.10 symbol: {config.symbol}")
    url = (
        "https://www.federalreserve.gov/datadownload/Output.aspx?"
        "rel=H10&series=122e3bcb627e8e53f1bf72a1a09cfb81&lastobs=600&from=&to=&"
        "filetype=csv&label=include&layout=seriescolumn&type=package"
    )
    response = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    return _parse_federal_reserve_h10_csv(config, response.content)[-lookback_days:]


def _parse_federal_reserve_h10_csv(config: MarketAssetConfig, content: bytes) -> list[DailyBar]:
    response = type("Response", (), {"content": content})()
    text = _validated_csv_text(response, ["Series Description", "Nominal Broad Dollar Index"])
    rows = list(csv.reader(StringIO(text)))
    date_row_index = next((index for index, row in enumerate(rows) if row and row[0] == "Time Period"), None)
    if date_row_index is None:
        raise ValueError("Federal Reserve H.10 CSV missing Time Period row")
    header = rows[0]
    try:
        value_col = header.index("Nominal Broad Dollar Index")
    except ValueError as error:
        raise ValueError("Federal Reserve H.10 CSV missing Nominal Broad Dollar Index") from error
    bars = []
    for row in rows[date_row_index + 1 :]:
        if len(row) <= value_col:
            continue
        value = _float_or_none(row[value_col])
        raw_date = row[0] if row else ""
        if value is None or not raw_date:
            continue
        bars.append(DailyBar(config.asset_id, _date_text(raw_date), value, config.provider))
    if not bars:
        raise ValueError("Federal Reserve H.10 CSV had no valid broad dollar observations")
    return _merge_bars([], bars)


def _parse_eia_wti_excel(config: MarketAssetConfig, content: bytes) -> list[DailyBar]:
    if not content:
        raise ValueError("provider returned empty response")
    if content.lstrip().startswith(b"<"):
        raise ValueError("provider returned HTML instead of Excel")
    sheets = pd.read_excel(BytesIO(content), sheet_name=None, header=None)
    for frame in sheets.values():
        parsed = _parse_eia_wti_frame(config, frame)
        if parsed:
            return parsed
    raise ValueError("EIA file missing WTI daily date/value columns")


def _parse_eia_wti_frame(config: MarketAssetConfig, frame) -> list[DailyBar]:
    for row_index in range(len(frame)):
        row_values = [str(value).strip() for value in frame.iloc[row_index].tolist()]
        date_col = _first_matching_index(row_values, ["Date"])
        value_col = _first_matching_index(row_values, ["Cushing", "WTI", "Dollars per Barrel"])
        if date_col is None or value_col is None or date_col == value_col:
            continue
        bars = []
        for _, row in frame.iloc[row_index + 1 :].iterrows():
            raw_date = row.iloc[date_col]
            raw_value = row.iloc[value_col]
            price = _float_or_none(raw_value)
            if price is None:
                continue
            date_value = pd.to_datetime(raw_date, errors="coerce")
            if pd.isna(date_value):
                continue
            bars.append(
                DailyBar(
                    asset_id=config.asset_id,
                    date=date_value.date().isoformat(),
                    close=price,
                    provider=config.provider,
                )
            )
        return _merge_bars([], bars)
    return []


def _normalize_frame(
    config: MarketAssetConfig,
    frame,
    date_col: str,
    close_col: str,
    open_col: str | None,
    high_col: str | None,
    low_col: str | None,
    volume_col: str | None,
) -> list[DailyBar]:
    bars = []
    for _, row in frame.iterrows():
        close = _float_or_none(row[close_col])
        if close is None:
            continue
        bars.append(
            DailyBar(
                asset_id=config.asset_id,
                date=_date_text(row[date_col]),
                close=close,
                provider=config.provider,
                open=_float_or_none(row[open_col]) if open_col else None,
                high=_float_or_none(row[high_col]) if high_col else None,
                low=_float_or_none(row[low_col]) if low_col else None,
                volume=_float_or_none(row[volume_col]) if volume_col else None,
            )
        )
    return _merge_bars([], bars)


def _build_market_structure(series: dict[str, NormalizedDailySeries]) -> list[MarketStructureRegion]:
    regions = []
    for region, (benchmark_id, member_ids) in MARKET_STRUCTURE_GROUPS.items():
        benchmark_metrics = calculate_return_metrics(series[benchmark_id])
        members = []
        for asset_id in member_ids:
            metrics = calculate_return_metrics(series[asset_id])
            members.append(
                MarketStructureMember(
                    asset_id=asset_id,
                    display_name=ASSET_CONFIGS[asset_id].display_name,
                    metrics=metrics,
                    relative_to_benchmark=calculate_relative_performance(metrics, benchmark_metrics),
                )
            )
        regions.append(
            MarketStructureRegion(
                region=region,
                benchmark_asset_id=benchmark_id,
                benchmark_name=ASSET_CONFIGS[benchmark_id].display_name,
                members=members,
            )
        )
    return regions


def _cross_asset_metrics(asset_id: str, series: NormalizedDailySeries) -> ReturnMetrics | YieldMetrics:
    if asset_id == "us10y":
        return calculate_yield_metrics(series)
    metrics = calculate_return_metrics(series)
    return ReturnMetrics(
        current=metrics.current,
        one_day_pct=metrics.one_day_pct,
        five_day_pct=metrics.five_day_pct,
        twenty_day_pct=metrics.twenty_day_pct,
        three_month_pct=None,
        ytd_pct=None,
        distance_from_52w_high_pct=None,
        latest_observation_date=metrics.latest_observation_date,
        freshness_status=metrics.freshness_status,
        provider=metrics.provider,
        note=metrics.note,
    )


def _required_asset_ids() -> list[str]:
    ordered = []
    for asset_id in MARKET_STATE_IDS + CROSS_ASSET_IDS:
        if asset_id not in ordered:
            ordered.append(asset_id)
    for _, member_ids in MARKET_STRUCTURE_GROUPS.values():
        for asset_id in member_ids:
            if asset_id not in ordered:
                ordered.append(asset_id)
    return ordered


def _pct_return(bars: list[DailyBar], periods: int) -> float | None:
    if len(bars) <= periods:
        return None
    base = bars[-1 - periods].close
    if base == 0:
        return None
    return (bars[-1].close - base) / base * 100


def _bp_change(bars: list[DailyBar], periods: int) -> float | None:
    if len(bars) <= periods:
        return None
    return (bars[-1].close - bars[-1 - periods].close) * 100


def _ytd_return(bars: list[DailyBar]) -> float | None:
    if not bars:
        return None
    latest_year = bars[-1].date[:4]
    first_bar = next((bar for bar in bars if bar.date[:4] == latest_year), None)
    if first_bar is None or first_bar.close == 0:
        return None
    return (bars[-1].close - first_bar.close) / first_bar.close * 100


def _distance_from_52w_high(bars: list[DailyBar]) -> float | None:
    if len(bars) < 252:
        return None
    high_close = max(bar.close for bar in bars[-252:])
    if high_close == 0:
        return None
    return (bars[-1].close - high_close) / high_close * 100


def _diff(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None
    return left - right


def _freshness_status(market: str, latest_date: str | None, provider: str = "") -> str:
    if latest_date is None:
        return "unavailable"
    expected = _expected_latest_completed_day(market)
    lag = _weekday_lag(latest_date, expected)
    if provider in {"fred", "eia", "us_treasury", "federal_reserve"}:
        return "fresh" if lag <= 5 else "stale"
    return "fresh" if lag <= 1 else "stale"


def _expected_latest_completed_day(market: str) -> str:
    now_utc = datetime.now(ZoneInfo("UTC"))
    if market in {"China", "Hong Kong"}:
        now = now_utc.astimezone(ZoneInfo("Asia/Shanghai"))
        cutoff = time(16, 30) if market == "Hong Kong" else time(15, 30)
    elif market in {"United States"}:
        now = now_utc.astimezone(ZoneInfo("America/New_York"))
        cutoff = time(16, 30)
    else:
        now = now_utc
        cutoff = time(23, 0)

    candidate = now.date()
    if now.time() < cutoff:
        candidate -= timedelta(days=1)
    return _previous_weekday(candidate).isoformat()


def _previous_weekday(day) -> object:
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _weekday_lag(latest_date: str, expected_date: str) -> int:
    latest = datetime.strptime(latest_date, "%Y-%m-%d").date()
    expected = datetime.strptime(expected_date, "%Y-%m-%d").date()
    if latest >= expected:
        return 0
    lag = 0
    day = latest
    while day < expected:
        day += timedelta(days=1)
        if day.weekday() < 5:
            lag += 1
    return lag


def _load_cache() -> dict:
    if not CACHE_PATH.exists():
        return {"schema_version": CACHE_SCHEMA_VERSION, "series": {}}
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"schema_version": CACHE_SCHEMA_VERSION, "series": {}}
    if data.get("schema_version") != CACHE_SCHEMA_VERSION:
        return {"schema_version": CACHE_SCHEMA_VERSION, "series": {}}
    data.setdefault("series", {})
    return data


def _save_cache(cache: dict) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def _update_cache(cache: dict, series: NormalizedDailySeries) -> None:
    existing = cache.setdefault("series", {}).get(series.asset_id, {})
    existing_bars = [
        DailyBar(
            asset_id=series.asset_id,
            date=item["date"],
            close=float(item["close"]),
            provider=series.provider,
            open=item.get("open"),
            high=item.get("high"),
            low=item.get("low"),
            volume=item.get("volume"),
        )
        for item in existing.get("bars", [])
    ]
    merged_bars = _merge_bars(existing_bars, series.bars)
    cache["series"][series.asset_id] = {
        "asset_id": series.asset_id,
        "display_name": series.display_name,
        "market": series.market,
        "category": series.category,
        "provider": series.provider,
        "frequency": series.frequency,
        "latest_observation_date": merged_bars[-1].date if merged_bars else None,
        "fetched_at": series.fetched_at,
        "bars": [_bar_to_dict(bar) for bar in merged_bars],
    }


def _series_from_cache(
    config: MarketAssetConfig,
    cache: dict,
    fetched_at: str,
    error: str,
) -> NormalizedDailySeries | None:
    record = cache.get("series", {}).get(config.asset_id)
    if not record:
        return None
    bars = [
        DailyBar(
            asset_id=config.asset_id,
            date=item["date"],
            close=float(item["close"]),
            provider=config.provider,
            open=item.get("open"),
            high=item.get("high"),
            low=item.get("low"),
            volume=item.get("volume"),
        )
        for item in record.get("bars", [])
    ]
    if not bars:
        return None
    return NormalizedDailySeries(
        asset_id=config.asset_id,
        display_name=config.display_name,
        market=config.market,
        category=config.category,
        provider=config.provider,
        frequency=config.frequency,
        latest_observation_date=bars[-1].date,
        fetched_at=fetched_at,
        freshness_status="stale",
        bars=bars,
        success=True,
        note=f"provider 获取失败，使用本地缓存；原因: {_short_error_text(error)}",
    )


def _series_from_cache_for_display(
    config: MarketAssetConfig,
    cache: dict,
    fetched_at: str,
) -> NormalizedDailySeries | None:
    record = cache.get("series", {}).get(config.asset_id)
    if not record:
        return None
    bars = [
        DailyBar(
            asset_id=config.asset_id,
            date=item["date"],
            close=float(item["close"]),
            provider=config.provider,
            open=item.get("open"),
            high=item.get("high"),
            low=item.get("low"),
            volume=item.get("volume"),
        )
        for item in record.get("bars", [])
    ]
    if not bars:
        return None
    freshness = _freshness_status(config.market, bars[-1].date, config.provider)
    return NormalizedDailySeries(
        asset_id=config.asset_id,
        display_name=config.display_name,
        market=config.market,
        category=config.category,
        provider=config.provider,
        frequency=config.frequency,
        latest_observation_date=bars[-1].date,
        fetched_at=fetched_at,
        freshness_status=freshness,
        bars=bars,
        success=True,
        note="使用本地缓存",
    )


def _merge_bars(existing: list[DailyBar], incoming: list[DailyBar]) -> list[DailyBar]:
    by_date = {bar.date: bar for bar in existing}
    for bar in incoming:
        by_date[bar.date] = bar
    return [by_date[date] for date in sorted(by_date)]


def _bar_to_dict(bar: DailyBar) -> dict:
    return {
        "date": bar.date,
        "close": bar.close,
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "volume": bar.volume,
    }


def _without_output(fetch_function):
    with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        return fetch_function()


def _validated_csv_text(response, required_columns: list[str]) -> str:
    text = response.content.decode("utf-8-sig", errors="replace")
    stripped = text.lstrip()
    if not stripped:
        raise ValueError("provider returned empty response")
    if stripped.startswith("<"):
        raise ValueError("provider returned HTML instead of CSV")
    reader = csv.reader(StringIO(text))
    header = next(reader, None)
    if not header:
        raise ValueError("provider returned CSV without header")
    missing = [column for column in required_columns if column not in header]
    if missing:
        raise ValueError(f"provider CSV missing columns: {', '.join(missing)}")
    return text


def _xml_child_text(parent, path: str, namespaces: dict[str, str]) -> str | None:
    child = parent.find(path, namespaces)
    if child is None:
        return None
    return child.text


def _date_text(value) -> str:
    return str(value)[:10]


def _float_or_none(value) -> float | None:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, str) and value.strip() in {"", ".", "ND"}:
        return None
    return float(value)


def _first_matching_index(values: list[str], keywords: list[str]) -> int | None:
    lowered_keywords = [keyword.lower() for keyword in keywords]
    for index, value in enumerate(values):
        lowered = value.lower()
        if all(keyword in lowered for keyword in lowered_keywords):
            return index
    return None


def _short_error(error: Exception) -> str:
    return _short_error_text(f"{type(error).__name__}: {error}")


def _short_error_text(text: str) -> str:
    return str(text).replace("\n", " ")[:180]


def _fmt_num(value: float | None) -> str:
    return "NA" if value is None else f"{value:.2f}"


def _fmt_pct(value: float | None) -> str:
    return "NA" if value is None else f"{value:+.2f}%"


def _fmt_pp(value: float | None) -> str:
    return "NA" if value is None else f"{value:+.2f}pp"


def _fmt_bp(value: float | None) -> str:
    return "NA" if value is None else f"{value:+.0f}bp"


def _print_return_line(name: str, metrics: ReturnMetrics, include_long: bool) -> None:
    long_text = ""
    if include_long:
        long_text = f" 3M={_fmt_pct(metrics.three_month_pct)} YTD={_fmt_pct(metrics.ytd_pct)} 52W={_fmt_pct(metrics.distance_from_52w_high_pct)}"
    print(
        f"{name}: latest={metrics.latest_observation_date} close={_fmt_num(metrics.current)} "
        f"1D={_fmt_pct(metrics.one_day_pct)} 5D={_fmt_pct(metrics.five_day_pct)} "
        f"20D={_fmt_pct(metrics.twenty_day_pct)}{long_text} "
        f"provider={metrics.provider} freshness={metrics.freshness_status}"
    )


if __name__ == "__main__":
    print_debug_snapshot()
