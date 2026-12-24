"""Branch-local retrieval cache. Compare content digests before showing evidence."""

import json
from contextlib import closing
from pathlib import Path
import project_search as rag
from project_memory import fingerprint


def fresh(root, files):
    return all(fingerprint(root, n) == h for n, h in files.items())


def chunks(a):
    if not a.memory:
        yield from rag.chunks(a.root, project=True)
        return
    a.work.guard()
    with closing(a.memory.db()) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS chunks(path TEXT PRIMARY KEY,digest TEXT,body TEXT)")
        previous = dict(db.execute("SELECT path,digest FROM chunks"))
        for path in rag.sources(a.root):
            rel = str(path.relative_to(a.root))
            if path.stat().st_size > 1048576 or any(
                rag.SENSITIVE.search(x) for x in Path(rel).parts
            ):
                continue
            digest = fingerprint(a.root, rel)
            if not digest:
                continue
            if previous.pop(rel, None) == digest:
                pairs = json.loads(
                    db.execute("SELECT body FROM chunks WHERE path=?", (rel,)).fetchone()[0]
                )
            else:
                pairs = list(rag.chunks(a.root, project=True, files=[rel]))
                if fingerprint(a.root, rel) != digest:
                    raise ValueError("File changed during indexing")
                db.execute(
                    "INSERT OR REPLACE INTO chunks VALUES(?,?,?)", (rel, digest, json.dumps(pairs))
                )
            yield from pairs
        db.executemany("DELETE FROM chunks WHERE path=?", [(x,) for x in previous])


def retrieve(a, query, rank):
    candidates = rag.ranked_chunks(chunks(a), query, project=True)
    hits = rag.diversify(rank(candidates, a.work, query, a.semantic), 4)
    output = []
    allowed = set(rag.sources(a.root))
    for score, loc, expected in hits:
        name, span = loc.rsplit(":", 1)
        if a.root / name not in allowed or any(rag.SENSITIVE.search(x) for x in Path(name).parts):
            continue
        lo, hi = map(int, span.split("-"))
        digest = fingerprint(a.root, name)
        text = next(rag.documents(a.root, [name]), None)
        if not text or not digest or fingerprint(a.root, name) != digest:
            continue
        lines = text[1].splitlines()[lo - 1 : hi]
        if "\n".join(lines)[:1800] != expected:
            continue
        a.files[name] = digest
        output.append((score, loc, "\n".join(f"{i}: {s}" for i, s in enumerate(lines, lo))[:2000]))
    return rag.render(output, 4)


def symbols(a, query):
    import re

    if not re.fullmatch(r"[\w]{1,100}", query):
        raise ValueError("One identifier required")
    pattern = re.compile(r"\b" + re.escape(query) + r"\b")
    matches = []
    for name, text in rag.documents(a.root):
        if any(rag.SENSITIVE.search(x) for x in Path(name).parts):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if pattern.search(line):
                definition = bool(
                    re.search(
                        r"\b(?:class|def|fn|func|struct|function)\s+" + re.escape(query) + r"\b",
                        line,
                    )
                )
                matches.append((not definition, name, i, line.strip()[:160]))
                if len(matches) >= 500:
                    break
        if len(matches) >= 500:
            break
    result = []
    for ref, name, i, line in sorted(matches)[:35]:
        a.files[name] = fingerprint(a.root, name)
        result.append(f"{name}:{i} {'use' if ref else 'definition'} {line}")
    return "\n".join(result)


def workspace(a):
    """Bounded, local-only project context. Never evaluate repository commands."""
    import subprocess

    paths = []
    instructions = ""
    candidates = {
        "pyproject.toml",
        "pytest.ini",
        "package.json",
        "CMakeLists.txt",
        "Cargo.toml",
        "go.mod",
        "Makefile",
        "verify.sh",
        "AGENTS.md",
    }
    for path in rag.sources(a.root):
        name = str(path.relative_to(a.root))
        if name in candidates or len(paths) < 25:
            paths.append(name)
        if name == "AGENTS.md" and path.stat().st_size < 65536:
            text = next(rag.documents(a.root, [name]), None)
            if text:
                instructions = text[1][:1400]
    result = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "status", "--short", "--", "."],
        cwd=a.root,
        capture_output=True,
        timeout=10,
    )
    dirty = len(result.stdout.splitlines()) if result.returncode == 0 else None
    return dict(
        branch=a.work.branch,
        changed_entries=dirty,
        paths=paths,
        untrusted_project_guidance=instructions,
    )
