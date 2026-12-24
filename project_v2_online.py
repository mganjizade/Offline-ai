"""Public search and timestamped feeds. One request per approved provider."""

import json
import re
from datetime import datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit
from urllib.request import Request
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo
import project_prices

MW = "Mwmbl"
JP = "Yahoo! JAPAN"
NEWS = "News RSS"
GOOGLE = "Google News"
TEHRAN = ZoneInfo("Asia/Tehran")
TOPICS = {
    "اقتصاد": 25,
    "اقتصادی": 25,
    "ورزش": 9,
    "ورزشی": 9,
    "سیاسی": 7,
    "سیاست": 7,
    "بین الملل": 8,
    "جهان": 8,
    "دنیا": 8,
    "جهانی": 8,
    "سلامت": 550,
    "فرهنگ": 2,
    "هنر": 1,
    "جامعه": 6,
    "علمی": 5,
}
TECH = {"فناوری", "تکنولوژی", "فناوری اطلاعات"}
GENERAL = {"", "ایران", "روز", "عمومی", "مهم", "روز ایران"}


def special(q):
    q = " ".join(q.replace("‌", " ").replace("ي", "ی").replace("ك", "ک").split())
    if re.search(r"دیروز|هفته قبل|سال پیش|yesterday|last week", q, re.I):
        return
    if re.search(r"اخبار|خبر ?ها|آخرین خبر|خبر امروز|\bnews\b", q, re.I):
        topic = re.sub(
            r"(?<!\S)(?:خبر ?های?|اخبار|تیتر|مهم|می ?خوام|چیه|چه|هست|داریم|هستند|بهم|پیدا کن|سرچ کن|خبر|آخرین|تازه ترین|جدیدترین|امروز|روز|درباره|در مورد|حوزه|رو|را|برام|برایم|لطفا|لطفاً|پیدا کن|بگو|نشون بده|بیار|بده|چیست|چیه|چیا هستن|مهم ترین|latest|today[’']s|today|news|about|on|the)(?!\S)",
            " ",
            q.strip(" ؟?!."),
            flags=re.I,
        )
        return "web_news", " ".join(topic.split()) or "عمومی"
    item = project_prices.product_query(q)
    if item:
        return "web_price", item


def feed(topic, engine):
    if engine == GOOGLE or topic.isascii():
        term = ("news" if topic in GENERAL else topic) + " when:1d"
        return (
            GOOGLE,
            "https://news.google.com/rss/search?"
            + urlencode(dict(q=term, hl="en-US", gl="US", ceid="US:en")),
            term,
        )
    if topic in TECH:
        return "دیجیاتو", "https://digiato.com/feed", ""
    return (
        "مهر",
        "https://www.mehrnews.com/rss" + (f"/tp/{TOPICS[topic]}" if topic in TOPICS else ""),
        "",
    )


def news(raw, topic, engine, now):
    if re.search(rb"<!\s*(DOCTYPE|ENTITY)", raw, re.I):
        raise ValueError("Unsafe feed")
    publisher, url, _ = feed(topic, engine)
    items = []
    try:
        root = ET.fromstring(raw.decode("utf-8-sig"))
    except ET.ParseError as exc:
        raise ValueError("Bad feed") from exc
    for entry in root.findall("./channel/item"):
        if any(
            re.search("تبلیغات|رپورتاژ|آگهی|sponsored", category.text or "", re.I)
            for category in entry.findall("category")
        ):
            continue
        title = " ".join((entry.findtext("title") or "").split())
        link = (entry.findtext("link") or "").strip()
        try:
            stamp = parsedate_to_datetime(entry.findtext("pubDate") or "")
            if stamp.tzinfo is None:
                continue
            stamp = stamp.astimezone(TEHRAN)
            parts = urlsplit(link)
            if parts.scheme != "https" or parts.netloc != urlsplit(url).netloc or "\\" in link:
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        if not title or stamp.date() != now.date() or stamp > now:
            continue
        if topic not in GENERAL and (
            publisher == GOOGLE or topic not in TECH and topic not in TOPICS
        ):
            if not all(w.casefold() in title.casefold() for w in topic.split() if len(w) > 1):
                continue
        source = (entry.findtext("source") or "").strip() if publisher == GOOGLE else ""
        if source:
            title = title.removesuffix(" - " + source)
        items.append((stamp, link, title[:240], source or publisher))
    seen = set()
    rows = []
    for stamp, link, title, source in sorted(items, reverse=True):
        if title in seen or link in seen:
            continue
        seen.update((title, link))
        rows.append((link, title, f"{source} · انتشار {stamp:%Y-%m-%d %H:%M} به وقت تهران"))
    return rows[:5]


