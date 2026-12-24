"""Private local calendar and an optional Google primary calendar."""

import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import sqlite3
import tempfile
import time
import webbrowser
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, build_opener

from project_harness import approve, notify, printable, NoRedirect

GOOGLE = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
TOKEN = "https://oauth2.googleapis.com/token"
HELP = "local یا google سپس YYYY-MM-DD یا امروز یا فردا. برای ثبت، ساعت HH:MM و عنوان را اضافه کن."


def directory():
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "offline-ai"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def request(url, data=None, token=None):
    req = Request(url, data=data)
    if token:
        req.add_header("Authorization", "Bearer " + token)
        req.add_header("Content-Type", "application/json")
    with build_opener(NoRedirect).open(req, timeout=18) as response:
        return json.load(response)


def authorize(client):
    verifier = secrets.token_urlsafe(56)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    state = secrets.token_urlsafe(30)
    reply = {}

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            params = parse_qs(urlsplit(self.path).query)
            if params.get("state") != [state]:
                self.send_error(400)
                return
            reply.update(params)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Return to Offline AI.")

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        redirect = f"http://127.0.0.1:{server.server_port}/"
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
            dict(
                client_id=client["client_id"],
                redirect_uri=redirect,
                response_type="code",
                scope="https://www.googleapis.com/auth/calendar.events.owned",
                state=state,
                code_challenge=challenge,
                code_challenge_method="S256",
                access_type="offline",
                prompt="consent",
            )
        )
        notify("در مرورگر به حساب گوگل وارد شو و دسترسی تقویم را بررسی کن.")
        if not webbrowser.open(url):
            raise ValueError("مرورگر باز نشد.")
        server.timeout = 1
        end = time.monotonic() + 120
        while not reply and time.monotonic() < end:
            server.handle_request()
    if not reply.get("code"):
        raise ValueError("اجازهٔ گوگل دریافت نشد.")
    return dict(
        code=reply["code"][0],
        code_verifier=verifier,
        redirect_uri=redirect,
        grant_type="authorization_code",
    )


def access():
    config = directory() / "google-client.json"
    if not config.is_file():
        raise ValueError(
            f"ابتدا فایل Desktop OAuth را در {config} قرار بده. راهنمای DESKTOP-FA.md را ببین."
        )
    client = json.loads(config.read_text())["installed"]
    path = directory() / "google-token.json"
    saved = json.loads(path.read_text()) if path.exists() else {}
    if saved.get("client_id") != client["client_id"]:
        saved = {}
    if saved.get("expires", 0) > time.time() + 60:
        return saved["access_token"]
    params = (
        dict(refresh_token=saved["refresh_token"], grant_type="refresh_token")
        if saved.get("refresh_token")
        else authorize(client)
    )
    params.update(client_id=client["client_id"], client_secret=client["client_secret"])
    result = request(TOKEN, urlencode(params).encode())
    saved.update(result, client_id=client["client_id"], expires=time.time() + result["expires_in"])
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
        json.dump(saved, out)
    Path(out.name).replace(path)
    return saved["access_token"]


def google(day, start, title):
    token = access()
    if start:
        end = start.astimezone(timezone.utc) + timedelta(hours=1)
        payload = dict(
            summary=title,
            start=dict(dateTime=start.isoformat()),
            end=dict(dateTime=end.isoformat()),
        )
        request(GOOGLE, json.dumps(payload).encode(), token)
        return "رویداد در Google Calendar ثبت شد."
    minimum = datetime.combine(day, datetime.min.time())
    params = dict(
        timeMin=minimum.astimezone().isoformat(),
        timeMax=(minimum + timedelta(days=1)).astimezone().isoformat(),
        singleEvents="true",
        orderBy="startTime",
        maxResults=250,
    )
    data = request(GOOGLE + "?" + urlencode(params), token=token)
    rows = []
    for item in data.get("items", []):
        stamp = item["start"].get("dateTime")
        when = (
            datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M")
            if stamp
            else "تمام روز"
        )
        rows.append(when + "  " + printable(item.get("summary", "بدون عنوان")))
    if data.get("nextPageToken"):
        rows.append("فقط ۲۵۰ مورد اول نمایش داده شد.")
    return "\n".join(rows) or "رویدادی وجود ندارد."


