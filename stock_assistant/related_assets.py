from contextlib import redirect_stderr, redirect_stdout
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from io import StringIO

import akshare as ak
import requests

from stock_assistant.history import HistoricalData, calculate_market_signals
from stock_assistant.market_data import MarketQuote, get_a_stock_quote
from stock_assistant.market_status import get_a_share_market_status
from stock_assistant import market_overview


RELATED_ASSET_MAX_WORKERS = 4


@dataclass
class RelatedAssetConfig:
    key: str
    name: str
    asset_type: str
    symbol: str
    quote_unit: str
    currency: str


@dataclass
class RelatedAssetPerformance:
    key: str
    name: str
    symbol: str
    latest_price: float | None
    quote_unit: str
    currency: str
    one_day_return_pct: float | None
    five_day_return_pct: float | None
    twenty_day_return_pct: float | None
    data_source: str
    data_status: str
    data_timestamp: str
    return_end_date: str
    is_intraday: bool
    returns_complete: bool
    note: str = ""


def get_related_asset_performances(
    core_quote: MarketQuote,
    core_history: HistoricalData,
    configs: list[RelatedAssetConfig] | None = None,
    core_ticker: str | None = None,
) -> list[RelatedAssetPerformance]:
    if configs is None:
        from stock_assistant.profiles import get_analysis_profile

        if core_ticker is None:
            core_ticker = core_quote.ticker.replace("sh", "").replace("sz", "")
        configs = get_analysis_profile(core_ticker).related_assets

    results_by_key = {}
    pending_configs = []

    for config in configs:
        if config.asset_type != "a_stock":
            pending_configs.append(config)
            continue
        try:
            result = _a_stock_performance(config, core_quote, core_history)
        except Exception as error:
            result = _failed_related_asset(config, error)

        results_by_key[config.key] = result

    if pending_configs:
        with ThreadPoolExecutor(max_workers=min(RELATED_ASSET_MAX_WORKERS, len(pending_configs))) as executor:
            futures = {executor.submit(_related_asset_performance, config): config for config in pending_configs}
            for future in as_completed(futures):
                config = futures[future]
                try:
                    results_by_key[config.key] = future.result()
                except Exception as error:
                    results_by_key[config.key] = _failed_related_asset(config, error)

    return [results_by_key[config.key] for config in configs]


def _related_asset_performance(config: RelatedAssetConfig) -> RelatedAssetPerformance:
    if config.asset_type == "hk_stock":
        return _hk_stock_performance(config)
    if config.asset_type == "foreign_future":
        return _foreign_future_performance(config)
    if config.asset_type == "cn_index":
        return _cn_index_performance(config)
    raise ValueError(f"暂不支持的相关资产类型: {config.asset_type}")


def _failed_related_asset(config: RelatedAssetConfig, error: Exception) -> RelatedAssetPerformance:
    return RelatedAssetPerformance(
        key=config.key,
        name=config.name,
        symbol=config.symbol,
        latest_price=None,
        quote_unit=config.quote_unit,
        currency=config.currency,
        one_day_return_pct=None,
        five_day_return_pct=None,
        twenty_day_return_pct=None,
        data_source="获取失败",
        data_status="失败",
        data_timestamp="暂无可靠数据",
        return_end_date="暂无可靠数据",
        is_intraday=False,
        returns_complete=False,
        note=str(error),
    )


def _a_stock_performance(
    config: RelatedAssetConfig,
    quote: MarketQuote,
    history: HistoricalData,
) -> RelatedAssetPerformance:
    signals = calculate_market_signals(quote, history)
    latest_price = quote.latest_price
    today = datetime.now().strftime("%Y-%m-%d")
    market_status = get_a_share_market_status()
    is_intraday = market_status == "交易中"

    return RelatedAssetPerformance(
        key=config.key,
        name=config.name,
        symbol=quote.ticker,
        latest_price=latest_price,
        quote_unit=config.quote_unit,
        currency=config.currency,
        one_day_return_pct=signals.one_day_change_pct,
        five_day_return_pct=signals.five_day_change_pct,
        twenty_day_return_pct=signals.twenty_day_change_pct,
        data_source=quote.data_source,
        data_status="实时（盘中，未完成）" if is_intraday else "当日收盘",
        data_timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        return_end_date=today if is_intraday else signals.analysis_as_of_date,
        is_intraday=is_intraday,
        returns_complete=not is_intraday,
        note="盘中数据未完成，暂不与收盘口径资产直接比较。" if is_intraday else "",
    )


def _hk_stock_performance(config: RelatedAssetConfig) -> RelatedAssetPerformance:
    history = _without_system_proxy(lambda: ak.stock_hk_daily(symbol=config.symbol, adjust=""))

    if history.empty:
        raise ValueError(f"港股历史行情未找到证券代码: {config.symbol}")

    recent_history = history.tail(20)
    latest_price = float(recent_history.iloc[-1]["close"])
    end_date = _date_text(recent_history.iloc[-1]["date"])

    return RelatedAssetPerformance(
        key=config.key,
        name=config.name,
        symbol=config.symbol,
        latest_price=latest_price,
        quote_unit=config.quote_unit,
        currency=config.currency,
        one_day_return_pct=_pct_change(latest_price, float(recent_history.iloc[-2]["close"])),
        five_day_return_pct=_pct_change(latest_price, float(recent_history.iloc[-5]["close"])),
        twenty_day_return_pct=_pct_change(latest_price, float(recent_history.iloc[0]["close"])),
        data_source="新浪港股历史行情（AKShare stock_hk_daily）",
        data_status=_close_status(end_date),
        data_timestamp=end_date,
        return_end_date=end_date,
        is_intraday=False,
        returns_complete=True,
    )


