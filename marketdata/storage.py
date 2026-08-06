"""storage.py — the persistence layer: raw trades + derived OHLCV candles.

SQLite here so it runs with zero setup; the schema and access patterns are identical to what
you'd run on TimescaleDB / DuckDB / ClickHouse in production (just swap the connection). Trades
are the immutable source of truth; candles are a derived, re-computable view.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "market.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    symbol TEXT    NOT NULL,
    tid    INTEGER NOT NULL,
    ts_ms  INTEGER NOT NULL,
    price  REAL    NOT NULL,
    size   REAL    NOT NULL,
    side   TEXT,
    PRIMARY KEY (symbol, tid)              -- idempotent: re-ingesting a trade is a no-op
);
CREATE INDEX IF NOT EXISTS ix_trades_sym_ts ON trades(symbol, ts_ms);

CREATE TABLE IF NOT EXISTS candles (
    symbol   TEXT    NOT NULL,
    interval TEXT    NOT NULL,
    open_ms  INTEGER NOT NULL,
    open  REAL, high REAL, low REAL, close REAL,
    volume REAL, vwap REAL, trades INTEGER,
    PRIMARY KEY (symbol, interval, open_ms)
);
"""


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def insert_trades(con: sqlite3.Connection, rows) -> int:
    """rows: iterable of (symbol, tid, ts_ms, price, size, side). Duplicates are ignored."""
    cur = con.executemany(
        "INSERT OR IGNORE INTO trades(symbol,tid,ts_ms,price,size,side) VALUES(?,?,?,?,?,?)", rows)
    con.commit()
    return cur.rowcount


def upsert_candles(con: sqlite3.Connection, rows: list[dict]) -> int:
    """Insert or replace candles (recomputing a bucket is safe and idempotent)."""
    cur = con.executemany(
        """INSERT INTO candles(symbol,interval,open_ms,open,high,low,close,volume,vwap,trades)
           VALUES(:symbol,:interval,:open_ms,:open,:high,:low,:close,:volume,:vwap,:trades)
           ON CONFLICT(symbol,interval,open_ms) DO UPDATE SET
               open=excluded.open, high=excluded.high, low=excluded.low, close=excluded.close,
               volume=excluded.volume, vwap=excluded.vwap, trades=excluded.trades""", rows)
    con.commit()
    return cur.rowcount


def get_candles(con: sqlite3.Connection, symbol: str, interval: str, limit: int = 100) -> list[dict]:
    cur = con.execute(
        "SELECT * FROM candles WHERE symbol=? AND interval=? ORDER BY open_ms DESC LIMIT ?",
        (symbol, interval, limit))
    return [dict(r) for r in cur.fetchall()]


def latest_price(con: sqlite3.Connection, symbol: str) -> dict | None:
    r = con.execute(
        "SELECT price, ts_ms FROM trades WHERE symbol=? ORDER BY ts_ms DESC LIMIT 1", (symbol,)).fetchone()
    return dict(r) if r else None


def symbols(con: sqlite3.Connection) -> list[str]:
    return [r[0] for r in con.execute("SELECT DISTINCT symbol FROM trades ORDER BY symbol")]
