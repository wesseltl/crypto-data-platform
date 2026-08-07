"""quality.py — data-quality checks over the candle time-series.

A clean candle series has exactly one bucket per interval, with no holes. Real feeds drop out,
reconnects miss messages, and backfills come up short — so before you trust a series you want to
know whether it's actually complete. `find_gaps` returns the missing bucket timestamps between the
first and last candle; `coverage_report` summarises it.

This is the difference between "I wrote a script" and "I think about data integrity".
"""
from __future__ import annotations

import sqlite3

from marketdata.aggregator import INTERVAL_MS


def find_gaps(open_ms: list[int], interval_ms: int) -> list[int]:
    """Given sorted candle bucket-starts, return the missing bucket-starts between first and last.

    Pure function (no DB, no network) so it's trivial to unit-test.
    """
    if len(open_ms) < 2:
        return []
    present = set(open_ms)
    lo, hi = open_ms[0], open_ms[-1]
    return [t for t in range(lo, hi + interval_ms, interval_ms) if t not in present]


def coverage_report(con: sqlite3.Connection, symbol: str, interval: str) -> dict:
    """How complete is the stored candle series for (symbol, interval)?"""
    if interval not in INTERVAL_MS:
        raise ValueError(f"unknown interval {interval!r}; use one of {list(INTERVAL_MS)}")
    interval_ms = INTERVAL_MS[interval]
    rows = con.execute(
        "SELECT open_ms FROM candles WHERE symbol=? AND interval=? ORDER BY open_ms",
        (symbol, interval)).fetchall()
    open_ms = [r[0] for r in rows]
    gaps = find_gaps(open_ms, interval_ms)
    expected = 0 if len(open_ms) < 2 else (open_ms[-1] - open_ms[0]) // interval_ms + 1
    return {
        "symbol": symbol, "interval": interval,
        "candles": len(open_ms),
        "expected": expected,
        "missing": len(gaps),
        "coverage": round(len(open_ms) / expected, 4) if expected else 1.0,
        "gap_starts": gaps[:50],                 # cap the payload; first 50 holes is plenty to act on
    }
