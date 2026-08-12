from dataclasses import dataclass
from datetime import datetime

from stock_assistant.events import Event


SIGNIFICANT_ONE_DAY_MOVE_PCT = 3.0


@dataclass
class DecisionAnalysis:
    facts: list[str]
    driver: str
    price_state: str
    key_position: str
    action: str
    trend_status: str
    risk_reward: str
    recommendation: str
    reasons: list[str]
    reassessment_conditions: list[str]
    confidence: str
    analysis_snapshot: dict


def analyze_decision(
    quote,
    signals,
    price_levels,
    related_assets,
    comparison,
    events: list[Event],
    profile=None,
    market_status: str | None = None,
) -> DecisionAnalysis:
    if profile is None:
        from stock_assistant.profiles import get_analysis_profile

        profile = get_analysis_profile(quote.ticker.replace("sh", "").replace("sz", ""))

    by_key = {asset.key: asset for asset in related_assets}
    if market_status is None:
        from stock_assistant.market_status import get_a_share_market_status

        market_status = get_a_share_market_status()

    facts = _build_facts(quote, signals, price_levels, related_assets, comparison, events, profile, market_status)
    driver = _judge_driver(signals, comparison, by_key, events, profile)
    price_state = _judge_price_state(signals, price_levels, comparison, profile, market_status)
    key_position, key_position_rule = _judge_key_position(quote, price_levels, profile)
    action = _recommend_action(price_state, key_position, signals, price_levels, profile, market_status)
    reasons = _build_reasons(
        price_state,
        key_position,
        driver,
        quote,
        signals,
        price_levels,
        related_assets,
        comparison,
        events,
        profile,
        market_status,
    )
    reassessment_conditions = _build_reassessment_conditions(price_levels, profile)
    confidence = _confidence(related_assets, comparison, events, driver, market_status)
    analysis_snapshot = _build_analysis_snapshot(
        quote=quote,
        signals=signals,
        price_levels=price_levels,
        related_assets=related_assets,
        comparison=comparison,
        events=events,
        profile=profile,
        market_status=market_status,
        price_state=price_state,
        key_position=key_position,
        key_position_rule=key_position_rule,
        action=action,
    )

    return DecisionAnalysis(
        facts=facts,
        driver=driver,
        price_state=price_state,
        key_position=key_position,
        action=action,
        trend_status=price_state,
        risk_reward=key_position,
        recommendation=action,
        reasons=reasons,
        reassessment_conditions=reassessment_conditions,
        confidence=confidence,
        analysis_snapshot=analysis_snapshot,
    )


def _build_facts(
    quote,
    signals,
    price_levels,
    related_assets,
    comparison,
    events: list[Event],
    profile,
    market_status: str,
) -> list[str]:
    facts = [
        f"{profile.name}最新价 {quote.latest_price:.2f} 元，1日涨跌幅 {signals.one_day_change_pct:+.2f}%。",
        f"5日涨跌幅 {signals.five_day_change_pct:+.2f}%，20日涨跌幅 {signals.twenty_day_change_pct:+.2f}%。",
    ]

    if market_status == "交易中":
        facts.append("当前为盘中成交量，数据未完成，暂不用于放量/缩量判断。")
    else:
        facts.append(f"当前成交量为20日均量的 {signals.volume_vs_twenty_day_avg:.2f} 倍。")

    if price_levels.resistance_zones:
        zone = price_levels.resistance_zones[0]
        facts.append(f"第一压力区 {zone.lower:.2f}–{zone.upper:.2f} 元。")

    if price_levels.support_zones:
        zone = price_levels.support_zones[0]
        facts.append(f"第一支撑区 {zone.lower:.2f}–{zone.upper:.2f} 元。")

    for asset in related_assets:
        if asset.key == profile.core_asset_key:
            continue
        if asset.one_day_return_pct is not None:
            facts.append(f"{asset.name} 1日涨跌幅 {asset.one_day_return_pct:+.2f}%。")

    relative_texts = []
    by_key = {asset.key: asset for asset in related_assets}
    for asset_key in profile.fundamental_drivers:
        asset = by_key.get(asset_key)
        relative_return = comparison.relative_returns.get(asset_key)
        if asset is not None and relative_return is not None:
            relative_texts.append(f"相对{asset.name} {relative_return:+.2f}%")

    if relative_texts:
        facts.append(f"{profile.name}{'，'.join(relative_texts)}。")
    else:
        facts.append("相关资产时间口径不一致，暂不计算相对表现和驱动归因。")

    if events:
        facts.append(f"最近30天保留 {len(events)} 条重要公司/新闻事件。")
    else:
        facts.append("最近30天没有保留足以明显改变投资判断的重要事件。")

    return facts


