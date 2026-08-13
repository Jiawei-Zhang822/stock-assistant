from datetime import datetime
from html import escape
import importlib

import altair as alt
import pandas as pd
import streamlit as st

from stock_assistant.analysis import analyze_decision
from stock_assistant.comparison import compare_related_assets
from stock_assistant.events import fetch_recent_important_events_cache_first
from stock_assistant.history import calculate_market_signals, get_a_stock_history
from stock_assistant.market_data import get_a_stock_quote
import stock_assistant.market_overview as market_overview
from stock_assistant.market_status import get_a_share_market_status
from stock_assistant.price_levels import analyze_price_levels
from stock_assistant.profiles import ANALYSIS_PROFILES, get_analysis_profile
from stock_assistant.related_assets import get_related_asset_performances

if not all(
    hasattr(market_overview, name)
    for name in ("get_market_overview_snapshot_cache_first", "get_market_overview_snapshot_live")
):
    market_overview = importlib.reload(market_overview)

YieldMetrics = market_overview.YieldMetrics


DATA_MODEL_VERSION = "related-asset-performance-v3"
EVENT_MODEL_VERSION = "event-relevance-v7-content-cleaning"


st.set_page_config(
    page_title="个人股票研究助手",
    page_icon="📈",
    layout="wide",
)

TOP_QUOTE_METRIC_CSS = """
<style>
.st-key-top_quote_metrics [data-testid="stMetricValue"] {
    font-size: 1.6rem;
}
</style>
"""

st.markdown(TOP_QUOTE_METRIC_CSS, unsafe_allow_html=True)

ASSET_RESEARCH_CSS = """
<style>
.asset-history-panel {
    margin-top: 0.15rem;
}
.asset-history-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: baseline;
    column-gap: 16px;
    margin-bottom: 9px;
}
.asset-history-label,
.related-benchmark-label {
    color: rgba(128, 128, 128, 0.95);
    font-size: 15px;
    font-weight: 500;
    line-height: 1.35;
}
.asset-history-value,
.asset-volume-value {
    color: inherit;
    font-size: 23px;
    font-weight: 600;
    line-height: 1.2;
    text-align: right;
    white-space: nowrap;
}
.asset-volume-title {
    font-size: 16px;
    font-weight: 600;
    line-height: 1.35;
    margin: 0 0 12px 0;
}
.asset-volume-status {
    font-size: 21px;
    font-weight: 600;
    line-height: 1.25;
    text-align: right;
    white-space: nowrap;
}
.asset-history-note,
.related-note {
    color: rgba(90, 90, 90, 0.95);
    font-size: 14px;
    font-weight: 400;
    line-height: 1.45;
    margin: 8px 0 0 0;
}
.asset-history-divider {
    border-top: 1px solid rgba(128, 128, 128, 0.22);
    margin: 16px 0;
}
.related-benchmark-status {
    font-size: 22px;
    font-weight: 500;
    line-height: 1.3;
    margin-bottom: 0.25rem;
}
</style>
"""

st.markdown(ASSET_RESEARCH_CSS, unsafe_allow_html=True)

