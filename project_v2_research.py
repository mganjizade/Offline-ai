"""Public query routing and source quality checks. No network here."""

import re
from urllib.parse import urlsplit

FRESH = re.compile(
    r"هوا(?:ی|شناسی)|آب.وهوا|قیمت (?:روز|امروز|فعلی)|اخبار (?:امروز|جدید)|آخرین نسخه|جدیدترین|\b(?:weather|current price|latest release|breaking news)\b",
    re.I,
)
LOOKUP = re.compile(
    r"سرچ کن|(?:مدل|محصول|دستگاه).{1,65}پیدا کن|در اینترنت|جست.وجوی وب|از اینترنت|\b(?:search the web|look up|research online)\b",
    re.I,
)
LOCAL = re.compile(
    r"پروژه|فایل|گیت|تقویم|سورس|مخزن|\b(?:my|git|codebase|repository|files?)\b", re.I
)
FOLLOW = re.compile(
    r"خب|همون|اینا|از بین|کدوما|کدام|چیا|اونها|از این|\b(?:those|them|which of|what about|these)\b",
    re.I,
)


def route(q, history, old, offline):
    if q.startswith("/"):
        return
    if re.match(
        r"^(?:translate\b|ترجمه کن|سلام[!؟. ]*$|hello[!?. ]*$)", q, re.I
    ) and not LOOKUP.search(q):
        return dict(action="finish", input="")
    if re.search(
        r"کدوم فایل|تعریف (?:تابع|کلاس)|where is .* defined", q, re.I
    ) and not LOOKUP.search(q):
        return dict(action="search", input=q)
    expr = re.search(r"(?<![\w.])(\d+(?:\.\d+)?\s*[×*÷+]\s*\d+(?:\.\d+)?)(?![\w.])", q)
    if (
        expr
        and re.search("ماشین حساب|حساب کن|calculate", q, re.I)
        and not re.search(r"[-+×*/÷]", q[: expr.start()] + q[expr.end() :])
    ):
        return dict(action="calculate", input=expr[1])
    if re.search("تقویمم|تقویم محلی", q) and not re.search(
        r"ثبت|اضافه|بساز|گوگل|ساعت|لغو|حذف|\d", q
    ):
        for day, en in [("فردا", "tomorrow"), ("امروز", "today")]:
            if day in q:
                return dict(action="calendar", input="local " + en)
    if offline or LOCAL.search(q):
        return
    if (LOOKUP.search(q) or FRESH.search(q)) and len(q) < 200 and not FOLLOW.search(q):
        return dict(action="web", input=q)
    if old and len(q) < 85 and FOLLOW.search(q) and not (FRESH.search(q) or LOOKUP.search(q)):
        return dict(action="finish", input="")


def terms(q):
    return {
        s
        for s in re.findall(r"[a-z0-9]+|[آ-ی]+", q.casefold())
        if len(s) > 2
        and s
        not in {
            "the",
            "for",
            "and",
            "search",
            "web",
            "price",
            "مدل",
            "های",
            "قیمت",
            "پیدا",
            "بگرد",
            "برای",
            "سرچ",
            "امروز",
            "اینترنت",
        }
    }


def order(rows, query):
    wanted = terms(query)
    scored = []
    for url, title, body in rows:
        try:
            parts = urlsplit(url)
        except ValueError:
            continue
        if (
            not body
            or parts.scheme not in ("https", "http")
            or not parts.hostname
            or parts.username
            or parts.password
        ):
            continue
        content = (title + " " + body).casefold()
        if re.search(
            r"verify you are human|captcha required|access denied|just a moment\.\.\.",
            content[:250],
        ):
            continue
        common = wanted & terms(content)
        if (
            len(wanted) >= 2
            and not common
            and all(t.isascii() for t in wanted)
            and len(content) > 80
        ):
            continue
        score = (
            len(common) * 3
            + int(parts.hostname.endswith((".edu", ".gov", ".ac.ir")))
            + int(parts.hostname.startswith("docs."))
        )
        scored.append((score, (url, title, body)))
    seen = set()
    for _, row in sorted(scored, key=lambda i: -i[0]):
        url = row[0].split("#")[0]
        if url not in seen:
            seen.add(url)
            yield row
