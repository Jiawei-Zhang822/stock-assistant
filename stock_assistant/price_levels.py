from dataclasses import dataclass

from stock_assistant.history import HistoricalData


ZONE_WIDTH_PCT = 0.01
MIN_TOUCH_COUNT = 2
HIGH_VOLUME_MULTIPLIER = 1.5
CONFIRM_CLOSE_DAYS = 2
NEAR_INTEGER_MAX_DISTANCE_PCT = 0.08
GAP_THRESHOLD_PCT = 0.02


@dataclass
class PriceZone:
    lower: float
    upper: float
    basis: list[str]
    touch_count: int = 0
    zone_type: str = "neutral"


@dataclass
class GapZone:
    lower: float
    upper: float
    date: str
    direction: str


@dataclass
class PriceLevelAnalysis:
    resistance_zones: list[PriceZone]
    support_zones: list[PriceZone]
    twenty_day_vwap: float | None
    nearby_integer_levels: list[float]
    gap_zones: list[GapZone]
    current_status: str
    risk_note: str
    breakout_note: str


def analyze_price_levels(quote, history_data: HistoricalData) -> PriceLevelAnalysis:
    bars = history_data.bars
    if len(bars) < 20:
        return PriceLevelAnalysis([], [], None, [], [], "历史数据不足，暂无明显支撑/压力", "", "")

    current_price = quote.latest_price
    avg_20_volume = _average(bar.volume_shares for bar in bars[-20:])
    twenty_day_vwap = _calculate_vwap(bars[-20:])
    candidates = _build_candidate_zones(bars, twenty_day_vwap)

    resistance_zones = _select_zones(
        [zone for zone in candidates if zone.upper >= current_price],
        current_price,
        "resistance",
    )
    support_zones = _select_zones(
        [zone for zone in candidates if zone.lower <= current_price],
        current_price,
        "support",
    )
    nearby_integer_levels = _nearby_integer_levels(current_price)
    gap_zones = _find_gap_zones(bars)
    current_status = _breakout_status(quote, bars, resistance_zones, support_zones, avg_20_volume)

    first_support = support_zones[0] if support_zones else None
    first_resistance = resistance_zones[0] if resistance_zones else None

    return PriceLevelAnalysis(
        resistance_zones=resistance_zones,
        support_zones=support_zones,
        twenty_day_vwap=twenty_day_vwap,
        nearby_integer_levels=nearby_integer_levels,
        gap_zones=gap_zones,
        current_status=current_status,
        risk_note=_risk_note(first_support),
        breakout_note=_breakout_note(first_resistance),
    )


def _build_candidate_zones(bars, twenty_day_vwap: float | None) -> list[PriceZone]:
    candidates = []
    lookbacks = [(20, "20日"), (60, "60日"), (120, "120日")]

    for days, label in lookbacks:
        if len(bars) < days:
            continue
        recent_bars = bars[-days:]
        high = max(bar.high for bar in recent_bars)
        low = min(bar.low for bar in recent_bars)
        candidates.append(_zone_from_price(high, [f"{label}高点"]))
        candidates[-1].zone_type = "resistance"
        candidates.append(_zone_from_price(low, [f"{label}低点"]))
        candidates[-1].zone_type = "support"

    swing_high_zones, swing_low_zones = _find_repeated_swing_zones(bars)
    candidates.extend(swing_high_zones)
    candidates.extend(swing_low_zones)

    volume_zone = _volume_cluster_zone(bars)
    if volume_zone is not None:
        candidates.append(volume_zone)

    if twenty_day_vwap is not None:
        candidates.append(_zone_from_price(twenty_day_vwap, ["接近20日VWAP"]))

    return _merge_zones(candidates)