def _judge_driver(signals, comparison, by_key, events: list[Event], profile) -> str:
    params = profile.analysis_parameters
    close_factors = []
    for asset_key in profile.fundamental_drivers:
        relative_return = comparison.relative_returns.get(asset_key)
        if _abs_le(relative_return, params.driver_close_return_diff_pct):
            close_factors.append(asset_key)

    if not close_factors:
        return "unclear"

    close_to_market = profile.benchmark in close_factors
    paired_listing_key = _paired_listing_driver(profile)
    close_to_pair = paired_listing_key in close_factors if paired_listing_key else False
    has_recent_company_event = any(
        event.source_type == "company" and _event_days_ago(event) <= params.recent_event_days
        for event in events[:2]
    )

    if (
        has_recent_company_event
        and close_to_pair
        and abs(signals.one_day_change_pct) >= params.driver_clear_return_diff_pct
    ):
        return "company_specific"

    if len(close_factors) >= 2:
        return "mixed"

    causal_factors = [
        asset_key
        for asset_key in close_factors
        if asset_key not in {profile.benchmark, paired_listing_key}
    ]
    if len(causal_factors) == 1 and not close_to_market:
        return causal_factors[0]

    if close_to_market and not causal_factors and not close_to_pair:
        return "market_beta"

    return "unclear"


def _judge_price_state(signals, price_levels, comparison, profile, market_status: str) -> str:
    params = profile.analysis_parameters
    near_high = signals.is_near_twenty_day_high
    outperforming = (
        comparison.benchmark_relative_pct is not None
        and comparison.benchmark_relative_pct > params.driver_close_return_diff_pct
    )

    if (
        signals.one_day_change_pct <= -SIGNIFICANT_ONE_DAY_MOVE_PCT
        and (signals.five_day_change_pct > 0 or signals.twenty_day_change_pct > 0)
    ):
        return "short_term_weak_mid_intact"

    if (
        signals.one_day_change_pct <= -SIGNIFICANT_ONE_DAY_MOVE_PCT
        and signals.five_day_change_pct <= 0
        and signals.twenty_day_change_pct <= 0
    ):
        return "short_and_mid_weak"

    if (
        signals.one_day_change_pct >= SIGNIFICANT_ONE_DAY_MOVE_PCT
        and (signals.five_day_change_pct < 0 or signals.twenty_day_change_pct < 0)
    ):
        return "short_term_repair_mid_weak"

    if (
        signals.five_day_change_pct >= params.strong_5d_return_pct
        and signals.twenty_day_change_pct >= params.strong_20d_return_pct
        and near_high
    ):
        return "medium_strong"

    if (
        signals.five_day_change_pct <= params.weak_5d_return_pct
        or signals.twenty_day_change_pct <= params.weak_20d_return_pct
    ):
        return "weakening"

    if outperforming and signals.twenty_day_change_pct > 0:
        return "medium_strong"

    if (
        signals.one_day_change_pct >= SIGNIFICANT_ONE_DAY_MOVE_PCT
        and (signals.five_day_change_pct > 0 or signals.twenty_day_change_pct > 0)
    ):
        return "short_term_repair"

    return "mixed"


def _judge_key_position(quote, price_levels, profile) -> tuple[str, str]:
    params = profile.analysis_parameters
    resistance_distance = _distance_to_first_resistance_pct(quote.latest_price, price_levels)
    support_distance = _distance_to_first_support_pct(quote.latest_price, price_levels)
    first_support = price_levels.support_zones[0] if price_levels.support_zones else None
    first_resistance = price_levels.resistance_zones[0] if price_levels.resistance_zones else None

    if first_support and quote.latest_price < first_support.lower:
        return "below_first_support", "价格低于第一支撑区下沿。"

    if first_support and first_support.lower <= quote.latest_price <= first_support.upper:
        return "inside_first_support", "价格位于第一支撑区内。"

    if support_distance is not None and support_distance <= params.near_resistance_pct:
        return "near_first_support", "价格距离第一支撑区不超过接近阈值。"

    if first_resistance and quote.latest_price > first_resistance.upper:
        return "above_first_resistance", "价格高于第一压力区上沿。"

    if first_resistance and first_resistance.lower <= quote.latest_price <= first_resistance.upper:
        return "inside_first_resistance", "价格位于第一压力区内。"

    if resistance_distance is not None and resistance_distance <= params.near_resistance_pct:
        return "near_first_resistance", "价格距离第一压力区不超过接近阈值。"

    return "middle_area", "价格处于主要支撑与压力之间。"


