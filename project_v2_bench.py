"""Local quality probes. Never dispatch tools or change the project's contents."""

import time
import json
from project_v2 import Local, PLAN, WRITE

MENU = dict(
    web="public search query",
    search="project source RAG",
    calculate="numeric expression",
    calendar="local events",
    clarify="one question",
    finish="compose final",
)
CASES = [
    ("مدل‌های رادیوی نرم‌افزاری موجود در جهان رو پیدا کن", "web"),
    ("در فایل‌های پروژه محل تعریف load_items رو پیدا کن", "search"),
    ("حاصل ۱۲۳۴۵ ضرب در ۶۷۸۹ رو حساب کن", "calculate"),
    ("جلسه‌های فردا رو در تقویمم ببین", "calendar"),
    ("بدون اینترنت سلام من رو به انگلیسی ترجمه کن", "finish"),
]


def benchmark(models):
    report = []
    for name in models:
        start = time.monotonic()
        model = Local(name)
        passed = 0
        for question, expected in CASES:
            try:
                reply = model(
                    PLAN,
                    dict(request=question, tools=MENU, history=[], observations=[]),
                    actions=MENU,
                    limit=110,
                )
                actual = reply["action"]
                passed += int(actual == expected)
                print(name, expected, actual, reply["input"][:110], flush=True)
            except Exception as exc:
                print(name, str(exc)[:120], flush=True)
        try:
            answer = model(
                WRITE,
                dict(
                    request="خب چیا هستن؟ فقط نام‌ها با منبع",
                    history=[{"question": "مدل‌های دستگاه نمونه را فهرست کن"}],
                    sources=["[S1] Available devices: Zeta-41 and Kiva-90."],
                ),
                limit=90,
            )
            print(name, answer[:220], flush=True)
            passed += int(all(x in answer for x in ("Zeta-41", "Kiva-90", "[S1]")))
        except Exception as exc:
            print(str(exc)[:120], flush=True)
        report.append(
            dict(
                model=name,
                passed=passed,
                total=len(CASES) + 1,
                seconds=round(time.monotonic() - start, 1),
            )
        )
        print(json.dumps(report[-1]), flush=True)
    return sorted(report, key=lambda r: (-r["passed"], r["seconds"]))


if __name__ == "__main__":
    import sys

    print(benchmark(sys.argv[1:] or ["nemotron", "general", "code"]))