def _find_repeated_swing_zones(bars) -> tuple[list[PriceZone], list[PriceZone]]:
    swing_highs = []
    swing_lows = []

    for index in range(1, len(bars) - 1):
        previous_bar = bars[index - 1]
        current_bar = bars[index]
        next_bar = bars[index + 1]

        if current_bar.high > previous_bar.high and current_bar.high > next_bar.high:
            swing_highs.append(current_bar.high)

        if current_bar.low < previous_bar.low and current_bar.low < next_bar.low:
            swing_lows.append(current_bar.low)

    high_zones = _cluster_touch_prices(swing_highs, "历史多次冲高")
    low_zones = _cluster_touch_prices(swing_lows, "历史多次止跌")
    return high_zones, low_zones


def _cluster_touch_prices(prices: list[float], basis: str) -> list[PriceZone]:
    zones = []
    zone_type = "resistance" if "冲高" in basis else "support"

    for price in sorted(prices):
        matched_zone = None
        for zone in zones:
            midpoint = (zone.lower + zone.upper) / 2
            if abs(price - midpoint) / midpoint <= ZONE_WIDTH_PCT:
                matched_zone = zone
                break

        if matched_zone is None:
            zones.append(_zone_from_price(price, [basis], touch_count=1))
            zones[-1].zone_type = zone_type
        else:
            matched_zone.lower = min(matched_zone.lower, price * (1 - ZONE_WIDTH_PCT))
            matched_zone.upper = max(matched_zone.upper, price * (1 + ZONE_WIDTH_PCT))
            matched_zone.touch_count += 1

    return [
        zone
        for zone in zones
        if zone.touch_count >= MIN_TOUCH_COUNT
    ]


def _volume_cluster_zone(bars) -> PriceZone | None:
    if not bars:
        return None

    min_price = min(bar.low for bar in bars)
    max_price = max(bar.high for bar in bars)
    bucket_size = max((max_price - min_price) / 20, 0.01)
    buckets = {}

    for bar in bars:
        typical_price = (bar.high + bar.low + bar.close) / 3
        bucket_index = int((typical_price - min_price) / bucket_size)
        buckets[bucket_index] = buckets.get(bucket_index, 0) + bar.volume_shares

    best_bucket = max(buckets, key=buckets.get)
    lower = min_price + best_bucket * bucket_size
    upper = lower + bucket_size
    return PriceZone(
        lower=lower,
        upper=upper,
        basis=["成交密集区"],
        touch_count=0,
        zone_type="neutral",
    )


def _select_zones(zones: list[PriceZone], current_price: float, zone_type: str) -> list[PriceZone]:
    if zone_type == "resistance":
        valid_zones = [
            zone for zone in zones
            if zone.zone_type in ("resistance", "neutral") and zone.lower > current_price
        ]
        sorted_zones = sorted(valid_zones, key=lambda zone: zone.lower - current_price)
    else:
        valid_zones = [
            zone for zone in zones
            if zone.zone_type in ("support", "neutral") and zone.upper < current_price
        ]
        sorted_zones = sorted(valid_zones, key=lambda zone: current_price - zone.upper)

    selected = []
    for zone in sorted_zones:
        if len(zone.basis) == 0:
            continue
        if _overlaps_any(zone, selected):
            continue
        selected.append(zone)
        if len(selected) >= 2:
            break

    return selected


def _merge_zones(zones: list[PriceZone]) -> list[PriceZone]:
    merged = []

    for zone in sorted(zones, key=lambda item: item.lower):
        overlapping = None
        for existing_zone in merged:
            zone_midpoint = (zone.lower + zone.upper) / 2
            existing_midpoint = (existing_zone.lower + existing_zone.upper) / 2
            midpoint_distance = abs(zone_midpoint - existing_midpoint) / existing_midpoint
            if zone.zone_type == existing_zone.zone_type and midpoint_distance <= ZONE_WIDTH_PCT:
                overlapping = existing_zone
                break

        if overlapping is None:
            merged.append(zone)
        else:
            overlapping.lower = min(overlapping.lower, zone.lower)
            overlapping.upper = max(overlapping.upper, zone.upper)
            for basis in zone.basis:
                if basis not in overlapping.basis:
                    overlapping.basis.append(basis)
            overlapping.touch_count += zone.touch_count

    return merged


def _overlaps_any(zone: PriceZone, selected_zones: list[PriceZone]) -> bool:
    return any(zone.lower <= selected.upper and zone.upper >= selected.lower for selected in selected_zones)


