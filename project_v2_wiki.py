"""Public MediaWiki search and bounded reading of up to two matching revisions."""

import html
import json
import re
from urllib.parse import urlencode
from urllib.request import Request

ENGINE = "Wikipedia"
RADIO_QUERY = '"software-defined radio" receivers transceivers'
PREFIX = "Names from the first column: "


def reference_query(query):
    if re.search(
        r"قیمت|خرید|امروز|فردا|اخبار|هواشناسی|نتیجه بازی|تازه|جدید|آخرین|نرخ|\b(?:price|weather|today|news|current|latest|buy|schedule|live)\b",
        query,
        re.I,
    ):
        return False
    return bool(
        re.search(
            r"تاریخچه|زندگینامه|زندگی‌نامه|دانشنامه|ویکی|فهرست|انواع|چیست|کیست|\b(?:wikipedia|encyclopedia|history of|list of|what is|biography|types of)\b",
            query,
            re.I,
        )
    )


def host(query):
    return ("fa" if re.search("[آ-ی]", query) else "en") + ".wikipedia.org"


def request(opener, domain, **params):
    url = f"https://{domain}/w/api.php?" + urlencode(dict(action="query", format="json", **params))
    req = Request(
        url, headers={"User-Agent": "OfflineAI/2.0 (https://github.com/mganjizade/Offline-ai)"}
    )
    with opener.open(req, timeout=10) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Oversized response")
    return json.loads(raw)["query"]


def plain(text):
    text = re.sub(
        r"<ref\b[^>]*?/>|<ref\b[^>]*>.*?</ref\s*>|<!--.*?-->", "", text, flags=re.I | re.S
    )
    for _ in range(4):
        text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\[\[(?:File|Image|پرونده):[^\n]*", "", text, flags=re.I)
    text = re.sub(r"\[\[(?:[^|\]\n]+\|)?([^\]\n]+)\]\]", r"\1", text)
    text = re.sub(r"<[^>]*>|'{2,}|\[https?://[^\]]*\]", "", text)
    return " ".join(html.unescape(text).split())


def names(text):
    """Read the actual Name column, excluding cost, status, footnotes and headers."""
    found = {}
    for table in re.finditer(r"^\{\|[^\n]*wikitable.*?^\|\}", text, re.M | re.S):
        lines = re.split(r"^\|-[^\n]*\n", table[0], flags=re.M)
        if not re.match(
            r"\s*(?:Name|Model|نام|مدل)\s*(?:!!|$)", lines[0].partition("!")[2], re.I | re.M
        ):
            continue
        for line in lines[1:]:
            cell = line.strip().split("\n", 1)[0]
            if not cell.startswith("|"):
                continue
            label = plain(cell[1:].split("||", 1)[0])
            if (
                2 < len(label) < 65
                and re.fullmatch(r"[\w +./()–-]+", label)
                and not label.isdecimal()
            ):
                row = plain(line[:6000]).casefold()
                score = (
                    int("usb" in row)
                    + int("pre-built" in row)
                    + int(bool(re.search("SDR|RF", label, re.I)))
                )
                if "discontinued" in row:
                    score -= 4
                found.setdefault(label, score)
            if len(found) >= 400:
                break
    return sorted(found, key=found.get, reverse=True)[:80]


def select(query, hits):
    def tokens(s):
        return set(re.findall(r"\w{3,}", s.casefold()))

    terms = tokens(query)

    def score(row):
        title = row["title"].casefold()
        return (len(terms & tokens(title)), title.startswith(("list of ", "فهرست ")))

    hits = [r for r in hits if type(r.get("pageid")) is int and r["pageid"] > 0 and r.get("title")]
    hits.sort(key=score, reverse=True)
    if query == RADIO_QUERY:
        hits = [r for r in hits if "software-defined radio" in r["title"].casefold()]
    return [r["pageid"] for r in hits[:2]]


def lookup(query, opener):
    domain = host(query)
    hits = request(opener, domain, list="search", srsearch=query, srlimit=8)["search"]
    ids = select(query, hits)
    if not ids:
        return []
    pages = request(
        opener,
        domain,
        formatversion=2,
        pageids="|".join(map(str, ids)),
        prop="revisions",
        rvslots="main",
        rvprop="content",
    )["pages"]
    by_id = {p["pageid"]: p for p in pages if p.get("revisions")}
    rows = []
    for ident in ids:
        page = by_id.get(ident)
        if not page:
            continue
        rev = page["revisions"][0]
        text = rev["slots"]["main"]["content"]
        title = plain(page["title"])[:150]
        entries = names(text) if title.casefold().startswith(("list of ", "فهرست ")) else []
        if entries:
            body = PREFIX + "; ".join(entries)
            if len(body) > 1350:
                body = body[:1350].rsplit(";", 1)[0]
        else:
            body = plain(text.split("\n==", 1)[0].split("{|", 1)[0][:20000])[:1250]
        if body:
            rows.append([f"https://{domain}/?curid={ident}", title, body])
    if query == RADIO_QUERY and not any(body.startswith(PREFIX) for _, _, body in rows):
        return []
    return rows


def catalog_answer(sources):
    # Only use a validated Name column from the approved list, never a search snippet.
    for source in sources:
        if not source.get("url", "").startswith("https://en.wikipedia.org/?curid="):
            continue
        if "list of software-defined radios" not in source.get("title", "").casefold():
            continue
        body = source.get("excerpt", "")
        if not body.startswith(PREFIX):
            continue
        options = body[len(PREFIX) :].split("; ")
        picks = []
        families = set()
        for name in options:
            if not name.strip():
                continue
            family = name.split()[0].split("-")[0].lower()
            if family in families:
                continue
            families.add(family)
            picks.append(name)
            if len(picks) == 6:
                break
        if len(picks) >= 3:
            return (
                f"چند مدل رادیوی نرم‌افزاری (SDR) از جدول دستگاه‌ها [{source['id']}]\n\n"
                + "\n".join("• " + name for name in picks)
            )
