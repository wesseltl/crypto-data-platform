"""volatility.py — honest volatility analytics: forecast the *range*, not the direction.

Which way price goes next is a coin flip, and this module never pretends otherwise. But *how much*
it is likely to move — its volatility — genuinely clusters in time and is forecastable. We estimate
volatility from the candle series and produce a one-step-ahead EWMA forecast (RiskMetrics, λ=0.94),
then turn it into an expected move: ±1σ / ±2σ price bands for the next period.

Honest caveats, baked into the output's meaning:
  - The bands say nothing about up vs. down — they're a symmetric risk range.
  - ±1σ/±2σ assume roughly normal returns. Crypto has fat tails, so realised moves land outside the
    ±2σ band somewhat more often than the ~5% a normal distribution implies. It's a risk gauge, not a
    crystal ball.

Standard library only (math) — no extra dependencies.
"""
from __future__ import annotations

import math
import sqlite3

# candle periods in a 365-day year, for annualising a per-period vol
PERIODS_PER_YEAR = {"1m": 525_600, "5m": 105_120, "15m": 35_040, "1h": 8_760}


def log_returns(closes: list[float]) -> list[float]:
    """Log returns between consecutive closes. Skips non-positive prices defensively."""
    out = []
    for i in range(1, len(closes)):
        a, b = closes[i - 1], closes[i]
        if a > 0 and b > 0:
            out.append(math.log(b / a))
    return out


def ewma_vol(returns: list[float], lam: float = 0.94) -> float:
    """One-step-ahead EWMA volatility forecast — the (std) size of the next return.

    σ²_t = λ·σ²_{t-1} + (1-λ)·r²_{t-1}. Recent moves weigh more, so the forecast reacts to changing
    conditions. λ=0.94 is the RiskMetrics daily default.
    """
    if not returns:
        return 0.0
    var = returns[0] ** 2
    for r in returns[1:]:
        var = lam * var + (1 - lam) * r * r
    return math.sqrt(var)


def realized_vol(returns: list[float]) -> float:
    """Backward-looking equal-weighted volatility (sample std of returns) over the window."""
    n = len(returns)
    if n < 2:
        return 0.0
    mean = sum(returns) / n
    var = sum((r - mean) ** 2 for r in returns) / (n - 1)
    return math.sqrt(var)


def forecast(closes: list[float], interval: str, lam: float = 0.94) -> dict:
    """Full volatility view for a close series: EWMA forecast + expected-range bands."""
    rets = log_returns(closes)
    sigma = ewma_vol(rets, lam)                 # forecast std of next-period log return
    last = closes[-1] if closes else 0.0
    ppy = PERIODS_PER_YEAR.get(interval)

    def band(z: float) -> dict:
        return {"low": round(last * math.exp(-z * sigma), 2),
                "high": round(last * math.exp(z * sigma), 2)}

    return {
        "interval": interval,
        "last_close": last,
        "sigma_period": round(sigma, 6),                       # std of next-period log return
        "expected_move_pct": round(sigma * 100, 3),            # ≈ typical next-period move, %
        "annualized_vol_pct": round(sigma * math.sqrt(ppy) * 100, 2) if ppy else None,
        "realized_vol_pct": round(realized_vol(rets) * 100, 3),  # equal-weighted, for comparison
        "expected_range_1sigma": band(1),                      # ~68% under normal (a bit less w/ fat tails)
        "expected_range_2sigma": band(2),                      # ~95% under normal (a bit less w/ fat tails)
        "n_returns": len(rets),
        "note": "Range/risk forecast only — says nothing about direction (up vs. down is a coin flip).",
    }


def forecast_from_db(con: sqlite3.Connection, symbol: str, interval: str,
                     lookback: int = 200, lam: float = 0.94) -> dict:
    """Load the most recent `lookback` closes for (symbol, interval) and forecast volatility."""
    rows = con.execute(
        "SELECT close FROM candles WHERE symbol=? AND interval=? ORDER BY open_ms DESC LIMIT ?",
        (symbol, interval, lookback)).fetchall()
    closes = [r[0] for r in reversed(rows)]       # oldest -> newest
    return {"symbol": symbol, **forecast(closes, interval, lam)}