def _recommend_action(price_state: str, key_position: str, signals, price_levels, profile, market_status: str) -> str:
    if price_state == "short_and_mid_weak":
        return "考虑减仓"

    if price_state == "medium_strong" and key_position not in ("inside_first_resistance", "near_first_resistance"):
        return "持有"

    return "观察"


def _build_reasons(
    price_state,
    key_position,
    driver,
    quote,
    signals,
    price_levels,
    related_assets,
    comparison,
    events,
    profile,
    market_status: str,
) -> list[str]:
    return [
        _price_state_reason(price_state, signals),
        _key_position_reason(key_position, quote, signals, price_levels, profile, market_status),
        _driver_reason(driver, signals, related_assets, comparison, events, profile),
    ]


def _price_state_reason(price_state: str, signals) -> str:
    if price_state == "short_term_weak_mid_intact":
        return (
            f"今日下跌 {signals.one_day_change_pct:.2f}%，但5日涨跌幅为 {signals.five_day_change_pct:+.2f}%，"
            f"20日涨跌幅为 {signals.twenty_day_change_pct:+.2f}%；短期价格明显转弱，"
            "中期结构尚未完全逆转。"
        )
    if price_state == "short_and_mid_weak":
        return (
            f"今日下跌 {signals.one_day_change_pct:.2f}%，且5日涨跌幅为 {signals.five_day_change_pct:+.2f}%，"
            f"20日涨跌幅为 {signals.twenty_day_change_pct:+.2f}%；短期和中期价格状态同步转弱。"
        )
    if price_state == "short_term_repair_mid_weak":
        return (
            f"今日上涨 {signals.one_day_change_pct:+.2f}%，5日涨跌幅为 {signals.five_day_change_pct:+.2f}%，"
            f"20日涨跌幅为 {signals.twenty_day_change_pct:+.2f}%；短期出现反弹或修复，"
            "但中期弱势尚未扭转。"
        )
    if price_state == "short_term_repair":
        return (
            f"今日上涨 {signals.one_day_change_pct:+.2f}%，5日涨跌幅为 {signals.five_day_change_pct:+.2f}%，"
            f"20日涨跌幅为 {signals.twenty_day_change_pct:+.2f}%；短期价格出现修复，"
            "中期结构未明显转弱。"
        )
    if price_state == "medium_strong":
        return (
            f"5日涨跌幅为 {signals.five_day_change_pct:+.2f}%，20日涨跌幅为 "
            f"{signals.twenty_day_change_pct:+.2f}%，且价格接近近期高位，中期价格状态偏强。"
        )
    if price_state == "weakening":
        return (
            f"5日涨跌幅为 {signals.five_day_change_pct:+.2f}%，20日涨跌幅为 "
            f"{signals.twenty_day_change_pct:+.2f}%，近期收益或关键区间状态显示价格转弱。"
        )
    return (
        f"今日涨跌幅为 {signals.one_day_change_pct:+.2f}%，5日涨跌幅为 {signals.five_day_change_pct:+.2f}%，"
        f"20日涨跌幅为 {signals.twenty_day_change_pct:+.2f}%；短中期信号混合，暂未形成清晰单边状态。"
    )


def _key_position_reason(key_position: str, quote, signals, price_levels, profile, market_status: str) -> str:
    support = price_levels.support_zones[0] if price_levels.support_zones else None
    resistance = price_levels.resistance_zones[0] if price_levels.resistance_zones else None
    volume_text = _volume_context(signals, profile, market_status)

    if key_position == "below_first_support" and support:
        return (
            f"价格已低于第一支撑区 {support.lower:.2f}–{support.upper:.2f} 元，"
            f"该支撑区暂时失守；{volume_text}"
        )
    if key_position in ("inside_first_support", "near_first_support") and support:
        close_word = "收盘" if market_status != "交易中" else "价格"
        return (
            f"{close_word}接近第一支撑区 {support.lower:.2f}–{support.upper:.2f} 元；"
            f"该区间只是历史价格行为形成的观察区域，后续需观察价格是否在该区域企稳。{volume_text}"
        )
    if key_position == "above_first_resistance" and resistance:
        return (
            f"价格高于第一压力区 {resistance.lower:.2f}–{resistance.upper:.2f} 元；"
            f"需要观察后续交易日是否保持在压力区上方，不能只凭一次触及判断突破有效。{volume_text}"
        )
    if key_position in ("inside_first_resistance", "near_first_resistance") and resistance:
        return (
            f"价格接近第一压力区 {resistance.lower:.2f}–{resistance.upper:.2f} 元；"
            f"该区域来自历史价格行为，后续需观察是突破、回落，还是在区间附近反复。{volume_text}"
        )
    return f"价格目前位于主要支撑与压力之间，关键位置没有给出明确突破或跌破信号。{volume_text}"


