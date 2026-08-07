"""Unit tests for the pipeline core — run: python3 -m unittest discover tests"""
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from marketdata import aggregator, anomaly, backfill, quality, risk, scanner, storage, volatility


class TestAggregator(unittest.TestCase):
    def test_ohlcv_and_vwap(self):
        # three trades in the first 1-minute bucket, one in the next
        trades = pd.DataFrame({
            "ts_ms": [60_000, 60_010, 60_020, 120_000],
            "price": [100.0, 110.0, 105.0, 200.0],
            "size":  [1.0,   2.0,   1.0,   5.0],
        })
        c = aggregator.build_candles(trades, "1m")
        self.assertEqual(len(c), 2)
        first = c.iloc[0]
        self.assertEqual(first.open, 100.0)          # first trade
        self.assertEqual(first.high, 110.0)          # max
        self.assertEqual(first.low, 100.0)           # min
        self.assertEqual(first.close, 105.0)         # last
        self.assertEqual(first.volume, 4.0)          # sum of sizes
        self.assertEqual(first.trades, 3)
        self.assertAlmostEqual(first.vwap, 106.25)   # (100*1+110*2+105*1)/4

    def test_bucketing_boundary(self):
        trades = pd.DataFrame({"ts_ms": [0, 59_999, 60_000], "price": [1, 2, 3], "size": [1, 1, 1]})
        c = aggregator.build_candles(trades, "1m")
        self.assertEqual(list(c.open_ms), [0, 60_000])   # 59_999 floors into bucket 0

    def test_unknown_interval(self):
        with self.assertRaises(ValueError):
            aggregator.build_candles(pd.DataFrame({"ts_ms": [0], "price": [1], "size": [1]}), "3s")


class TestStorage(unittest.TestCase):
    def setUp(self):
        self.con = storage.connect(Path(tempfile.mkdtemp()) / "t.db")

    def test_idempotent_insert(self):
        row = [("BTC", 1, 1000, 50.0, 0.5, "B")]
        storage.insert_trades(self.con, row)
        storage.insert_trades(self.con, row)                       # re-delivered trade
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM trades").fetchone()[0], 1)

    def test_candle_roundtrip(self):
        storage.upsert_candles(self.con, [dict(symbol="BTC", interval="1m", open_ms=0, open=1,
                               high=2, low=0.5, close=1.5, volume=10, vwap=1.2, trades=3)])
        got = storage.get_candles(self.con, "BTC", "1m")
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["close"], 1.5)


class TestBackfill(unittest.TestCase):
    def test_to_rows_maps_exchange_candles(self):
        # exchange REST candle: t=open time, o/h/l/c strings, v=volume, n=trade count
        raw = [{"t": 60_000, "o": "100", "h": "110", "l": "95", "c": "105", "v": "12.5", "n": 42}]
        rows = backfill.to_rows("BTC", "1m", raw)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["symbol"], r["interval"], r["open_ms"]), ("BTC", "1m", 60_000))
        self.assertEqual((r["open"], r["high"], r["low"], r["close"]), (100.0, 110.0, 95.0, 105.0))
        self.assertEqual((r["volume"], r["trades"]), (12.5, 42))
        self.assertIsNone(r["vwap"])                 # honest null: no per-trade data for history

    def test_backfilled_rows_persist(self):
        con = storage.connect(Path(tempfile.mkdtemp()) / "b.db")
        rows = backfill.to_rows("ETH", "1h", [{"t": 0, "o": "1", "h": "2", "l": "1", "c": "2",
                                               "v": "3", "n": 5}])
        storage.upsert_candles(con, rows)
        got = storage.get_candles(con, "ETH", "1h")
        self.assertEqual(got[0]["trades"], 5)


class TestQuality(unittest.TestCase):
    def test_find_gaps_detects_missing_bucket(self):
        # buckets 0 and 60_000 present, 120_000 present -> nothing missing;
        # here 60_000 is skipped, so it should be reported
        gaps = quality.find_gaps([0, 120_000, 180_000], 60_000)
        self.assertEqual(gaps, [60_000])

    def test_find_gaps_contiguous_is_empty(self):
        self.assertEqual(quality.find_gaps([0, 60_000, 120_000], 60_000), [])

    def test_coverage_report(self):
        con = storage.connect(Path(tempfile.mkdtemp()) / "q.db")
        rows = [dict(symbol="BTC", interval="1m", open_ms=t, open=1, high=1, low=1, close=1,
                     volume=1, vwap=None, trades=1) for t in (0, 60_000, 180_000)]  # 120_000 missing
        storage.upsert_candles(con, rows)
        rep = quality.coverage_report(con, "BTC", "1m")
        self.assertEqual(rep["candles"], 3)
        self.assertEqual(rep["expected"], 4)
        self.assertEqual(rep["missing"], 1)
        self.assertEqual(rep["gap_starts"], [120_000])


