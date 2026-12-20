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


def sources(root, *, code_only=True):
    """Only enumerate regular project files. Git ignore rules apply inside a repo."""
    proc = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."],
        cwd=root,
        capture_output=True,
    )
    if proc.returncode == 0:
        names = (Path(os.fsdecode(n)) for n in proc.stdout.split(b"\0") if n)
    else:

        def walk():
            for base, dirs, files in os.walk(root):
                dirs[:] = sorted(
                    d
                    for d in dirs
                    if not d.startswith(".") and d not in SKIP and not d.startswith("cmake-build-")
                )
                for name in sorted(files):
                    yield (Path(base) / name).relative_to(root)

        names = walk()
    for rel in names:
        if any(s.startswith(".") or s in SKIP or s.startswith("cmake-build-") for s in rel.parts):
            continue
        if (
            rel.suffix.lower() in (".gguf", ".pem", ".key", ".p12", ".pfx", ".tar", ".zip")
            or rel.stem.lower() in ("credentials", "secrets", "id_rsa", "id_ed25519")
            or not str(rel).isprintable()
        ):
            continue
        if (
            code_only
            and rel.suffix.lower()[1:] not in EXTENSIONS
            and rel.name not in ("Makefile", "Kconfig", "Dockerfile", "Kbuild", "meson.build")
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


def chunks(root):
    for path in sources(root):
        try:
            if path.stat().st_size > 1024 * 1024:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        if "\x00" in text or "PRIVATE KEY-----" in text:
            continue
        lines = text.splitlines()
        start = 0
        while start < len(lines):
            end = start
            size = 0
            while end < min(start + 32, len(lines)) and size < 680:
                size += len(lines[end]) + 1
                end += 1
            snippet = "\n".join(lines[start:end])[:900]
            if snippet.strip():
                yield f"{path.relative_to(root)}:{start + 1}-{end}", snippet
            start = end if end == len(lines) else max(start + 1, end - 3)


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


def search(root, cache, query, limit=4, *, semantic=True):
    if not query.strip():
        raise ValueError("Provide a search query")
    terms = words(query)
    # Give identifiers in mixed-language questions a separate vote.
    identifiers = {term for term in terms if term.isascii() and len(term) >= 3}
    # Bound memory even on a large tree. Preserve source order on ties.
    heap = []
    for index, (location, snippet) in enumerate(chunks(root)):
        text = location.split(":")[0] + "\n" + snippet
        tokens = words(text)
        score = len(terms & tokens) / max(1, len(terms))
        if identifiers and any(not t.isascii() for t in terms):
            score += 0.65 * len(identifiers & tokens) / len(identifiers)
        definitions = set(
            re.findall(r"(?m)^\s*(?:class|def|struct|fn|func|function)\s+(\w+)", snippet)
        )
        if identifiers & words(" ".join(definitions)):
            score += 0.35
        if query.strip().lower() in text.lower():
            score += 0.5
        hit = (score, -index, location, snippet)
        if len(heap) < 3001:
            heapq.heappush(heap, hit)
        elif hit > heap[0]:
            heapq.heapreplace(heap, hit)
    matches = [(s, loc, text) for s, _, loc, text in sorted(heap, reverse=True)]
    if not matches:
        return ""
    name, _, size, sha = json.loads((APP / "embedding.json").read_text())
    model = APP / name
    if not semantic or not model.is_file():
        if semantic:
            print("Keyword search only. Install E5 with ./install.py --embedding")
        return render([hit for hit in matches if hit[0] > 0], limit)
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
                ranked.append((cosine + 0.15 * lexical, location, snippet))
    return render(sorted(ranked, key=lambda x: -x[0]), limit)


def render(hits, limit):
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
    text = "\n\n".join(f"--- {loc} ---\n{body}" for _, loc, body in (selected + reserve)[:limit])
    return "".join(c if c.isprintable() or c in "\n\t\u200c" else " " for c in text)
