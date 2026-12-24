"""Capabilities granted to one project. All external effects require an exact preview."""

import ast
import json
import math
import operator
import re
import shlex
import time
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import project_harness as web
import project_v2_wiki as wiki
import project_v2_online as online
from project_v2_research import order
from datetime import datetime
from zoneinfo import ZoneInfo
import project_internet as net
import project_mcp as parallel
import project_review as review
import project_sandbox as sandbox
import project_search as rag
import project_v2_index as idx
from project_memory import fingerprint
from project_v2 import HOME, clip, rank

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}


def calculate(expr):
    expr = (
        "".join(str(int(c)) if c.isdecimal() else c for c in expr)
        .replace("×", "*")
        .replace("÷", "/")
        .replace("٫", ".")
    )
    if len(expr) > 250:
        raise ValueError("Expression too long")

    def eval_node(n):
        if isinstance(n, ast.Constant) and type(n.value) in (float, int):
            res = n.value
        elif isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            res = eval_node(n.operand) * (-1 if isinstance(n.op, ast.USub) else 1)
        elif isinstance(n, ast.BinOp) and type(n.op) in OPS:
            x, y = eval_node(n.left), eval_node(n.right)
            if isinstance(n.op, ast.Pow) and abs(y) > 100:
                raise ValueError("Exponent too large")
            res = OPS[type(n.op)](x, y)
        else:
            raise ValueError("Only arithmetic")
        if type(res) not in (int, float) or abs(res) > 1e100 or not math.isfinite(res):
            raise ValueError("Out of range")
        return res

    return str(eval_node(ast.parse(expr.strip(), mode="eval").body))


def document(path):
    if path.stat().st_size > 16_000_000:
        raise ValueError("Document too large")
    if path.suffix.lower() == ".pdf":
        return subprocess.run(
            ["pdftotext", "-f", "1", "-l", "40", str(path), "-"],
            timeout=20,
            capture_output=True,
            check=True,
        ).stdout.decode(errors="replace")[:200000]
    with ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > 32_000_000:
            raise ValueError("Archive too large")

        def tree(name):
            raw = z.read(name)
            if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
                raise ValueError("Unsupported XML")
            return ET.fromstring(raw)

        def text(el):
            return "".join(t.text or "" for t in el.iterfind(".//{*}t"))

        if path.suffix.lower() == ".docx":
            return "\n".join(text(p) for p in tree("word/document.xml").iterfind(".//{*}p"))[
                :200000
            ]
        strings = (
            [text(si) for si in tree("xl/sharedStrings.xml")]
            if "xl/sharedStrings.xml" in z.namelist()
            else []
        )
        lines = []
        for name in sorted(z.namelist()):
            if not re.fullmatch(r"xl/worksheets/sheet\d+.xml", name):
                continue
            lines.append(name)
            for row in tree(name).iterfind(".//{*}row"):
                cells = []
                for c in row.findall("{*}c"):
                    val = c.findtext("{*}v") or text(c)
                    if c.get("t") == "s":
                        val = strings[int(val)]
                    cells.append(c.get("r", "") + "=" + val)
                lines.append(" | ".join(cells))
                if len(lines) > 5000:
                    break
        return "\n".join(lines)[:200000]


def file_path(a, name, create=False):
    rel = Path(name)
    if (
        rel.is_absolute()
        or ".." in rel.parts
        or any(s.startswith(".") or s in rag.SKIP or rag.SENSITIVE.search(s) for s in rel.parts)
        or rel.name.lower() in ("google-client.json", "google-token.json")
        or rel.suffix.lower() in (".key", ".pem", ".pfx", ".p12", ".gguf")
    ):
        raise ValueError("Unsafe or private file")
    path = review.checked(a.root, a.root / rel)
    if not create or path.exists():
        if path not in rag.sources(a.root, code_only=False):
            raise ValueError("Ignored or missing file")
    return path


def read(a, arg):
    name, _, offset = arg.partition("|")
    start = max(int(offset or "1"), 1)
    p = file_path(a, name)
    digest = fingerprint(a.root, name)
    if p.suffix.lower() in (".pdf", ".docx", ".xlsx"):
        body = document(p)
    else:
        if p.stat().st_size > 2_000_000:
            raise ValueError("File too large")
        body = review.snapshot(p)
    if not body or "PRIVATE KEY-----" in body:
        raise ValueError("No accessible text")
    if fingerprint(a.root, name) != digest:
        raise ValueError("File changed while reading")
    a.files[name] = digest
    a.read_files.add(p)
    return "\n".join(
        f"{i}: {s}" for i, s in enumerate(body.splitlines()[start - 1 : start + 120], start)
    )


