"""Small hybrid source retriever. The embedding server exists only during a search."""

import hashlib
import heapq
import http.client
import json
import math
import os
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from array import array
from contextlib import closing, contextmanager
from pathlib import Path

APP = Path(__file__).resolve().parent
EXTENSIONS = set(
    """c h cpp hpp cc cxx hxx inl m mm ui qml qrc pro pri ts js jsx tsx css
html vue py pyx rs go java kt cs swift sh bash zsh sql rb lua pl cmake mk make txt md rst
php dart scala kts gradle svelte mjs cjs scss sass less cu cuh qmltypes qbs
toml ini yaml yml json xml proto bb bbappend bbclass inc conf dts dtsi s asm v sv vhd""".split()
)
SKIP = {
    "node_modules",
    "build",
    "dist",
    "target",
    "venv",
    "runtime",
    "__pycache__",
    "CMakeFiles",
    "out",
    "vendor",
    "coverage",
}
BUILD_FILES = {"Makefile", "Kconfig", "Dockerfile", "Kbuild", "meson.build"}
SENSITIVE = re.compile(
    r"(^|[._-])(secrets?|credentials?|private[-_]?key|id_rsa|id_ed25519)([._-]|$)", re.I
)


def sources(root, *, code_only=True):
    """Apply Git exclusions even in a plain folder, without initializing it."""
    args = ["ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."]
    proc = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, env=dict(os.environ, LC_ALL="C")
    )
    if proc.returncode:
        if b"not a git repository" not in proc.stderr:
            raise ValueError("Cannot list project files with Git.")
        with tempfile.TemporaryDirectory(prefix="ai-index-") as tmp:
            init = subprocess.run(
                ["git", "init", "-q", "--bare", "--template=", tmp], capture_output=True
            )
            if init.returncode:
                raise ValueError("Cannot prepare a temporary Git index.")
            proc = subprocess.run(
                ["git", "--git-dir", tmp, "--work-tree", str(root), *args],
                cwd=root,
                capture_output=True,
            )
            if proc.returncode:
                raise ValueError("Cannot list project files.")
    for name in proc.stdout.split(b"\0"):
        if not name:
            continue
        rel = Path(os.fsdecode(name))
        if any(s.startswith(".") or s in SKIP or s.startswith("cmake-build-") for s in rel.parts):
            continue
        if (
            rel.suffix.lower() in (".gguf", ".pem", ".key", ".p12", ".pfx", ".tar", ".zip")
            or rel.stem.lower() in ("credentials", "secrets", "id_rsa", "id_ed25519")
            or not str(rel).isprintable()
        ):
            continue
        if code_only:
            if (
                rel.name.lower() in {"google-client.json", "google-token.json"}
                or SENSITIVE.search(rel.name)
                or any(p.startswith("build-") for p in rel.parts[:-1])
            ):
                continue
            if (
                rel.suffix
                and rel.suffix.lower()[1:] not in EXTENSIONS
                and rel.name not in BUILD_FILES
            ):
                continue
        path = root / rel
        if (
            path.is_relative_to(root)
            and not path.is_symlink()
            and path.is_file()
            and path.resolve() == path
        ):
            yield path


def documents(root, files=None):
    """Read only ordinary, bounded UTF-8 files within the selected directory."""
    paths = (root / f for f in files) if files else sources(root)
    for path in paths:
        try:
            if (
                not path.is_relative_to(root)
                or path.resolve() != path
                or not path.is_file()
                or path.stat().st_size > 1024 * 1024
            ):
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        if "\x00" in text or "PRIVATE KEY-----" in text or not text.strip():
            continue
        if (
            not files
            and not path.suffix
            and path.name not in BUILD_FILES
            and not text.startswith("#!")
        ):
            continue
        yield str(path.relative_to(root)), text


def inventory(root):
    return sorted(name for name, _ in documents(root))


def chunks(root, *, project=False, files=None, names=None):
    for name, text in documents(root, files):
        if names is not None:
            names.append(name)
        lines = text.splitlines()
        start = 0
        while start < len(lines):
            end = start
            size = 0
            while end < min(start + (64 if project else 32), len(lines)) and size < (
                1500 if project else 680
            ):
                if project and end > start and size + len(lines[end]) > 1800:
                    break
                size += len(lines[end]) + 1
                end += 1
            snippet = "\n".join(lines[start:end])[: 1800 if project else 900]
            if snippet.strip():
                yield f"{name}:{start + 1}-{end}", snippet
            start = end if project or end == len(lines) else max(start + 1, end - 3)