def _volume_context(signals, profile, market_status: str) -> str:
    if market_status == "交易中":
        return "盘中成交量尚未完成，未用于放量/缩量判断。"

    return f"当日成交量约为此前20个完整交易日日均量的 {signals.volume_vs_twenty_day_avg:.2f} 倍。"


def _driver_reason(driver: str, signals, related_assets, comparison, events: list[Event], profile) -> str:
    by_key = {asset.key: asset for asset in related_assets}
    excluded_notes = [
        comparison.comparability_notes.get(key, "未参与判断")
        for key in profile.fundamental_drivers
        if comparison.relative_returns.get(key) is None
    ]

    if excluded_notes:
        return (
            "核心相关资产数据时间口径尚未完全对齐，因此当前不能可靠判断此次股价变化"
            "是否由核心驱动或市场 Beta 驱动，暂不强行归因。"
        )

    if driver != "unclear":
        event_text = _event_context(events)
        return (
            f"在时间口径一致的数据中，{_driver_text(driver, profile)}与当前股价变化方向较接近，"
            f"可以作为解释线索，但不能直接视为因果确认。{event_text}"
        )

    return _unclear_driver_reason(signals, by_key, events, profile)


def _unclear_driver_reason(signals, by_key, events: list[Event], profile) -> str:
    paired_key = _paired_listing_driver(profile)
    paired_asset = by_key.get(paired_key) if paired_key else None
    benchmark_asset = by_key.get(profile.benchmark)
    other_driver_assets = [
        asset
        for key, asset in by_key.items()
        if key in profile.fundamental_drivers and key not in {profile.benchmark, paired_key}
    ]

    parts = []
    if paired_asset and _same_direction(signals.one_day_change_pct, paired_asset.one_day_return_pct):
        parts.append(f"{profile.name}与{paired_asset.name}同步走弱")
    elif paired_asset and paired_asset.one_day_return_pct is not None:
        parts.append(f"{profile.name}与{paired_asset.name}走势不同步")

    mild_other_assets = [
        asset.name
        for asset in other_driver_assets
        if asset.one_day_return_pct is not None
        and abs(asset.one_day_return_pct) < abs(signals.one_day_change_pct) * 0.5
    ]
    if mild_other_assets and signals.one_day_change_pct <= -SIGNIFICANT_ONE_DAY_MOVE_PCT:
        parts.append(f"{'、'.join(mild_other_assets)}未出现对应幅度的恶化")

    if benchmark_asset and benchmark_asset.one_day_return_pct is not None:
        parts.append(f"{benchmark_asset.name}当日涨跌幅为 {benchmark_asset.one_day_return_pct:+.2f}%")

    if parts:
        return f"{'，'.join(parts)}；当前只能确认股票端价格明显变化，尚不能可靠归因到单一核心驱动。{_event_context(events)}"

    return f"{profile.name}与相关资产之间的关系不够一致，当前不强行归因。{_event_context(events)}"


def _event_context(events: list[Event]) -> str:
    if any(event.relevance_level == "company_direct" for event in events):
        return "当前已保留公司直接相关的重要事件，需结合事件事实继续验证。"
    if events:
        return "当前已保留重要事件，但尚不足以单独确认驱动来源。"
    return "当前没有保留足以单独解释价格变化的重大事件。"


def _same_direction(left: float | None, right: float | None) -> bool:
    if left is None or right is None:
        return False
    return (left < 0 and right < 0) or (left > 0 and right > 0)



def _build_reassessment_conditions(price_levels, profile) -> list[str]:
    conditions = []

    if price_levels.support_zones:
        conditions.append(_downside_price_condition(price_levels.support_zones[0]))

    if price_levels.resistance_zones:
        conditions.append(_upside_price_condition(price_levels.resistance_zones[0]))

    conditions.append(_driver_condition(profile))
    conditions.append(_event_condition())
    return conditions[:4]


def _downside_price_condition(support_zone) -> str:
    return f"收盘跌破第一支撑区下沿 {support_zone.lower:.2f} 元，并在后续交易日未能收回。"


def _upside_price_condition(resistance_zone) -> str:
    return f"收盘重新站上第一压力区上沿 {resistance_zone.upper:.2f} 元，并在后续交易日保持其上。"


def _driver_condition(profile) -> str:
    driver_names = _profile_driver_names(profile)
    if driver_names:
        return f"{'、'.join(driver_names)}等核心相关驱动与股价弱势开始形成持续一致的恶化信号。"
    return "核心相关驱动与股价弱势开始形成持续一致的恶化信号。"