def edit(a, arg):
    obj = json.loads(arg)
    name, old, new = (obj[k] for k in ("path", "old", "new"))
    path = file_path(a, name, True)
    if (
        not path.exists()
        and subprocess.run(
            ["git", "check-ignore", "--quiet", "--", name], cwd=a.root, capture_output=True
        ).returncode
        == 0
    ):
        raise ValueError("Ignored path")
    if path.exists() and (
        path not in a.read_files or fingerprint(a.root, name) != a.files.get(name)
    ):
        raise ValueError("Read this file first using read")
    if path.exists() and path.stat().st_size > 2_000_000:
        raise ValueError("File too large")
    before = review.snapshot(path)
    if before and "PRIVATE KEY-----" in before:
        raise ValueError("Protected file")
    if before is None and old == "":
        after = new
    elif before is not None and old and before.count(old) == 1:
        after = before.replace(old, new, 1)
    else:
        raise ValueError(
            "Read the file and supply one unique exact match. Empty old only creates files."
        )
    if not isinstance(after, str) or after == before or "\x00" in after:
        raise ValueError("No valid change")
    a.permit("edit", review.diff(name, before, after) + "\n+ .ai/PLAN.md, .ai/CHANGES.md")
    review.review(a.root, {path: (before, after)}, confirm=lambda _: "yes", work=a.work)
    a.files[name] = fingerprint(a.root, name)
    return "Applied and logged: " + name


def git(a, arg):
    modes = {
        "status": ["status", "--short"],
        "log": ["log", "-8", "--oneline"],
        "diff": ["diff", "--no-ext-diff", "--no-textconv"],
        "staged": ["diff", "--cached", "--no-ext-diff", "--no-textconv"],
    }
    if arg not in modes:
        raise ValueError("Choose status, log, diff or staged")
    r = subprocess.run(
        ["git", "--no-pager", "-c", "core.fsmonitor=false", *modes[arg]],
        cwd=a.root,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=15,
        check=True,
    )
    return r.stdout or "Clean"


def command(a, arg):
    code, out = sandbox.run(a.root, arg, timeout=60, limits=True)
    if code:
        raise ValueError(f"exit {code}: " + out[-360:])
    return out or "exit 0"


def commit(a, message):
    if not message.strip() or len(message) > 300:
        raise ValueError("Short commit message required")
    staged = git(a, "staged")
    if staged == "Clean" or len(staged) > 40000:
        raise ValueError("Stage a small change in Git first")
    a.permit("commit", message + "\n" + staged)
    a.work.guard()
    if staged != git(a, "staged"):
        raise ValueError("Index changed")
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "commit", "-m", message],
        cwd=a.root,
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    ).stdout


def rollback(a, key):
    keys = a.work.keys()
    key = key.strip() or (keys[0] if keys else "")
    if key not in keys:
        raise ValueError("Unknown checkpoint")
    changes = json.loads((a.work.backups / (key + ".json")).read_text())
    preview = "".join(
        review.diff(name, review.snapshot(review.checked(a.root, a.root / name)), pair[0])
        for name, pair in changes.items()
    )
    a.permit("rollback", key + "\n" + preview)
    restored = a.work.rollback(key, confirm=lambda _: "yes")
    for path in restored:
        name = str(path.relative_to(a.root))
        a.files[name] = fingerprint(a.root, name)
    return "Restored: " + str(len(restored))


def calendar(a, arg):
    arg = {
        "فردا": "local tomorrow",
        "امروز": "local today",
        "جلسه‌های فردا": "local tomorrow",
        "جلسه‌های امروز": "local today",
        "today": "local today",
        "tomorrow": "local tomorrow",
    }.get(arg, arg)

    if not re.fullmatch(
        r"(?:local|google) (?:today|tomorrow|\d{4}-\d\d-\d\d)(?: \d\d?:\d\d [^\r\n]{1,200})?", arg
    ):
        raise ValueError("Calendar format invalid")
    import project_dates
    import os

    parts = arg.split()
    if parts[1] not in ("today", "tomorrow"):
        y, m, d = map(int, parts[1].split("-"))
        if y < 1700:
            parts[1] = project_dates.gregorian(y, m, d).isoformat()
        else:
            parts[1] = datetime(y, m, d).date().isoformat()
    normalized = " ".join(parts)
    a.permit(
        "calendar",
        ("ثبت رویداد یک‌ساعته" if len(arg.split()) > 2 else "خواندن تقویم")
        + "\n"
        + arg
        + " → "
        + normalized
        + " · Asia/Tehran",
    )
    return subprocess.run(
        [str(HOME / "ai"), "--calendar", normalized],
        env=dict(os.environ, TZ="Asia/Tehran"),
        input="yes\n",
        capture_output=True,
        timeout=180,
        text=True,
        check=True,
    ).stdout


def search(a, query):
    return idx.retrieve(a, query, rank)


