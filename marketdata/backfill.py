"""backfill.py — populate historical candles from the exchange REST API.

The live path (collector -> trades -> aggregator) builds candles from raw trades. But for history
you usually don't have every raw trade, so you backfill the *derived candle view* directly from the
exchange's public REST candle endpoint. Same `candles` table, same consumers — just a different
source for the historical range.

Honest note: VWAP is left NULL for backfilled candles. True VWAP needs per-trade data (which the
live path has and this one does not), so we don't fake it — a null is more honest than a wrong
number. Everything else (OHLC, volume, trade count) comes straight from the exchange.

Uses only the standard library (urllib) — no extra dependencies.

Run:  python3 -m marketdata.backfill BTC,ETH,SOL 1h 240
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
import urllib.request

from marketdata import storage
from marketdata.aggregator import INTERVAL_MS

API_URL = "https://api.hyperliquid.xyz/info"


def fetch_candles(symbol: str, interval: str, count: int) -> list[dict]:
    """Fetch the most recent `count` candles for a symbol from the exchange REST API."""
    if interval not in INTERVAL_MS:
        raise ValueError(f"unknown interval {interval!r}; use one of {list(INTERVAL_MS)}")
    per = INTERVAL_MS[interval]
    end = int(time.time() * 1000)
    start = end - count * per
    body = json.dumps({"type": "candleSnapshot", "req": {
        "coin": symbol, "interval": interval, "startTime": start, "endTime": end}}).encode()
    req = urllib.request.Request(API_URL, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def to_rows(symbol: str, interval: str, raw: list[dict]) -> list[dict]:
    """Map exchange candle dicts to our candle rows. Pure function — unit-tested, no network."""
    return [{
        "symbol": symbol, "interval": interval, "open_ms": int(c["t"]),
        "open": float(c["o"]), "high": float(c["h"]), "low": float(c["l"]), "close": float(c["c"]),
        "volume": float(c["v"]), "vwap": None, "trades": int(c["n"]),
    } for c in raw]


def backfill(con: sqlite3.Connection, symbols: list[str], interval: str = "1h",
             count: int = 240) -> dict[str, int]:
    """Fetch and upsert historical candles for each symbol. Idempotent (re-runs overwrite safely)."""
    result: dict[str, int] = {}
    for s in symbols:
        rows = to_rows(s, interval, fetch_candles(s, interval, count))
        storage.upsert_candles(con, rows)
        result[s] = len(rows)
        time.sleep(0.15)                       # be polite to the public endpoint
    return result


if __name__ == "__main__":
    syms = (sys.argv[1] if len(sys.argv) > 1 else "BTC,ETH,SOL").split(",")
    iv = sys.argv[2] if len(sys.argv) > 2 else "1h"
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 240
    con = storage.connect()
    try:
        for sym, got in backfill(con, syms, iv, n).items():
            print(f"backfilled {got:4d} {iv} candles for {sym}")
    finally:
        con.close()
