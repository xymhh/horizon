#!/usr/bin/env python3
"""Small authenticated receiver that discards upload probe bodies."""
from __future__ import annotations

import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


TOKEN = os.environ.get("PROBE_TOKEN", "")
MAX_BYTES = int(os.environ.get("MAX_UPLOAD_MIB", "128")) * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = "UploadProbe/1"

    def do_POST(self) -> None:
        if self.path != "/v1/upload":
            self.send_error(404)
            return
        auth = self.headers.get("Authorization", "")
        expected = f"Bearer {TOKEN}"
        if not TOKEN or not hmac.compare_digest(auth, expected):
            self.send_error(401)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400)
            return
        if length <= 0 or length > MAX_BYTES:
            self.send_error(413 if length > MAX_BYTES else 400)
            return
        remaining = length
        while remaining:
            chunk = self.rfile.read(min(1024 * 1024, remaining))
            if not chunk:
                self.send_error(400)
                return
            remaining -= len(chunk)
        body = json.dumps({"received_bytes": length}, separators=(",", ":")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path != "/health":
            self.send_error(404)
            return
        body = b'{"ok":true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format: str, *_args: object) -> None:
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8787"))), Handler).serve_forever()
