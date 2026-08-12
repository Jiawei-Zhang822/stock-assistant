from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from datetime import datetime, time
from io import StringIO

import akshare as ak
import requests

from stock_assistant.data_source_status import record_failure, record_success, should_skip


COL_DATE = "\u65e5\u671f"
COL_CODE = "\u80a1\u7968\u4ee3\u7801"
COL_OPEN = "\u5f00\u76d8"
COL_CLOSE = "\u6536\u76d8"
COL_HIGH = "\u6700\u9ad8"
COL_LOW = "\u6700\u4f4e"
COL_VOLUME = "\u6210\u4ea4\u91cf"
COL_TURNOVER = "\u6210\u4ea4\u989d"
COL_TURNOVER_RATE = "\u6362\u624b\u7387"


@dataclass
class HistoricalBar:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume_shares: float
    turnover_cny: float | None
    turnover_rate_pct: float | None


@dataclass
class HistoricalData:
    bars: list[HistoricalBar]
    data_source: str
    note: str
    raw_fields: list[str]


@dataclass
class MarketSignals:
    one_day_change_pct: float
    five_day_change_pct: float
    twenty_day_change_pct: float
    quote_date: str
    history_latest_date: str
    analysis_as_of_date: str
    return_base_date_1d: str
    return_base_date_5d: str
    return_base_date_20d: str
    twenty_day_high: float
    twenty_day_low: float
    distance_from_twenty_day_high_pct: float
    distance_from_twenty_day_low_pct: float
    five_day_avg_volume_shares: float
    twenty_day_avg_volume_shares: float
    volume_vs_twenty_day_avg: float
    five_day_avg_turnover_cny: float | None
    twenty_day_avg_turnover_cny: float | None
    is_near_twenty_day_high: bool
    is_near_twenty_day_low: bool
    is_twenty_day_new_high: bool
    is_twenty_day_new_low: bool
    consecutive_up_days: int
    consecutive_down_days: int
    intraday_amplitude_pct: float
    history_data_source: str
    history_note: str = ""


def get_a_stock_history(ticker: str, trading_days: int = 120) -> HistoricalData:
    normalized_ticker = ticker.strip()
    errors = []

    if not should_skip("tencent_history"):
        try:
            history_data = _get_history_from_tencent(normalized_ticker, trading_days)
            record_success("tencent_history")
            return history_data
        except Exception as error:
            record_failure("tencent_history", error)
            errors.append(f"腾讯历史行情失败: {_describe_error(error)}")

    if not should_skip("eastmoney_history"):
        try:
            history_data = _get_history_from_eastmoney(normalized_ticker, trading_days)
            record_success("eastmoney_history")
            return history_data
        except Exception as error:
            record_failure("eastmoney_history", error)
            errors.append(f"东方财富历史行情失败: {_describe_error(error)}")

    raise RuntimeError(f"历史行情获取失败；{'；'.join(errors)}")


