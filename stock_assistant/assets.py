from dataclasses import dataclass


@dataclass
class Asset:
    ticker: str
    name: str
    market: str
    asset_type: str


TEST_ASSETS = [
    Asset(
        ticker="601899",
        name="紫金矿业 A 股",
        market="上海证券交易所",
        asset_type="股票",
    ),
    Asset(
        ticker="02899",
        name="紫金矿业 H 股",
        market="香港交易所",
        asset_type="股票",
    ),
]
