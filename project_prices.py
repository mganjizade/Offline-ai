"""Price requests use a single approved product search, never a visit to a seller."""

import re

PROVIDER = "ترب"
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك", "01234567890123456789یک")
BRANDS = {
    "ایسوس": "asus",
    "اسوس": "asus",
    "گیگابایت": "gigabyte",
    "سامسونگ": "samsung",
    "شیائومی": "xiaomi",
    "لنوو": "lenovo",
}
FILLER = set(
    """قیمت قیمتش قیمتشو قیمتشون قیمتای قیمت‌های روز امروز چنده چند چندتومنه تومن تومنه تومان برو پیدا کن بگرد رو را برام برای من بیار بگو میخوام می‌خوام میشه می‌شه از تو در بازار ایران ایرانی ترب الان یه یک ببین هست چقدره چقدر است لطفا لطفاً جستجو جست‌وجو سرچ بگیر بده میدی بپرس این مدل چک how much is price of the find for in iran today search please""".split()
)


def product_query(message):
    text = message.strip().translate(DIGITS)
    if re.match(r"^(?:/web\b|web:)", text, re.I) or re.search(
        r"بدون (?:اینترنت|سرچ|وب)|سرچ نکن|آفلاین|offline|do not search", text, re.I
    ):
        return ""
    direct = re.fullmatch(r"(?:/torob|ترب:)\s*(.+)", text, re.I)
    if direct:
        return direct[1].strip()
    if not re.search(r"قیمت|چنده|چند توم|چند می.ارزه|\bprice\b|how much", text, re.I):
        return ""
    if re.search(r"طلا|دلار|ارز|سکه|بیت.کوین|نفت|سهام|بورس|یورو|\b(?:USD|EUR|BTC)\b", text, re.I):
        return ""
    if not re.search(
        r"مادربو?رد|لپ.تاپ|گوشی|پردازنده|کارت گرافیک|مانیتور|کالا|ترب|خرید|[a-z][a-z0-9-]*\d|\b(?:asus|msi|ssd|ram|iphone|intel|amd|rtx|samsung)\b",
        text,
        re.I,
    ):
        return ""
    words = [
        word
        for word in re.split(r"[\s،,؟?!؛:]+", text.strip(".…"))
        if word and word.casefold() not in FILLER
    ]
    if any(re.search("[a-z]", w, re.I) for w in words):
        words = [w for w in words if w not in {"مادربورد", "مادربرد", "motherboard"}]
    return " ".join(words)


def normalized(text):
    text = text.casefold().translate(DIGITS)
    for fa, en in BRANDS.items():
        text = text.replace(fa, en)
    return re.sub(r"[\W_]+", "", text)


def products(query, data):
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return []
    tokens = [normalized(w) for w in query.split()]
    # Keep suffixes (B650E-F, B650M-K) intact. A chipset alone can match several boards.
    required = [w for w in tokens if re.search("[a-z0-9]", w) and len(w) >= 2]
    keywords = [w for w in tokens if len(w) >= 3]
    used = "کارکرده" in query or "دست دوم" in query
    seen = set()
    rows = []
    for item in data["results"]:
        if not isinstance(item, dict) or item.get("is_adv"):
            continue

        def field(name):
            value = item.get(name)
            return " ".join(value.split()) if isinstance(value, str) else ""

        title = field("name1")
        name = normalized(title + " " + field("name2"))
        if not title or any(w not in name for w in required):
            continue
        if not required and not any(w in name for w in keywords):
            continue
        price = item.get("price")
        if type(price) is not int or price <= 0 or field("price_text_mode") != "active":
            continue
        status = field("stock_status")
        if ("کارکرده" in status + " " + title or "دست دوم" in status + " " + title) != used:
            continue
        if "ناموجود" in status or "به همراه خرید" in title:
            continue
        path = field("web_client_absolute_url")
        match = re.fullmatch(r"/p/([a-zA-Z0-9-]+)/[^?#\\\s]*", path)
        if not match or match[1] in seen or ".." in path:
            continue
        price_text = field("price_text")
        if "تومان" not in price_text or re.sub(r"\D", "", price_text.translate(DIGITS)) != str(
            price
        ):
            continue
        seen.add(match[1])
        amount = ("از " if price_text.startswith("از") else "") + f"{price:,} تومان"
        details = " · ".join(s for s in (amount, status, field("shop_text")[:70]) if s)
        rows.append((price, ["https://torob.com" + path, title[:165], details]))
    return [row for _, row in sorted(rows)[:4]]
