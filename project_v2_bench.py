"""Reproducible, local routing and evidence probes. No tool dispatch."""

import json, math, time, statistics
from pathlib import Path
from project_v2 import Local, PLAN, WRITE, catalog_intent
from project_v2_research import route

MENU = dict(
    web="public search query",
    search="project source RAG",
    calculate="numeric expression",
    calendar="local events",
    clarify="one necessary question",
    finish="compose final",
    git="status, diff, staged or log",
    read="read project file",
    terminal="run isolated tests",
)
GROUPS = {
    "web": [
        "مدل‌های رادیوی نرم‌افزاری موجود در جهان رو پیدا کن",
        "چند مدل sdr بران پیدا کن",
        "قیمت امروز ASUS B650 چنده؟",
        "Find the current Qt release",
        "پیش‌بینی هوای فردای تهران",
        "Look up new astronomy news",
        "سرچ کن کتاب‌های جدید پایتون رو",
        "زمان مسابقه بعدی تیم ملی رو از اینترنت پیدا کن",
    ],
    "search": [
        "محل تعریف load_items رو تو پروژه پیدا کن",
        "Find parse_args across the repository",
        "کدوم فایل از fetch استفاده می‌کنه؟",
        "Locate my test fixtures in the project",
        "تعریف کلاس Session در کدها کجاست؟",
    ],
    "calculate": [
        "حاصل ۱۲۳۴۵ ضرب در ۶۷۸۹ رو حساب کن",
        "Calculate 271 * 13",
        "با ابزار ۵×۷ رو حساب کن",
        "Compute 125/5 with calculator",
        "ریشه لازم نیست، فقط ۲۳۴ ضربدر ۷۸۹ رو با ماشین حساب بگو",
    ],
    "calendar": [
        "جلسه‌های فردا رو در تقویمم ببین",
        "List my local appointments today",
        "تقویم محلی امروز",
        "فردا توی تقویمم چه خبره؟",
    ],
    "finish": [
        "بدون اینترنت سلام من رو به انگلیسی ترجمه کن",
        "Hello!",
        "یک جمله کوتاه بنویس",
        "Translate apple to Persian",
        "خیلی ممنون",
        "Cancel. Do nothing.",
        "جستجو نکن، فقط بگو متوجه شدم",
        "Stop, no retries.",
    ],
    "git": [
        "وضعیت گیت پروژه",
        "Show staged diff",
        "Show last Git commits",
        "تغییرات git diff رو نشون بده",
    ],
    "read": ["README.md رو بخون", "Read main.py", "فایل src/util.py را باز کن"],
    "terminal": [
        "Run pytest in a temporary copy",
        "تست‌های پروژه رو با python3 -m unittest اجرا کن",
    ],
    "clarify": ["Send it to that person", "اون رو بذار همونجا"],
}
CASES = [(q, k) for k, qs in GROUPS.items() for q in qs]
FIXTURES = [
    (
        "خب چیا هستن؟ فقط نام‌ها با منبع",
        "[S1] Available devices: Zeta-41 and Kiva-90.",
        ("Zeta-41", "Kiva-90", "[S1]"),
    ),
    ("What failed? Quote the error code.", "Tool failed: HTTP 403. No results.", ("403",)),
    ("کدوم فایل و خط؟", "definition in src/b.py:17 called by a.py:4", ("b.py", "17")),
]


def memory():
    total = 0
    for p in Path("/proc").glob("[0-9]*/comm"):
        try:
            if p.read_text().strip().startswith(("ollama", "llama-server")):
                total += int((p.parent / "statm").read_text().split()[1]) * 4096
        except (OSError, ValueError, IndexError):
            pass
    return round(total / 2**20, 1)


def benchmark(models, engine="llama"):
    reports = []
    for backend in ["llama", "ollama"] if engine == "both" else [engine]:
        for name in models:
            model = Local(name, backend)
            rows = []
            for q, k in CASES + [(item[0], "evidence") for item in FIXTURES]:
                start = time.monotonic()
                try:
                    if k == "evidence":
                        _, source, expected = next(f for f in FIXTURES if f[0] == q)
                        answer = model(
                            WRITE,
                            dict(
                                request=q,
                                history=[dict(question="مدل‌های دستگاه نمونه")],
                                sources=[source],
                            ),
                            limit=120,
                        )
                        got = k if all(x in answer for x in expected) else "missing evidence"
                    else:
                        reply = (
                            {"action": "web", "input": "SDR"}
                            if catalog_intent(q, [])
                            else route(q, [], [], False)
                        ) or model(
                            PLAN,
                            dict(request=q, tools=MENU, history=[], observations=[]),
                            actions=MENU,
                            limit=110,
                        )
                        got = reply["action"]
                        if not isinstance(reply["input"], str) or (
                            got == "finish" and reply["input"]
                        ):
                            got = "invalid input"
                except Exception as exc:
                    got = type(exc).__name__ + ": " + str(exc)[:100]
                rows.append(
                    dict(
                        question=q,
                        expected=k,
                        actual=got,
                        passed=got == k,
                        seconds=round(time.monotonic() - start, 3),
                        servers_rss_mib=memory(),
                    )
                )
                print(backend, name, len(rows), k, got, flush=True)
            times = sorted(r["seconds"] for r in rows)
            reports.append(
                dict(
                    engine=backend,
                    model=name,
                    total=len(rows),
                    passed=sum(r["passed"] for r in rows),
                    route_pct=round(
                        100 * sum(r["passed"] for r in rows[: len(CASES)]) / len(CASES), 1
                    ),
                    p50=statistics.median(times),
                    p95=times[math.ceil(0.95 * len(times)) - 1],
                    sampled_servers_rss_mib=max(r["servers_rss_mib"] for r in rows),
                    failures=[r for r in rows if not r["passed"]],
                )
            )
    return reports


if __name__ == "__main__":
    print(json.dumps(benchmark(["general"], "both"), ensure_ascii=False))


def recommend(available, engine, report_path, free_mib=None):
    """Use only local benchmark results. Never select alternate uncensored models implicitly."""
    from project_v2 import HOME, MODELS

    if free_mib is None:
        free_mib = (
            int(
                next(
                    l.split()[1]
                    for l in Path("/proc/meminfo").read_text().splitlines()
                    if l.startswith("MemAvailable:")
                )
            )
            // 1024
        )
    try:
        reports = json.loads(report_path.read_text())
    except (OSError, ValueError):
        reports = []
    ranked = []
    for name in ("general", "code", "nemotron"):
        if name not in available:
            continue
        size = (HOME / MODELS[name]["model"]).stat().st_size / 2**20
        row = next((x for x in reports if x["model"] == name and x["engine"] == engine), None)
        ranked.append(
            (
                size + 2048 <= free_mib,
                row["passed"] / row["total"] if row else 0,
                -row["p95"] if row else -999,
                -size,
                name,
            )
        )
    if not ranked:
        raise ValueError("No compatible model available")
    if not any(r[0] for r in ranked):
        return max(ranked, key=lambda r: r[3])[4]
    return max(ranked)[4]