MARKET_OVERVIEW_CSS = """
<style>
.mo-card {
    border: 1px solid rgba(128, 128, 128, 0.25);
    border-radius: 8px;
    padding: 1.1rem 1.2rem;
    margin-bottom: 0.85rem;
}
.mo-name {
    font-size: 1.1rem;
    font-weight: 600;
    margin-bottom: 0.35rem;
}
.mo-current {
    font-size: 2.15rem;
    font-weight: 700;
    line-height: 1.15;
    margin: 0.2rem 0 0.45rem 0;
}
.mo-cross-current {
    font-size: 2.05rem;
    font-weight: 700;
    line-height: 1.15;
    margin: 0.2rem 0 0.45rem 0;
}
.mo-one-day {
    font-size: 1.25rem;
    font-weight: 600;
    margin-bottom: 0.5rem;
}
.mo-secondary {
    font-size: 1.05rem;
    font-weight: 500;
    line-height: 1.65;
    color: inherit;
}
.mo-muted {
    color: rgba(128, 128, 128, 0.95);
    font-size: 1rem;
    font-weight: 500;
    line-height: 1.55;
}
.mo-date {
    color: rgba(128, 128, 128, 0.9);
    font-size: 0.95rem;
    line-height: 1.5;
    margin-top: 0.35rem;
}
.mo-mini-row {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.7rem;
    margin: 0.45rem 0 0.55rem 0;
}
.mo-mini-metric {
    min-width: 0;
}
.mo-mini-label {
    font-size: 0.92rem;
    color: rgba(128, 128, 128, 0.95);
    line-height: 1.25;
}
.mo-mini-value {
    font-size: 1.1rem;
    font-weight: 500;
    line-height: 1.35;
}
.mo-ytd-row {
    display: flex;
    flex-wrap: wrap;
    gap: 1.2rem;
    margin-top: 0.2rem;
}
.mo-ytd-item {
    font-size: 1.05rem;
    font-weight: 500;
    line-height: 1.45;
}
.mo-ytd-label {
    color: rgba(128, 128, 128, 0.95);
    margin-right: 0.25rem;
}
.mo-region-title {
    font-size: 1.15rem;
    font-weight: 600;
    margin-bottom: 0.25rem;
}
.mo-benchmark {
    font-size: 0.95rem;
    color: inherit;
    margin-bottom: 0.55rem;
}
.mo-structure-row {
    border-top: 1px solid rgba(128, 128, 128, 0.18);
    padding: 0.75rem 0 0.7rem 0;
}
.mo-structure-asset {
    font-size: 1.05rem;
    font-weight: 600;
    margin-bottom: 0.25rem;
}
.mo-structure-status {
    font-size: 0.95rem;
    font-weight: 500;
    margin-bottom: 0.45rem;
}
.mo-structure-metrics {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 0.55rem;
}
.mo-relative-label {
    font-size: 0.9rem;
    color: rgba(128, 128, 128, 0.95);
    line-height: 1.25;
}
.mo-relative-value {
    font-size: 1.08rem;
    font-weight: 600;
    line-height: 1.35;
}
.mo-structure-unavailable {
    font-size: 0.96rem;
    color: rgba(128, 128, 128, 0.95);
    line-height: 1.5;
}
.mo-structure-note {
    font-size: 1.06rem;
    color: rgba(80, 80, 80, 0.96);
    line-height: 1.55;
    margin-top: 0.8rem;
    padding-top: 0.65rem;
    border-top: 1px solid rgba(128, 128, 128, 0.18);
}
.mo-structure-note-title {
    font-size: 0.95rem;
    font-weight: 600;
    margin-bottom: 0.25rem;
}
.mo-section-gap {
    margin-top: 0.35rem;
}
.mo-positive {
    color: #15803d;
}
.mo-negative {
    color: #b91c1c;
}
.mo-neutral {
    color: rgba(128, 128, 128, 0.95);
}
.mo-market-card,
.mo-cross-card {
    border: 1px solid rgba(128, 128, 128, 0.25);
    border-radius: 8px;
    padding: 18px 20px;
    margin-bottom: 12px;
}
.mo-market-name,
.mo-cross-name {
    font-size: 18px;
    font-weight: 600;
    line-height: 1.25;
    margin: 0 0 10px 0;
}
.mo-market-current {
    font-size: 34px;
    font-weight: 700;
    line-height: 1.05;
    margin: 0 0 6px 0;
}
.mo-cross-current {
    font-size: 32px;
    font-weight: 700;
    line-height: 1.05;
    margin: 0 0 14px 0;
}
.mo-market-one-day {
    font-size: 20px;
    font-weight: 600;
    line-height: 1.2;
    margin: 0 0 14px 0;
}
.mo-market-period-grid,
.mo-cross-periods {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 12px;
    margin: 0 0 12px 0;
}
.mo-market-ytd-grid {
    display: grid;
    grid-template-columns: repeat(2, 1fr);
    gap: 12px;
    margin: 0 0 10px 0;
}
.mo-market-period-item,
.mo-cross-period-item {
    min-width: 0;
}
.mo-market-period-label,
.mo-cross-period-label {
    color: rgba(128, 128, 128, 0.95);
    font-size: 14px;
    line-height: 1.25;
    margin: 0 0 3px 0;
}
.mo-market-period-value,
.mo-cross-period-value {
    font-size: 18px;
    font-weight: 600;
    line-height: 1.25;
}
.mo-market-ytd-value {
    font-size: 17px;
    font-weight: 500;
    line-height: 1.25;
}
.mo-market-date,
.mo-cross-date {
    color: rgba(128, 128, 128, 0.95);
    font-size: 14px;
    line-height: 1.35;
    margin: 0;
}
.mo-cross-date-stale {
    font-size: 15px;
    font-weight: 500;
}
</style>
"""


def format_pct(value):
    if value is None:
        return "暂无可靠数据"
    return f"{value:+.2f}%"


def format_amount_cny(value):
    if value is None:
        return "暂无可靠数据"
    if abs(value) >= 100_000_000:
        return f"{value / 100_000_000:.2f} 亿元"
    if abs(value) >= 10_000:
        return f"{value / 10_000:.2f} 万元"
    return f"{value:.2f} 元"


def format_volume_shares(value):
    if value is None:
        return "暂无可靠数据"
    if abs(value) >= 100_000_000:
        return f"{value / 100_000_000:.2f} 亿股"
    if abs(value) >= 10_000:
        return f"{value / 10_000:.2f} 万股"
    return f"{value:.0f} 股"