def sources(a, rows):
    output = []
    for url, title, body in rows[:5]:
        if not body:
            continue
        parsed = urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            continue
        ident = "S" + str(1 + max([int(s["id"][1:]) for s in a.sources] + [0]))
        text = f"[{ident}] {title} ({parsed.hostname}) {clip(body, 1400)}"
        item = dict(
            retrieved=datetime.now(ZoneInfo("Asia/Tehran")).isoformat(timespec="seconds"),
            id=ident,
            url=url,
            title=title,
            text=text,
            excerpt=clip(body, 1400),
        )
        a.sources.append(item)
        a.emit("source", item)
        output.append(text)
    if not output:
        raise ValueError("No usable sources. Consider a different query.")
    return "\n".join(output)


def research(a, query, engine, *, alternate=False):
    query = web.printable(query)
    if (
        not query
        or web.sensitive(query)
        or any(x in query for x in (str(a.root), ".env", "-----BEGIN", "Bearer "))
        or any(len(n) > 3 and n in query for n in a.files)
    ):
        raise ValueError("Public query only, max 220 characters")
    if a.web_count >= 3:
        raise ValueError("Search budget exhausted")
    engines = [engine]
    if engine == online.NEWS and not query.isascii():
        engines.append(online.GOOGLE)
    if alternate:
        first, second = (
            (online.JP, online.MW)
            if a.catalog or re.search("[آ-ی]", query)
            else (online.MW, online.JP)
        )
        if engine == parallel.ENGINE:
            engine = first
        engines = [engine, second if engine == first else first]
        if time.monotonic() < a.provider_retry.get(engine, 0):
            a.emit("plan", f"{engine} اخیراً دسترسی را رد کرد. این سرویس موقتاً کنار گذاشته شد.")
            engines = engines[1:]
    if alternate and a.catalog and query == web.SDR_HARDWARE:
        engines.insert(1, wiki.ENGINE)
    elif alternate and wiki.reference_query(query):
        engines.append(wiki.ENGINE)
    errors = []
    for provider in engines:
        actual = (
            wiki.RADIO_QUERY if provider == wiki.ENGINE and query == web.SDR_HARDWARE else query
        )
        if a.web_count >= 3:
            errors.append("سقف سه جست‌وجو در این نوبت پر شد.")
            break
        preview = web.approval_preview(actual, provider)
        if errors:
            preview = errors[-1] + "\n\nبرای جست‌وجوی جایگزین اجازهٔ جداگانه لازم است.\n" + preview
        try:
            a.permit("web", preview)
        except PermissionError as exc:
            if not errors:
                raise
            raise PermissionError(errors[-1] + "\nجست‌وجوی جایگزین اجرا نشد. " + str(exc)) from exc
        a.web_count += 1
        if a.job:
            a.job.save("executing")
        try:
            rows = web.fetch(actual, provider)
            if provider not in (web.project_prices.PROVIDER, online.NEWS, online.GOOGLE):
                rows = list(order(rows, actual))
            if a.catalog and provider in (online.MW, online.JP) and rows:
                names = online.radio_matches(
                    (url, title + " " + body) for url, title, body in rows[:5]
                )
                if len(names) < 2:
                    raise web.SearchError("گزیده‌ها نام چند دستگاه را تأیید نمی‌کنند.")
            if not rows:
                raise web.SearchError("نتیجهٔ مرتبط و قابل خواندن پیدا نشد.")
        except (web.SearchError, subprocess.SubprocessError, OSError, ValueError) as exc:
            detail = str(exc) if isinstance(exc, web.SearchError) else "دریافت نتایج کامل نشد."
            if alternate and provider == engine and re.search(r"HTTP (401|403|429)\b", detail):
                a.provider_retry[provider] = time.monotonic() + 600
            errors.append(detail if detail.startswith(provider) else f"{provider} — {detail}")
            a.emit("error", errors[-1])
            continue
        if provider == wiki.ENGINE:
            rows.sort(key=lambda row: not row[2].startswith(wiki.PREFIX))
        a.emit("plan", f"{provider} · {len(rows)} نتیجه برای بررسی")
        return sources(a, rows)
    raise web.SearchError("\n".join(errors))


