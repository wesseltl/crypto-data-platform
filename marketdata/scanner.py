"""scanner.py — a descriptive market scanner across every stored symbol.

For each symbol it summarises what's *happening right now*: latest price, recent change, the volatility
forecast, and how many candles were flagged as unusual. It ranks by activity (anomalies, then expected
move) so the noisiest markets surface first.

This is an attention list — "here's what's moving" — explicitly **not** a buy list. It never scores a
symbol by expected profit, because that edge isn't there; it only describes what is happening.
"""
from __future__ import annotations

import sqlite3

from marketdata import anomaly, volatility
from marketdata.aggregator import INTERVAL_MS


def scan(con: sqlite3.Connection, interval: str = "1h", lookback: int = 200) -> dict:
    """Summarise every stored symbol for the given interval, ranked by recent activity."""
    if interval not in INTERVAL_MS:
        raise ValueError(f"unknown interval {interval!r}; use one of {list(INTERVAL_MS)}")
    # symbols come from the candles table (works for backfilled data too, which has no raw trades)
    symbols = [r[0] for r in con.execute(
        "SELECT DISTINCT symbol FROM candles WHERE interval=? ORDER BY symbol", (interval,))]
    rows_out = []
    for sym in symbols:
        rows = con.execute(
            "SELECT open_ms, close, volume FROM candles WHERE symbol=? AND interval=? "
            "ORDER BY open_ms DESC LIMIT ?", (sym, interval, lookback)).fetchall()
        candles = [dict(r) for r in reversed(rows)]
        if len(candles) < 3:
            continue
        closes = [c["close"] for c in candles]
        vf = volatility.forecast(closes, interval)
        an = anomaly.detect(candles)
        rows_out.append({
            "symbol": sym,
            "last_close": closes[-1],
            "change_pct": round((closes[-1] / closes[0] - 1) * 100, 3) if closes[0] else 0.0,
            "expected_move_pct": vf["expected_move_pct"],
            "annualized_vol_pct": vf["annualized_vol_pct"],
            "anomalies": an["count"],
            "candles": len(candles),
        })
    # rank by activity: most anomalies first, then most volatile. Descriptive, not a profit ranking.
    rows_out.sort(key=lambda r: (r["anomalies"], r["expected_move_pct"]), reverse=True)
    return {
        "interval": interval,
        "count": len(rows_out),
        "symbols": rows_out,
        "note": "Descriptive activity scan (volatility + anomalies) — an attention list, not a buy list.",
    }
