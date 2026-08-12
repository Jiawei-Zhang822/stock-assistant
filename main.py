import sys
from datetime import datetime

from stock_assistant.analysis import analyze_decision
from stock_assistant.assets import TEST_ASSETS
from stock_assistant.comparison import compare_related_assets
from stock_assistant.events import fetch_recent_important_events
from stock_assistant.history import calculate_market_signals, get_a_stock_history
from stock_assistant.market_data import get_a_stock_quote
from stock_assistant.market_status import get_a_share_market_status
from stock_assistant.price_levels import analyze_price_levels
from stock_assistant.profiles import get_analysis_profile
from stock_assistant.related_assets import get_related_asset_performances


sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")


def format_cny_amount(amount):
    if amount is None:
        return "暂无可靠数据"

    if abs(amount) >= 100_000_000:
        return f"{amount / 100_000_000:.2f} 亿元"

    if abs(amount) >= 10_000:
        return f"{amount / 10_000:.2f} 万元"

    return f"{amount:.2f} 元"


def format_shares(amount):
    return f"{amount:.0f} 股"


def format_pct(value):
    if value is None:
        return "暂无可靠数据"

    return f"{value:+.2f}%"


def format_distance_to_zone(current_price, zone):
    if zone is None:
        return "暂无可靠数据"

    if current_price < zone.lower:
        distance = (zone.lower - current_price) / current_price * 100
    elif current_price > zone.upper:
        distance = (zone.upper - current_price) / current_price * 100
    else:
        distance = 0

    return f"{distance:+.2f}%"


def format_event_type(event_type):
    event_type_names = {
        "earnings": "财报/业绩",
        "production_cost": "产量/成本",
        "acquisition_asset": "并购/资产",
        "mine_operation": "矿山运营",
        "country_policy": "资源国政策",
        "dividend_financing": "分红/融资",
        "regulatory_legal": "监管/法律",
        "other": "其他重大事项",
    }
    return event_type_names.get(event_type, event_type)


def format_driver(driver, profile=None):
    driver_names = {
        "company_specific": "公司自身事件驱动",
        "gold": "黄金因素",
        "copper": "铜因素",
        "market_beta": "整体市场Beta",
        "mixed": "多因素共同驱动",
        "unclear": "驱动不明确",
    }
    if profile is not None:
        driver_names.update(
            {asset.key: f"{asset.name}因素" for asset in profile.related_assets}
        )
    return driver_names.get(driver, driver)


def format_trend_status(status):
    status_names = {
        "strong": "偏强",
        "neutral": "中性",
        "weakening": "转弱",
    }
    return status_names.get(status, status)


def format_risk_reward(status):
    status_names = {
        "favorable": "风险收益较有利",
        "balanced": "中性",
        "less_favorable": "风险收益开始变差",
    }
    return status_names.get(status, status)


def format_source_type(source_type):
    source_type_names = {
        "company": "公司公告",
        "exchange": "交易所公告",
        "news": "新闻",
    }
    return source_type_names.get(source_type, source_type)


def format_data_source(data_source):
    source_names = {
        "AKShare Eastmoney stock_zh_a_spot_em": "AKShare 东方财富实时行情接口",
        "AKShare stock_zh_a_spot + Tencent stock_zh_a_spot_tx": (
            "AKShare 实时行情接口 + 腾讯换手率数据"
        ),
        "Tencent direct quote API": "腾讯单股实时行情接口",
    }
    return source_names.get(data_source, data_source)


def format_raw_volume_unit(unit):
    unit_names = {
        "hands": "手",
        "shares": "股",
    }
    return unit_names.get(unit, unit)


def format_raw_turnover_unit(unit):
    unit_names = {
        "CNY": "元",
    }
    return unit_names.get(unit, unit)


