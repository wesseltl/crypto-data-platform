"""Unit tests for the pipeline core — run: python3 -m unittest discover tests"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from marketdata import aggregator, storage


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


if __name__ == "__main__":
    unittest.main()
