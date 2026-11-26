"""Self-owned HTTP fixture. Run with python -m tests.local_site."""

import argparse
import base64
from collections import Counter
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from time import monotonic, sleep


PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j3ioAAAAASUVORK5CYII="
)
APP = b"const answer = 42;\n"
UNKNOWN = b"\x98\xab\x00\x01\xa1fixture"

SITE = b"""<!doctype html>
<html>
<head>
  <script src="assets/app.js"></script>
  <link rel="stylesheet" href="assets/theme.css">
  <link rel="preload" as="font" href="assets/type.woff2">
</head>
<body>
  <img src="assets/pixel.png" srcset="assets/mirror.png 2x">
  <img src="assets/redirect.png">
  <a href="assets/unknown" download>Unknown binary</a>
</body>
</html>
"""
BLOCKERS = b"""<!doctype html>
<script src="/forbidden"></script>
<script src="/missing"></script>
<script src="/slow"></script>
<script src="/scope-redirect"></script>
<script src="/truncated"></script>
<iframe src="/verification"></iframe>
<script src="/challenge-header"></script>
<script src="/unexpected-html"></script>
"""


class FixtureSite(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.hits = Counter()
        self.starts = []
        self.lock = Lock()
        self.active = 0
        self.peak_active = 0
        self.deny_app = False

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        with self.server.lock:
            self.server.hits[self.path] += 1
            self.server.starts.append(monotonic())
            self.server.active += 1
            self.server.peak_active = max(self.server.peak_active, self.server.active)
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            with self.server.lock:
                self.server.active -= 1

    def respond(self, code, content_type, body=b"", *, length=None, headers=()):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body) if length is None else length))
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def dispatch(self):
        path = self.path
        if path == "/go":
            self.respond(302, "text/plain", headers=[("Location", "/site/index.html")])
        elif path == "/site/index.html":
            self.respond(200, "text/html; charset=utf-8", SITE,
                         headers=[("X-Example", "first"), ("X-Example", "second")])
        elif path == "/blockers.html":
            self.respond(200, "text/html", BLOCKERS)
        elif path == "/site/assets/app.js":
            if self.server.deny_app:
                self.respond(403, "text/plain")
            else:
                self.respond(200, "application/javascript", gzip.compress(APP),
                             headers=[("Content-Encoding", "gzip")])
        elif path == "/site/assets/theme.css":
            self.respond(200, "text/css", b"body { color: navy; }")
        elif path == "/site/assets/type.woff2":
            self.respond(200, "font/woff2", b"wOF2" + bytes(48))
        elif path in {"/site/assets/pixel.png", "/site/assets/mirror.png"}:
            self.respond(200, "image/png", PNG)
        elif path == "/site/assets/redirect.png":
            self.respond(307, "text/plain", headers=[("Location", "pixel.png")])
        elif path == "/site/assets/unknown":
            self.respond(200, "application/octet-stream", UNKNOWN)
        elif path == "/forbidden":
            self.respond(403, "text/plain")
        elif path == "/slow":
            sleep(0.35)
            self.respond(200, "application/javascript", APP)
        elif path == "/scope-redirect":
            self.respond(302, "text/plain", headers=[
                ("Location", f"http://localhost:{self.server.server_port}/out-of-scope")
            ])
        elif path == "/out-of-scope":
            self.respond(200, "application/javascript", APP)
        elif path == "/truncated":
            self.respond(200, "application/javascript", APP, length=len(APP) + 20)
        elif path == "/verification":
            self.respond(200, "text/html", b"<!doctype html><title>\n Verify you are human</title>")
        elif path == "/challenge-header":
            self.respond(503, "text/plain", headers=[("CF-Mitigated", "challenge")])
        elif path == "/unexpected-html":
            self.respond(200, "application/octet-stream", b"<!-- banner --> <html><title>Sign in</title>")
        elif path.startswith("/delayed/"):
            sleep(0.15)
            self.respond(200, "application/javascript", APP)
        else:
            self.respond(404, "text/plain")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    with FixtureSite(parser.parse_args().port) as site:
        print(site.url, flush=True)
        try:
            site.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
