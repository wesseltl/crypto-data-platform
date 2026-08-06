"""collector.py — live trade ingestion over websocket into storage.

Connects to a public exchange feed, subscribes to trades, and writes each one to the trades table.
Reconnects with exponential backoff (real connections drop), and dedup is free — storage keys on
(symbol, tid), so a re-delivered trade is silently ignored.

    python3 marketdata/collector.py BTC,ETH,SOL          # collect forever (Ctrl-C to stop)
    python3 marketdata/collector.py BTC,ETH,SOL 60       # collect for 60 seconds
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import websockets

from marketdata import storage

WS_URL = "wss://api.hyperliquid.xyz/ws"


async def collect(coins: list[str], seconds: int | None = None) -> None:
    con = storage.connect()
    stop_at = None if not seconds else time.time() + seconds
    backoff, ingested = 1.0, 0
    print(f"collecting {', '.join(coins)}" + (f" for {seconds}s" if seconds else " (Ctrl-C to stop)"))
    while stop_at is None or time.time() < stop_at:
        try:
            async with websockets.connect(WS_URL, ping_interval=20, ping_timeout=20) as ws:
                for c in coins:
                    await ws.send(json.dumps(
                        {"method": "subscribe", "subscription": {"type": "trades", "coin": c}}))
                backoff = 1.0
                while stop_at is None or time.time() < stop_at:
                    timeout = None if stop_at is None else max(0.1, stop_at - time.time())
                    try:
                        raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                    except asyncio.TimeoutError:
                        break
                    msg = json.loads(raw)
                    if msg.get("channel") != "trades":
                        continue
                    rows = [(t["coin"], int(t["tid"]), int(t["time"]),
                             float(t["px"]), float(t["sz"]), t.get("side", ""))
                            for t in msg.get("data", [])]
                    n = storage.insert_trades(con, rows)
                    ingested += n
                    if n:
                        print(f"\r  ingested {ingested} trades", end="", flush=True)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print(f"\n  reconnect in {backoff:.0f}s ({type(e).__name__}: {e})")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30.0)
    print(f"\ndone — {ingested} new trades ingested.")


def main() -> None:
    coins = [c.strip().upper() for c in (sys.argv[1] if len(sys.argv) > 1 else "BTC,ETH,SOL").split(",")]
    seconds = int(sys.argv[2]) if len(sys.argv) > 2 else None
    try:
        asyncio.run(collect(coins, seconds))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