def _event_condition() -> str:
    return "出现可能显著改变公司经营、资产价值、盈利预期或核心投资逻辑的重大新事件。"


def _profile_driver_names(profile) -> list[str]:
    names_by_key = {asset.key: asset.name for asset in profile.related_assets}
    return [
        names_by_key[asset_key]
        for asset_key in profile.fundamental_drivers
        if asset_key in names_by_key
    ]


def _confidence(related_assets, comparison, events: list[Event], driver: str, market_status: str) -> str:
    missing_count = sum(
        1 for asset in related_assets
        if asset.one_day_return_pct is None
    )

    comparable_count = sum(
        1 for value in comparison.relative_returns.values()
        if value is not None
    )

    if market_status == "交易中":
        return "低"

    if comparable_count == 0:
        return "低"

    if missing_count >= 2 or driver == "unclear":
        return "低"

    if comparison.h_share_divergence_label == "明显背离":
        return "低"

    if any(
        event.source_type == "news"
        and (
            "正文未可靠获取" in event.summary
            or "相关性不足" in event.summary
        )
        for event in events
    ):
        return "低"

    if events and missing_count == 0:
        return "中"

    return "中"


def _build_analysis_snapshot(
    quote,
    signals,
    price_levels,
    related_assets,
    comparison,
    events: list[Event],
    profile,
    market_status: str,
    price_state: str,
    key_position: str,
    key_position_rule: str,
    action: str,
) -> dict:
    resistance_distance = _distance_to_first_resistance_pct(quote.latest_price, price_levels)
    support_distance = _distance_to_first_support_pct(quote.latest_price, price_levels)
    used_related_assets = []
    excluded_related_assets = []

    for asset in related_assets:
        if asset.key == profile.core_asset_key:
            continue
        if comparison.relative_returns.get(asset.key) is not None:
            used_related_assets.append(asset.key)
        else:
            excluded_related_assets.append({
                "key": asset.key,
                "reason": comparison.comparability_notes.get(asset.key, "未参与判断"),
            })

    volume_used = market_status != "交易中"

    return {
        "current_price": quote.latest_price,
        "five_day_change_pct": signals.five_day_change_pct,
        "twenty_day_change_pct": signals.twenty_day_change_pct,
        "distance_to_first_resistance_pct": resistance_distance,
        "distance_to_first_support_pct": support_distance,
        "market_status": market_status,
        "used_related_assets": used_related_assets,
        "excluded_related_assets": excluded_related_assets,
        "volume_metric_used": volume_used,
        "events_used": [
            {
                "title": event.title,
                "source": event.source,
                "relevance_level": event.relevance_level,
                "importance_score": event.importance_score,
            }
            for event in events
        ],
        "price_state": price_state,
        "key_position": key_position,
        "key_position_rule": key_position_rule,
        "action": action,
    }


def _paired_listing_driver(profile) -> str | None:
    stock_asset_types = {"a_stock", "hk_stock", "us_stock", "stock"}
    configs_by_key = {asset.key: asset for asset in profile.related_assets}
    for asset_key in profile.fundamental_drivers:
        config = configs_by_key.get(asset_key)
        if (
            config is not None
            and asset_key != profile.benchmark
            and asset_key != profile.core_asset_key
            and config.asset_type in stock_asset_types
        ):
            return asset_key
    return None


def _distance_to_first_resistance_pct(current_price: float, price_levels) -> float | None:
    if not price_levels.resistance_zones:
        return None

    resistance = price_levels.resistance_zones[0]
    return max((resistance.lower - current_price) / current_price * 100, 0)


def _distance_to_first_support_pct(current_price: float, price_levels) -> float | None:
    if not price_levels.support_zones:
        return None

    support = price_levels.support_zones[0]
    return max((current_price - support.upper) / current_price * 100, 0)


def _abs_le(value: float | None, threshold: float) -> bool:
    return value is not None and abs(value) <= threshold


def _driver_text(driver: str, profile=None) -> str:
    names = {
        "company_specific": "公司自身事件",
        "market_beta": "整体市场Beta",
        "mixed": "多因素共同驱动",
        "unclear": "驱动不明确",
    }
    if profile is not None:
        names.update({asset.key: f"{asset.name}因素" for asset in profile.related_assets})
    return names.get(driver, driver)


def _event_days_ago(event: Event) -> int:
    try:
        event_date = datetime.strptime(event.published_at[:10], "%Y-%m-%d")
    except ValueError:
        return 999

    return (datetime.now() - event_date).days
