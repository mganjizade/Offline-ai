"""Loopback-only UI, one active run, single-use approvals bound to the stream."""

import copy
from contextlib import closing
import json
import re
import secrets
import threading
import time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from project_v2 import Agent, Cancelled, HOME, MODELS, dump


def tool_menu(args):
    from project_v2_tools import install

    agent = Agent(args.project, None, None, None, memory=False)
    install(agent)
    return agent.tools


def server(args, make):
    lock = threading.Lock()
    guard = threading.Lock()
    active = {}
    latest = {}
    provider_retry = {}
    available = getattr(
        args, "available", [m for m in MODELS.sections() if (HOME / MODELS[m]["model"]).exists()]
    )
    html = (HOME / "project_v2.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def allowed(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def start(self, mime):
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            )
            self.send_header("Referrer-Policy", "same-origin")
            self.end_headers()

        def do_GET(self):
            if not self.allowed() or self.path != "/":
                return self.send_error(404)
            self.start("text/html")
            self.wfile.write(html)

        def do_POST(self):
            if (
                not self.allowed()
                or self.headers.get("Origin") != "http://" + self.headers["Host"]
                or self.headers.get("X-AI2") != "1"
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Transfer-Encoding")
            ):
                return self.send_error(403)
            try:
                n = int(self.headers["Content-Length"])
                if not 0 < n <= 32768:
                    raise ValueError()
                data = json.loads(self.rfile.read(n))
                if not isinstance(data, dict):
                    raise ValueError()
            except (TypeError, KeyError, ValueError):
                return self.send_error(400)
            if self.path == "/config":
                self.start("application/json")
                self.wfile.write(
                    dump(
                        dict(
                            root=str(args.project),
                            models=available,
                            engine=getattr(args, "engine", "llama"),
                            team=getattr(args, "team", False),
                            model=args.model,
                            thread=args.thread,
                            verify=not args.fast,
                            memory=not args.no_memory,
                            offline=getattr(args, "offline", False),
                            tools=[
                                dict(name=n, effect=t.effect, description=t.description)
                                for n, t in tool_menu(args).items()
                            ],
                        )
                    ).encode()
                )
                return
            if self.path in ("/threads", "/messages", "/continuity"):
                thread = data.get("thread", "default")
                if (
                    args.no_memory
                    or not isinstance(thread, str)
                    or not re.fullmatch(r"[\w -]{1,60}", thread)
                ):
                    return self.send_error(400)
                mem = Agent(args.project, None, None, None, thread=thread).memory
                with closing(mem.db()) as db:
                    if self.path == "/continuity":
                        from project_v2_runs import listing

                        result = dict(note=mem.note(), runs=listing(mem))
                    elif self.path == "/threads":
                        rows = db.execute("""
                        WITH items AS (
                          SELECT thread,question,ts FROM turns
                          UNION ALL SELECT thread,'اجرای ناتمام',updated FROM runs
                          UNION ALL SELECT thread,substr(body,1,70),0 FROM notes WHERE body!=''
                        ), ranked AS (
                          SELECT *,row_number() OVER (PARTITION BY thread ORDER BY ts DESC) AS priority FROM items
                        )
                        SELECT thread,question,ts FROM ranked WHERE priority=1 ORDER BY ts DESC LIMIT 100""")
                        result = [
                            dict(id=k, title=q[:70], time=t)
                            for k, q, t in rows
                            if re.fullmatch(r"[\w -]{1,60}", k)
                        ]
                    else:
                        rows = db.execute(
                            "SELECT question,summary FROM turns WHERE thread=? ORDER BY rowid DESC LIMIT 40",
                            (thread,),
                        )
                        result = [dict(question=q, answer=a) for q, a in rows][::-1]
                self.start("application/json")
                self.wfile.write(dump(result).encode())
                return
            if self.path in ("/decision", "/cancel"):
                with guard:
                    if not active or data.get("run") != active["run"]:
                        return self.send_error(409)
                    if self.path == "/cancel":
                        active["cancel"] = True
                    elif not active.get("token") or data.get("token") != active["token"]:
                        return self.send_error(409)
                    else:
                        if type(data.get("yes")) is not bool:
                            return self.send_error(400)
                        active.update(token=None, yes=data["yes"])
                    active["ready"].set()
                self.start("application/json")
                self.wfile.write(b"{}")
                return
            if self.path == "/attach":
                with guard:
                    if (
                        not latest
                        or data.get("run") != latest["run"]
                        or time.monotonic() > latest["expires"]
                    ):
                        return self.send_error(409)
                    channel = latest["channel"]
                return self.stream(channel)
            if self.path != "/run":
                return self.send_error(404)
            opts = copy.copy(args)
            opts.offline = getattr(args, "offline", False) or data.get("offline") is True
            opts.model = data.get("model")
            opts.thread = data.get("thread")
            opts.team = args.team or data.get("team") is True
            opts.fast = data.get("verify") is not True
            opts.no_memory = args.no_memory or data.get("memory") is not True
            if (
                not isinstance(data.get("question"), str)
                or not isinstance(opts.model, str)
                or opts.model not in available
                or not isinstance(opts.thread, str)
                or not re.fullmatch(r"[\w -]{1,60}", opts.thread)
            ):
                return self.send_error(400)
            if not lock.acquire(False):
                return self.send_error(409)
            clients = []
            run = secrets.token_urlsafe(24)

            channel = dict(events=[], condition=threading.Condition(), done=False)
            with guard:
                active.update(run=run, ready=threading.Event(), cancel=False)
                latest.update(run=run, channel=channel, expires=float("inf"))

            def emit(kind, value):
                if active["cancel"]:
                    raise Cancelled()
                with channel["condition"]:
                    channel["events"].append(dict(kind=kind, value=value, run=run))
                    channel["condition"].notify_all()

            def confirm(kind, value):
                token = secrets.token_urlsafe(24)
                with guard:
                    if active["cancel"]:
                        raise Cancelled()
                    active["ready"].clear()
                    active.update(token=token, yes=False)
                emit("approval", dict(token=token, tool=kind, preview=value))
                if not active["ready"].wait(180):
                    with guard:
                        if active["token"] == token:
                            active["token"] = None
                            raise PermissionError("مهلت سه‌دقیقه‌ای تأیید تمام شد. درخواست اجرا نشد.")
                if active["cancel"]:
                    raise Cancelled()
                return active["yes"]

            def worker():
                try:
                    emit("start", opts.model)
                    agent = make(opts, emit, confirm, clients)
                    agent.provider_retry = provider_retry
                    if getattr(opts, "engine", "") == "ollama" and hasattr(agent, "model"):
                        agent.model.stream = emit
                    if data["question"] == "/clear":
                        if agent.memory and confirm("memory", "حذف سابقهٔ همین گفتگو؟"):
                            agent.memory.clear()
                            emit("answer", "حافظهٔ گفتگو پاک شد.")
                        else:
                            emit("answer", "تغییری انجام نشد.")
                    else:
                        agent.run(data["question"])
                except (Cancelled, BrokenPipeError, ConnectionResetError):
                    pass
                except Exception as e:
                    if not active["cancel"]:
                        emit("failure", str(e)[:500])
                finally:
                    with guard:
                        if active["cancel"]:
                            channel["events"].append(
                                dict(kind="failure", value="اجرا متوقف شد.", run=run)
                            )
                        active.clear()
                        latest["expires"] = time.monotonic() + 120
                    with channel["condition"]:
                        channel["done"] = True
                        channel["condition"].notify_all()
                    lock.release()
                    for c in clients:
                        c.close()

            threading.Thread(target=worker, daemon=True).start()
            self.stream(channel)

        def stream(self, channel):
            self.start("application/x-ndjson")
            i = 0
            try:
                while True:
                    with channel["condition"]:
                        channel["condition"].wait_for(
                            lambda: i < len(channel["events"]) or channel["done"]
                        )
                        if i == len(channel["events"]):
                            return
                        event = channel["events"][i]
                        i += 1
                    if event["kind"] == "approval":
                        with guard:
                            if active.get("token") != event["value"]["token"]:
                                continue
                    self.wfile.write((dump(event) + "\n").encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return

    return ThreadingHTTPServer(("127.0.0.1", args.port), Handler)


def serve(args, make):
    with server(args, make) as httpd:
        print(f"Offline AI 2 · http://127.0.0.1:{httpd.server_port}/", flush=True)
        if getattr(args, "open", False):
            import subprocess

            subprocess.Popen(["xdg-open", f"http://127.0.0.1:{httpd.server_port}/"])
        httpd.serve_forever()
