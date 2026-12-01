"""Local HTTP server for the explorer (stdlib only, binds 127.0.0.1, read-only)."""

from __future__ import annotations

import json
import re
import time
import traceback
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import api
from .graphview import figure

STATIC = Path(__file__).parent / "static"
_DIGITS = re.compile(r"[0-9]{1,9}")


def _int_param(q: dict, name: str, default: int) -> int:
    """Strict decimal integer (no sign, no spaces, no exponent), else ValueError -> HTTP 400."""
    if name not in q:
        return default
    v = q[name]
    if not _DIGITS.fullmatch(v):
        raise ValueError(f"{name} must be a non-negative decimal integer, got {v!r}")
    return int(v)


def _flag(q: dict, name: str) -> bool:
    v = q.get(name, "0")
    if v not in ("0", "1"):
        raise ValueError(f"{name} must be 0 or 1, got {v!r}")
    return v == "1"


@lru_cache(maxsize=1)
def _plotly_js() -> bytes:
    from plotly.offline import get_plotlyjs
    return get_plotlyjs().encode()


def make_handler(db: str, root: str):
    con = api.connect(db)  # label-denied, read-only; shared for alert listing (sqlite3 serialises)
    overview_cache = api.overview(root)
    facets_cache = api.facets(con)

    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # keep the console quiet but useful
            print(f"[{time.strftime('%H:%M:%S')}] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}",
                  flush=True)

        def _send(self, code, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, default=str).encode(), "application/json")

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query, keep_blank_values=True).items()}
            try:
                if u.path in ("/", "/index.html"):
                    return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
                if u.path == "/static/plotly.js":
                    return self._send(200, _plotly_js(), "application/javascript")
                if u.path == "/api/overview":
                    return self._json(overview_cache)
                if u.path == "/api/facets":
                    return self._json(facets_cache)
                if u.path == "/api/alerts":
                    t0 = time.perf_counter()
                    r = api.alerts(con, partition=q.get("partition", "test"), sort=q.get("sort", "score_hgb_desc"),
                                   decision=q.get("decision") or None, pay_ccy=q.get("pay_ccy") or None,
                                   fmt=q.get("fmt") or None, account=q.get("account") or None,
                                   page=_int_param(q, "page", 1), page_size=_int_param(q, "page_size", 50))
                    r["query_ms"] = round(1000 * (time.perf_counter() - t0), 1)
                    return self._json(r)
                if u.path.startswith("/api/case/"):
                    t0 = time.perf_counter()
                    line = u.path[len("/api/case/"):]
                    if not _DIGITS.fullmatch(line):
                        raise ValueError(f"source_line must be a positive decimal integer, got {line!r}")
                    # validated here AND in api.case, before any history query; out of range -> 400
                    kw = {"hops": _int_param(q, "hops", 1), "max_edges": _int_param(q, "max_edges", 60),
                          "max_nodes": _int_param(q, "max_nodes", 30)}
                    for k, v in kw.items():
                        api.check_limit(k, v)
                    r = api.case(db, int(line), **kw, reveal_labels=_flag(q, "reveal_labels"))
                    r["figure"] = json.loads(figure(r["context"]).to_json())
                    r["query_ms"] = round(1000 * (time.perf_counter() - t0), 1)
                    return self._json(r)
                return self._json({"error": "not found"}, 404)
            except KeyError as e:  # unknown source_line
                return self._json({"error": str(e).strip("'\"")}, 404)
            except ValueError as e:  # invalid parameter: rejected before any history query
                return self._json({"error": str(e)}, 400)
            except Exception as e:  # pragma: no cover
                traceback.print_exc()
                return self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    return H


def serve(db: str, root: str = ".", port: int = 8800) -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(db, root))
    print(f"Fraud Network Investigator explorer on http://127.0.0.1:{port}  (Ctrl+C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
