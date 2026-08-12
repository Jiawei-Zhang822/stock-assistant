from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from io import StringIO

import akshare as ak
import requests

from stock_assistant.data_source_status import record_failure, record_success, should_skip


COL_CODE = "\u4ee3\u7801"
COL_NAME = "\u540d\u79f0"
COL_LATEST_PRICE = "\u6700\u65b0\u4ef7"
COL_CHANGE_PERCENT = "\u6da8\u8dcc\u5e45"
COL_OPEN_PRICE = "\u4eca\u5f00"
COL_HIGH_PRICE = "\u6700\u9ad8"
COL_LOW_PRICE = "\u6700\u4f4e"
COL_PREVIOUS_CLOSE = "\u6628\u6536"
COL_VOLUME = "\u6210\u4ea4\u91cf"
COL_TURNOVER = "\u6210\u4ea4\u989d"
COL_TURNOVER_RATE = "\u6362\u624b\u7387"


@dataclass
class MarketQuote:
    ticker: str
    name: str
    latest_price: float
    change_percent: float
    open_price: float
    high_price: float
    low_price: float
    previous_close: float
    volume_shares: float
    turnover_cny: float
    turnover_rate_pct: float
    data_source: str
    raw_volume: float
    raw_volume_unit: str
    raw_turnover: float
    raw_turnover_unit: str
    raw_turnover_rate: float
    raw_turnover_rate_unit: str
    note: str = ""


def get_a_stock_quote(ticker: str) -> MarketQuote:
    normalized_ticker = ticker.strip()
    stock_code = _to_prefixed_a_stock_code(normalized_ticker)
    errors = []

    if not should_skip("tencent_realtime"):
        try:
            quote = _get_a_stock_quote_from_tencent_direct(stock_code)
            record_success("tencent_realtime")
            return quote
        except Exception as error:
            record_failure("tencent_realtime", error)
            errors.append(f"腾讯实时行情失败: {_describe_error(error)}")

    if not should_skip("eastmoney_realtime"):
        try:
            quote = _get_a_stock_quote_from_eastmoney(normalized_ticker)
            record_success("eastmoney_realtime")
            return quote
        except Exception as error:
            record_failure("eastmoney_realtime", error)
            errors.append(f"东方财富实时行情失败: {_describe_error(error)}")

    raise RuntimeError(f"实时行情获取失败；{'；'.join(errors)}")


def _get_a_stock_quote_from_eastmoney(ticker: str) -> MarketQuote:
    market_data = _without_system_proxy(ak.stock_zh_a_spot_em)
    matched_rows = market_data[market_data[COL_CODE].astype(str) == ticker]

    if matched_rows.empty:
        raise ValueError(f"东方财富接口未找到 A 股证券代码: {ticker}")

    row = matched_rows.iloc[0]
    raw_volume_hands = float(row[COL_VOLUME])
    raw_turnover_cny = float(row[COL_TURNOVER])
    raw_turnover_rate_pct = float(row[COL_TURNOVER_RATE])

    return MarketQuote(
        ticker=str(row[COL_CODE]),
        name=str(row[COL_NAME]),
        latest_price=float(row[COL_LATEST_PRICE]),
        change_percent=float(row[COL_CHANGE_PERCENT]),
        open_price=float(row[COL_OPEN_PRICE]),
        high_price=float(row[COL_HIGH_PRICE]),
        low_price=float(row[COL_LOW_PRICE]),
        previous_close=float(row[COL_PREVIOUS_CLOSE]),
        # Eastmoney's A-share spot volume is in hands; 1 hand = 100 shares.
        volume_shares=raw_volume_hands * 100,
        turnover_cny=raw_turnover_cny,
        turnover_rate_pct=raw_turnover_rate_pct,
        data_source="AKShare Eastmoney stock_zh_a_spot_em",
        raw_volume=raw_volume_hands,
        raw_volume_unit="hands",
        raw_turnover=raw_turnover_cny,
        raw_turnover_unit="CNY",
        raw_turnover_rate=raw_turnover_rate_pct,
        raw_turnover_rate_unit="%",
    )


def _get_a_stock_quote_from_tencent_direct(
    stock_code: str,
) -> MarketQuote:
    url = f"https://qt.gtimg.cn/q={stock_code}"
    session = requests.Session()
    session.trust_env = False
    response = session.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()

    fields = response.text.split('"')[1].split("~")
    amount_text = fields[35].split("/")[-1]
    raw_volume_hands = float(fields[36])
    raw_turnover_cny = float(amount_text)
    raw_turnover_rate_pct = float(fields[38])

    return MarketQuote(
        ticker=stock_code,
        name=fields[1],
        latest_price=float(fields[3]),
        change_percent=float(fields[32]),
        open_price=float(fields[5]),
        high_price=float(fields[33]),
        low_price=float(fields[34]),
        previous_close=float(fields[4]),
        # Tencent direct quote volume is in hands; 1 hand = 100 shares.
        volume_shares=raw_volume_hands * 100,
        turnover_cny=raw_turnover_cny,
        turnover_rate_pct=raw_turnover_rate_pct,
        data_source="Tencent direct quote API",
        raw_volume=raw_volume_hands,
        raw_volume_unit="hands",
        raw_turnover=raw_turnover_cny,
        raw_turnover_unit="CNY",
        raw_turnover_rate=raw_turnover_rate_pct,
        raw_turnover_rate_unit="%",
    )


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


def _describe_error(error: Exception) -> str:
    error_text = str(error)

    if "RemoteDisconnected" in error_text or "Connection aborted" in error_text:
        return "连接被远端断开，当前网络环境无法稳定访问该行情接口"

    if "Can not decode value starting with character '<'" in error_text:
        return "接口返回了网页内容，AKShare 无法按行情数据格式解析"

    return "实时行情接口返回异常"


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
