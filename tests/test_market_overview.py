import tempfile
import unittest
from pathlib import Path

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


class MarketOverviewCalculationTests(unittest.TestCase):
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

    def test_us10y_bp_change(self):
        series = mo.NormalizedDailySeries(
            asset_id="us10y",
            display_name="US10Y",
            market="United States",
            category="yield",
            provider="fred",
            frequency="daily",
            latest_observation_date="2026-01-30",
            fetched_at="2026-01-30 00:00:00",
            freshness_status="fresh",
            bars=[
                mo.DailyBar("us10y", "2026-01-01", 4.00, "fred"),
                mo.DailyBar("us10y", "2026-01-02", 4.05, "fred"),
                mo.DailyBar("us10y", "2026-01-03", 4.10, "fred"),
                mo.DailyBar("us10y", "2026-01-04", 4.20, "fred"),
                mo.DailyBar("us10y", "2026-01-05", 4.30, "fred"),
                mo.DailyBar("us10y", "2026-01-06", 4.38, "fred"),
            ],
            success=True,
        )

        metrics = mo.calculate_yield_metrics(series)

        self.assertAlmostEqual(metrics.one_day_bp, 8)
        self.assertAlmostEqual(metrics.five_day_bp, 38)
        self.assertIsNone(metrics.twenty_day_bp)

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
        self.assertIn("provider 获取失败", series.note)

    def test_single_asset_failure_does_not_block_snapshot(self):
        original_configs = mo.ASSET_CONFIGS
        original_state = mo.MARKET_STATE_IDS
        original_cross = mo.CROSS_ASSET_IDS
        original_groups = mo.MARKET_STRUCTURE_GROUPS
        original_get = mo.get_normalized_series

        good_config = mo.MarketAssetConfig("good", "Good", "Test", "index", "test", "GOOD")
        bad_config = mo.MarketAssetConfig("bad", "Bad", "Test", "index", "bad_provider", "BAD")

        def fake_get(config):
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

        try:
            mo.ASSET_CONFIGS = {"good": good_config, "bad": bad_config}
            mo.MARKET_STATE_IDS = ["good", "bad"]
            mo.CROSS_ASSET_IDS = []
            mo.MARKET_STRUCTURE_GROUPS = {"Test": ("good", ["good", "bad"])}
            mo.get_normalized_series = fake_get
            snapshot = mo.get_market_overview_snapshot()
        finally:
            mo.ASSET_CONFIGS = original_configs
            mo.MARKET_STATE_IDS = original_state
            mo.CROSS_ASSET_IDS = original_cross
            mo.MARKET_STRUCTURE_GROUPS = original_groups
            mo.get_normalized_series = original_get

        self.assertEqual(len(snapshot.market_state), 2)
        self.assertTrue(snapshot.series["good"].success)
        self.assertFalse(snapshot.series["bad"].success)
        self.assertEqual(snapshot.data_status, "partial")


if __name__ == "__main__":
    unittest.main()
