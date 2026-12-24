"""Loopback gateway for the bundled Llama Chat UI. No external API passthrough."""

import configparser
import gzip
import http.client
import json
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import project_harness as harness
import project_dates

MODELS = configparser.ConfigParser(interpolation=None)
MODELS.read(ROOT / "models.ini")
SCRIPT = (ROOT / "project_web.js").read_bytes()
HOP = {
    "connection",
    "keep-alive",
    "transfer-encoding",
    "proxy-connection",
    "upgrade",
    "te",
    "trailer",
}


class Approvals:
    def __init__(self):
        self.pending = {}
        self.lock = threading.Lock()

    def propose(self, message, model):
        query, engine = harness.proposal(message, model)
        if not query:
            return {}
        if harness.sensitive(query):
            return {"error": "عبارت حساس یا طولانی است. با /web عبارت کوتاه و عمومی بنویسید."}
        return self.issue(query, engine)

    def issue(self, query, engine):
        token = secrets.token_urlsafe(32)
        with self.lock:
            now = time.monotonic()
            self.pending = {k: v for k, v in self.pending.items() if v[1] > now}
            if len(self.pending) >= 128:
                self.pending.pop(next(iter(self.pending)))
            self.pending[token] = (query, now + 180, engine)
        return {"query": query, "token": token, "engine": engine}

    def decide(self, token, yes):
        with self.lock:
            query, expires, engine = self.pending.pop(token, ("", 0, ""))
        if not query or expires <= time.monotonic() or yes is not True:
            return {"context": harness.UNAVAILABLE, "note": "جست‌وجو لغو شد یا مهلت تأیید گذشت."}
        notes = []
        products = []
        excerpts = []
        context = harness.approved_context(query, notes.append, engine, products, excerpts)
        result = {"context": context, "note": "\n".join(notes)}
        if excerpts:
            result["excerpts"] = excerpts
        if products:
            result["products"] = products
        if context == harness.UNAVAILABLE:
            if engine != "Bing":
                result["retry"] = self.issue(query, "Bing")
            else:
                result["manual"] = query
        return result


class Gateway(BaseHTTPRequestHandler):
    approvals = Approvals()
    upstream = 18080

    def log_message(self, *args):
        pass

    def tool(self):
        host = self.headers.get("Host")
        if (
            self.command != "POST"
            or self.headers.get("Origin") != "http://" + host
            or self.headers.get("X-Offline-AI") != "1"
            or self.headers.get_content_type() != "application/json"
        ):
            return self.send_error(403)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 32768:
                raise ValueError()
            obj = json.loads(self.rfile.read(n))
            if (
                self.path == "/_offline/propose"
                and isinstance(obj["message"], str)
                and obj["model"] in MODELS.sections()
            ):
                data = self.approvals.propose(obj["message"], obj["model"])
            elif self.path == "/_offline/decide" and isinstance(obj["token"], str):
                data = self.approvals.decide(obj["token"], obj.get("yes"))
            else:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            return self.send_error(400)
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve(self):
        port = self.server.server_port
        if self.headers.get("Host") not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            return self.send_error(403)
        if self.headers.get("Transfer-Encoding"):
            return self.send_error(400)
        if self.path.startswith("/_offline/"):
            return self.tool()
        conn = http.client.HTTPConnection("127.0.0.1", self.upstream, timeout=600)
        started = False
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= 128 * 1024**2:
                return self.send_error(413)
            body = self.rfile.read(size) if size else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            page = self.command == "GET" and "text/html" in self.headers.get("Accept", "")
            if self.command == "GET" and (page or self.path.split("?")[0] in ("/", "/index.html")):
                headers = {
                    k: v
                    for k, v in headers.items()
                    if k.lower() not in ("if-none-match", "if-modified-since", "accept-encoding")
                }
                headers["Accept-Encoding"] = "gzip"
            known = None
            if self.command == "POST" and self.path.split("?")[0].endswith("/chat/completions"):
                known = project_dates.evidence_dates(body)
                if known is not None:
                    headers = {k: v for k, v in headers.items() if k.lower() != "accept-encoding"}
                    headers["Accept-Encoding"] = "identity"
            conn.request(self.command, self.path, body, headers)
            res = conn.getresponse()
            patch = (
                self.command == "GET"
                and res.status == 200
                and res.headers.get_content_type() == "text/html"
            )
            if patch:
                html = res.read()
                if res.getheader("Content-Encoding") == "gzip":
                    html = gzip.decompress(html)
                html = html.replace(
                    b"<head>", b'<head><script id="offline-web-search">' + SCRIPT + b"</script>", 1
                )
            filtered = (
                known is not None and res.status == 200 and not res.getheader("Content-Encoding")
            )
            streaming = filtered and res.headers.get_content_type() == "text/event-stream"
            answer = None
            if filtered and res.headers.get_content_type() == "application/json":
                answer = project_dates.completion(res.read(), known)
            self.send_response(res.status)
            for key, val in res.getheaders():
                if key.lower() == "content-length" and (streaming or answer is not None):
                    continue
                if key.lower() in HOP or (
                    patch
                    and key.lower()
                    in {"content-length", "content-encoding", "etag", "cache-control"}
                ):
                    continue
                self.send_header(key, val)
            if patch:
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(html)))
                self.send_header("X-Frame-Options", "DENY")
            if answer is not None:
                self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            started = True
            if patch:
                self.wfile.write(html)
            elif streaming:
                for line in project_dates.stream(res, known):
                    self.wfile.write(line)
            elif answer is not None:
                self.wfile.write(answer)
            else:
                while chunk := res.read1(65536):
                    self.wfile.write(chunk)
        except (OSError, ValueError, http.client.HTTPException):
            if not started:
                self.send_error(502)
        finally:
            conn.close()

    do_GET = do_POST = do_HEAD = do_OPTIONS = do_DELETE = do_PUT = serve


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8080), Gateway).serve_forever()
