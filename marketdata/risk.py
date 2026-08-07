"""risk.py — position sizing by risk. The one genuinely additive trading tool.

It never says whether to trade or which way — only *how big* a position may be so that a single trade
risks a fixed, small fraction of the account, with a volatility-appropriate stop. This is textbook risk
management: the size is the protection, and it's completely direction-agnostic.

Standard library only (math) — no extra dependencies.
"""
from __future__ import annotations

import math
import sqlite3

from marketdata import volatility
from marketdata.aggregator import INTERVAL_MS


def position_size(account: float, risk_pct: float, entry: float, stop: float) -> dict:
    """Units to trade so the loss at `stop` equals risk_pct% of `account`.

    risk_amount = account * risk_pct/100 ; units = risk_amount / |entry - stop|.
    """
    if account <= 0 or entry <= 0 or risk_pct <= 0:
        raise ValueError("account, entry and risk_pct must be positive")
    per_unit_risk = abs(entry - stop)
    if per_unit_risk <= 0:
        raise ValueError("stop must differ from entry")
    risk_amount = account * risk_pct / 100.0
    units = risk_amount / per_unit_risk
    return {
        "account": account, "risk_pct": risk_pct, "risk_amount": round(risk_amount, 2),
        "entry": entry, "stop": stop,
        "stop_distance_pct": round(per_unit_risk / entry * 100, 3),
        "units": round(units, 8), "notional": round(units * entry, 2),
        "note": "Sizing only — direction-agnostic. Says how much to risk, never whether/which way to trade.",
    }


def volatility_stop(entry: float, sigma: float, z: float = 2.0, side: str = "long") -> float:
    """A stop `z` volatility-units from entry. sigma = per-period std of the log return."""
    factor = math.exp(-z * sigma) if side == "long" else math.exp(z * sigma)
    return round(entry * factor, 2)


def size_from_volatility(con: sqlite3.Connection, symbol: str, interval: str, account: float,
                         risk_pct: float, z: float = 2.0, side: str = "long") -> dict:
    """Size a position using a volatility-derived stop for (symbol, interval)."""
    if interval not in INTERVAL_MS:
        raise ValueError(f"unknown interval {interval!r}; use one of {list(INTERVAL_MS)}")
    if side not in ("long", "short"):
        raise ValueError("side must be 'long' or 'short'")
    vf = volatility.forecast_from_db(con, symbol, interval)
    entry, sigma = vf["last_close"], vf["sigma_period"]
    if entry <= 0 or sigma <= 0:
        return {"symbol": symbol, "interval": interval, "error": "insufficient data for a volatility stop"}
    stop = volatility_stop(entry, sigma, z, side)
    result = position_size(account, risk_pct, entry, stop)
    result.update({"symbol": symbol, "interval": interval, "side": side, "z": z,
                   "sigma_period": sigma, "entry_source": "last close"})
    return result
