from dataclasses import dataclass, field

from stock_assistant.events import EventSourceConfig
from stock_assistant.related_assets import RelatedAssetConfig


@dataclass
class AnalysisParameters:
    driver_close_return_diff_pct: float = 1.0
    driver_clear_return_diff_pct: float = 2.0
    recent_event_days: int = 7
    strong_5d_return_pct: float = 3.0
    strong_20d_return_pct: float = 8.0
    weak_5d_return_pct: float = -3.0
    weak_20d_return_pct: float = -8.0
    near_resistance_pct: float = 2.0
    far_from_support_pct: float = 4.0
    extended_20d_return_pct: float = 15.0
    high_volume_multiplier: float = 1.5
    divergence_threshold_pct: float = 3.0
    mild_divergence_threshold_pct: float = 1.0
    observation_threshold_pct: float = 2.0


@dataclass
class AnalysisProfile:
    ticker: str
    name: str
    market: str
    benchmark: str
    core_asset_key: str
    related_assets: list[RelatedAssetConfig]
    fundamental_drivers: list[str]
    important_event_types: list[str]
    analysis_parameters: AnalysisParameters = field(default_factory=AnalysisParameters)
    event_sources: list[EventSourceConfig] = field(default_factory=list)
    news_queries: list[str] = field(default_factory=list)
    news_days: int = 7
    company_event_days: int = 30


ZIJIN_PROFILE = AnalysisProfile(
    ticker="601899",
    name="紫金矿业 A股",
    market="上海证券交易所",
    benchmark="csi300",
    core_asset_key="zijin_a",
    related_assets=[
        RelatedAssetConfig("zijin_a", "紫金A股", "a_stock", "601899", "元", "人民币"),
        RelatedAssetConfig("zijin_h", "紫金H股", "hk_stock", "02899", "港元", "港币"),
        RelatedAssetConfig("gold", "黄金", "foreign_future", "XAU", "美元/盎司", "美元"),
        RelatedAssetConfig("copper", "铜", "foreign_future", "CAD", "美元/吨", "美元"),
        RelatedAssetConfig("csi300", "沪深300", "cn_index", "sh000300", "点", "人民币"),
    ],
    fundamental_drivers=["zijin_h", "gold", "copper", "csi300"],
    important_event_types=[
        "earnings",
        "production_cost",
        "acquisition_asset",
        "mine_operation",
        "country_policy",
        "dividend_financing",
        "regulatory_legal",
    ],
    event_sources=[
        EventSourceConfig(
            name="紫金矿业官网 A股公告",
            source_type="company",
            asset_ticker="601899",
            url="https://www.zjky.cn/investor/Agu.jsp",
            parser="zijin_official",
        ),
        EventSourceConfig(
            name="紫金矿业官网 H股公告",
            source_type="company",
            asset_ticker="02899",
            url="https://www.zjky.cn/investor/Hgu.jsp",
            parser="zijin_official",
        ),
        EventSourceConfig(
            name="上海证券交易所公告",
            source_type="exchange",
            asset_ticker="601899",
            url="",
            parser="not_available_yet",
            optional=True,
        ),
        EventSourceConfig(
            name="港交所披露易公告",
            source_type="exchange",
            asset_ticker="02899",
            url="",
            parser="not_available_yet",
            optional=True,
        ),
        EventSourceConfig(
            name="高质量新闻发现层（白名单媒体搜索）",
            source_type="news",
            asset_ticker="601899/02899",
            url="",
            parser="tavily_news",
            optional=True,
        ),
    ],
    news_queries=[
        (
            "紫金矿业 OR Zijin Mining OR (紫金 铜) OR (紫金 黄金) OR "
            "(紫金 矿山) OR (紫金 并购) OR (紫金 刚果)"
        ),
    ],
)


ANALYSIS_PROFILES = {
    "601899": ZIJIN_PROFILE,
}


def get_analysis_profile(ticker: str) -> AnalysisProfile:
    return ANALYSIS_PROFILES[ticker]
