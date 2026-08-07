"""api.py — query service for the platform (standard-library http.server, zero deps).

Endpoints:
    GET /                                  -> live dashboard
    GET /symbols                           -> {"symbols": [...]}
    GET /price?symbol=BTC                  -> latest trade price
    GET /candles?symbol=BTC&interval=1m&limit=100
    GET /stats?symbol=BTC                  -> trade count, span, volume, last price
    GET /gaps?symbol=BTC&interval=1m       -> candle-coverage / missing-bucket report
    GET /volatility?symbol=BTC&interval=1h -> EWMA volatility forecast + expected-range bands
    GET /anomalies?symbol=BTC&interval=1h  -> unusual price-move / volume-spike candles (robust z-score)
    GET /scan?interval=1h                   -> descriptive activity scan across all symbols
    GET /risk?symbol=BTC&interval=1h&account=1000&risk_pct=1&z=2&side=long  -> position sizing by risk

Run:  python3 marketdata/api.py 8000     (then open http://localhost:8000)
In production this is a drop-in swap for FastAPI; the query logic (storage.*) is unchanged.
"""
from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from marketdata import anomaly, quality, risk, scanner, storage, volatility
from marketdata.aggregator import INTERVAL_MS

STATIC = Path(__file__).resolve().parent.parent / "static"


def _stats(con, sym: str) -> dict:
    r = con.execute("SELECT COUNT(*), MIN(ts_ms), MAX(ts_ms), SUM(size) FROM trades WHERE symbol=?",
                    (sym,)).fetchone()
    last = storage.latest_price(con, sym)
    return {"symbol": sym, "trades": r[0], "first_ms": r[1], "last_ms": r[2],
            "volume": r[3], "last_price": last["price"] if last else None}


class Handler(BaseHTTPRequestHandler):
    def _send(self, obj, code=200, ctype="application/json", raw=False):
        body = obj if raw else json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        con = storage.connect()
        try:
            if u.path in ("/", "/index.html"):
                try:
                    return self._send((STATIC / "index.html").read_bytes(),
                                      ctype="text/html; charset=utf-8", raw=True)
                except FileNotFoundError:
                    return self._send({"error": "dashboard not found"}, 404)
            if u.path == "/symbols":
                return self._send({"symbols": storage.symbols(con)})
            if u.path == "/price":
                return self._send({"symbol": q.get("symbol", ""),
                                   "price": storage.latest_price(con, q.get("symbol", ""))})
            if u.path == "/candles":
                candles = storage.get_candles(con, q.get("symbol", ""),
                                              q.get("interval", "1m"), int(q.get("limit", 100)))
                return self._send({"symbol": q.get("symbol", ""), "interval": q.get("interval", "1m"),
                                   "candles": list(reversed(candles))})   # oldest -> newest
            if u.path == "/stats":
                return self._send(_stats(con, q.get("symbol", "")))
            if u.path == "/gaps":
                interval = q.get("interval", "1m")
                if interval not in INTERVAL_MS:
                    return self._send({"error": f"unknown interval {interval!r}"}, 400)
                return self._send(quality.coverage_report(con, q.get("symbol", ""), interval))
            if u.path == "/volatility":
                interval = q.get("interval", "1h")
                if interval not in INTERVAL_MS:
                    return self._send({"error": f"unknown interval {interval!r}"}, 400)
                return self._send(volatility.forecast_from_db(con, q.get("symbol", ""), interval))
            if u.path == "/anomalies":
                interval = q.get("interval", "1h")
                if interval not in INTERVAL_MS:
                    return self._send({"error": f"unknown interval {interval!r}"}, 400)
                return self._send(anomaly.detect_from_db(con, q.get("symbol", ""), interval))
            if u.path == "/scan":
                interval = q.get("interval", "1h")
                if interval not in INTERVAL_MS:
                    return self._send({"error": f"unknown interval {interval!r}"}, 400)
                return self._send(scanner.scan(con, interval))
            if u.path == "/risk":
                interval = q.get("interval", "1h")
                if interval not in INTERVAL_MS:
                    return self._send({"error": f"unknown interval {interval!r}"}, 400)
                try:
                    account = float(q.get("account", 1000))
                    risk_pct = float(q.get("risk_pct", 1))
                    z = float(q.get("z", 2))
                    side = q.get("side", "long")
                    return self._send(risk.size_from_volatility(
                        con, q.get("symbol", ""), interval, account, risk_pct, z, side))
                except ValueError as e:
                    return self._send({"error": str(e)}, 400)
            return self._send({"error": "unknown endpoint"}, 404)
        finally:
            con.close()

    def log_message(self, *args):
        pass                                    # keep the console quiet


def serve(port: int = 8000) -> None:
    print(f"marketdata API on http://localhost:{port}   (dashboard at /)")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
