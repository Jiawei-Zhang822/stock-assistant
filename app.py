from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

from stock_assistant.analysis import analyze_decision
from stock_assistant.comparison import compare_related_assets
from stock_assistant.events import fetch_recent_important_events
from stock_assistant.history import calculate_market_signals, get_a_stock_history
from stock_assistant.market_data import get_a_stock_quote
from stock_assistant.market_status import get_a_share_market_status
from stock_assistant.price_levels import analyze_price_levels
from stock_assistant.profiles import ANALYSIS_PROFILES, get_analysis_profile
from stock_assistant.related_assets import get_related_asset_performances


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
    return fetch_recent_important_events(
        core_ticker=profile.ticker,
        days=profile.company_event_days,
        limit=3,
        profile=profile,
    )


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


def price_chart(history_data, price_levels):
    frame = history_to_dataframe(history_data)
    min_price = frame["low"].min()
    max_price = frame["high"].max()
    padding = (max_price - min_price) * 0.05
    y_scale = alt.Scale(domain=[min_price - padding, max_price + padding], zero=False)
    base = alt.Chart(frame).encode(x=alt.X("date:T", title="日期"))

    close_line = base.mark_line(color="#2563eb", strokeWidth=2).encode(
        y=alt.Y("close:Q", title="收盘价", scale=y_scale),
        tooltip=[
            alt.Tooltip("date:T", title="日期"),
            alt.Tooltip("close:Q", title="收盘价", format=".2f"),
            alt.Tooltip("high:Q", title="最高", format=".2f"),
            alt.Tooltip("low:Q", title="最低", format=".2f"),
        ],
    )

    layers = [close_line]

    if price_levels.resistance_zones:
        resistance = price_levels.resistance_zones[0]
        layers.append(
            alt.Chart(pd.DataFrame({"price": [resistance.lower]}))
            .mark_rule(color="#dc2626", strokeDash=[6, 4])
            .encode(y="price:Q")
        )
        layers.append(
            alt.Chart(pd.DataFrame({"price": [resistance.upper]}))
            .mark_rule(color="#dc2626", strokeDash=[6, 4])
            .encode(y="price:Q")
        )

    if price_levels.support_zones:
        support = price_levels.support_zones[0]
        layers.append(
            alt.Chart(pd.DataFrame({"price": [support.lower]}))
            .mark_rule(color="#16a34a", strokeDash=[6, 4])
            .encode(y="price:Q")
        )
        layers.append(
            alt.Chart(pd.DataFrame({"price": [support.upper]}))
            .mark_rule(color="#16a34a", strokeDash=[6, 4])
            .encode(y="price:Q")
        )

    if price_levels.twenty_day_vwap is not None:
        layers.append(
            alt.Chart(pd.DataFrame({"price": [price_levels.twenty_day_vwap]}))
            .mark_rule(color="#f59e0b")
            .encode(y="price:Q")
        )

    return alt.layer(*layers).properties(height=320)


def volume_chart(history_data):
    frame = history_to_dataframe(history_data)
    return (
        alt.Chart(frame)
        .mark_bar(color="#64748b")
        .encode(
            x=alt.X("date:T", title="日期"),
            y=alt.Y("volume_shares:Q", title="成交量（股）"),
            tooltip=[
                alt.Tooltip("date:T", title="日期"),
                alt.Tooltip("volume_shares:Q", title="成交量（股）", format=",.0f"),
            ],
        )
        .properties(height=180)
    )


def show_unavailable(section_name, error):
    st.warning(f"{section_name}: 数据暂不可用")
    with st.expander("查看错误信息"):
        st.write(str(error))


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
        st.altair_chart(price_chart(history_data, price_level_analysis), use_container_width=True)
        st.altair_chart(volume_chart(history_data), use_container_width=True)
        st.caption("蓝线为历史收盘价；红色虚线为第一压力区；绿色虚线为第一支撑区；橙线为20日VWAP。")
    else:
        st.info("价格与成交量图: 数据暂不可用")

with state_col:
    st.subheader("历史状态")
    if signals is not None:
        st.metric("5日涨跌幅", format_pct(signals.five_day_change_pct))
        st.metric("20日涨跌幅", format_pct(signals.twenty_day_change_pct))
        st.metric("距20日高点", format_pct(signals.distance_from_twenty_day_high_pct))
        st.markdown("**成交量**")
        if get_a_share_market_status() == "交易中":
            st.metric("当前成交量", format_volume_shares(quote.volume_shares))
            st.caption(f"盘中，截至 {format_loaded_time_hm(quote_loaded_at)}，数据尚未完成。")
            st.metric("20日完整日均成交量", format_volume_shares(signals.twenty_day_avg_volume_shares))
            st.metric("量比判断", "盘中暂不判断")
            st.caption(
                "没有历史同期分钟级成交量，因此不使用“当前盘中成交量 / 完整日20日均量”判断放量或缩量。"
            )
        else:
            st.metric("当日成交量", format_volume_shares(quote.volume_shares))
            st.metric("20日均成交量", format_volume_shares(signals.twenty_day_avg_volume_shares))
            st.metric("成交量 / 20日均量", f"{signals.volume_vs_twenty_day_avg:.2f} 倍")
        if signals.is_near_twenty_day_high:
            twenty_day_position = "接近高位"
        elif signals.is_near_twenty_day_low:
            twenty_day_position = "接近低位"
        else:
            twenty_day_position = "中间区域"
        st.write(f"20日位置: {twenty_day_position}")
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
        st.caption(format_comparison_scope(comparison, related_assets, profile))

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
                st.metric(f"相对 benchmark（{benchmark_asset.name}）", benchmark_value)
                if benchmark_note and comparison.benchmark_relative_pct is None:
                    st.caption(benchmark_note)
            st.caption(comparison.objective_observation)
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