class LocalSocket(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost")
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(45)
        self.sock.connect(self.path)


@contextmanager
def encoder(model):
    with tempfile.TemporaryDirectory(prefix="ai-e5-", dir="/tmp") as tmp:
        sock = tmp + "/e.sock"
        cmd = [
            str(APP / "runtime/llama-server"),
            "-m",
            str(model),
            "--embedding",
            "--pooling",
            "mean",
            "--offline",
            "--host",
            sock,
            "--cors-origins",
            "localhost",
            "-c",
            "512",
            "-b",
            "512",
            "-ub",
            "512",
            "-np",
            "1",
            "-t",
            "4",
            "-ngl",
            "0",
        ]
        with (
            open(tmp + "/server.log", "w+") as log,
            subprocess.Popen(cmd, cwd=APP, stderr=log, stdout=log) as process,
        ):
            try:
                for _ in range(300):
                    if process.poll() is not None:
                        log.seek(0)
                        raise ValueError("Embedding server failed: " + log.read()[-500:])
                    if os.path.exists(sock):
                        with closing(LocalSocket(sock)) as conn:
                            conn.request("GET", "/health")
                            response = conn.getresponse()
                            if response.status not in (200, 503):
                                raise ValueError(f"Health check HTTP {response.status}")
                            if response.status == 200:
                                break
                    time.sleep(0.1)
                else:
                    raise ValueError("Timed out loading E5")

                def encode(texts):
                    with closing(LocalSocket(sock)) as conn:
                        conn.request(
                            "POST",
                            "/v1/embeddings",
                            json.dumps(dict(input=texts, model="e5")),
                            {"Content-Type": "application/json"},
                        )
                        result = conn.getresponse()
                        if result.status != 200:
                            if len(texts) > 1:
                                return [encode([t])[0] for t in texts]
                            if result.status in (400, 413) and len(texts[0]) > 200:
                                return encode([texts[0][: len(texts[0]) // 2]])
                            raise ValueError(
                                f"Embedding error HTTP {result.status}: {result.read(250)!r}"
                            )
                        rows = sorted(json.load(result)["data"], key=lambda row: row["index"])
                        return [array("f", row["embedding"]) for row in rows]

                yield encode
            finally:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()


def words(text):
    return set(re.findall(r"[^\W_]{2,}", re.sub("([a-z])([A-Z])", r"\1 \2", text).lower()))


def ranked_chunks(items, query, *, project=False):
    if not query.strip():
        raise ValueError("Provide a search query")
    terms = words(query)
    folded = query.strip().casefold()
    # Give identifiers in mixed-language questions a separate vote.
    identifiers = {term for term in terms if term.isascii() and len(term) >= 3}
    # Bound memory even on a large tree. Preserve source order on ties.
    heap = []
    for index, (location, snippet) in enumerate(items):
        name, lines = location.rsplit(":", 1)
        text = name + "\n" + snippet
        tokens = words(text)
        score = len(terms & tokens) / max(1, len(terms))
        if identifiers and any(not t.isascii() for t in terms):
            score += 0.65 * len(identifiers & tokens) / len(identifiers)
        definitions = set(
            re.findall(r"(?m)^\s*(?:class|def|struct|fn|func|function)\s+(\w+)", snippet)
        )
        if identifiers & words(" ".join(definitions)):
            score += 0.35
        if folded in text.casefold():
            score += 0.5
        if project:
            path = Path(name)
            # A generic code review rarely shares any words with the source.
            if name.casefold() in folded:
                score += 5
            elif path.name.casefold() in folded:
                score += 4
            if path.suffix.lower() in {
                ".txt",
                ".md",
                ".rst",
                ".json",
                ".xml",
                ".yaml",
                ".yml",
                ".ini",
                ".ui",
                ".qrc",
            }:
                score -= 0.45
            elif path.suffix.lower() in {
                ".cpp",
                ".c",
                ".cc",
                ".py",
                ".rs",
                ".go",
                ".js",
                ".ts",
                ".qml",
                ".java",
                ".kt",
            }:
                score += 0.12
            if path.stem.lower() in {"main", "mainwindow", "app", "index", "server", "__main__"}:
                score += 0.12
            if lines.startswith("1-"):
                score += 0.03
            if definitions or re.search(r"\w+::\w+\s*\(|\bmain\s*\(", snippet):
                score += 0.07
        hit = (score, -index, location, snippet)
        if len(heap) < 3001:
            heapq.heappush(heap, hit)
        elif hit > heap[0]:
            heapq.heapreplace(heap, hit)
    return [(s, loc, text) for s, _, loc, text in sorted(heap, reverse=True)]


def rerank(matches, cache, query, *, project=False):
    name, _, size, sha = json.loads((APP / "embedding.json").read_text())
    model = APP / name
    if not model.is_file():
        if not project:
            print("Keyword search only. Install E5 with ./install.py --embedding")
            return [hit for hit in matches if hit[0] > 0]
        return matches
    if model.stat().st_size != size:
        raise ValueError("Incomplete embedding model. Run ./install.py --embedding")
    if len(matches) > 3000:
        print("Large project. Ranking the top 3000 keyword candidates.")
        matches = matches[:3000]
    cache.mkdir(parents=True, mode=0o700, exist_ok=True)
    ranked = []
    with (
        closing(sqlite3.connect(cache / "vectors.sqlite", timeout=30)) as db,
        encoder(model) as encode,
    ):
        db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vec BLOB)")
        vec = encode(["query: " + query[:650]])[0]
        for offset in range(0, len(matches), 12):
            if offset and offset % 120 == 0:
                print(f"Searching {offset}/{len(matches)} chunks…", file=sys.stderr, flush=True)
            batch = matches[offset : offset + 12]
            data = ["passage: " + loc.split(":")[0] + "\n" + body for _, loc, body in batch]
            keys = [hashlib.sha256((sha + s).encode()).hexdigest() for s in data]
            missing = {
                k: s
                for k, s in zip(keys, data)
                if not db.execute("SELECT 1 FROM vectors WHERE key=?", (k,)).fetchone()
            }
            if missing:
                vectors = encode(list(missing.values()))
                with db:
                    db.executemany(
                        "INSERT OR REPLACE INTO vectors VALUES (?,?)",
                        zip(missing, (v.tobytes() for v in vectors), strict=True),
                    )
            for key, (lexical, location, snippet) in zip(keys, batch):
                blob = db.execute("SELECT vec FROM vectors WHERE key=?", (key,)).fetchone()[0]
                emb = array("f", blob)
                # llama-server returns L2-normalized embeddings.
                cosine = math.fsum(a * b for a, b in zip(vec, emb, strict=True))
                ranked.append((cosine + (0.4 if project else 0.15) * lexical, location, snippet))
    return sorted(ranked, key=lambda x: -x[0])


def search(root, cache, query, limit=4, *, semantic=True):
    matches = ranked_chunks(chunks(root), query)
    if semantic and matches:
        matches = rerank(matches, cache, query)
    else:
        matches = [hit for hit in matches if hit[0] > 0]
    return render(matches, limit)


def diversify(hits, limit):
    # Keep one documentation hit and diversify code locations before filling gaps.
    selected, reserve, seen = [], [], set()
    for hit in hits:
        file = hit[1].rsplit(":", 1)[0]
        group = "docs" if file.lower().endswith((".md", ".rst", ".txt")) else file
        if group in seen:
            reserve.append(hit)
        else:
            seen.add(group)
            selected.append(hit)
        if len(selected) >= limit:
            break
    return (selected + reserve)[:limit]


def clean(text):
    return "".join(c if c.isprintable() or c in "\n\t\u200c" else " " for c in text)


def render(hits, limit):
    return clean("\n\n".join(f"--- {loc} ---\n{body}" for _, loc, body in diversify(hits, limit)))


def project_sources(root, cache, query, *, files=None, numbered=True, count_tokens=None):
    """Return bounded, fresh file contents and their exact locations for the desktop."""
    names = []
    items = chunks(root, project=True, files=files, names=names)
    matches = ranked_chunks(items, query, project=True)
    if not matches:
        return "", []
    # Do not require embeddings, or index an entire repository for a general review.
    broad = re.search(
        r"بررسی کد|کد (?:پیوست|پروژه) را بررسی|(?:code review|review (?:the |this )?(?:code|project))\b",
        query,
        re.I,
    )
    if not broad and matches[0][0] < 3 and sum(len(m[2]) for m in matches) > 9000:
        try:
            matches = rerank(matches[:96], cache, query, project=True)
        except (OSError, ValueError, sqlite3.Error, http.client.HTTPException) as exc:
            print(f"Using keyword ranking: {exc}", file=sys.stderr)
    listing = []
    listing_size = 0
    for name in sorted(names):
        listing_size += len(name) + 1
        if listing_size > 1800 or len(listing) >= 100:
            break
        listing.append(name)
    contents = f"Project paths ({len(listing)} of {len(names)}):\n" + "\n".join(listing)
    if count_tokens and (count_tokens(contents) or 0) > 1100:
        contents = f"Project files: {len(names)}"
    locations = []
    # Keep subsequent parts of explicitly requested files ahead of unrelated files.
    named = [hit for hit in matches if hit[0] >= 3]
    rest = [hit for hit in matches if hit[0] < 3]
    for _, loc, body in diversify(named, 100) + diversify(rest, 100):
        if numbered:
            start = int(loc.rsplit(":", 1)[1].split("-")[0])
            body = "\n".join(f"{n} | {line}" for n, line in enumerate(body.splitlines(), start))
        block = clean(f"\n\n--- {loc} ---\n{body}")
        if len(contents) + len(block) > 11500:
            continue
        if count_tokens and (count_tokens(contents + block) or 0) > 3600:
            continue
        contents += block
        locations.append(loc)
    return contents, locations
