from dataclasses import dataclass

from stock_assistant.related_assets import RelatedAssetPerformance


@dataclass
class RelativeComparison:
    core_return_1d_pct: float | None
    core_return_5d_pct: float | None
    core_return_20d_pct: float | None
    relative_returns: dict[str, float | None]
    comparability_notes: dict[str, str]
    benchmark_relative_pct: float | None
    paired_listing_divergence_pct: float | None
    h_share_divergence_label: str
    objective_observation: str
    zijin_a_return_1d_pct: float | None = None
    zijin_a_return_5d_pct: float | None = None
    zijin_a_return_20d_pct: float | None = None
    relative_to_csi300_pct: float | None = None
    relative_to_gold_pct: float | None = None
    relative_to_copper_pct: float | None = None
    h_share_divergence_pct: float | None = None


def compare_related_assets(
    performances: list[RelatedAssetPerformance],
    profile,
) -> RelativeComparison:
    by_key = {performance.key: performance for performance in performances}
    core = by_key[profile.core_asset_key]
    relative_returns = {}
    comparability_notes = {}

    for asset_key in profile.fundamental_drivers:
        asset = by_key.get(asset_key)
        if asset is None:
            relative_returns[asset_key] = None
            comparability_notes[asset_key] = "相关资产缺失，暂不计算"
            continue
        if not _returns_are_comparable(core, asset):
            relative_returns[asset_key] = None
            comparability_notes[asset_key] = _comparability_note(core, asset)
            continue
        relative_returns[asset_key] = _diff(core.one_day_return_pct, asset.one_day_return_pct)
        comparability_notes[asset_key] = "时间口径一致"

    benchmark_relative = relative_returns.get(profile.benchmark)
    paired_listing_key = _first_non_benchmark_driver(profile)
    paired_listing_divergence = relative_returns.get(paired_listing_key)

    relative_to_csi300 = relative_returns.get("csi300")
    relative_to_gold = relative_returns.get("gold")
    relative_to_copper = relative_returns.get("copper")
    h_share_divergence = relative_returns.get("zijin_h")

    return RelativeComparison(
        core_return_1d_pct=core.one_day_return_pct,
        core_return_5d_pct=core.five_day_return_pct,
        core_return_20d_pct=core.twenty_day_return_pct,
        relative_returns=relative_returns,
        comparability_notes=comparability_notes,
        benchmark_relative_pct=benchmark_relative,
        paired_listing_divergence_pct=paired_listing_divergence,
        relative_to_csi300_pct=relative_to_csi300,
        relative_to_gold_pct=relative_to_gold,
        relative_to_copper_pct=relative_to_copper,
        h_share_divergence_pct=h_share_divergence,
        h_share_divergence_label=_divergence_label(h_share_divergence),
        objective_observation=_objective_observation(relative_returns, profile),
        zijin_a_return_1d_pct=core.one_day_return_pct,
        zijin_a_return_5d_pct=core.five_day_return_pct,
        zijin_a_return_20d_pct=core.twenty_day_return_pct,
    )


def compare_zijin_related_assets(
    performances: list[RelatedAssetPerformance],
) -> RelativeComparison:
    from stock_assistant.profiles import get_analysis_profile

    return compare_related_assets(performances, get_analysis_profile("601899"))


def _diff(left: float | None, right: float | None) -> float | None:
    if left is None or right is None:
        return None

    return left - right


def _returns_are_comparable(
    left: RelatedAssetPerformance,
    right: RelatedAssetPerformance,
) -> bool:
    if not left.returns_complete or not right.returns_complete:
        return False

    if left.return_end_date != right.return_end_date:
        return False

    return True


def _comparability_note(
    left: RelatedAssetPerformance,
    right: RelatedAssetPerformance,
) -> str:
    if not left.returns_complete or not right.returns_complete:
        return "时间口径不一致，盘中数据未完成，暂不计算"

    if left.return_end_date != right.return_end_date:
        return (
            "时间口径不一致，"
            f"核心标的截止 {left.return_end_date}，"
            f"相关资产截止 {right.return_end_date}，暂不计算"
        )

    return "时间口径不一致，暂不计算"


def _divergence_label(value: float | None) -> str:
    if value is None:
        return "暂无可靠数据"

    if abs(value) >= 3:
        return "明显背离"

    if abs(value) >= 1:
        return "轻微背离"

    return "基本同步"


def _objective_observation(
    relative_returns: dict[str, float | None],
    profile,
) -> str:
    values = list(relative_returns.values())
    if any(value is None for value in values):
        return "相关资产数据不完整，暂不生成综合观察。"

    average_relative = sum(values) / len(values)
    threshold = profile.analysis_parameters.observation_threshold_pct

    if average_relative >= threshold:
        return f"按规则：{profile.name}今日明显跑赢相关资产。"

    if average_relative <= -threshold:
        return f"按规则：{profile.name}今日明显跑输相关资产。"

    return f"按规则：{profile.name}今日与相关资产基本同步。"


def _first_non_benchmark_driver(profile) -> str | None:
    for asset_key in profile.fundamental_drivers:
        if asset_key != profile.benchmark:
            return asset_key
    return None
