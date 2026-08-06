"""marketdata — a small, dependency-light crypto market-data platform.

Pipeline: live trades (websocket) -> storage (SQLite) -> OHLCV aggregation -> query API.
This is the shape of the infrastructure crypto exchanges, trading firms and data vendors run.
"""
__version__ = "0.1.0"