def browse(a, arg, visible=False):
    item = next((x for x in a.sources if x["id"] == arg), None)
    url = item["url"] if item else arg
    if (
        not re.fullmatch(r"https://[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?:/[^\s\\]*)?", url)
        or len(url) > 512
    ):
        raise ValueError("Expected HTTPS URL or source ID")
    if visible:
        browser = net.browser()
        if not browser:
            raise ValueError("Chromium and a graphical session are required")
        a.permit(
            "browser",
            "باز کردن صفحه و محتوای جانبی آن در مرورگر موقت و خواندن متن و لینک‌ها\n" + url,
        )
        expression = """(() => {
        if (document.readyState!=='complete'||location.protocol!=='https:'||!document.body) return [];
        const node=document.querySelector('main,article')||document.body;
        const text=node.innerText.trim();
        if (!text) return [];
        const rows=[[location.href,document.title||location.hostname,text.slice(0,460)]];
        for (const link of node.querySelectorAll('a[href]')){
          if(link.protocol==='https:' && link.innerText.trim() && link.origin===location.origin)
            rows.push([link.href,link.innerText.trim(),'Link only. Open separately to read this page.']);
          if(rows.length>=5)break;
        }
        return rows;
        })()"""
        rows = net.chromium(browser, url, expression, seconds=40)
        if not rows:
            raise ValueError("No readable page")
        result = sources(a, rows[:1])
        return result + "\nLinks only (unread):\n" + "\n".join(f"{r[1]} {r[0]}" for r in rows[1:])
    a.permit("browse", "خواندن نشانی از طریق Parallel MCP\n" + url)
    client = parallel.Session(web.build_opener(web.NoRedirect))
    data = client.rpc(
        3, "tools/call", dict(name="web_fetch", arguments=dict(urls=[url], full_content=True))
    )
    items = data.get("structuredContent", {}).get("results", [])
    for row in items:
        if row.get("url") == url:
            body = row.get("full_content") or " ".join(row.get("excerpts") or [])
            return sources(a, [(url, row.get("title") or url, body)]) + "\n" + body[1400:4900]
    raise ValueError("Page unavailable")


def install(a):
    import project_v2_code as code

    add = a.register
    add(
        "workspace",
        "project structure, Git summary and local guidance",
        lambda _: json.dumps(idx.workspace(a), ensure_ascii=False),
    )
    add(
        "patch",
        'test then apply reviewed batch JSON {"changes":[{"path":"...","old":"...","new":"..."}],"test":"command"}',
        lambda q: code.patch(a, q),
    )
    add("ocr", "read Persian and English text from a project image path", lambda q: code.ocr(a, q))
    add(
        "lsp",
        "Python definition and references, file.py:line:column (1-based)",
        lambda q: code.lsp(a, q),
    )
    add(
        "list_files",
        "list project file names, input optional substring",
        lambda q: "\n".join(
            str(p.relative_to(a.root))
            for p in rag.sources(a.root, code_only=False)
            if q.casefold() in p.name.casefold()
        ),
    )
    add(
        "symbols",
        "Find definitions and references, input one identifier",
        lambda q: idx.symbols(a, q),
    )
    add("search", "semantic project code and text search, input keywords", lambda q: search(a, q))
    add(
        "read",
        "read project text, PDF, DOCX, XLSX. Input path or path|start_line",
        lambda q: read(a, q),
    )
    add(
        "edit",
        'propose exact patch. input JSON string {"path":"...","old":"...","new":"..."}',
        lambda q: edit(a, q),
    )
    add(
        "commit",
        "commit already staged changes locally. Input commit message",
        lambda q: commit(a, q),
    )
    add("rollback", "restore last approved edit, optional checkpoint ID", lambda q: rollback(a, q))
    add("git", "inspect repository: status, diff, staged or log", lambda q: git(a, q))
    add(
        "terminal",
        "run test/build in temporary offline project copy. Input shell command",
        lambda q: command(a, q),
        "terminal",
    )
    add(
        "python",
        "execute Python in isolated offline project copy",
        lambda q: command(a, "python3 -I -c " + shlex.quote(q)),
        "python",
    )
    add("calculate", "evaluate arithmetic e.g. (2+3)*5", calculate)
    add(
        "calendar",
        "read or add: local|google YYYY-MM-DD or today or tomorrow [HH:MM title]",
        lambda q: calendar(a, q),
    )
    add(
        "web",
        "public research with sources, specific standalone query",
        lambda q: research(a, q, net.default_engine(), alternate=True),
    )
    add(
        "web_wiki",
        "Encyclopedic reference search in English or Persian Wikipedia",
        lambda q: research(a, q, wiki.ENGINE),
    )
    add(
        "web_news",
        "today's headlines, input topic only or عمومی",
        lambda q: research(a, q, online.NEWS),
    )
    add("web_parallel", "Parallel MCP public research", lambda q: research(a, q, parallel.ENGINE))
    add("web_bing", "alternative search on Bing", lambda q: research(a, q, "Bing"))
    add("web_google", "visible Google browser search", lambda q: research(a, q, net.GOOGLE))
    add(
        "web_price",
        "Iranian product model lookup via Torob",
        lambda q: research(a, q, web.project_prices.PROVIDER),
    )
    add(
        "browser",
        "open HTTPS page in isolated visible Chromium and list links",
        lambda q: browse(a, q, True),
    )
    add(
        "browse",
        "read a public page via Parallel: source ID e.g. S1 or HTTPS URL",
        lambda q: browse(a, q),
    )