def _foreign_future_performance(config: RelatedAssetConfig) -> RelatedAssetPerformance:
    history = _without_system_proxy(lambda: ak.futures_foreign_hist(symbol=config.symbol))

    if history.empty:
        raise ValueError(f"外盘期货历史行情未找到代码: {config.symbol}")

    recent_history = history.tail(20)
    latest_price = float(recent_history.iloc[-1]["close"])
    end_date = _date_text(recent_history.iloc[-1]["date"])

    return RelatedAssetPerformance(
        key=config.key,
        name=config.name,
        symbol=config.symbol,
        latest_price=latest_price,
        quote_unit=config.quote_unit,
        currency=config.currency,
        one_day_return_pct=_pct_change(latest_price, float(recent_history.iloc[-2]["close"])),
        five_day_return_pct=_pct_change(latest_price, float(recent_history.iloc[-5]["close"])),
        twenty_day_return_pct=_pct_change(latest_price, float(recent_history.iloc[0]["close"])),
        data_source="新浪外盘期货历史行情（AKShare futures_foreign_hist）",
        data_status=_close_status(end_date),
        data_timestamp=end_date,
        return_end_date=end_date,
        is_intraday=False,
        returns_complete=True,
    )


def _cn_index_performance(config: RelatedAssetConfig) -> RelatedAssetPerformance:
    cached_result = _cn_index_performance_from_market_overview_cache(config)
    if cached_result is not None:
        return cached_result

    history = _without_system_proxy(lambda: ak.stock_zh_index_daily_tx(symbol=config.symbol))

    if history.empty:
        raise ValueError(f"A 股指数历史行情未找到代码: {config.symbol}")

    recent_history = history.tail(20)
    latest_price = float(recent_history.iloc[-1]["close"])
    end_date = _date_text(recent_history.iloc[-1]["date"])

    return RelatedAssetPerformance(
        key=config.key,
        name=config.name,
        symbol=config.symbol,
        latest_price=latest_price,
        quote_unit=config.quote_unit,
        currency=config.currency,
        one_day_return_pct=_pct_change(latest_price, float(recent_history.iloc[-2]["close"])),
        five_day_return_pct=_pct_change(latest_price, float(recent_history.iloc[-5]["close"])),
        twenty_day_return_pct=_pct_change(latest_price, float(recent_history.iloc[0]["close"])),
        data_source="腾讯指数历史行情（AKShare stock_zh_index_daily_tx）",
        data_status=_close_status(end_date),
        data_timestamp=end_date,
        return_end_date=end_date,
        is_intraday=False,
        returns_complete=True,
    )


def _cn_index_performance_from_market_overview_cache(config: RelatedAssetConfig) -> RelatedAssetPerformance | None:
    overview_config = next(
        (
            item
            for item in market_overview.ASSET_CONFIGS.values()
            if item.provider == "akshare_cn_index_tx" and item.symbol == config.symbol
        ),
        None,
    )
    if overview_config is None:
        return None

    cache = market_overview._load_cache()
    series = market_overview._series_from_cache_for_display(
        overview_config,
        cache,
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    if series is None or not series.success or len(series.bars) < 21:
        return None

    recent_history = series.bars[-21:]
    latest_price = float(recent_history[-1].close)
    end_date = recent_history[-1].date

    return RelatedAssetPerformance(
        key=config.key,
        name=config.name,
        symbol=config.symbol,
        latest_price=latest_price,
        quote_unit=config.quote_unit,
        currency=config.currency,
        one_day_return_pct=_pct_change(latest_price, float(recent_history[-2].close)),
        five_day_return_pct=_pct_change(latest_price, float(recent_history[-5].close)),
        twenty_day_return_pct=_pct_change(latest_price, float(recent_history[0].close)),
        data_source=f"Market Overview 本地缓存（{series.provider}）",
        data_status=_close_status(end_date),
        data_timestamp=end_date,
        return_end_date=end_date,
        is_intraday=False,
        returns_complete=True,
        note="",
    )


def _pct_change(current_value: float, base_value: float) -> float:
    return (current_value - base_value) / base_value * 100


def _date_text(value) -> str:
    return str(value)[:10]


def _close_status(end_date: str) -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    if end_date == today:
        return f"当日最近收盘，日期 {end_date}"
    return f"上一交易日收盘，日期 {end_date}"


def _without_system_proxy(fetch_function):
    original_session = requests.Session
    original_sessions_session = requests.sessions.Session
    original_get = requests.get

    class NoProxySession(original_session):
        def __init__(self):
            super().__init__()
            self.trust_env = False

    def get_with_timeout(*args, **kwargs):
        kwargs.setdefault("timeout", 10)
        return original_get(*args, **kwargs)

    try:
        requests.Session = NoProxySession
        requests.sessions.Session = NoProxySession
        requests.get = get_with_timeout
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return fetch_function()
    finally:
        requests.Session = original_session
        requests.sessions.Session = original_sessions_session
        requests.get = original_get
