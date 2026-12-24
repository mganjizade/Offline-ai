"""One approved search in an ephemeral Parallel MCP session."""

import json
import re
import os
import stat
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from http.client import HTTPException
from urllib.request import Request

ENGINE = "Parallel MCP"
VERSION = "2025-06-18"
LIMIT = 3_000_000


class AccessError(Exception):
    """Safe to show to the user. Never include request headers or server text."""


def api_key():
    config = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    path = config / "offline-ai/parallel.key"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise AccessError("فایل parallel.key قابل خواندن نیست. عبارت ارسال نشد.") from exc
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise AccessError(
                "فایل parallel.key باید متعلق به شما و فقط برای شما قابل دسترسی باشد (۶۰۰). عبارت ارسال نشد."
            )
        key = f.read(4097).strip()
    if not key or len(key) > 4096 or not all(33 <= c <= 126 for c in key):
        raise AccessError("محتوای parallel.key معتبر نیست. عبارت ارسال نشد.")
    return key.decode("ascii")


def response_data(response):
    raw = response.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("Oversized response")
    if response.headers.get_content_type() != "text/event-stream":
        yield raw
        return
    for event in raw.replace(b"\r\n", b"\n").split(b"\n\n"):
        data = b"\n".join(
            line[5:].lstrip() for line in event.splitlines() if line.startswith(b"data:")
        )
        if data:
            yield data


class Session:
    def __init__(self, opener):
        self.opener = opener
        self.headers = {
            "User-Agent": "OfflineAI/1.1 (MCP client; Linux)",
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        key = api_key()
        if key:
            self.headers["Authorization"] = "Bearer " + key
        init = self.rpc(
            1,
            "initialize",
            dict(
                protocolVersion=VERSION,
                capabilities={},
                clientInfo={"name": "offline-ai", "version": "1.1"},
            ),
        )
        if init.get("protocolVersion") != VERSION:
            raise ValueError("Unsupported MCP version")
        self.headers["MCP-Protocol-Version"] = VERSION
        self.rpc(None, "notifications/initialized", {})

    def rpc(self, ident, method, params):
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if ident is not None:
            msg["id"] = ident
        req = Request("https://mcp.parallel.ai/mcp", json.dumps(msg).encode(), self.headers)
        try:
            response = self.opener.open(req, timeout=20)
        except HTTPError as exc:
            with exc:
                if exc.code not in (401, 403, 429):
                    raise
                stage = {"web_search": "جست‌وجو", "web_fetch": "خواندن منابع"}.get(
                    params.get("name"), "اتصال اولیه"
                )
                detail = {
                    401: "احراز هویت پذیرفته نشد. تنظیمات parallel.key را بررسی کنید.",
                    403: "دسترسی رد شد. علت دقیق از روی این کد مشخص نیست.",
                    429: "تعداد درخواست‌ها به سقف مجاز رسیده است. بعداً امتحان کنید.",
                }[exc.code]
                status = "عبارت ارسال نشد." if method != "tools/call" else "درخواست تکرار نشد."
                raise AccessError(
                    f"Parallel MCP در مرحلهٔ {stage} (HTTP {exc.code}) — {detail} {status}"
                ) from exc
        with response:
            if method == "initialize" and response.headers.get("mcp-session-id"):
                self.headers["Mcp-Session-Id"] = response.headers["mcp-session-id"]
            if ident is None:
                return
            for data in response_data(response):
                reply = json.loads(data)
                if reply.get("jsonrpc") == "2.0" and reply.get("id") == ident:
                    result = reply.get("result")
                    if isinstance(result, dict) and not result.get("isError"):
                        return result
                    break
        raise ValueError("MCP request failed")

    def search(self, query):
        return self.rpc(
            2,
            "tools/call",
            dict(name="web_search", arguments=dict(objective=query, search_queries=[query])),
        )

    def fetch(self, query, urls):
        return self.rpc(
            3,
            "tools/call",
            dict(
                name="web_fetch", arguments=dict(urls=urls[:2], objective=query, full_content=False)
            ),
        )


def results(data):
    payload = data.get("structuredContent")
    if not payload:
        payload = json.loads(
            next((b["text"] for b in data.get("content", []) if b.get("type") == "text"), "{}")
        )
    for item in payload.get("results", []):
        url = item.get("url", "")
        try:
            parts = urlsplit(url)
            host = parts.hostname or ""
            if (
                parts.scheme not in ("http", "https")
                or parts.netloc.lower() != host
                or "." not in host
                or host.endswith((".local", ".internal", ".localhost"))
                or not re.fullmatch(r"[a-z0-9.-]+[a-z]", host)
                or len(url) > 512
                or not url.isprintable()
                or " " in url
                or "\\" in url
            ):
                continue
        except ValueError:
            continue
        title = " ".join((item.get("title") or host).split())[:150]
        date = item.get("publish_date") or ""
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            title += f" ({date})"
        excerpts = " ".join(" ".join(item.get("excerpts") or []).split())
        excerpts = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", excerpts)
        if excerpts:
            yield url, title, excerpts


def lookup(query, opener):
    client = Session(opener)
    rows = {}
    for url, title, body in results(client.search(query)):
        rows.setdefault(url, [url, title, body[:650]])
        if len(rows) == 5:
            break
    if not rows:
        return []
    # Prefer independent hosts for the two longer extracts.
    urls = list(rows)
    first = urlsplit(urls[0]).hostname
    targets = urls[:1] + sorted(urls[1:], key=lambda u: urlsplit(u).hostname == first)[:1]
    try:
        for url, _, body in results(client.fetch(query, targets)):
            if url in targets:
                row = rows[url]
                row[2] = body[:1650] if body.startswith(row[2]) else row[2] + " … " + body[:1000]
                row[1] += " [گزیدهٔ صفحه]"
    except (AccessError, OSError, HTTPException, ValueError, TypeError, AttributeError, KeyError):
        # Search excerpts remain useful even if page extraction is unavailable.
        pass
    return list(rows.values())