def local(day, start, title):
    with closing(sqlite3.connect(directory() / "calendar.sqlite")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS events(stamp TEXT,title TEXT, UNIQUE(stamp,title))")
        if start:
            inserted = db.execute(
                "INSERT OR IGNORE INTO events VALUES(?,?)",
                (start.strftime("%Y-%m-%d %H:%M"), title),
            )
            return "رویداد محلی ثبت شد." if inserted.rowcount else "این رویداد قبلاً ثبت شده."
        rows = db.execute(
            "SELECT stamp,title FROM events WHERE substr(stamp,1,10)=? ORDER BY stamp",
            (day.isoformat(),),
        )
        return "\n".join(f"{stamp[11:]}  {title}" for stamp, title in rows) or "رویدادی وجود ندارد."


def calendar(argument):
    parts = printable(argument).split()
    remote = bool(parts and parts[0].lower() in ("google", "گوگل"))
    if remote or (parts and parts[0].lower() in ("local", "محلی")):
        parts.pop(0)
    raw = parts.pop(0) if parts else "امروز"
    days = {"امروز": 0, "today": 0, "فردا": 1, "tomorrow": 1, "پس‌فردا": 2}
    title = ""
    start = None
    try:
        day = (
            date.today() + timedelta(days=days[raw])
            if raw in days
            else date.fromisoformat("".join(str(int(c)) if c.isdecimal() else c for c in raw))
        )
        if day.year < 1900 or day.year > 9998:
            raise ValueError
        if parts:
            title = " ".join(parts[1:])
            if not title or len(title) > 200 or not re.fullmatch(r"\d{1,2}:\d{2}", parts[0]):
                raise ValueError
            h, m = map(int, parts[0].split(":"))
            start = datetime(day.year, day.month, day.day, h, m).astimezone()
    except (ValueError, OverflowError):
        return HELP
    provider = "Google Calendar" if remote else "تقویم محلی"
    description = f"{provider} — {day}"
    if start:
        description += f"\n{start:%H:%M %Z}  ·  ۶۰ دقیقه\n{title}"
    if (remote or start) and not approve(
        "calendar", ("ثبت رویداد" if start else "خواندن رویدادهای روز") + "\n" + description
    ):
        return "عملیات تقویم لغو شد."
    try:
        output = (google if remote else local)(day, start, title)
    except (
        OSError,
        http.client.HTTPException,
        sqlite3.Error,
        KeyError,
        ValueError,
        TypeError,
    ) as error:
        if remote and not (directory() / "google-client.json").exists():
            return str(error)
        return "عملیات تقویم کامل نشد. دسترسی، اتصال و تنظیمات تقویم را بررسی کن."
    return description + "\n" + output


def calendar_intent(message):
    match = re.fullmatch(
        r"(امروز|فردا|پس‌فردا)\s+ساعت\s+(\d{1,2})(:\d{2})?\s+(.+?)\s+(?:(?:رو|را)\s+)?(?:در تقویم\s+)?ثبت کن[.؟]?",
        message.strip(),
    )
    if match:
        return f"{match[1]} {match[2]}{match[3] or ':00'} {match[4]}"
    match = re.fullmatch(r"(?:/calendar|تقویم(?:م)?|کلندر)(?:\s+(.*))?", message.strip(), re.I)
    if match:
        return match[1] or "امروز"
    match = re.fullmatch(
        r"(امروز|فردا) (?:چه (?:برنامه|جلسه|قرار)(?:‌ای|هایی)? دارم|برنامه[‌ ]ام چیه)[؟?]?",
        message.strip(),
    )
    if match:
        return match[1]
    return None
