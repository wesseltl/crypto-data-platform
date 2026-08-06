"""aggregator.py — the core data-engineering step: raw trades -> OHLCV candles.

Every crypto data system does this. From a stream of individual trades it derives, per time
bucket: open / high / low / close, total volume, VWAP (volume-weighted average price), and the
trade count. Bucketing is done by integer-flooring the timestamp, so it's exact and reproducible.
"""
from __future__ import annotations

import sqlite3

import pandas as pd

from marketdata import storage

INTERVAL_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000}


def build_candles(trades: pd.DataFrame, interval: str = "1m") -> pd.DataFrame:
    """trades: columns [ts_ms, price, size]. Returns OHLCV + VWAP + trade-count candles."""
    if interval not in INTERVAL_MS:
        raise ValueError(f"unknown interval {interval!r}; use one of {list(INTERVAL_MS)}")
    ms = INTERVAL_MS[interval]
    t = trades.copy()
    t["open_ms"] = (t["ts_ms"] // ms) * ms          # floor each trade into its time bucket
    t["pv"] = t["price"] * t["size"]                # price*volume, for VWAP
    g = t.groupby("open_ms")
    c = pd.DataFrame({
        "open":   g["price"].first(),
        "high":   g["price"].max(),
        "low":    g["price"].min(),
        "close":  g["price"].last(),
        "volume": g["size"].sum(),
        "vwap":   g["pv"].sum() / g["size"].sum(),
        "trades": g.size(),
    }).reset_index()
    return c.sort_values("open_ms").reset_index(drop=True)


def aggregate_symbol(con: sqlite3.Connection, symbol: str, interval: str = "1m") -> int:
    """Read a symbol's trades from storage, build candles, and persist them. Returns #candles."""
    df = pd.read_sql_query(
        "SELECT ts_ms, price, size FROM trades WHERE symbol=? ORDER BY ts_ms", con, params=(symbol,))
    if df.empty:
        return 0
    candles = build_candles(df, interval)
    rows = [{"symbol": symbol, "interval": interval, **rec} for rec in candles.to_dict("records")]
    storage.upsert_candles(con, rows)
    return len(rows)


def aggregate_all(con: sqlite3.Connection, interval: str = "1m") -> dict[str, int]:
    return {s: aggregate_symbol(con, s, interval) for s in storage.symbols(con)}
