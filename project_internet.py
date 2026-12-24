"""Public search through a private, visible Chromium window or Brave's search API."""

import html
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request

GOOGLE = "Google"
BRAVE = "Brave Search API"


def key_path():
    return (
        Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
        / "offline-ai/brave-search.key"
    )


def browser():
    if not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        return None
    return next(
        (
            str(p)
            for p in (
                "/snap/chromium/current/usr/lib/chromium-browser/chrome",
                shutil.which("chromium"),
                shutil.which("google-chrome"),
                shutil.which("chromium-browser"),
            )
            if p and os.access(p, os.X_OK)
        ),
        None,
    )


def default_engine():
    if key_path().is_file():
        return BRAVE
    return GOOGLE if browser() else "DuckDuckGo"


def clean(rows):
    results = []
    seen = set()
    for url, title, summary in rows:
        try:
            parts = urlsplit(url)
        except ValueError:
            continue
        if not (parts.scheme in ("https", "http") and parts.hostname and not parts.username):
            continue
        if len(url) > 512 or url in seen or not url.isprintable():
            continue

        def text(value):
            return " ".join(html.unescape(re.sub(r"<[^>]*>", "", value)).split())

        title = text(title)[:150]
        summary = text(summary)[:460]
        if title and summary:
            results.append([url, title, summary])
            seen.add(url)
        if len(results) == 5:
            break
    return results


def brave(query, opener):
    path = key_path()
    if not path.is_file() or path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("فایل کلید Brave را با دسترسی فقط مالک (۶۰۰) تنظیم کنید.")
    key = path.read_text().strip()
    if not key or not key.isascii() or not key.isprintable():
        raise ValueError("کلید Brave معتبر نیست.")
    url = "https://api.search.brave.com/res/v1/web/search?" + urlencode({"q": query, "count": 5})
    req = Request(url, headers={"X-Subscription-Token": key, "Accept": "application/json"})
    with opener.open(req, timeout=12) as res:
        data = json.loads(res.read(2000000))
    return clean(
        (r.get("url", ""), r.get("title", ""), r.get("description", ""))
        for r in data.get("web", {}).get("results", [])
    )


# Only the approved query's result page is read. No interaction with CAPTCHA or consent controls.
EXTRACT = r"""
(() => {
  const page = new URL(location.href);
  if (page.origin !== "https://www.google.com" || page.pathname !== "/search" ||
      page.searchParams.get("q") !== QUERY || document.querySelector("form#captcha-form, #recaptcha")) return [];
  const rows = [];
  for (const h of document.querySelectorAll('#search a h3, #rso a h3')) {
    const link = h.closest('a');
    if (!link || link.hostname === location.hostname) continue;
    let box = link.parentElement;
    while(box && box.id!=='search' && box.id!=='rso' && box.querySelectorAll('h3').length===1) {
      const excerpt=box.querySelector('.VwiC3b, .IsZvec, [data-sncf], .yXK7lf, .aCOpRe, .ITZIwc');
      if(excerpt && excerpt.innerText.trim()) {
        rows.push([link.href,h.innerText.slice(0,200),excerpt.innerText.slice(0,600)]);
        break;
      }
      box=box.parentElement;
    }
    if(rows.length===7)break;
  }
  return rows;
})()
"""


def chromium(executable, url, expression, *, headless=False, seconds=105):
    """Use anonymous pipes instead of exposing a debugging port or attaching to an existing profile."""
    with tempfile.TemporaryDirectory(prefix="offline-ai-web-") as directory:
        args = [
            executable,
            "--user-data-dir=" + directory,
            "--remote-debugging-pipe",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--disable-extensions",
            "--disable-background-networking",
        ]
        if headless:
            args += ["--headless", "--disable-gpu", "--host-resolver-rules=MAP * ~NOTFOUND"]
        args += ["about:blank"]
        read_in, write_in = os.pipe()
        read_out, write_out = os.pipe()
        # This small launcher maps the two private descriptors to Chromium's fd 3/4.
        launcher = "import sys,os;os.dup2(int(sys.argv[1]),3);os.dup2(int(sys.argv[2]),4);os.execv(sys.argv[3],sys.argv[3:])"
        try:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-c", launcher, str(read_in), str(write_out), *args],
                pass_fds=(read_in, write_out),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        finally:
            os.close(read_in)
            os.close(write_out)
        buffer = bytearray()
        until = time.monotonic() + seconds
        index = 0

        def call(method, params=None, session=None):
            nonlocal index
            index += 1
            obj = dict(id=index, method=method, params=params or {})
            if session:
                obj["sessionId"] = session
            os.write(write_in, json.dumps(obj).encode() + b"\x00")
            while time.monotonic() < until:
                if b"\x00" not in buffer:
                    if not select.select([read_out], [], [], 1)[0]:
                        continue
                    chunk = os.read(read_out, 65536)
                    if not chunk:
                        raise ValueError("پنجرهٔ جست‌وجو بسته شد یا مرورگر اجرا نشد.")
                    buffer.extend(chunk)
                    continue
                pos = buffer.index(0)
                msg = json.loads(buffer[:pos])
                del buffer[: pos + 1]
                if msg.get("id") == index:
                    return msg.get("result", {})
            raise TimeoutError

        try:
            tabs = call("Target.getTargets").get("targetInfos", [])
            tab = next((x for x in tabs if x["type"] == "page" and x["url"] == "about:blank"), None)
            if not tab:
                raise ValueError("پنجرهٔ خالی مرورگر در دسترس نبود.")
            session = call(
                "Target.attachToTarget", dict(targetId=tab["targetId"], flatten=True)
            ).get("sessionId")
            if not session:
                raise ValueError("اتصال به پنجرهٔ جست‌وجو برقرار نشد.")
            call("Page.navigate", {"url": url}, session)
            while time.monotonic() < until:
                time.sleep(0.65)
                result = call(
                    "Runtime.evaluate", dict(expression=expression, returnByValue=True), session
                )
                rows = result.get("result", {}).get("value")
                if rows:
                    return clean(rows)
            raise TimeoutError
        finally:
            os.close(write_in)
            os.close(read_out)
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def google(query):
    executable = browser()
    if not executable:
        raise ValueError("برای جست‌وجوی گوگل پنجرهٔ گرافیکی و Chromium یا Chrome لازم است.")
    url = "https://www.google.com/search?" + urlencode({"q": query})
    return chromium(executable, url, EXTRACT.replace("QUERY", json.dumps(query)))
