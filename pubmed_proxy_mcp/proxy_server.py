"""
Rate-limiting HTTP proxy for NCBI E-utilities.

Provides a shared TokenBucket so parallel CLI commands and the MCP server
can coordinate NCBI API rate limiting through a single process.

Usage:
    pubmed-proxy server [--port 8765]

Endpoints:
    GET /fetch?url=<encoded_url>   Rate-limited proxy fetch
    GET /health                    Health check
"""

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import Request, urlopen

from .ncbi_client import TokenBucket


class ProxyHandler(BaseHTTPRequestHandler):
    """Handle rate-limited proxy requests."""

    def log_message(self, format, *args):
        ts = time.strftime("%H:%M:%S")
        sys.stderr.write(f"[{ts}] {args[0]}\n")

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, text, status=200):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path == "/health":
            self._send_json({"status": "ok"})
            return

        if path == "/fetch":
            params = parse_qs(parsed.query)
            url_list = params.get("url", [])
            if not url_list:
                self._send_text("Error: missing url parameter", 400)
                return

            target_url = unquote(url_list[0])

            # Rate limit
            self.server.bucket.acquire()

            # Fetch from NCBI
            req = Request(
                target_url,
                headers={"User-Agent": "iModulon-review/1.0"},
            )
            try:
                with urlopen(req, timeout=30) as resp:
                    body = resp.read().decode("utf-8")
                self._send_text(body)
            except HTTPError as e:
                self._send_text(f"NCBI HTTP {e.code}: {e.reason}", 502)
            except URLError as e:
                self._send_text(f"NCBI connection error: {e.reason}", 502)
            return

        self._send_json({"error": "Not found"}, 404)


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True


def run_server(port=8765, api_key=""):
    """Start the rate-limiting proxy server."""
    from .ncbi_client import check_proxy_running

    url = f"http://127.0.0.1:{port}"
    if check_proxy_running(url):
        print(
            f"A proxy server is already running on {url}.\n"
            f"Use --server {url} to connect CLI commands to it.",
            file=sys.stderr,
        )
        sys.exit(0)

    rate = 10.0 if api_key else 3.0
    bucket = TokenBucket(rate=rate, capacity=int(rate))

    server = ThreadedHTTPServer(("127.0.0.1", port), ProxyHandler)
    server.bucket = bucket

    print(
        f"Rate-limiting proxy server on {url}",
        file=sys.stderr,
    )
    print(
        f"Rate limit: {rate} req/s"
        + (f", API key: ...{api_key[-6:]}" if api_key else ", no API key"),
        file=sys.stderr,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...", file=sys.stderr)
    finally:
        server.server_close()