def main():
    profile = get_analysis_profile("601899")

    print("测试资产:")
    for asset in TEST_ASSETS:
        print(f"证券代码: {asset.ticker}")
        print(f"名称: {asset.name}")
        print(f"市场: {asset.market}")
        print(f"资产类型: {asset.asset_type}")
        print()

    print("A 股实时行情:")
    try:
        quote = get_a_stock_quote(profile.ticker)
    except Exception as error:
        print(f"实时行情获取失败: {error}")
        return

    try:
        history_data = get_a_stock_history(profile.ticker, trading_days=120)
        signals = calculate_market_signals(quote, history_data)
    except Exception as error:
        print(f"历史行情获取失败: {error}")
        return

    market_status = get_a_share_market_status()
    latest_history_bar = history_data.bars[-1]
    today_text = datetime.now().strftime("%Y-%m-%d")
    official_close = None
    close_check = ""

    if market_status == "已收盘":
        official_close = quote.latest_price
        if latest_history_bar.date == today_text:
            history_close = latest_history_bar.close
            close_diff = abs(history_close - quote.latest_price)
            if close_diff < 0.01:
                close_check = "今日历史收盘价与实时接口最终价格一致。"
            else:
                close_check = f"今日历史收盘价与实时接口最新价相差 {close_diff:.2f} 元。"
        else:
            close_check = (
                f"历史日线最近日期为 {latest_history_bar.date}，尚未更新到今天，"
                "暂无法用历史 close 校验。"
            )

    print(f"证券代码: {quote.ticker}")
    print(f"名称: {quote.name}")
    print(f"市场状态: {market_status}")
    print(f"最新价: {quote.latest_price} 元")
    if official_close is not None:
        print(f"今日收盘价: {official_close:.2f} 元")
        print(f"收盘价校验: {close_check}")
    elif market_status == "交易中":
        print("今日收盘价: 尚未收盘，实时最新价不作为正式 close")
    print(f"涨跌幅: {quote.change_percent}%")
    print(f"今开: {quote.open_price} 元")
    print(f"最高: {quote.high_price} 元")
    print(f"最低: {quote.low_price} 元")
    print(f"昨收: {quote.previous_close} 元")
    print(f"成交量: {quote.volume_shares:.0f} 股")
    print(f"成交额: {format_cny_amount(quote.turnover_cny)}")
    print(f"换手率: {quote.turnover_rate_pct}%")
    print(
        "原始成交量: "
        f"{quote.raw_volume} {format_raw_volume_unit(quote.raw_volume_unit)} "
        f"-> {quote.volume_shares:.0f} 股"
    )
    print(
        "原始成交额: "
        f"{quote.raw_turnover} {format_raw_turnover_unit(quote.raw_turnover_unit)} "
        f"-> {quote.turnover_cny:.2f} 元"
    )
    print(
        "原始换手率: "
        f"{quote.raw_turnover_rate} {quote.raw_turnover_rate_unit} -> {quote.turnover_rate_pct}%"
    )
    print(f"数据源: {format_data_source(quote.data_source)}")
    if quote.note:
        print(f"备注: {quote.note}")

    print()
    print("近期历史比较指标:")
    print(f"历史交易日数量: {len(history_data.bars)} 个")
    print(f"历史数据源: {signals.history_data_source}")
    if signals.history_note:
        print(f"历史备注: {signals.history_note}")
    print(f"1日涨跌幅: {signals.one_day_change_pct:.2f}%")
    print(f"5日涨跌幅: {signals.five_day_change_pct:.2f}%")
    print(f"20日涨跌幅: {signals.twenty_day_change_pct:.2f}%")
    print(f"最近20日最高价: {signals.twenty_day_high:.2f} 元")
    print(f"最近20日最低价: {signals.twenty_day_low:.2f} 元")
    print(f"距离20日最高价: {signals.distance_from_twenty_day_high_pct:.2f}%")
    print(f"距离20日最低价: {signals.distance_from_twenty_day_low_pct:.2f}%")
    print(f"最近5日平均成交量: {format_shares(signals.five_day_avg_volume_shares)}")
    print(f"最近20日平均成交量: {format_shares(signals.twenty_day_avg_volume_shares)}")
    if market_status == "交易中":
        print("当前成交量 / 20日平均成交量: 盘中数据未完成，暂不判断放量/缩量")
    else:
        print(f"当前成交量 / 20日平均成交量: {signals.volume_vs_twenty_day_avg:.2f} 倍")
    print(f"最近5日平均成交额: {format_cny_amount(signals.five_day_avg_turnover_cny)}")
    print(f"最近20日平均成交额: {format_cny_amount(signals.twenty_day_avg_turnover_cny)}")
    print(f"是否接近20日新高: {'是' if signals.is_near_twenty_day_high else '否'}")
    print(f"是否接近20日新低: {'是' if signals.is_near_twenty_day_low else '否'}")
    print(f"是否创20日新高: {'是' if signals.is_twenty_day_new_high else '否'}")
    print(f"是否创20日新低: {'是' if signals.is_twenty_day_new_low else '否'}")
    print(f"当前连续上涨交易日数: {signals.consecutive_up_days} 日")
    print(f"当前连续下跌交易日数: {signals.consecutive_down_days} 日")
    print(f"今日振幅: {signals.intraday_amplitude_pct:.2f}%")

    price_level_analysis = analyze_price_levels(quote, history_data)

    print()
    print("【关键价格区间】")
    if price_level_analysis.resistance_zones:
        first_resistance = price_level_analysis.resistance_zones[0]
        print(f"第一压力区: {first_resistance.lower:.2f}–{first_resistance.upper:.2f} 元")
        print(f"依据: {'；'.join(first_resistance.basis[:3])}")
        print(f"距现价: {format_distance_to_zone(quote.latest_price, first_resistance)}")
    else:
        print("第一压力区: 暂无明显压力")

    if len(price_level_analysis.resistance_zones) >= 2:
        second_resistance = price_level_analysis.resistance_zones[1]
        print(f"第二压力区: {second_resistance.lower:.2f}–{second_resistance.upper:.2f} 元")
        print(f"依据: {'；'.join(second_resistance.basis[:3])}")

    if price_level_analysis.support_zones:
        first_support = price_level_analysis.support_zones[0]
        print(f"第一支撑区: {first_support.lower:.2f}–{first_support.upper:.2f} 元")
        print(f"依据: {'；'.join(first_support.basis[:3])}")
        print(f"距现价: {format_distance_to_zone(quote.latest_price, first_support)}")
    else:
        print("第一支撑区: 暂无明显支撑")

    if len(price_level_analysis.support_zones) >= 2:
        second_support = price_level_analysis.support_zones[1]
        print(f"第二支撑区: {second_support.lower:.2f}–{second_support.upper:.2f} 元")
        print(f"依据: {'；'.join(second_support.basis[:3])}")

    if price_level_analysis.twenty_day_vwap is not None:
        print(f"20日VWAP: {price_level_analysis.twenty_day_vwap:.2f} 元")
    else:
        print("20日VWAP: 暂无可靠数据")

    if price_level_analysis.nearby_integer_levels:
        levels = "、".join(f"{level:.0f}" for level in price_level_analysis.nearby_integer_levels)
        print(f"附近整数心理关口: {levels} 元")

    if price_level_analysis.gap_zones:
        for gap in price_level_analysis.gap_zones:
            print(f"跳空缺口: {gap.date} {gap.direction} {gap.lower:.2f}–{gap.upper:.2f} 元")

    print("当前状态:")
    print(price_level_analysis.current_status)
    print(f"短期风险观察: {price_level_analysis.risk_note}")
    print(f"突破观察: {price_level_analysis.breakout_note}")

    print()
    print("【相关资产】")
    related_assets = get_related_asset_performances(
        quote,
        history_data,
        configs=profile.related_assets,
    )
    for asset in related_assets:
        print(
            f"{asset.name}: 1日 {format_pct(asset.one_day_return_pct)}，"
            f"5日 {format_pct(asset.five_day_return_pct)}，"
            f"20日 {format_pct(asset.twenty_day_return_pct)}"
        )
        print(
            f"  最新/最近收盘: "
            f"{asset.latest_price if asset.latest_price is not None else '暂无可靠数据'} {asset.quote_unit}；"
            f"状态: {asset.data_status}；数据时间: {asset.data_timestamp}；"
            f"数据源: {format_data_source(asset.data_source)}"
        )
        if asset.note:
            print(f"  备注: {asset.note}")

    comparison = compare_related_assets(related_assets, profile)

    print()
    print("【相对表现】")
    related_assets_by_key = {asset.key: asset for asset in related_assets}
    for asset_key in profile.fundamental_drivers:
        asset = related_assets_by_key.get(asset_key)
        if asset is None:
            continue
        relative_return = comparison.relative_returns.get(asset_key)
        print(f"相对{asset.name}: {format_pct(relative_return)}")
        if relative_return is None:
            print(f"  说明: {comparison.comparability_notes.get(asset_key, '时间口径不一致，暂不计算')}")

    if "zijin_h" in comparison.relative_returns:
        print(f"A/H 股背离: {format_pct(comparison.h_share_divergence_pct)}，{comparison.h_share_divergence_label}")
    print(f"客观观察: {comparison.objective_observation}")

    print()
    print("【重大事件】")
    event_result = fetch_recent_important_events(
        core_ticker=profile.ticker,
        days=profile.company_event_days,
        limit=3,
        profile=profile,
    )

    if not event_result.events:
        print("近期暂无足以明显改变投资判断的重要事件")
    else:
        for event in event_result.events:
            print()
            print(event.published_at)
            print(f"[{format_source_type(event.source_type)}] {event.title}")
            primary_source = event.primary_source or event.source
            supporting_sources = event.supporting_sources or []
            print(f"来源: {primary_source}")
            if supporting_sources:
                print(f"补充来源: {', '.join(supporting_sources)}")
            print(f"类型: {format_event_type(event.event_type)}")
            print(f"时间: {event.published_at}")
            print(f"摘要: {event.summary}")
            print(f"传导逻辑: {event.relevance_reason}")
            print(f"重要性评分: {event.importance_score}")
            print(f"链接: {event.url}")

    print()
    print("事件来源状态:")
    for status in event_result.source_statuses:
        result = "成功" if status.success else "失败"
        print(f"{status.name}: {result}，{status.message}")

    decision = analyze_decision(
        quote=quote,
        signals=signals,
        price_levels=price_level_analysis,
        related_assets=related_assets,
        comparison=comparison,
        events=event_result.events,
        profile=profile,
        market_status=market_status,
    )

    print()
    print("【分析判断】")
    print("Facts:")
    for fact in decision.facts:
        print(f"- {fact}")

    print()
    print("Analysis:")
    print(f"今日主要驱动: {format_driver(decision.driver, profile)}")
    print(f"趋势状态: {format_trend_status(decision.trend_status)}")
    print(f"风险收益: {format_risk_reward(decision.risk_reward)}")
    print(f"当前建议: {decision.recommendation}")
    print("理由:")
    for reason in decision.reasons:
        print(f"- {reason}")
    print("重新评估条件:")
    for condition in decision.reassessment_conditions:
        print(f"- {condition}")
    print(f"判断置信度: {decision.confidence}")


if __name__ == "__main__":
    main()
