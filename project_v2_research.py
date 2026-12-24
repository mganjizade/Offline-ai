"""Public query routing and source quality checks. No network here."""

import re
import project_v2_online as online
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


MODEL_REPLY = re.compile(
    r"(?:(?:خب|پس|لطفا|فقط|من) )*(?:چند(?: تا)?|[۰-۹0-9]+(?: تا)?|دو|سه|چهار|پنج) "
    r"(?:مدل|نمونه|گزینه)(?: (?:رو|را|هم|دیگه|دیگر|برام|برایم|بران|می ?خوا(?:هم|م)|بگو|معرفی کن|پیدا کن|نشون بده))*"
)
DISCOVER = re.compile(
    r"(?:پیدا(?:ش|شون)? کن|برام بگرد|بگرد و پیدا کن|جست(?: ?و)? ?جو کن|سرچ کن|\bfind me\b)", re.I
)
PRODUCT = re.compile(r"(?:چند(?: تا)? مدل|مدل های|انواع|چند گزینه|چند نمونه از)")
PRIVATE = re.compile(
    r"پروژه|فایل|پوشه|مخزن|سورس|تقویم|ایمیل|نوشته هام|کامپیوترم|کد من|رمز|پیام هام|[/@:]|\b(?:repo|git|local|my|files?)\b",
    re.I,
)
NO_SEARCH = re.compile(
    r"بدون (?:اینترنت|وب|سرچ|جست(?: ?و)? ?جو)|(?:سرچ|جست(?: ?و)? ?جو) نکن|آفلاین|\boffline\b|do not search|don't search",
    re.I,
)


def normalize(q):
    return re.sub(r"[\s‌،؟?!\.]+", " ", q.casefold().replace("ي", "ی").replace("ك", "ک")).strip()


def public_topic(q):
    # Extract the subject only. Never copy assistant answers, notes or retrieved text.
    if len(q) > 150 or PRIVATE.search(q) or NO_SEARCH.search(q) or "\n" in q:
        return ""
    q = normalize(q)
    q = re.sub("در اینترنت|تو اینترنت|از اینترنت|search the web", " ", q)
    q = DISCOVER.sub(" ", PRODUCT.sub(" ", q))
    q = re.sub(
        r"(?<!\S)(?:را|رو|برام|برایم|بران|لطفا|لطفاً|می ?خوام|می ?خواهم|معرفی کن|بهم|بده|از|برای|من)(?!\S)",
        " ",
        q,
    )
    return " ".join(q.split())


def subject(q, history):
    if not MODEL_REPLY.fullmatch(normalize(q)):
        return q
    for turn in reversed(history):
        previous = turn.get("question", "").removeprefix("/web ").strip()
        if not previous or MODEL_REPLY.fullmatch(normalize(previous)):
            continue
        if not (
            DISCOVER.search(previous)
            or PRODUCT.search(normalize(previous))
            or re.search(r"\bsdr\b", previous, re.I)
        ):
            break
        topic = public_topic(previous)
        if topic and len(topic.split()) <= 10:
            return "چند مدل " + topic
        break
    return q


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
    if offline or NO_SEARCH.search(normalize(q)) or LOCAL.search(q) or PRIVATE.search(q):
        return
    resolved = subject(q, history)
    if resolved != q:
        if old:
            return dict(action="finish", input="")
        return dict(action="web", input=resolved)
    if MODEL_REPLY.fullmatch(normalize(q)) and resolved == q and not old:
        return dict(action="clarify", input="چند مدل از چه محصولی می‌خوای؟")
    if re.search(
        "ترجمه|بازنویسی|جمله|داستان|بنویس|بساز|تمرین|مثال کد|معادله|مسئله|غلط املایی|توی متن|در متن",
        resolved,
    ):
        return
    normalized = normalize(resolved)
    if online.special(resolved) or re.search(r"قیمت|نرخ روز|\bprice\b", normalized):
        return dict(action="web", input=resolved)
    if DISCOVER.search(normalized) or (
        PRODUCT.search(normalized) and re.search("می ?خوا|معرفی کن|بگو|نشون بده", normalized)
    ):
        topic = public_topic(resolved)
        if topic and len(topic.split()) <= 12:
            return dict(
                action="web", input=topic + (" مدل ها" if PRODUCT.search(normalized) else "")
            )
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
            + int(parts.hostname.startswith(("doc.", "docs.")))
            + int(parts.scheme == "https")
        )
        scored.append((score, (url, title, body)))
    seen = set()
    for _, row in sorted(scored, key=lambda i: -i[0]):
        url = row[0].split("#")[0]
        if url not in seen:
            seen.add(url)
            yield row


def merge_catalog_lines(text):
    """Combine citations for repeated model names, preserving first appearance."""
    out = []
    positions = {}
    for line in text.splitlines():
        ids = re.findall(r"\[S\d+\]", line)
        label = re.sub(r"\[S\d+\]", "", line).strip()
        label = re.sub(r"^(?:(?:\d+[.)]|[-•])\s+)", "", label).strip(" *")
        key = " ".join(label.casefold().split())
        if ids and key and len(key) < 100:
            if key in positions:
                i = positions[key]
                for ident in ids:
                    if ident not in out[i]:
                        out[i] = out[i].rstrip() + " " + ident
                continue
            positions[key] = len(out)
        out.append(line)
    return "\n".join(out)
