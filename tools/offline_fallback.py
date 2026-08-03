"""Minimal offline fallback HTTP server (same port as FastAPI).

Serves static/offline.html for all routes so the public tunnel still shows
a friendly message when the main app is down.
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OFFLINE_PAGE = ROOT / "static" / "offline.html"


class OfflineHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        self._serve()

    def do_HEAD(self) -> None:  # noqa: N802
        self._serve(body=False)

    def do_POST(self) -> None:  # noqa: N802
        self._serve()

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        # Keep console quiet; start.ps1 already logs.
        return

    def _serve(self, body: bool = True) -> None:
        data = OFFLINE_PAGE.read_bytes() if OFFLINE_PAGE.is_file() else (
            b"<!DOCTYPE html><meta charset=utf-8>"
            b"<title>offline</title>"
            b"<p>\xe7\xae\xa1\xe7\x90\x86\xe5\x91\x98\xe6\xb2\xa1\xe5\xbc\x80\xe7\x94\xb5"
            b"\xe8\x84\x91\xef\xbc\x8c\xe4\xba\xba\xe6\x9c\xba\xe5\xb0\x8f\xe5\xbc\xa0"
            b"\xe6\xb2\xa1\xe6\x9c\x89\xe8\xbf\x90\xe8\xa1\x8c\xef\xbc\x8c\xe8\xaf\xb7"
            b"\xe8\x87\xaa\xe8\xa1\x8c\xe8\x81\x94\xe7\xb3\xbb\xe7\xae\xa1\xe7\x90\x86"
            b"\xe5\x91\x98\xe3\x80\x82</p>"
        )
        self.send_response(503)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(data)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8100)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), OfflineHandler)
    print(f"offline fallback listening on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