def _zone_from_price(price: float, basis: list[str], touch_count: int = 0) -> PriceZone:
    return PriceZone(
        lower=price * (1 - ZONE_WIDTH_PCT),
        upper=price * (1 + ZONE_WIDTH_PCT),
        basis=basis,
        touch_count=touch_count,
    )


def _calculate_vwap(bars) -> float | None:
    valid_bars = [bar for bar in bars if bar.volume_shares > 0]
    if not valid_bars:
        return None

    total_value = sum(((bar.high + bar.low + bar.close) / 3) * bar.volume_shares for bar in valid_bars)
    total_volume = sum(bar.volume_shares for bar in valid_bars)
    return total_value / total_volume


def _nearby_integer_levels(current_price: float) -> list[float]:
    lower_level = int(current_price // 5) * 5
    levels = [lower_level, lower_level + 5, lower_level + 10]
    return [
        float(level)
        for level in levels
        if level > 0 and abs(level - current_price) / current_price <= NEAR_INTEGER_MAX_DISTANCE_PCT
    ]


def _find_gap_zones(bars) -> list[GapZone]:
    gaps = []

    for previous_bar, current_bar in zip(bars, bars[1:]):
        if current_bar.low > previous_bar.high * (1 + GAP_THRESHOLD_PCT):
            gaps.append(
                GapZone(
                    lower=previous_bar.high,
                    upper=current_bar.low,
                    date=current_bar.date,
                    direction="向上跳空",
                )
            )
        elif current_bar.high < previous_bar.low * (1 - GAP_THRESHOLD_PCT):
            gaps.append(
                GapZone(
                    lower=current_bar.high,
                    upper=previous_bar.low,
                    date=current_bar.date,
                    direction="向下跳空",
                )
            )

    return gaps[-3:]


def _breakout_status(quote, bars, resistance_zones, support_zones, avg_20_volume: float) -> str:
    if not bars:
        return "历史数据不足，暂无法判断突破/跌破状态"

    last_closes = [bar.close for bar in bars[-CONFIRM_CLOSE_DAYS:]]
    current_volume_is_high = quote.volume_shares >= avg_20_volume * HIGH_VOLUME_MULTIPLIER

    if resistance_zones:
        first_resistance = resistance_zones[0]
        if quote.latest_price > first_resistance.upper and current_volume_is_high:
            if all(close > first_resistance.upper for close in last_closes):
                return "收盘已连续站上第一压力区，且当前成交量明显高于20日均量，突破得到初步确认"
            return "放量突破第一压力区，等待连续收盘站稳确认"
        if quote.latest_price <= first_resistance.upper:
            return "尚未有效突破第一压力区"

    if support_zones:
        first_support = support_zones[0]
        if quote.latest_price < first_support.lower and current_volume_is_high:
            if all(close < first_support.lower for close in last_closes):
                return "收盘已连续跌破第一支撑区，且当前成交量明显高于20日均量，跌破得到初步确认"
            return "放量跌破第一支撑区，等待连续收盘确认"

    return "当前价格位于主要支撑和压力之间，暂无明确突破/跌破确认"


def _risk_note(first_support: PriceZone | None) -> str:
    if first_support is None:
        return "历史依据不足，暂无明确短期风险观察区。"

    return (
        f"若收盘跌破 {first_support.lower:.2f}–{first_support.upper:.2f} 支撑区"
        f"并且成交量超过20日均量的 {HIGH_VOLUME_MULTIPLIER:.1f} 倍，短期趋势可能转弱。"
    )


def _breakout_note(first_resistance: PriceZone | None) -> str:
    if first_resistance is None:
        return "历史依据不足，暂无明确突破观察区。"

    return (
        f"若收盘站上 {first_resistance.upper:.2f} 元并且成交量超过20日均量的 "
        f"{HIGH_VOLUME_MULTIPLIER:.1f} 倍，可能意味着原压力区域被有效突破。"
    )


def _average(values) -> float:
    values = list(values)
    return sum(values) / len(values)
