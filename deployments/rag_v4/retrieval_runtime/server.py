"""Small internal HTTP retrieval endpoint. Bind only to loopback by default."""
from __future__ import annotations

import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os

from .search import get_engine


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Do not log query strings, request bodies or authorization values.

    def respond(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path != "/healthz":
            return self.respond(404, {"error": "Not found"})
        engine = get_engine()
        self.respond(200, {"status": "ready", "model_id": engine.manifest["model_id"], "chunks": len(engine.rows)})

    def do_POST(self):
        if self.path != "/search":
            return self.respond(404, {"error": "Not found"})
        token = os.environ.get("YESVISA_RAG_HTTP_TOKEN", "")
        if token and not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
            return self.respond(401, {"error": "Unauthorized"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16_384:
                return self.respond(413, {"error": "Invalid request size"})
            payload = json.loads(self.rfile.read(length))
            query = payload.get("query")
            if not isinstance(query, str) or not query.strip():
                raise ValueError("A query is required")
            top_k = int(payload.get("top_k", 3))
            if not 1 <= top_k <= 10:
                raise ValueError("top_k must be between 1 and 10")
            hits = get_engine().search(query, top_k=top_k)
            return self.respond(200, {"hits": hits})
        except (ValueError, TypeError, AttributeError):
            return self.respond(400, {"error": "Invalid query request"})
        except Exception:
            return self.respond(503, {"error": "Retrieval unavailable"})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "::1", "localhost"} and not os.environ.get("YESVISA_RAG_HTTP_TOKEN"):
        raise RuntimeError("An HTTP token is required when binding beyond loopback")
    get_engine()  # Load and verify model/index before accepting traffic.
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
