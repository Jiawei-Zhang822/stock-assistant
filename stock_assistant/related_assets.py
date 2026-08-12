from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from datetime import datetime
from io import StringIO

import akshare as ak
import requests

from stock_assistant.history import HistoricalData, calculate_market_signals
from stock_assistant.market_data import MarketQuote, get_a_stock_quote
from stock_assistant.market_status import get_a_share_market_status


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

    results = []

    for config in configs:
        try:
            if config.asset_type == "a_stock":
                result = _a_stock_performance(config, core_quote, core_history)
            elif config.asset_type == "hk_stock":
                result = _hk_stock_performance(config)
            elif config.asset_type == "foreign_future":
                result = _foreign_future_performance(config)
            elif config.asset_type == "cn_index":
                result = _cn_index_performance(config)
            else:
                raise ValueError(f"暂不支持的相关资产类型: {config.asset_type}")
        except Exception as error:
            result = RelatedAssetPerformance(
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

        results.append(result)

    return results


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