def format_loaded_time_hm(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").strftime("%H:%M")
    except (TypeError, ValueError):
        return datetime.now().strftime("%H:%M")


def format_related_data_status(asset):
    if asset.data_status == "失败":
        return "失败"
    if asset.is_intraday:
        return "实时"
    if asset.data_status == "当日收盘":
        return "当日收盘"
    if "当日最近" in asset.data_status:
        return "当日最近"
    if asset.return_end_date and asset.return_end_date != "暂无可靠数据":
        try:
            end_date = datetime.strptime(asset.return_end_date, "%Y-%m-%d")
            return f"{end_date.month}/{end_date.day}收盘"
        except ValueError:
            pass
    return asset.data_status.split("，")[0]


def format_comparison_scope(comparison, related_assets, profile):
    if comparison is None:
        return "比较口径：数据暂不可用。"

    by_key = {asset.key: asset for asset in related_assets}
    comparable_names = []
    excluded_names = []

    for asset in related_assets:
        if asset.key == profile.core_asset_key:
            continue
        note = comparison.comparability_notes.get(asset.key, "")
        if note == "时间口径一致" and comparison.relative_returns.get(asset.key) is not None:
            comparable_names.append(asset.name)
        elif note:
            excluded_names.append(asset.name)

    message = (
        "比较口径：只有收益截止日期一致的数据才进行相对表现比较；"
        "时间口径不一致的相关资产仍展示自身表现，但暂不参与同期比较。"
    )
    if comparable_names:
        message += f" 当前可比较：{'、'.join(comparable_names)}。"
    if excluded_names:
        message += f" 暂不参与同期比较：{'、'.join(excluded_names)}。"
    if not comparable_names and not excluded_names and by_key:
        message += " 当前暂无可用于同期比较的相关资产。"
    return message


def format_driver(driver, profile):
    names = {
        "company_specific": "公司自身事件驱动",
        "market_beta": "整体市场 Beta",
        "mixed": "多因素共同驱动",
        "unclear": "暂未确认",
    }
    names.update({asset.key: f"{asset.name}因素" for asset in profile.related_assets})
    return names.get(driver, driver)


def format_trend(status):
    names = {
        "strong": "偏强",
        "neutral": "中性",
        "weakening": "转弱",
        "short_term_weak_mid_intact": "短期明显转弱，中期结构尚未完全破坏",
        "short_and_mid_weak": "短中期同步转弱",
        "short_term_repair": "短期修复",
        "medium_strong": "中期偏强",
        "mixed": "短中期信号混合",
    }
    return names.get(status, status)


def format_key_position(status):
    names = {
        "below_first_support": "跌破第一支撑区",
        "inside_first_support": "位于第一支撑区内，支撑有效性待确认",
        "near_first_support": "接近第一支撑区，支撑有效性待确认",
        "above_first_resistance": "站上第一压力区，等待确认",
        "inside_first_resistance": "位于第一压力区内",
        "near_first_resistance": "接近第一压力区",
        "middle_area": "位于中间区域",
    }
    return names.get(status, status)


def render_decision_text(label, value):
    st.caption(label)
    st.markdown(f"**{value}**")


def asset_history_row(label, value, value_class="asset-history-value"):
    return (
        '<div class="asset-history-row">'
        f'<div class="asset-history-label">{escape(label)}</div>'
        f'<div class="{escape(value_class)}">{escape(value)}</div>'
        "</div>"
    )


def render_related_note(text):
    if text:
        st.html(f'<div class="related-note">{escape(text)}</div>')


def render_related_benchmark(label, value):
    st.html(
        (
            '<div class="related-benchmark">'
            f'<div class="related-benchmark-label">{escape(label)}</div>'
            f'<div class="related-benchmark-status">{escape(value)}</div>'
            "</div>"
        )
    )


def format_event_type(event_type):
    names = {
        "earnings": "财报/业绩",
        "production_cost": "产量/成本",
        "acquisition_asset": "并购/资产",
        "mine_operation": "矿山运营",
        "country_policy": "资源国政策",
        "dividend_financing": "分红/融资",
        "regulatory_legal": "监管/法律",
        "other": "其他重大事项",
    }
    return names.get(event_type, event_type)


@st.cache_data(ttl=45, show_spinner=False)
def load_quote(ticker):
    return get_a_stock_quote(ticker), datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@st.cache_data(ttl=1800, show_spinner=False)
def load_history(ticker):
    return get_a_stock_history(ticker, trading_days=120)


@st.cache_data(ttl=180, show_spinner=False)
def load_related_assets(ticker, data_model_version):
    profile = get_analysis_profile(ticker)
    quote, _ = load_quote(ticker)
    history_data = load_history(ticker)
    return get_related_asset_performances(
        quote,
        history_data,
        configs=profile.related_assets,
    )


@st.cache_data(ttl=1800, show_spinner=False)
def load_events(ticker, event_model_version):
    profile = get_analysis_profile(ticker)
    return fetch_recent_important_events_cache_first(
        core_ticker=profile.ticker,
        days=profile.company_event_days,
        limit=3,
        profile=profile,
    )


@st.cache_data(ttl=600, show_spinner=False)
def load_market_overview_snapshot():
    return market_overview.get_market_overview_snapshot_cache_first()


@st.cache_data(ttl=600, show_spinner=False)
def refresh_market_overview_snapshot():
    return market_overview.get_market_overview_snapshot_live()


def history_to_dataframe(history_data):
    rows = [
        {
            "date": bar.date,
            "open": bar.open,
            "high": bar.high,
            "low": bar.low,
            "close": bar.close,
            "volume_shares": bar.volume_shares,
        }
        for bar in history_data.bars
    ]
    frame = pd.DataFrame(rows)
    frame["date"] = pd.to_datetime(frame["date"])
    return frame


def price_chart(history_data, price_levels, quote):
    frame = history_to_dataframe(history_data)
    current_date = pd.Timestamp(datetime.now().date())
    label_date = max(frame["date"].max(), current_date)
    zone_values = []
    visible_zones = price_levels.resistance_zones[:1] + price_levels.support_zones[:1]
    for zone in visible_zones:
        zone_values.extend([zone.lower, zone.upper])
    if price_levels.twenty_day_vwap is not None:
        zone_values.append(price_levels.twenty_day_vwap)
    zone_values.append(quote.latest_price)
    min_price = min([frame["low"].min(), *zone_values])
    max_price = max([frame["high"].max(), *zone_values])
    padding = (max_price - min_price) * 0.05
    y_scale = alt.Scale(domain=[min_price - padding, max_price + padding], zero=False)
    x_encoding = alt.X("date:T", title=None, axis=alt.Axis(labels=False, ticks=False))
    base = alt.Chart(frame).encode(x=x_encoding)

    close_line = base.mark_line(color="#2563eb", strokeWidth=2, clip=True).encode(
        y=alt.Y("close:Q", title="收盘价", scale=y_scale),
        tooltip=[
            alt.Tooltip("date:T", title="日期"),
            alt.Tooltip("close:Q", title="收盘价", format=".2f"),
            alt.Tooltip("high:Q", title="最高", format=".2f"),
            alt.Tooltip("low:Q", title="最低", format=".2f"),
        ],
    )

    layers = [close_line]

    band_rows = []
    for zone in price_levels.resistance_zones[:1]:
        band_rows.append(
            {
                "start": frame["date"].min(),
                "end": label_date,
                "lower": zone.lower,
                "upper": zone.upper,
                "zone": "第一压力区",
            }
        )
    for zone in price_levels.support_zones[:1]:
        band_rows.append(
            {
                "start": frame["date"].min(),
                "end": label_date,
                "lower": zone.lower,
                "upper": zone.upper,
                "zone": "第一支撑区",
            }
        )

    if band_rows:
        band_frame = pd.DataFrame(band_rows)
        layers.append(
            alt.Chart(band_frame)
            .mark_rect()
            .encode(
                x=alt.X("start:T"),
                x2="end:T",
                y=alt.Y("lower:Q", scale=y_scale),
                y2="upper:Q",
                color=alt.Color(
                    "zone:N",
                    scale=alt.Scale(
                        domain=["第一压力区", "第一支撑区"],
                        range=["#dc2626", "#16a34a"],
                    ),
                    legend=None,
                ),
                opacity=alt.value(0.1),
                tooltip=[
                    alt.Tooltip("zone:N", title="区间"),
                    alt.Tooltip("lower:Q", title="下沿", format=".2f"),
                    alt.Tooltip("upper:Q", title="上沿", format=".2f"),
                ],
            )
        )

    if price_levels.twenty_day_vwap is not None:
        vwap_frame = pd.DataFrame(
            {
                "price": [price_levels.twenty_day_vwap],
                "date": [frame["date"].min()],
                "label": [f"20D VWAP {price_levels.twenty_day_vwap:.2f}"],
            }
        )
        layers.append(
            alt.Chart(vwap_frame)
            .mark_rule(color="#f59e0b", strokeDash=[4, 3], strokeWidth=1.5)
            .encode(y=alt.Y("price:Q", scale=y_scale))
        )
        layers.append(
            alt.Chart(vwap_frame)
            .mark_text(align="left", dx=8, dy=12, fontSize=11, fontWeight=500, color="#d97706")
            .encode(x=alt.X("date:T"), y=alt.Y("price:Q", scale=y_scale), text="label:N")
        )

    current_frame = pd.DataFrame(
        {
            "date": [current_date],
            "price": [quote.latest_price],
            "label": [f"当前 {quote.latest_price:.2f}"],
        }
    )
    layers.append(
        alt.Chart(current_frame)
        .mark_point(filled=True, size=80, color="#2563eb")
        .encode(x=alt.X("date:T"), y=alt.Y("price:Q", scale=y_scale))
    )
    layers.append(
        alt.Chart(current_frame)
        .mark_text(align="left", dx=8, dy=-10, fontSize=11, fontWeight=600, color="#1d4ed8")
        .encode(x=alt.X("date:T"), y=alt.Y("price:Q", scale=y_scale), text="label:N")
    )

    return alt.layer(*layers).resolve_scale(color="independent").properties(height=320)


def volume_chart(history_data, quote, signals, market_status):
    frame = history_to_dataframe(history_data)
    current_date = pd.Timestamp(datetime.now().date())
    label_date = max(frame["date"].max(), current_date)
    x_encoding = alt.X("date:T", title="日期")
    volume_axis = alt.Axis(
        labelExpr=(
            "datum.value >= 100000000 ? format(datum.value / 100000000, '.1f') + '亿' : "
            "datum.value >= 10000 ? format(datum.value / 10000, '.0f') + '万' : "
            "format(datum.value, ',.0f')"
        )
    )
    historical_bars = (
        alt.Chart(frame)
        .mark_bar(color="#64748b", opacity=0.72)
        .encode(
            x=x_encoding,
            y=alt.Y("volume_shares:Q", title="成交量", axis=volume_axis),
            tooltip=[
                alt.Tooltip("date:T", title="日期"),
                alt.Tooltip("volume_shares:Q", title="成交量（股）", format=",.0f"),
            ],
        )
    )
    layers = [historical_bars]

    avg_frame = pd.DataFrame(
        {
            "volume": [signals.twenty_day_avg_volume_shares],
            "date": [frame["date"].min()],
            "label": [f"20D均量 {format_volume_shares(signals.twenty_day_avg_volume_shares)}"],
        }
    )
    layers.append(
        alt.Chart(avg_frame)
        .mark_rule(color="#9ca3af", strokeDash=[5, 4], strokeWidth=1.4)
        .encode(y="volume:Q")
    )
    layers.append(
        alt.Chart(avg_frame)
        .mark_text(align="left", dx=8, dy=-7, fontSize=11, fontWeight=500, color="#6b7280")
        .encode(x=alt.X("date:T"), y="volume:Q", text="label:N")
    )

    if market_status == "交易中":
        current_frame = pd.DataFrame(
            {
                "date": [current_date],
                "volume": [quote.volume_shares],
                "label": [f"盘中 {format_volume_shares(quote.volume_shares)}"],
            }
        )
        layers.append(
            alt.Chart(current_frame)
            .mark_bar(color="#93c5fd", opacity=0.55, stroke="#2563eb", strokeWidth=1.2)
            .encode(
                x=alt.X("date:T"),
                y=alt.Y("volume:Q"),
                tooltip=[
                    alt.Tooltip("date:T", title="日期"),
                    alt.Tooltip("volume:Q", title="盘中成交量（股）", format=",.0f"),
                ],
            )
        )
        layers.append(
            alt.Chart(current_frame)
            .mark_text(align="left", dx=8, dy=-8, fontSize=11, fontWeight=500, color="#2563eb")
            .encode(x=alt.X("date:T"), y="volume:Q", text="label:N")
        )

    return alt.layer(*layers).properties(height=180)


def show_unavailable(section_name, error):
    st.warning(f"{section_name}: 数据暂不可用")
    with st.expander("查看错误信息"):
        st.write(str(error))


def format_market_number(value, digits=2):
    if value is None:
        return "-"
    return f"{value:,.{digits}f}"


def format_market_pct(value):
    if value is None:
        return "-"
    return f"{value:+.2f}%"


def format_market_pp(value):
    if value is None:
        return "-"
    return f"{value:+.2f}pp"


def format_market_bp(value):
    if value is None:
        return "-"
    return f"{value:+.0f}bp"


def market_change_class(value):
    if value is None:
        return "mo-neutral"
    if value > 0:
        return "mo-positive"
    if value < 0:
        return "mo-negative"
    return "mo-neutral"


def render_colored_value(value, formatter=format_market_pct, css_class="mo-mini-value"):
    return (
        f'<span class="{escape(css_class)} {market_change_class(value)}">'
        f"{escape(formatter(value))}"
        "</span>"
    )


def market_period_html(label, value, formatter=format_market_pct):
    return (
        '<div class="mo-market-period-item">'
        f'<div class="mo-market-period-label">{escape(label)}</div>'
        f'{render_colored_value(value, formatter, "mo-market-period-value")}'
        "</div>"
    )


def cross_period_html(label, value, formatter=format_market_pct):
    return (
        '<div class="mo-cross-period-item">'
        f'<div class="mo-cross-period-label">{escape(label)}</div>'
        f'{render_colored_value(value, formatter, "mo-cross-period-value")}'
        "</div>"
    )


def render_relative_metric(label, value):
    return (
        "<div>"
        f'<div class="mo-relative-label">{escape(label)}</div>'
        f'<div class="mo-relative-value {market_change_class(value)}">{escape(format_market_pp(value))}</div>'
        "</div>"
    )


def relative_status_text(relative):
    values = [
        value
        for value in (relative.five_day_pp, relative.twenty_day_pp, relative.three_month_pp)
        if value is not None
    ]
    if not values:
        return "暂不比较", None
    positive = sum(1 for value in values if value > 0.5)
    negative = sum(1 for value in values if value < -0.5)
    if positive and negative:
        return "分化", None
    strongest = max(values, key=lambda value: abs(value))
    if abs(strongest) < 0.5:
        return "差异有限", 0
    if strongest > 0:
        return "相对占优", strongest
    return "相对落后", strongest


def structure_observation(region):
    observations = []
    for member in region.members:
        if member.asset_id == region.benchmark_asset_id:
            continue
        relative = member.relative_to_benchmark
        if not relative.date_aligned:
            continue
        values = {
            "5D": relative.five_day_pp,
            "20D": relative.twenty_day_pp,
            "3M": relative.three_month_pp,
        }
        valid_values = {label: value for label, value in values.items() if value is not None}
        if not valid_values:
            continue
        positives = [label for label, value in valid_values.items() if value > 0.5]
        negatives = [label for label, value in valid_values.items() if value < -0.5]
        if len(positives) == len(valid_values):
            observations.append(f"{member.display_name}在5D、20D和3M均相对{region.benchmark_name}占优。")
        elif len(negatives) == len(valid_values):
            observations.append(f"{member.display_name}在5D、20D和3M均相对{region.benchmark_name}落后。")
        elif positives and negatives:
            observations.append(
                f"{member.display_name}短中期表现分化："
                f"{'、'.join(positives)}相对占优，{'、'.join(negatives)}相对落后。"
            )
        else:
            strongest_label, strongest_value = max(valid_values.items(), key=lambda item: abs(item[1]))
            if abs(strongest_value) < 0.5:
                observations.append(f"{member.display_name}各周期相对表现差异有限。")
            elif strongest_value > 0:
                observations.append(f"{member.display_name}在{strongest_label}维度相对占优。")
            else:
                observations.append(f"{member.display_name}在{strongest_label}维度相对落后。")

    if not observations:
        return "当前可比数据不足，暂不做结构观察。"
    return "".join(observations[:2])


def format_market_date(metrics):
    if metrics.latest_observation_date is None:
        return "数据暂不可用"
    if metrics.freshness_status == "stale":
        return f"{metrics.latest_observation_date}（滞后）"
    return metrics.latest_observation_date


def market_state_rows(snapshot):
    rows = []
    for item in snapshot.market_state:
        metrics = item.metrics
        rows.append(
            {
                "指数": item.display_name,
                "当前": format_market_number(metrics.current),
                "1D": format_market_pct(metrics.one_day_pct),
                "5D": format_market_pct(metrics.five_day_pct),
                "20D": format_market_pct(metrics.twenty_day_pct),
                "3M": format_market_pct(metrics.three_month_pct),
                "YTD": format_market_pct(metrics.ytd_pct),
                "距52周高点": format_market_pct(metrics.distance_from_52w_high_pct),
                "数据日期": format_market_date(metrics),
            }
        )
    return rows


def market_structure_rows(region):
    rows = []
    for member in region.members:
        if member.asset_id == region.benchmark_asset_id:
            continue
        relative = member.relative_to_benchmark
        comparable = relative.date_aligned
        rows.append(
            {
                "资产": member.display_name,
                "5D": format_market_pp(relative.five_day_pp) if comparable else "不可比",
                "20D": format_market_pp(relative.twenty_day_pp) if comparable else "不可比",
                "3M": format_market_pp(relative.three_month_pp) if comparable else "不可比",
            }
        )
    return rows


def market_structure_note(region):
    candidates = []
    for member in region.members:
        if member.asset_id == region.benchmark_asset_id:
            continue
        relative = member.relative_to_benchmark
        if relative.date_aligned and relative.twenty_day_pp is not None:
            candidates.append((abs(relative.twenty_day_pp), relative.twenty_day_pp, member.display_name))

    if not candidates:
        return "部分数据日期不一致或数据暂不可用，当前不做跨日期相对比较。"

    _, value, name = max(candidates, key=lambda item: item[0])
    if abs(value) < 0.5:
        return "当前主要指数相对表现差异有限。"
    direction = "相对占优" if value > 0 else "相对落后"
    return f"{name} 近20日相对 {region.benchmark_name} {format_market_pp(value)}，阶段性{direction}。"


def cross_asset_value(metrics):
    if isinstance(metrics, YieldMetrics):
        return f"{format_market_number(metrics.current_yield_pct)}%"
    return format_market_number(metrics.current)


def cross_asset_change_line(metrics):
    if isinstance(metrics, YieldMetrics):
        return (
            f"1D {format_market_bp(metrics.one_day_bp)} | "
            f"5D {format_market_bp(metrics.five_day_bp)} | "
            f"20D {format_market_bp(metrics.twenty_day_bp)}"
        )
    return (
        f"1D {format_market_pct(metrics.one_day_pct)} | "
        f"5D {format_market_pct(metrics.five_day_pct)} | "
        f"20D {format_market_pct(metrics.twenty_day_pct)}"
    )


def render_market_state_card(item):
    metrics = item.metrics
    html = (
        '<div class="mo-market-card">'
        f'<div class="mo-market-name">{escape(item.display_name)}</div>'
        f'<div class="mo-market-current">{escape(format_market_number(metrics.current))}</div>'
        f'<div class="mo-market-one-day {market_change_class(metrics.one_day_pct)}">'
        f"1D {escape(format_market_pct(metrics.one_day_pct))}"
        "</div>"
        '<div class="mo-market-period-grid">'
        f'{market_period_html("5D", metrics.five_day_pct)}'
        f'{market_period_html("20D", metrics.twenty_day_pct)}'
        f'{market_period_html("3M", metrics.three_month_pct)}'
        "</div>"
        '<div class="mo-market-ytd-grid">'
        f'{market_period_html("YTD", metrics.ytd_pct).replace("mo-market-period", "mo-market-ytd")}'
        f'{market_period_html("距52周高点", metrics.distance_from_52w_high_pct).replace("mo-market-period", "mo-market-ytd")}'
        "</div>"
        f'<div class="mo-market-date">数据日期：{escape(format_market_date(metrics))}</div>'
        "</div>"
    )
    st.html(html)


def render_market_structure_region(region, region_name):
    with st.container(border=True):
        member_blocks = []
        for member in region.members:
            if member.asset_id == region.benchmark_asset_id:
                continue
            relative = member.relative_to_benchmark
            if not relative.date_aligned:
                member_blocks.append(
                    (
                        '<div class="mo-structure-row">'
                        f'<div class="mo-structure-asset">{escape(member.display_name)}</div>'
                        f'<div class="mo-structure-unavailable">数据日期与{escape(region.benchmark_name)}不一致，暂不比较。</div>'
                        "</div>"
                    )
                )
                continue
            status, status_value = relative_status_text(relative)
            member_blocks.append(
                (
                    '<div class="mo-structure-row">'
                    f'<div class="mo-structure-asset">{escape(member.display_name)}</div>'
                    f'<div class="mo-structure-status {market_change_class(status_value)}">{escape(status)}</div>'
                    '<div class="mo-structure-metrics">'
                    f'{render_relative_metric("5D", relative.five_day_pp)}'
                    f'{render_relative_metric("20D", relative.twenty_day_pp)}'
                    f'{render_relative_metric("3M", relative.three_month_pp)}'
                    "</div>"
                    "</div>"
                )
            )
        observation = structure_observation(region)
        html = (
            f'<div class="mo-region-title">{escape(region_name)}</div>'
            f'<div class="mo-benchmark">Benchmark: {escape(region.benchmark_name)}</div>'
            f'{"".join(member_blocks)}'
            '<div class="mo-structure-note">'
            '<div class="mo-structure-note-title">结构观察</div>'
            f"<div>{escape(observation)}</div>"
            "</div>"
        )
        st.markdown(html, unsafe_allow_html=True)


def render_cross_asset_card(item):
    metrics = item.metrics
    if metrics.latest_observation_date is None:
        date_line = "数据暂不可用"
        date_class = "mo-cross-date"
    elif metrics.freshness_status == "stale":
        date_line = f"数据截至 {metrics.latest_observation_date}（滞后）"
        date_class = "mo-cross-date mo-cross-date-stale"
    else:
        date_line = f"数据日期：{metrics.latest_observation_date}"
        date_class = "mo-cross-date"
    if isinstance(metrics, YieldMetrics):
        period_html = (
            f'{cross_period_html("1D", metrics.one_day_bp, format_market_bp)}'
            f'{cross_period_html("5D", metrics.five_day_bp, format_market_bp)}'
            f'{cross_period_html("20D", metrics.twenty_day_bp, format_market_bp)}'
        )
    else:
        period_html = (
            f'{cross_period_html("1D", metrics.one_day_pct)}'
            f'{cross_period_html("5D", metrics.five_day_pct)}'
            f'{cross_period_html("20D", metrics.twenty_day_pct)}'
        )

    html = (
        '<div class="mo-cross-card">'
        f'<div class="mo-cross-name">{escape(item.display_name)}</div>'
        f'<div class="mo-cross-current">{escape(cross_asset_value(metrics))}</div>'
        f'<div class="mo-cross-periods">{period_html}</div>'
        f'<div class="{date_class}">{escape(date_line)}</div>'
        "</div>"
    )
    st.html(html)


def market_overview_status_rows(snapshot):
    rows = []
    for series in snapshot.series.values():
        if not series.success:
            source_mode = "unavailable"
        elif series.note:
            source_mode = "cache fallback"
        else:
            source_mode = "live"
        rows.append(
            {
                "资产": series.display_name,
                "最新日期": series.latest_observation_date or "-",
                "freshness": series.freshness_status,
                "provider": series.provider,
                "live/cache": source_mode,
                "备注": series.note,
            }
        )
    return rows


def render_market_overview_page():
    st.markdown(MARKET_OVERVIEW_CSS, unsafe_allow_html=True)
    st.markdown('<div class="market-overview-scope">', unsafe_allow_html=True)
    st.header("Market Overview")
    st.caption("核心市场、内部结构与跨资产环境")

    refresh_columns = st.columns([1, 5])
    with refresh_columns[0]:
        refresh_requested = st.button("刷新市场数据")
    if refresh_requested:
        load_market_overview_snapshot.clear()
        refresh_market_overview_snapshot.clear()

    try:
        if refresh_requested:
            with st.spinner("正在更新市场数据..."):
                snapshot = refresh_market_overview_snapshot()
            st.session_state["market_overview_snapshot"] = snapshot
        elif "market_overview_snapshot" in st.session_state:
            snapshot = st.session_state["market_overview_snapshot"]
        else:
            snapshot = load_market_overview_snapshot()
            st.session_state["market_overview_snapshot"] = snapshot
    except Exception as error:
        show_unavailable("Market Overview", error)
        st.markdown("</div>", unsafe_allow_html=True)
        return

    st.subheader("Market State")
    for start in range(0, len(snapshot.market_state), 2):
        columns = st.columns(2)
        for column, item in zip(columns, snapshot.market_state[start : start + 2]):
            with column:
                render_market_state_card(item)

    st.subheader("Market Structure")
    region_names = {
        "United States": "美国",
        "China": "中国",
        "Hong Kong": "香港",
    }
    structure_columns = st.columns(3)
    for column, region in zip(structure_columns, snapshot.market_structure):
        with column:
            render_market_structure_region(region, region_names.get(region.region, region.region))

    st.subheader("Cross-Asset Context")
    cross_assets = snapshot.cross_asset_context
    for start in range(0, len(cross_assets), 3):
        columns = st.columns(3)
        for column, item in zip(columns, cross_assets[start : start + 3]):
            with column:
                render_cross_asset_card(item)

    with st.expander("数据状态"):
        st.dataframe(
            pd.DataFrame(market_overview_status_rows(snapshot)),
            hide_index=True,
            width="stretch",
        )
    st.markdown("</div>", unsafe_allow_html=True)


st.sidebar.title("研究工作台")
selected_page = st.sidebar.radio(
    "页面导航",
    ["Market Overview", "Asset Research"],
)
if selected_page == "Market Overview":
    render_market_overview_page()
    st.stop()


profile_options = {
    f"{profile.name} ({profile.ticker})": ticker
    for ticker, profile in ANALYSIS_PROFILES.items()
}

st.sidebar.header("观察设置")
selected_label = st.sidebar.selectbox("选择观察标的", list(profile_options.keys()))
selected_ticker = profile_options[selected_label]
profile = get_analysis_profile(selected_ticker)

st.header("个人股票研究助手")
st.caption("当前为规则模型判断，不是股价预测，也不是买卖建议。")

quote = None
history_data = None
signals = None
price_level_analysis = None
related_assets = []
comparison = None
event_result = None
decision = None

try:
    quote, quote_loaded_at = load_quote(profile.ticker)
except Exception as error:
    show_unavailable("实时行情", error)
    quote_loaded_at = "暂无可靠数据"

try:
    history_data = load_history(profile.ticker)
except Exception as error:
    show_unavailable("历史行情", error)

if quote is not None and history_data is not None:
    try:
        signals = calculate_market_signals(quote, history_data)
        price_level_analysis = analyze_price_levels(quote, history_data)
    except Exception as error:
        show_unavailable("历史状态和关键价格区间", error)

try:
    related_assets = load_related_assets(profile.ticker, DATA_MODEL_VERSION)
    comparison = compare_related_assets(related_assets, profile)
except Exception as error:
    show_unavailable("相关资产", error)

try:
    event_result = load_events(profile.ticker, EVENT_MODEL_VERSION)
except Exception as error:
    show_unavailable("重大事件", error)

if (
    quote is not None
    and signals is not None
    and price_level_analysis is not None
    and comparison is not None
    and event_result is not None
):
    try:
        market_status_for_analysis = get_a_share_market_status()
        decision = analyze_decision(
            quote=quote,
            signals=signals,
            price_levels=price_level_analysis,
            related_assets=related_assets,
            comparison=comparison,
            events=event_result.events,
            profile=profile,
            market_status=market_status_for_analysis,
        )
    except Exception as error:
        show_unavailable("分析判断", error)

st.subheader(f"{profile.name} ({profile.ticker})")

if quote is not None:
    market_status = get_a_share_market_status()
    price_label = "今日收盘价" if market_status == "已收盘" else "最新价"
    with st.container(key="top_quote_metrics"):
        top_cols = st.columns(5)
        top_cols[0].metric(price_label, f"{quote.latest_price:.2f} 元", format_pct(quote.change_percent))
        top_cols[1].metric("市场状态", market_status)
        top_cols[2].metric("今日最高 / 最低", f"{quote.high_price:.2f} / {quote.low_price:.2f} 元")
        top_cols[3].metric("成交额", format_amount_cny(quote.turnover_cny))
        top_cols[4].metric("换手率", f"{quote.turnover_rate_pct:.2f}%")
    st.caption(f"更新：{quote_loaded_at} ｜ 行情源：{quote.data_source}")
else:
    st.info("核心状态: 数据暂不可用")

st.divider()

st.subheader("当前判断")
if decision is not None:
    decision_cols = st.columns(4)
    with decision_cols[0]:
        render_decision_text("价格状态", format_trend(decision.price_state))
    with decision_cols[1]:
        render_decision_text("主要驱动", format_driver(decision.driver, profile))
    with decision_cols[2]:
        render_decision_text("关键位置", format_key_position(decision.key_position))
    with decision_cols[3]:
        render_decision_text("当前动作", decision.action)
    st.caption(f"判断置信度: {decision.confidence}")

    st.markdown("**核心理由**")
    for reason in decision.reasons[:3]:
        st.write(f"- {reason}")

    with st.expander("查看重新评估条件"):
        for condition in decision.reassessment_conditions:
            st.write(f"- {condition}")
else:
    st.info("分析判断: 数据暂不可用")

st.divider()

chart_col, state_col = st.columns([2, 1])
with chart_col:
    st.subheader("价格与成交量")
    if history_data is not None and price_level_analysis is not None:
        current_market_status = get_a_share_market_status()
        st.altair_chart(price_chart(history_data, price_level_analysis, quote), use_container_width=True)
        st.altair_chart(volume_chart(history_data, quote, signals, current_market_status), use_container_width=True)
        st.caption("支撑/压力为历史价格区间观察，不代表确定性买卖点。")
    else:
        st.info("价格与成交量图: 数据暂不可用")

with state_col:
    st.subheader("历史状态")
    if signals is not None:
        history_rows = [
            asset_history_row("5日涨跌幅", format_pct(signals.five_day_change_pct)),
            asset_history_row("20日涨跌幅", format_pct(signals.twenty_day_change_pct)),
            asset_history_row("距20日高点", format_pct(signals.distance_from_twenty_day_high_pct)),
        ]
        if get_a_share_market_status() == "交易中":
            volume_rows = [
                asset_history_row("当前成交量", format_volume_shares(quote.volume_shares), "asset-volume-value"),
                asset_history_row(
                    "20日完整日均成交量",
                    format_volume_shares(signals.twenty_day_avg_volume_shares),
                    "asset-volume-value",
                ),
                asset_history_row("量比判断", "盘中暂不判断", "asset-volume-status"),
            ]
            volume_note = (
                f"盘中，截至 {format_loaded_time_hm(quote_loaded_at)}，数据尚未完成。"
                "盘中数据尚未完成，因此暂不进行放量/缩量判断。"
            )
        else:
            volume_rows = [
                asset_history_row("当日成交量", format_volume_shares(quote.volume_shares), "asset-volume-value"),
                asset_history_row(
                    "20日均成交量",
                    format_volume_shares(signals.twenty_day_avg_volume_shares),
                    "asset-volume-value",
                ),
                asset_history_row("成交量 / 20日均量", f"{signals.volume_vs_twenty_day_avg:.2f} 倍"),
            ]
            volume_note = ""
        if signals.is_near_twenty_day_high:
            twenty_day_position = "接近高位"
        elif signals.is_near_twenty_day_low:
            twenty_day_position = "接近低位"
        else:
            twenty_day_position = "中间区域"
        note_html = f'<div class="asset-history-note">{escape(volume_note)}</div>' if volume_note else ""
        panel_html = (
            '<div class="asset-history-panel">'
            f'{"".join(history_rows)}'
            '<div class="asset-history-divider"></div>'
            '<div class="asset-volume-title">成交量</div>'
            f'{"".join(volume_rows)}'
            f"{note_html}"
        )
        panel_html += (
            '<div class="asset-history-divider"></div>'
            '<div class="asset-volume-title">20日位置</div>'
            f'{asset_history_row("当前状态", twenty_day_position, "asset-volume-status")}'
            "</div>"
        )
        st.html(panel_html)
    else:
        st.info("历史状态: 数据暂不可用")

st.divider()

level_col, related_col = st.columns(2)
with level_col:
    st.subheader("关键价格区间")
    if price_level_analysis is not None:
        for index, zone in enumerate(price_level_analysis.resistance_zones[:2], start=1):
            st.write(f"第{index}压力区: {zone.lower:.2f}–{zone.upper:.2f} 元")
            st.caption("依据: " + "；".join(zone.basis[:3]))
        for index, zone in enumerate(price_level_analysis.support_zones[:2], start=1):
            st.write(f"第{index}支撑区: {zone.lower:.2f}–{zone.upper:.2f} 元")
            st.caption("依据: " + "；".join(zone.basis[:3]))
        if price_level_analysis.twenty_day_vwap is not None:
            st.write(f"20日VWAP: {price_level_analysis.twenty_day_vwap:.2f} 元")
        else:
            st.write("20日VWAP: 暂无可靠数据")
        st.write(f"当前状态: {price_level_analysis.current_status}")
    else:
        st.info("关键价格区间: 数据暂不可用")

with related_col:
    st.subheader("相关资产")
    if related_assets:
        related_frame = pd.DataFrame(
            [
                {
                    "资产": asset.name,
                    "1日": format_pct(asset.one_day_return_pct),
                    "5日": format_pct(asset.five_day_return_pct),
                    "20日": format_pct(asset.twenty_day_return_pct),
                    "数据状态": format_related_data_status(asset),
                }
                for asset in related_assets
            ]
        )
        st.dataframe(related_frame, use_container_width=True, hide_index=True)
        render_related_note(format_comparison_scope(comparison, related_assets, profile))

        if comparison is not None:
            benchmark_asset = {
                asset.key: asset for asset in related_assets
            }.get(profile.benchmark)
            if benchmark_asset is not None:
                benchmark_note = comparison.comparability_notes.get(profile.benchmark, "")
                benchmark_value = (
                    format_pct(comparison.benchmark_relative_pct)
                    if comparison.benchmark_relative_pct is not None
                    else "暂不计算（时间口径不一致）"
                )
                render_related_benchmark(f"相对 benchmark（{benchmark_asset.name}）", benchmark_value)
                if benchmark_note and comparison.benchmark_relative_pct is None:
                    render_related_note(benchmark_note)
            render_related_note(comparison.objective_observation)
    else:
        st.info("相关资产: 数据暂不可用")

st.divider()

st.subheader("重大事件")
if event_result is not None and event_result.events:
    for event in event_result.events:
        with st.container(border=True):
            st.markdown(f"**{event.title}**")
            st.caption(
                f"{event.published_at} · {format_event_type(event.event_type)} · "
                f"{event.primary_source or event.source} · 重要性 {event.importance_score}"
            )
            st.markdown(f"**发生了什么：** {event.summary}")
            st.markdown(f"**为什么影响这只股票：** {event.relevance_reason}")

            with st.expander("查看详细信息"):
                st.write(f"主来源: {event.primary_source or event.source}")
                if event.supporting_sources:
                    st.write(f"补充来源: {', '.join(event.supporting_sources)}")
                st.write(f"来源类型: {event.source_type}")
                content_verified = getattr(event, "content_verified", None)
                if content_verified is not None:
                    st.write(f"正文已验证: {'是' if content_verified else '否'}")
                st.write(f"原始链接: {event.url}")
                st.link_button("打开原始链接", event.url)
elif event_result is not None:
    st.info("近期暂无足以明显改变投资判断的重大事件")
else:
    st.info("重大事件: 数据暂不可用")

with st.expander("信息源状态"):
    if event_result is not None:
        for status in event_result.source_statuses:
            result = "成功" if status.success else "失败"
            st.write(f"{status.name}: {result}，{status.message}")
    else:
        st.write("事件来源状态暂不可用")
