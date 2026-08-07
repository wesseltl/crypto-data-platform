"""anomaly.py — descriptive anomaly detection over the candle series.

Flags candles that are statistically unusual *relative to recent behaviour*: an outsized price move,
or a volume spike. This is descriptive, not predictive — it tells you something already happened that's
worth a look (an alert, an investigation), and says nothing about what happens next.

We score with the modified z-score (median + MAD, Iglewicz & Hoaglin) rather than mean/std, because
the very outliers we're hunting would inflate a mean-based score and hide themselves. The conventional
flag is |modified z| > 3.5.

Standard library only (math, statistics) — no extra dependencies.
"""
from __future__ import annotations

import sqlite3
import statistics

DEFAULT_Z = 3.5


def modified_zscores(xs: list[float]) -> list[float]:
    """Modified z-scores (robust, median/MAD-based). Returns a score per input value.

    z_i = 0.6745 * (x_i - median) / MAD. If MAD == 0 (more than half the values identical) we fall
    back to the mean-absolute-deviation form so we don't divide by zero.
    """
    n = len(xs)
    if n < 2:
        return [0.0] * n
    med = statistics.median(xs)
    abs_dev = [abs(x - med) for x in xs]
    mad = statistics.median(abs_dev)
    if mad > 0:
        return [0.6745 * (x - med) / mad for x in xs]
    mean_ad = sum(abs_dev) / n
    if mean_ad == 0:
        return [0.0] * n
    return [(x - med) / (1.253314 * mean_ad) for x in xs]


def _log_returns(closes: list[float]) -> list[float]:
    out = []
    for i in range(1, len(closes)):
        a, b = closes[i - 1], closes[i]
        out.append((b / a - 1.0) if a > 0 and b > 0 else 0.0)
    return out


def detect(candles: list[dict], z_thresh: float = DEFAULT_Z) -> dict:
    """Flag anomalous candles. `candles` oldest->newest, each with open_ms, close, volume.

    - price_move: |return| unusually large vs recent returns (both directions).
    - volume_spike: volume unusually high vs recent volume (high side only — spikes, not lulls).
    Pure function (no DB/network) so it's easy to unit-test.
    """
    anomalies: list[dict] = []
    if len(candles) >= 3:
        closes = [c["close"] for c in candles]
        vols = [c["volume"] for c in candles]
        rets = _log_returns(closes)
        rz = modified_zscores(rets)                 # aligns to candles[1:]
        for i, z in enumerate(rz):
            if abs(z) > z_thresh:
                c = candles[i + 1]
                anomalies.append({
                    "open_ms": c["open_ms"], "kind": "price_move",
                    "return_pct": round(rets[i] * 100, 3),
                    "direction": "up" if rets[i] > 0 else "down",   # descriptive: what happened
                    "zscore": round(z, 2),
                })
        vz = modified_zscores(vols)                 # aligns to candles
        for i, z in enumerate(vz):
            if z > z_thresh:                        # only high-side volume is a "spike"
                c = candles[i]
                anomalies.append({
                    "open_ms": c["open_ms"], "kind": "volume_spike",
                    "volume": round(c["volume"], 4), "zscore": round(z, 2),
                })
    anomalies.sort(key=lambda a: a["open_ms"])
    return {
        "count": len(anomalies),
        "z_threshold": z_thresh,
        "anomalies": anomalies[:100],               # cap payload
        "note": "Descriptive — flags moves/volume that are unusual vs recent history. Not a prediction.",
    }


def detect_from_db(con: sqlite3.Connection, symbol: str, interval: str,
                   lookback: int = 300, z_thresh: float = DEFAULT_Z) -> dict:
    """Load the most recent `lookback` candles for (symbol, interval) and detect anomalies."""
    rows = con.execute(
        "SELECT open_ms, close, volume FROM candles WHERE symbol=? AND interval=? "
        "ORDER BY open_ms DESC LIMIT ?", (symbol, interval, lookback)).fetchall()
    candles = [dict(r) for r in reversed(rows)]     # oldest -> newest
    return {"symbol": symbol, "interval": interval, **detect(candles, z_thresh)}
