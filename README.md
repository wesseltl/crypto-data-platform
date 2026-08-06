# Crypto Market-Data Platform

A dependency-light **real-time crypto market-data pipeline** — the kind of infrastructure exchanges,
trading firms, and data vendors run. It ingests raw trades, stores them, and derives clean **OHLCV
candles** (open/high/low/close, volume, VWAP, trade count) that you can query.

```
 live trades  ──▶  storage  ──▶  aggregation  ──▶  query API
 (websocket)       (SQLite)      (trades→OHLCV)     (candles, prices)
 collector.py      storage.py    aggregator.py      api.py
```

## What it does (working now)
- **`storage.py`** — persistence layer. Trades are the immutable source of truth (idempotent inserts,
  keyed by `(symbol, tid)`); candles are a derived, re-computable view. SQLite here; the schema and
  access patterns are identical on TimescaleDB / DuckDB / ClickHouse — swap the connection.
- **`aggregator.py`** — the core data-engineering step: floors each trade into a time bucket and
  derives OHLCV + VWAP + trade count. Exact and reproducible.

Run the full pipeline on real captured trades:
```bash
pip install -r requirements.txt
python3 load_and_demo.py     # ingest 1,747 real trades → aggregate → print 1-minute candles
```

## Design choices worth noting
- **Trades are the source of truth; candles are derived.** Re-running aggregation is safe and
  idempotent, so you can add intervals or fix a bug and just recompute — no data loss.
- **Near-zero dependencies.** SQLite + pandas means it runs anywhere; the interfaces are written so
  production storage is a drop-in swap.
- **Idempotent ingestion.** Re-delivering a trade (which real feeds do) can never create duplicates.

## Full pipeline (all working)
- [x] **Storage layer** — trades (source of truth) + derived candles, idempotent
- [x] **Aggregation** — trades → OHLCV + VWAP + trade count (`aggregator.py`)
- [x] **Live collector** — websocket ingestion with reconnect/backoff (`collector.py`)
- [x] **Query API** — `/candles`, `/price`, `/stats`, `/symbols` (`api.py`, stdlib server)
- [x] **Dashboard** — live candlestick chart, no external libraries (`static/index.html`)
- [x] **Tests** — `python3 -m unittest discover tests` (5 passing)
- [x] **Dockerfile** — `docker build -t marketdata . && docker run -p 8000:8000 marketdata`

## Run it
```bash
python3 marketdata/collector.py BTC,ETH,SOL 60   # collect 60s of live trades → DB
python3 load_and_demo.py                          # (or) load already-captured trades
python3 marketdata/api.py 8000                    # serve API + dashboard → http://localhost:8000
python3 -m unittest discover tests                # run the tests
```