class Yahoo(HTMLParser):
    def __init__(self):
        super().__init__()
        self.web = False
        self.rows = []
        self.part = None
        self.url = ""

    def handle_starttag(self, tag, attrs):
        props = dict(attrs)
        if props.get("id") == "web":
            self.web = True
        if not self.web:
            return
        if tag == "a":
            self.url = props.get("href") or ""
            self.title = []
            self.body = []
            self.part = self.title
        elif tag == "div" and self.url:
            self.part = self.body

    def handle_data(self, data):
        if self.part is not None:
            self.part.append(data)

    def handle_endtag(self, tag):
        if tag in ("a", "div", "li"):
            self.part = None
        if tag == "li" and self.url:
            self.rows.append((self.url, "".join(self.title), "".join(self.body)))
            self.url = ""
        if tag == "ol":
            self.web = False


def lookup(q, engine, opener):
    if engine in (NEWS, GOOGLE):
        url = feed(q, engine)[1]
    elif engine == MW:
        url = "https://api.mwmbl.org/search/?" + urlencode({"s": q})
    elif engine == JP:
        url = "https://search.yahoo.co.jp/search?" + urlencode({"p": q})
    else:
        raise ValueError("Unknown provider")
    with opener.open(
        Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) OfflineAI"}),
        timeout=12,
    ) as result:
        raw = result.read(1500001)
    if len(raw) > 1500000:
        raise ValueError("Response too large")
    if engine in (NEWS, GOOGLE):
        return news(raw, q, engine, datetime.now(TEHRAN))
    if engine == MW:

        def plain(parts):
            return "".join(p["value"] for p in parts)

        rows = [(r["url"], plain(r["title"]), plain(r["extract"])) for r in json.loads(raw)[:30]]
    else:
        page = Yahoo()
        page.feed(raw.decode("utf8"))
        rows = page.rows
    words = set(re.findall(r"\w{2,}", q.casefold())) - set(
        "the of for and documentation search today price در به از رو را قیمت امروز چیست مدل ها".split()
    )
    ids = {w for w in words if re.search("[a-z]", w) and re.search("[0-9]", w)}
    result = []
    for link, title, body in rows:
        if (
            not isinstance(link, str)
            or not link.startswith(("https://", "http://"))
            or not title
            or not body
        ):
            continue
        content = (title + " " + body).casefold()
        if words and not any(
            w in content for w in words if len(w) > 2 or max(map(len, words)) <= 2
        ):
            continue
        if not all(w in content for w in ids):
            continue
        result.append((link, title[:200], body[:1400]))
    return result


def answer(tool, rows):
    if tool == "web_price":
        head = (
            "قیمت‌های فهرست‌شده در ترب هنگام بررسی در "
            + rows[0]["retrieved"][:16].replace("T", " ")
            + " به وقت تهران (تومان). قبل از خرید قیمت نهایی فروشنده را بررسی کن."
        )
    else:
        head = "تیترهای امروز به ترتیب زمان انتشار، به وقت تهران"
    return head + "\n\n" + "\n\n".join(f"• {r['title']} — {r['excerpt']} [{r['id']}]" for r in rows)


# These are match patterns only. Never return names absent from the source text.
RADIO_NAME = re.compile(
    r"\b(?:HackRF One|RTL[- ]SDR(?: Blog)?(?: V[1-9])?|Airspy (?:Mini|R2|HF\+)(?: Discovery)?|"
    r"SDRplay RSP[\w-]+|RSP(?:1A|1B|2|duo|dx)|USRP[- ]?[A-Z]\d+[A-Z0-9]*|"
    r"bladeRF(?: 2\.0)?(?: x\d+)?|LimeSDR(?: Mini)?|ADALM[- ]Pluto|"
    r"FUNCube Dongle(?: Pro)?|KiwiSDR(?: 2)?|[A-Z]{2,6}[- ]?SDR[- ]?\d{2,5})"
    r"(?!\w)",
    re.I,
)


def radio_matches(texts):
    hits = {}
    for key, text in texts:
        for match in RADIO_NAME.finditer(text):
            name = match.group()
            hits.setdefault(re.sub(r"[ -]", "", name.lower()), (name, key))
    return list(hits.values())