def calculate_market_signals(quote, history_data: HistoricalData) -> MarketSignals:
    completed_bars, completion_note = _completed_history_bars(history_data.bars)

    if len(completed_bars) < 21:
        raise ValueError("历史行情获取失败，可用的已完成交易日少于 21 个，无法计算近期比较指标")

    (
        signal_bars,
        quote_date,
        history_latest_date,
        reconciliation_note,
    ) = _reconcile_signal_bars(quote, completed_bars)

    if len(signal_bars) < 21:
        raise ValueError("历史行情获取失败，可用的已完成交易日少于 21 个，无法计算近期比较指标")

    latest_bar = signal_bars[-1]
    previous_bar = signal_bars[-2]
    five_day_base_bar = signal_bars[-6]
    twenty_day_base_bar = signal_bars[-21]
    last_20_bars = signal_bars[-20:]
    last_5_bars = signal_bars[-5:]
    previous_20_bars = signal_bars[-21:-1]

    latest_price = latest_bar.close
    previous_close = previous_bar.close
    five_day_base_close = five_day_base_bar.close
    twenty_day_base_close = twenty_day_base_bar.close
    twenty_day_high = max(bar.high for bar in last_20_bars)
    twenty_day_low = min(bar.low for bar in last_20_bars)
    five_day_avg_volume = _average(bar.volume_shares for bar in last_5_bars)
    twenty_day_avg_volume = _average(bar.volume_shares for bar in previous_20_bars)
    five_day_avg_turnover = _average_optional(bar.turnover_cny for bar in last_5_bars)
    twenty_day_avg_turnover = _average_optional(bar.turnover_cny for bar in previous_20_bars)

    history_note = history_data.note
    for note in (completion_note, reconciliation_note):
        if note:
            history_note = f"{history_note}；{note}" if history_note else note

    return MarketSignals(
        one_day_change_pct=_pct_change(latest_price, previous_close),
        five_day_change_pct=_pct_change(latest_price, five_day_base_close),
        twenty_day_change_pct=_pct_change(latest_price, twenty_day_base_close),
        quote_date=quote_date,
        history_latest_date=history_latest_date,
        analysis_as_of_date=latest_bar.date,
        return_base_date_1d=previous_bar.date,
        return_base_date_5d=five_day_base_bar.date,
        return_base_date_20d=twenty_day_base_bar.date,
        twenty_day_high=twenty_day_high,
        twenty_day_low=twenty_day_low,
        distance_from_twenty_day_high_pct=_pct_change(latest_price, twenty_day_high),
        distance_from_twenty_day_low_pct=_pct_change(latest_price, twenty_day_low),
        five_day_avg_volume_shares=five_day_avg_volume,
        twenty_day_avg_volume_shares=twenty_day_avg_volume,
        volume_vs_twenty_day_avg=quote.volume_shares / twenty_day_avg_volume,
        five_day_avg_turnover_cny=five_day_avg_turnover,
        twenty_day_avg_turnover_cny=twenty_day_avg_turnover,
        is_near_twenty_day_high=latest_price >= twenty_day_high * 0.98,
        is_near_twenty_day_low=latest_price <= twenty_day_low * 1.02,
        is_twenty_day_new_high=quote.high_price >= twenty_day_high,
        is_twenty_day_new_low=quote.low_price <= twenty_day_low,
        consecutive_up_days=_count_consecutive_days(signal_bars, "up"),
        consecutive_down_days=_count_consecutive_days(signal_bars, "down"),
        intraday_amplitude_pct=(quote.high_price - quote.low_price) / quote.previous_close * 100,
        history_data_source=history_data.data_source,
        history_note=history_note,
    )


def _get_history_from_eastmoney(ticker: str, trading_days: int) -> HistoricalData:
    raw_data = _without_system_proxy(
        lambda: ak.stock_zh_a_hist(
            symbol=ticker,
            period="daily",
            adjust="",
            timeout=10,
        )
    )

    if raw_data.empty:
        raise ValueError(f"东方财富历史行情未找到 A 股证券代码: {ticker}")

    bars = []
    for _, row in raw_data.tail(trading_days).iterrows():
        raw_volume_hands = float(row[COL_VOLUME])
        bars.append(
            HistoricalBar(
                date=_date_text(row[COL_DATE]),
                open=float(row[COL_OPEN]),
                high=float(row[COL_HIGH]),
                low=float(row[COL_LOW]),
                close=float(row[COL_CLOSE]),
                # 东方财富历史日线成交量单位是“手”，统一转换成“股”。
                volume_shares=raw_volume_hands * 100,
                turnover_cny=float(row[COL_TURNOVER]),
                turnover_rate_pct=float(row[COL_TURNOVER_RATE]),
            )
        )

    return HistoricalData(
        bars=bars,
        data_source="东方财富历史行情（AKShare stock_zh_a_hist）",
        note="",
        raw_fields=list(raw_data.columns),
    )


def _get_history_from_tencent(
    ticker: str,
    trading_days: int,
) -> HistoricalData:
    stock_code = _to_prefixed_a_stock_code(ticker)
    raw_data = _without_system_proxy(
        lambda: ak.stock_zh_a_hist_tx(
            symbol=stock_code,
            adjust="",
            timeout=10,
        )
    )

    if raw_data.empty:
        raise ValueError(f"腾讯历史行情未找到 A 股证券代码: {stock_code}")

    bars = []
    for _, row in raw_data.tail(trading_days).iterrows():
        akshare_volume_shares = float(row["volume"])
        akshare_amount_cny = float(row["amount"])
        bars.append(
            HistoricalBar(
                date=_date_text(row["date"]),
                open=float(row["open"]),
                high=float(row["high"]),
                low=float(row["low"]),
                close=float(row["close"]),
                # AKShare stock_zh_a_hist_tx returns volume already normalized to shares.
                volume_shares=akshare_volume_shares,
                # AKShare stock_zh_a_hist_tx returns amount already normalized to CNY.
                turnover_cny=akshare_amount_cny,
                # The Tencent DataFrame does not name turnover as a percent field clearly enough.
                turnover_rate_pct=None,
            )
        )

    return HistoricalData(
        bars=bars,
        data_source="腾讯历史行情（AKShare stock_zh_a_hist_tx）",
        note="",
        raw_fields=list(raw_data.columns),
    )


