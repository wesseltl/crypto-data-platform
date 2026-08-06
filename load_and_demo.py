"""load_and_demo.py — end-to-end demo: ingest raw trades -> aggregate -> query candles.

In production the trades arrive live over a websocket (see collector.py, next step). Here we load
the real trades the Stage 2 collector already captured, so the full pipeline runs on real data.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from marketdata import storage, aggregator

TRADES_DIR = Path("/opt/hypurring/workspace/ml_learning/data/trades")


def ingest_captured_trades(con) -> int:
    """Load every captured trade CSV into the trades table (idempotent)."""
    total = 0
    for csv in sorted(TRADES_DIR.glob("*/*.csv")):
        df = pd.read_csv(csv)
        rows = list(zip(df["coin"], df["tid"], df["time_ms"], df["px"], df["sz"], df["side"]))
        total += storage.insert_trades(con, rows)
    return total


def main() -> None:
    con = storage.connect()
    con.execute("DELETE FROM trades"); con.execute("DELETE FROM candles"); con.commit()  # clean demo

    n = ingest_captured_trades(con)
    print(f"ingested {n} trades across {len(storage.symbols(con))} symbols: {storage.symbols(con)}\n")

    made = aggregator.aggregate_all(con, "1m")
    print("aggregated 1m candles:", made, "\n")

    for sym in storage.symbols(con):
        candles = storage.get_candles(con, sym, "1m", limit=3)          # newest 3
        last = storage.latest_price(con, sym)
        print(f"── {sym}  (last price ${last['price']:,.2f}) ── newest 1-minute candles:")
        for c in candles:
            t = pd.to_datetime(c["open_ms"], unit="ms").strftime("%H:%M")
            print(f"   {t}  O {c['open']:>9.2f}  H {c['high']:>9.2f}  L {c['low']:>9.2f} "
                  f" C {c['close']:>9.2f}  vol {c['volume']:>7.3f}  vwap {c['vwap']:>9.2f}  "
                  f"trades {c['trades']}")
        print()


if __name__ == "__main__":
    main()