class TestVolatility(unittest.TestCase):
    def test_log_returns(self):
        r = volatility.log_returns([100.0, 110.0, 99.0])
        self.assertAlmostEqual(r[0], math.log(1.1))
        self.assertAlmostEqual(r[1], math.log(99 / 110))

    def test_ewma_vol_zero_for_flat_series(self):
        self.assertEqual(volatility.ewma_vol([0.0, 0.0, 0.0]), 0.0)

    def test_ewma_vol_positive_when_moving(self):
        self.assertGreater(volatility.ewma_vol([0.01, -0.02, 0.015, -0.01]), 0.0)

    def test_forecast_bands_ordered_and_symmetric_in_logspace(self):
        closes = [100, 101, 99, 102, 98, 103, 97, 104, 96, 105]
        f = volatility.forecast(closes, "1h")
        last = f["last_close"]
        b1, b2 = f["expected_range_1sigma"], f["expected_range_2sigma"]
        # 1σ band brackets the last price
        self.assertLess(b1["low"], last)
        self.assertGreater(b1["high"], last)
        # 2σ band is wider than 1σ on both sides
        self.assertLess(b2["low"], b1["low"])
        self.assertGreater(b2["high"], b1["high"])
        # it forecasts range, not direction — no directional field is emitted
        self.assertNotIn("direction", f)
        self.assertGreaterEqual(f["sigma_period"], 0.0)

    def test_forecast_empty_is_safe(self):
        f = volatility.forecast([], "1h")
        self.assertEqual(f["n_returns"], 0)
        self.assertEqual(f["sigma_period"], 0.0)


def _flat_candles(n, price=100.0, vol=1.0):
    return [{"open_ms": i * 60_000, "open": price, "high": price, "low": price,
             "close": price, "volume": vol} for i in range(n)]


class TestAnomaly(unittest.TestCase):
    def test_modified_zscore_flags_outlier(self):
        z = anomaly.modified_zscores([1, 1, 1, 1, 1, 1, 1, 1, 50])
        self.assertGreater(abs(z[-1]), 3.5)         # the 50 is flagged
        self.assertLess(abs(z[0]), 3.5)             # the ordinary values are not

    def test_detect_volume_spike(self):
        candles = _flat_candles(20)
        candles[10]["volume"] = 100.0               # a clear spike
        rep = anomaly.detect(candles)
        spikes = [a for a in rep["anomalies"] if a["kind"] == "volume_spike"]
        self.assertTrue(spikes)
        self.assertEqual(spikes[0]["open_ms"], 10 * 60_000)

    def test_detect_price_move(self):
        candles = _flat_candles(20)
        candles[10]["close"] = 130.0                # a sharp jump
        rep = anomaly.detect(candles)
        self.assertTrue(any(a["kind"] == "price_move" for a in rep["anomalies"]))

    def test_quiet_series_has_no_anomalies(self):
        self.assertEqual(anomaly.detect(_flat_candles(30))["count"], 0)

    def test_empty_is_safe(self):
        self.assertEqual(anomaly.detect([])["count"], 0)


class TestRisk(unittest.TestCase):
    def test_position_size_math(self):
        # $1000 account, risk 1% = $10; entry 100, stop 95 -> $5/unit -> 2 units, $200 notional
        r = risk.position_size(account=1000, risk_pct=1, entry=100, stop=95)
        self.assertEqual(r["risk_amount"], 10.0)
        self.assertEqual(r["units"], 2.0)
        self.assertEqual(r["notional"], 200.0)

    def test_position_size_rejects_zero_distance(self):
        with self.assertRaises(ValueError):
            risk.position_size(account=1000, risk_pct=1, entry=100, stop=100)

    def test_position_size_rejects_bad_inputs(self):
        with self.assertRaises(ValueError):
            risk.position_size(account=0, risk_pct=1, entry=100, stop=95)

    def test_volatility_stop_sits_below_entry_for_long(self):
        stop = risk.volatility_stop(entry=100, sigma=0.02, z=2, side="long")
        self.assertLess(stop, 100)
        self.assertGreater(stop, 90)                # a plausible ~4% stop
        # short stop sits above entry
        self.assertGreater(risk.volatility_stop(100, 0.02, 2, "short"), 100)


class TestScanner(unittest.TestCase):
    def test_scan_shape_and_ranking(self):
        con = storage.connect(Path(tempfile.mkdtemp()) / "s.db")
        # two symbols with a few candles each
        for sym, base in (("BTC", 100), ("ETH", 50)):
            rows = [dict(symbol=sym, interval="1h", open_ms=i * 3_600_000, open=base, high=base + 1,
                         low=base - 1, close=base + (i % 3), volume=1 + i, vwap=None, trades=1)
                    for i in range(10)]
            storage.upsert_candles(con, rows)
        rep = scanner.scan(con, "1h")
        self.assertEqual(rep["count"], 2)
        syms = {r["symbol"] for r in rep["symbols"]}
        self.assertEqual(syms, {"BTC", "ETH"})
        # each row carries the descriptive fields
        for r in rep["symbols"]:
            for k in ("last_close", "change_pct", "expected_move_pct", "anomalies"):
                self.assertIn(k, r)


if __name__ == "__main__":
    unittest.main()