def _completed_history_bars(history_bars: list[HistoricalBar]) -> tuple[list[HistoricalBar], str]:
    if not history_bars:
        return [], ""

    latest_bar = history_bars[-1]
    today_text = datetime.now().strftime("%Y-%m-%d")

    if latest_bar.date == today_text and datetime.now().time() < time(15, 0):
        return (
            history_bars[:-1],
            "历史日线中包含今天的盘中数据；由于尚未收盘，计算近期比较指标时已排除今天这根日线。",
        )

    return history_bars, ""


def _reconcile_signal_bars(quote, completed_bars: list[HistoricalBar]) -> tuple[list[HistoricalBar], str, str, str]:
    history_latest_date = completed_bars[-1].date
    market_status = _current_market_status()
    today_text = datetime.now().strftime("%Y-%m-%d")

    if market_status == "交易中":
        return (
            completed_bars,
            today_text,
            history_latest_date,
            "当前为盘中行情；1日/5日/20日收益仍以最近一个完整历史收盘日为端点，未把盘中价格写成正式历史收盘价。",
        )

    if history_latest_date == today_text:
        return completed_bars, today_text, history_latest_date, ""

    if _can_append_quote_close(quote, completed_bars[-1]):
        reconciled_bars = [
            *completed_bars,
            HistoricalBar(
                date=today_text,
                open=quote.open_price,
                high=quote.high_price,
                low=quote.low_price,
                close=quote.latest_price,
                volume_shares=quote.volume_shares,
                turnover_cny=quote.turnover_cny,
                turnover_rate_pct=quote.turnover_rate_pct,
            ),
        ]
        return (
            reconciled_bars,
            today_text,
            history_latest_date,
            "历史日线尚未更新到今日；已用收盘后的实时行情在内存中补齐今日完整日线用于本次分析，未写入历史缓存。",
        )

    return (
        completed_bars,
        "无法可靠确认",
        history_latest_date,
        "实时行情与历史日线日期未对齐，且无法安全用实时行情补齐完整日线；本次收益指标以历史最新完整日线为端点。",
    )


def _current_market_status() -> str:
    if time(9, 30) <= datetime.now().time() < time(15, 0):
        return "交易中"

    return "已收盘"


def _can_append_quote_close(quote, latest_history_bar: HistoricalBar) -> bool:
    return (
        quote.latest_price > 0
        and quote.open_price > 0
        and quote.high_price >= max(quote.open_price, quote.latest_price, quote.low_price)
        and quote.low_price <= min(quote.open_price, quote.latest_price, quote.high_price)
        and quote.volume_shares > 0
        and _nearly_equal(quote.previous_close, latest_history_bar.close)
    )


def _nearly_equal(left: float, right: float, tolerance: float = 0.01) -> bool:
    return abs(left - right) <= tolerance


def _pct_change(current_value: float, base_value: float) -> float:
    return (current_value - base_value) / base_value * 100


def _average(values) -> float:
    values = list(values)
    return sum(values) / len(values)


def _average_optional(values) -> float | None:
    values = list(values)
    if any(value is None for value in values):
        return None

    return sum(values) / len(values)


def _count_consecutive_days(history_bars: list[HistoricalBar], direction: str) -> int:
    count = 0

    for bar in reversed(history_bars):
        if direction == "up" and bar.close > bar.open:
            count += 1
        elif direction == "down" and bar.close < bar.open:
            count += 1
        else:
            break

    return count


def _to_prefixed_a_stock_code(ticker: str) -> str:
    if ticker.startswith(("sh", "sz", "bj")):
        return ticker

    if ticker.startswith("6"):
        return f"sh{ticker}"

    if ticker.startswith(("0", "3")):
        return f"sz{ticker}"

    if ticker.startswith(("4", "8")):
        return f"bj{ticker}"

    return ticker


def _date_text(value) -> str:
    return str(value)[:10]


def _describe_error(error: Exception) -> str:
    error_text = str(error)

    if "RemoteDisconnected" in error_text or "Connection aborted" in error_text:
        return "连接被远端断开"

    if "timed out" in error_text or "Read timed out" in error_text:
        return "请求超时"

    if "Can not decode value starting with character '<'" in error_text:
        return "接口返回了网页内容，无法按行情数据解析"

    return f"{type(error).__name__}: {error}"


def _without_system_proxy(fetch_function):
    original_session = requests.Session
    original_sessions_session = requests.sessions.Session

    class NoProxySession(original_session):
        def __init__(self):
            super().__init__()
            self.trust_env = False

    try:
        requests.Session = NoProxySession
        requests.sessions.Session = NoProxySession
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return fetch_function()
    finally:
        requests.Session = original_session
        requests.sessions.Session = original_sessions_session
