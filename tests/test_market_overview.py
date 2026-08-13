import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import stock_assistant.market_overview as mo


def make_bars(asset_id="test", count=260, start_close=100.0):
    bars = []
    for index in range(count):
        month = 1 + (index // 28)
        day = 1 + (index % 28)
        bars.append(
            mo.DailyBar(
                asset_id=asset_id,
                date=f"2026-{month:02d}-{day:02d}",
                close=start_close + index,
                provider="test",
            )
        )
    return bars


def make_eia_excel(rows):
    output = BytesIO()
    pd.DataFrame(rows).to_excel(output, index=False, header=False)
    return output.getvalue()


class FakeResponse:
    def __init__(self, text, status_code=200, content_type="text/csv"):
        self.text = text
        self.content = text.encode("utf-8")
        self.status_code = status_code
        self.headers = {"Content-Type": content_type}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeJsonResponse:
    def __init__(self, data, status_code=200):
        self._data = data
        self.status_code = status_code
        self.content = b"{}"
        self.headers = {"Content-Type": "application/json"}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class MarketOverviewCalculationTests(unittest.TestCase):
    def test_v1_registry_uses_final_providers(self):
        self.assertNotIn("sp500_equal_weight", mo.ASSET_CONFIGS)
        self.assertNotIn("dxy", mo.ASSET_CONFIGS)
        self.assertEqual(mo.ASSET_CONFIGS["sp500"].provider, "akshare_us_index_sina")
        self.assertEqual(mo.ASSET_CONFIGS["sp500"].symbol, ".INX")
        self.assertEqual(mo.ASSET_CONFIGS["nasdaq100"].provider, "akshare_us_index_sina")
        self.assertEqual(mo.ASSET_CONFIGS["nasdaq100"].symbol, ".NDX")
        self.assertEqual(mo.ASSET_CONFIGS["vix"].provider, "cboe")
        self.assertEqual(mo.ASSET_CONFIGS["vix"].symbol, "VIX")
        self.assertEqual(mo.ASSET_CONFIGS["broad_dollar"].provider, "federal_reserve")
        self.assertEqual(mo.ASSET_CONFIGS["broad_dollar"].symbol, "JRXWTFB_N.B")
        self.assertEqual(mo.ASSET_CONFIGS["us10y"].provider, "us_treasury")
        self.assertEqual(mo.ASSET_CONFIGS["us10y"].symbol, "BC_10YEAR")
        self.assertEqual(mo.ASSET_CONFIGS["oil"].provider, "eia")
        self.assertEqual(mo.ASSET_CONFIGS["oil"].symbol, "RWTC")
        self.assertEqual(mo.MARKET_STRUCTURE_GROUPS["United States"][1], ["sp500", "nasdaq100", "russell2000"])

    def test_return_windows(self):
        series = mo.NormalizedDailySeries(
            asset_id="test",
            display_name="Test",
            market="Test",
            category="index",
            provider="test",
            frequency="daily",
            latest_observation_date="2026-10-08",
            fetched_at="2026-10-09 00:00:00",
            freshness_status="fresh",
            bars=make_bars(),
            success=True,
        )

        metrics = mo.calculate_return_metrics(series)

        self.assertAlmostEqual(metrics.one_day_pct, (359 - 358) / 358 * 100)
        self.assertAlmostEqual(metrics.five_day_pct, (359 - 354) / 354 * 100)
        self.assertAlmostEqual(metrics.twenty_day_pct, (359 - 339) / 339 * 100)
        self.assertAlmostEqual(metrics.three_month_pct, (359 - 296) / 296 * 100)
        self.assertAlmostEqual(metrics.ytd_pct, (359 - 100) / 100 * 100)
        self.assertEqual(metrics.distance_from_52w_high_pct, 0)

    def test_insufficient_history(self):
        series = mo.NormalizedDailySeries(
            asset_id="short",
            display_name="Short",
            market="Test",
            category="index",
            provider="test",
            frequency="daily",
            latest_observation_date="2026-01-20",
            fetched_at="2026-01-20 00:00:00",
            freshness_status="fresh",
            bars=make_bars(count=20),
            success=True,
        )

        metrics = mo.calculate_return_metrics(series)

        self.assertIsNone(metrics.twenty_day_pct)
        self.assertIsNone(metrics.three_month_pct)
        self.assertIsNone(metrics.distance_from_52w_high_pct)

    def test_akshare_us_index_normalize(self):
        frame = pd.DataFrame(
            {
                "date": ["2026-01-01", "2026-01-02"],
                "open": [100, 101],
                "high": [102, 103],
                "low": [99, 100],
                "close": [101, 102],
                "volume": [1000, 1100],
            }
        )

        with patch("stock_assistant.market_overview.ak.index_us_stock_sina", return_value=frame):
            bars = mo._fetch_us_index_sina(mo.ASSET_CONFIGS["sp500"], 10)

        self.assertEqual([bar.date for bar in bars], ["2026-01-01", "2026-01-02"])
        self.assertEqual(bars[-1].close, 102)
        self.assertEqual(bars[-1].provider, "akshare_us_index_sina")

    def test_us10y_bp_change(self):
        series = mo.NormalizedDailySeries(
            asset_id="us10y",
            display_name="US 10Y",
            market="United States",
            category="yield",
            provider="us_treasury",
            frequency="daily",
            latest_observation_date="2026-01-30",
            fetched_at="2026-01-30 00:00:00",
            freshness_status="fresh",
            bars=[
                mo.DailyBar("us10y", "2026-01-01", 4.00, "us_treasury"),
                mo.DailyBar("us10y", "2026-01-02", 4.05, "us_treasury"),
                mo.DailyBar("us10y", "2026-01-03", 4.10, "us_treasury"),
                mo.DailyBar("us10y", "2026-01-04", 4.20, "us_treasury"),
                mo.DailyBar("us10y", "2026-01-05", 4.30, "us_treasury"),
                mo.DailyBar("us10y", "2026-01-06", 4.38, "us_treasury"),
            ],
            success=True,
        )

        metrics = mo.calculate_yield_metrics(series)

        self.assertAlmostEqual(metrics.one_day_bp, 8)
        self.assertAlmostEqual(metrics.five_day_bp, 38)
        self.assertIsNone(metrics.twenty_day_bp)

    def test_cboe_vix_parse_and_invalid_response(self):
        response = FakeResponse("DATE,OPEN,HIGH,LOW,CLOSE\n01/02/2026,15,16,14,15.5\n01/05/2026,16,17,15,16.5\n")

        with patch("stock_assistant.market_overview.requests.get", return_value=response):
            bars = mo._fetch_cboe_vix(mo.ASSET_CONFIGS["vix"], 10)

        self.assertEqual([bar.date for bar in bars], ["2026-01-02", "2026-01-05"])
        self.assertEqual(bars[-1].close, 16.5)

        html = FakeResponse("<html>challenge</html>", content_type="text/html")
        with patch("stock_assistant.market_overview.requests.get", return_value=html):
            with self.assertRaisesRegex(ValueError, "HTML instead of CSV"):
                mo._fetch_cboe_vix(mo.ASSET_CONFIGS["vix"], 10)

    def test_treasury_10y_parse_and_missing_tenor_reject(self):
        xml = b"""<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom"
              xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata"
              xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices">
          <entry><content><m:properties><d:NEW_DATE>2026-01-02T00:00:00</d:NEW_DATE><d:BC_10YEAR>4.05</d:BC_10YEAR></m:properties></content></entry>
          <entry><content><m:properties><d:NEW_DATE>2026-01-05T00:00:00</d:NEW_DATE><d:BC_10YEAR>4.10</d:BC_10YEAR></m:properties></content></entry>
        </feed>"""

        bars = mo._parse_treasury_yield_xml(mo.ASSET_CONFIGS["us10y"], xml)

        self.assertEqual([bar.date for bar in bars], ["2026-01-02", "2026-01-05"])
        self.assertEqual(bars[-1].close, 4.10)

        missing = b"""<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom"
              xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata"
              xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices">
          <entry><content><m:properties><d:NEW_DATE>2026-01-02T00:00:00</d:NEW_DATE></m:properties></content></entry>
        </feed>"""
        with self.assertRaisesRegex(ValueError, "missing 10-year tenor"):
            mo._parse_treasury_yield_xml(mo.ASSET_CONFIGS["us10y"], missing)

    def test_federal_reserve_h10_parse_and_wrong_series_reject(self):
        csv_text = (
            '"Series Description","Nominal Broad Dollar Index","Nominal Advanced Foreign Economies Dollar Index"\n'
            '"Unit:","Index:_1997_Jan_100","Index:_1997_Jan_100"\n'
            '"Time Period","JRXWTFB_N.B","JRXWTFN_N.B"\n'
            "2026-01-02,119.1,112.1\n"
            "2026-01-03,ND,112.2\n"
            "2026-01-05,119.5,112.4\n"
        )

        bars = mo._parse_federal_reserve_h10_csv(mo.ASSET_CONFIGS["broad_dollar"], csv_text.encode("utf-8"))

        self.assertEqual([bar.date for bar in bars], ["2026-01-02", "2026-01-05"])
        self.assertEqual(bars[-1].close, 119.5)

        wrong = '"Series Description","Nominal Advanced Foreign Economies Dollar Index"\n"Time Period","JRXWTFN_N.B"\n'
        with self.assertRaisesRegex(ValueError, "missing columns"):
            mo._parse_federal_reserve_h10_csv(mo.ASSET_CONFIGS["broad_dollar"], wrong.encode("utf-8"))

    def test_ftse_russell_csv_parse(self):
        csv_text = (
            "Index_Name,Date,Value_Without_Dividends__USD_,Value_With_Dividends__USD_\n"
            "Russell 2000,01/03/2026,2000.50,3000.00\n"
            "Russell 2000,01/04/2026,2010.25,3010.00\n"
        )
        response = FakeResponse(csv_text)

        with patch("stock_assistant.market_overview.requests.get", return_value=response):
            bars = mo._fetch_ftse_russell_csv(mo.ASSET_CONFIGS["russell2000"], "https://example.test/russell.csv")

        self.assertEqual([bar.date for bar in bars], ["2026-01-03", "2026-01-04"])
        self.assertEqual(bars[-1].close, 2010.25)

    def test_ftse_russell_historical_ytd_merge_prefers_ytd_overlap(self):
        metadata = FakeJsonResponse(
            {
                "Data": [
                    {
                        "index": "Russell 2000®",
                        "historical_url": "https://example.test/historical.csv",
                        "ytd_url": "https://example.test/ytd.csv",
                    }
                ]
            }
        )
        historical = FakeResponse(
            "Index_Name,Date,Value_Without_Dividends__USD_,Value_With_Dividends__USD_\n"
            "Russell 2000,12/31/2025,2000.00,3000.00\n"
            "Russell 2000,01/02/2026,2010.00,3010.00\n"
        )
        ytd = FakeResponse(
            "Index_Name,Date,Value_Without_Dividends__USD_,Value_With_Dividends__USD_\n"
            "Russell 2000,01/02/2026,2011.00,3011.00\n"
            "Russell 2000,01/05/2026,2020.00,3020.00\n"
        )

        with patch("stock_assistant.market_overview.requests.get", side_effect=[metadata, historical, ytd]):
            bars = mo._fetch_ftse_russell(mo.ASSET_CONFIGS["russell2000"], 10)

        self.assertEqual([bar.date for bar in bars], ["2025-12-31", "2026-01-02", "2026-01-05"])
        self.assertEqual(bars[1].close, 2011.00)

    def test_eia_excel_parse(self):
        content = make_eia_excel(
            [
                ["Header", None],
                ["Date", "Cushing, OK WTI Spot Price FOB Dollars per Barrel"],
                ["2026-01-01", 70.5],
                ["2026-01-02", 71.25],
            ]
        )

        bars = mo._parse_eia_wti_excel(mo.ASSET_CONFIGS["oil"], content)

        self.assertEqual([bar.date for bar in bars], ["2026-01-01", "2026-01-02"])
        self.assertEqual(bars[-1].close, 71.25)

    def test_eia_invalid_responses_rejected(self):
        with self.assertRaisesRegex(ValueError, "HTML instead of Excel"):
            mo._parse_eia_wti_excel(mo.ASSET_CONFIGS["oil"], b"<html>error</html>")

        content = make_eia_excel([["Date", "Wrong Column"], ["2026-01-01", 70.5]])
        with self.assertRaisesRegex(ValueError, "missing WTI daily date/value columns"):
            mo._parse_eia_wti_excel(mo.ASSET_CONFIGS["oil"], content)

    def test_provider_specific_freshness(self):
        expected = mo._expected_latest_completed_day("United States")
        self.assertEqual(mo._freshness_status("United States", expected, "us_treasury"), "fresh")
        self.assertEqual(mo._freshness_status("United States", expected, "federal_reserve"), "fresh")

    def test_relative_requires_same_date(self):
        left = mo.ReturnMetrics(100, 1, 5, 10, 12, None, None, "2026-01-10", "fresh", "test")
        right = mo.ReturnMetrics(100, 1, 2, 4, 8, None, None, "2026-01-09", "fresh", "test")

        relative = mo.calculate_relative_performance(left, right)

        self.assertFalse(relative.date_aligned)
        self.assertEqual(relative.reason, "date_mismatch")
        self.assertIsNone(relative.five_day_pp)

    def test_relative_when_aligned(self):
        left = mo.ReturnMetrics(100, 1, 5, 10, 12, None, None, "2026-01-10", "fresh", "test")
        right = mo.ReturnMetrics(100, 1, 2, 4, 8, None, None, "2026-01-10", "fresh", "test")

        relative = mo.calculate_relative_performance(left, right)

        self.assertTrue(relative.date_aligned)
        self.assertEqual(relative.five_day_pp, 3)
        self.assertEqual(relative.twenty_day_pp, 6)
        self.assertEqual(relative.three_month_pp, 4)

    def test_cache_merge_deduplicates_dates(self):
        first = [mo.DailyBar("x", "2026-01-01", 100, "test"), mo.DailyBar("x", "2026-01-02", 101, "test")]
        second = [mo.DailyBar("x", "2026-01-02", 102, "test"), mo.DailyBar("x", "2026-01-03", 103, "test")]

        merged = mo._merge_bars(first, second)

        self.assertEqual([bar.date for bar in merged], ["2026-01-01", "2026-01-02", "2026-01-03"])
        self.assertEqual(merged[1].close, 102)

    def test_provider_failure_without_cache_is_unavailable(self):
        config = mo.MarketAssetConfig("bad", "Bad", "Test", "index", "bad_provider", "BAD")
        with tempfile.TemporaryDirectory() as tmpdir:
            original = mo.CACHE_PATH
            mo.CACHE_PATH = Path(tmpdir) / "cache.json"
            try:
                series = mo.get_normalized_series(config)
            finally:
                mo.CACHE_PATH = original

        self.assertFalse(series.success)
        self.assertEqual(series.freshness_status, "unavailable")

    def test_provider_failure_with_cache_is_stale(self):
        config = mo.MarketAssetConfig("cached", "Cached", "Test", "index", "bad_provider", "BAD")
        with tempfile.TemporaryDirectory() as tmpdir:
            original = mo.CACHE_PATH
            mo.CACHE_PATH = Path(tmpdir) / "cache.json"
            cache = {
                "schema_version": mo.CACHE_SCHEMA_VERSION,
                "series": {
                    "cached": {
                        "bars": [{"date": "2026-01-01", "close": 100}],
                    }
                },
            }
            mo.CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            mo.CACHE_PATH.write_text(mo.json.dumps(cache), encoding="utf-8")
            try:
                series = mo.get_normalized_series(config)
            finally:
                mo.CACHE_PATH = original

        self.assertTrue(series.success)
        self.assertEqual(series.freshness_status, "stale")
        self.assertIn("provider", series.note)

    def test_snapshot_from_cache_does_not_fetch_provider(self):
        config = mo.MarketAssetConfig("good", "Good", "Test", "index", "test", "GOOD")
        original_configs = mo.ASSET_CONFIGS
        original_state = mo.MARKET_STATE_IDS
        original_cross = mo.CROSS_ASSET_IDS
        original_groups = mo.MARKET_STRUCTURE_GROUPS

        with tempfile.TemporaryDirectory() as tmpdir:
            original_cache = mo.CACHE_PATH
            mo.CACHE_PATH = Path(tmpdir) / "cache.json"
            cache = {
                "schema_version": mo.CACHE_SCHEMA_VERSION,
                "series": {
                    "good": {
                        "bars": [{"date": "2026-01-30", "close": 100.0}],
                    }
                },
            }
            mo.CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            mo.CACHE_PATH.write_text(mo.json.dumps(cache), encoding="utf-8")
            try:
                mo.ASSET_CONFIGS = {"good": config}
                mo.MARKET_STATE_IDS = ["good"]
                mo.CROSS_ASSET_IDS = []
                mo.MARKET_STRUCTURE_GROUPS = {"Test": ("good", ["good"])}
                with patch("stock_assistant.market_overview._fetch_provider_bars") as fetch:
                    snapshot = mo.get_market_overview_snapshot_from_cache()
            finally:
                mo.CACHE_PATH = original_cache
                mo.ASSET_CONFIGS = original_configs
                mo.MARKET_STATE_IDS = original_state
                mo.CROSS_ASSET_IDS = original_cross
                mo.MARKET_STRUCTURE_GROUPS = original_groups

        fetch.assert_not_called()
        self.assertTrue(snapshot.series["good"].success)
        self.assertEqual(snapshot.series["good"].latest_observation_date, "2026-01-30")
        self.assertEqual(snapshot.series["good"].note, "使用本地缓存")

    def test_cache_first_falls_back_to_live_when_cache_missing(self):
        config = mo.MarketAssetConfig("good", "Good", "Test", "index", "test", "GOOD")
        original_configs = mo.ASSET_CONFIGS
        original_state = mo.MARKET_STATE_IDS
        original_cross = mo.CROSS_ASSET_IDS
        original_groups = mo.MARKET_STRUCTURE_GROUPS

        with tempfile.TemporaryDirectory() as tmpdir:
            original_cache = mo.CACHE_PATH
            mo.CACHE_PATH = Path(tmpdir) / "cache.json"
            try:
                mo.ASSET_CONFIGS = {"good": config}
                mo.MARKET_STATE_IDS = ["good"]
                mo.CROSS_ASSET_IDS = []
                mo.MARKET_STRUCTURE_GROUPS = {"Test": ("good", ["good"])}
                with patch(
                    "stock_assistant.market_overview._fetch_provider_bars",
                    return_value=[mo.DailyBar("good", "2026-01-30", 100.0, "test")],
                ) as fetch:
                    snapshot = mo.get_market_overview_snapshot_cache_first()
            finally:
                mo.CACHE_PATH = original_cache
                mo.ASSET_CONFIGS = original_configs
                mo.MARKET_STATE_IDS = original_state
                mo.CROSS_ASSET_IDS = original_cross
                mo.MARKET_STRUCTURE_GROUPS = original_groups

        fetch.assert_called_once()
        self.assertTrue(snapshot.series["good"].success)
        self.assertEqual(snapshot.series["good"].latest_observation_date, "2026-01-30")

    def test_wti_cache_fallback_is_stale(self):
        config = mo.ASSET_CONFIGS["oil"]
        with tempfile.TemporaryDirectory() as tmpdir:
            original = mo.CACHE_PATH
            mo.CACHE_PATH = Path(tmpdir) / "cache.json"
            cache = {
                "schema_version": mo.CACHE_SCHEMA_VERSION,
                "series": {
                    "oil": {
                        "bars": [{"date": "2026-01-01", "close": 70.0}],
                    }
                },
            }
            mo.CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            mo.CACHE_PATH.write_text(mo.json.dumps(cache), encoding="utf-8")
            try:
                with patch("stock_assistant.market_overview._fetch_provider_bars", side_effect=TimeoutError("timeout")):
                    series = mo.get_normalized_series(config)
            finally:
                mo.CACHE_PATH = original

        self.assertTrue(series.success)
        self.assertEqual(series.freshness_status, "stale")

    def test_single_asset_failure_does_not_block_snapshot(self):
        original_configs = mo.ASSET_CONFIGS
        original_state = mo.MARKET_STATE_IDS
        original_cross = mo.CROSS_ASSET_IDS
        original_groups = mo.MARKET_STRUCTURE_GROUPS
        good_config = mo.MarketAssetConfig("good", "Good", "Test", "index", "test", "GOOD")
        bad_config = mo.MarketAssetConfig("bad", "Bad", "Test", "index", "bad_provider", "BAD")

        def fake_fetch(config, cache, fetched_at, lookback_days=420):
            if config.asset_id == "bad":
                return mo.NormalizedDailySeries(
                    asset_id="bad",
                    display_name="Bad",
                    market="Test",
                    category="index",
                    provider="bad_provider",
                    frequency="daily",
                    latest_observation_date=None,
                    fetched_at="2026-01-01 00:00:00",
                    freshness_status="unavailable",
                    bars=[],
                    success=False,
                    note="failed",
                )
            return mo.NormalizedDailySeries(
                asset_id="good",
                display_name="Good",
                market="Test",
                category="index",
                provider="test",
                frequency="daily",
                latest_observation_date="2026-01-30",
                fetched_at="2026-01-30 00:00:00",
                freshness_status="fresh",
                bars=make_bars(asset_id="good", count=80),
                success=True,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            original_cache = mo.CACHE_PATH
            mo.CACHE_PATH = Path(tmpdir) / "cache.json"
            try:
                mo.ASSET_CONFIGS = {"good": good_config, "bad": bad_config}
                mo.MARKET_STATE_IDS = ["good", "bad"]
                mo.CROSS_ASSET_IDS = []
                mo.MARKET_STRUCTURE_GROUPS = {"Test": ("good", ["good", "bad"])}
                with patch("stock_assistant.market_overview._fetch_normalized_series", side_effect=fake_fetch):
                    snapshot = mo.get_market_overview_snapshot()
            finally:
                mo.CACHE_PATH = original_cache
                mo.ASSET_CONFIGS = original_configs
                mo.MARKET_STATE_IDS = original_state
                mo.CROSS_ASSET_IDS = original_cross
                mo.MARKET_STRUCTURE_GROUPS = original_groups

        self.assertEqual(len(snapshot.market_state), 2)
        self.assertTrue(snapshot.series["good"].success)
        self.assertFalse(snapshot.series["bad"].success)
        self.assertEqual(snapshot.data_status, "partial")

    def test_russell_failure_does_not_block_snapshot(self):
        def fake_fetch(config, cache, fetched_at, lookback_days=420):
            if config.asset_id == "russell2000":
                return mo.NormalizedDailySeries(
                    asset_id=config.asset_id,
                    display_name=config.display_name,
                    market=config.market,
                    category=config.category,
                    provider=config.provider,
                    frequency=config.frequency,
                    latest_observation_date=None,
                    fetched_at="2026-01-01 00:00:00",
                    freshness_status="unavailable",
                    bars=[],
                    success=False,
                    note="failed",
                )
            return mo.NormalizedDailySeries(
                asset_id=config.asset_id,
                display_name=config.display_name,
                market=config.market,
                category=config.category,
                provider=config.provider,
                frequency=config.frequency,
                latest_observation_date="2026-01-30",
                fetched_at="2026-01-30 00:00:00",
                freshness_status="fresh",
                bars=make_bars(asset_id=config.asset_id, count=260),
                success=True,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            original_cache = mo.CACHE_PATH
            mo.CACHE_PATH = Path(tmpdir) / "cache.json"
            try:
                with patch("stock_assistant.market_overview._fetch_normalized_series", side_effect=fake_fetch):
                    snapshot = mo.get_market_overview_snapshot()
            finally:
                mo.CACHE_PATH = original_cache

        self.assertIn("russell2000", snapshot.series)
        self.assertFalse(snapshot.series["russell2000"].success)
        self.assertEqual(snapshot.data_status, "partial")

    def test_live_snapshot_fetches_each_required_series_once(self):
        original_configs = mo.ASSET_CONFIGS
        original_state = mo.MARKET_STATE_IDS
        original_cross = mo.CROSS_ASSET_IDS
        original_groups = mo.MARKET_STRUCTURE_GROUPS

        first = mo.MarketAssetConfig("first", "First", "Test", "index", "test", "FIRST")
        second = mo.MarketAssetConfig("second", "Second", "Test", "index", "test", "SECOND")
        calls = []

        def fake_fetch(config, cache, fetched_at, lookback_days=420):
            calls.append(config.asset_id)
            return mo.NormalizedDailySeries(
                asset_id=config.asset_id,
                display_name=config.display_name,
                market=config.market,
                category=config.category,
                provider=config.provider,
                frequency=config.frequency,
                latest_observation_date="2026-01-30",
                fetched_at=fetched_at,
                freshness_status="fresh",
                bars=make_bars(asset_id=config.asset_id, count=80),
                success=True,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            original_cache = mo.CACHE_PATH
            mo.CACHE_PATH = Path(tmpdir) / "cache.json"
            try:
                mo.ASSET_CONFIGS = {"first": first, "second": second}
                mo.MARKET_STATE_IDS = ["first"]
                mo.CROSS_ASSET_IDS = ["first", "second"]
                mo.MARKET_STRUCTURE_GROUPS = {"Test": ("first", ["first", "second"])}
                with patch("stock_assistant.market_overview._fetch_normalized_series", side_effect=fake_fetch):
                    snapshot = mo.get_market_overview_snapshot_live()
            finally:
                mo.CACHE_PATH = original_cache
                mo.ASSET_CONFIGS = original_configs
                mo.MARKET_STATE_IDS = original_state
                mo.CROSS_ASSET_IDS = original_cross
                mo.MARKET_STRUCTURE_GROUPS = original_groups

        self.assertEqual(sorted(calls), ["first", "second"])
        self.assertEqual(set(snapshot.series), {"first", "second"})

    def test_live_snapshot_writes_cache_once_after_batch_fetch(self):
        config = mo.MarketAssetConfig("good", "Good", "Test", "index", "test", "GOOD")
        original_configs = mo.ASSET_CONFIGS
        original_state = mo.MARKET_STATE_IDS
        original_cross = mo.CROSS_ASSET_IDS
        original_groups = mo.MARKET_STRUCTURE_GROUPS

        def fake_fetch(config, cache, fetched_at, lookback_days=420):
            return mo.NormalizedDailySeries(
                asset_id=config.asset_id,
                display_name=config.display_name,
                market=config.market,
                category=config.category,
                provider=config.provider,
                frequency=config.frequency,
                latest_observation_date="2026-01-30",
                fetched_at=fetched_at,
                freshness_status="fresh",
                bars=[mo.DailyBar(config.asset_id, "2026-01-30", 100.0, "test")],
                success=True,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            original_cache = mo.CACHE_PATH
            mo.CACHE_PATH = Path(tmpdir) / "cache.json"
            try:
                mo.ASSET_CONFIGS = {"good": config}
                mo.MARKET_STATE_IDS = ["good"]
                mo.CROSS_ASSET_IDS = []
                mo.MARKET_STRUCTURE_GROUPS = {"Test": ("good", ["good"])}
                with patch("stock_assistant.market_overview._fetch_normalized_series", side_effect=fake_fetch):
                    with patch("stock_assistant.market_overview._save_cache") as save_cache:
                        snapshot = mo.get_market_overview_snapshot_live()
            finally:
                mo.CACHE_PATH = original_cache
                mo.ASSET_CONFIGS = original_configs
                mo.MARKET_STATE_IDS = original_state
                mo.CROSS_ASSET_IDS = original_cross
                mo.MARKET_STRUCTURE_GROUPS = original_groups

        save_cache.assert_called_once()
        self.assertTrue(snapshot.series["good"].success)


if __name__ == "__main__":
    unittest.main()
