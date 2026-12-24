"""Loopback-only UI, one active run, single-use approvals bound to the stream."""

import copy
from contextlib import closing
import json
import re
import secrets
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from project_v2 import Agent, Cancelled, HOME, MODELS, dump


def server(args, make):
    lock = threading.Lock()
    guard = threading.Lock()
    active = {}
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
                        )
                    ).encode()
                )
                return
            if self.path in ("/threads", "/messages"):
                thread = data.get("thread", "default")
                if (
                    args.no_memory
                    or not isinstance(thread, str)
                    or not re.fullmatch(r"[\w -]{1,60}", thread)
                ):
                    return self.send_error(400)
                mem = Agent(args.project, None, None, None, thread=thread).memory
                with closing(mem.db()) as db:
                    if self.path == "/threads":
                        rows = db.execute("""SELECT thread,question,ts FROM turns WHERE rowid IN
                          (SELECT max(rowid) FROM turns GROUP BY thread) ORDER BY ts DESC LIMIT 100""")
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
            if self.path != "/run":
                return self.send_error(404)
            opts = copy.copy(args)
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

            def emit(kind, value):
                if active["cancel"]:
                    raise Cancelled()
                self.wfile.write((dump(dict(kind=kind, value=value, run=run)) + "\n").encode())
                self.wfile.flush()

            def confirm(kind, value):
                token = secrets.token_urlsafe(24)
                with guard:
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

            try:
                with guard:
                    active.update(run=run, ready=threading.Event(), cancel=False)
                self.start("application/x-ndjson")
                emit("start", opts.model)
                agent = make(opts, emit, confirm, clients)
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
                    active.clear()
                lock.release()
                for c in clients:
                    c.close()

    return ThreadingHTTPServer(("127.0.0.1", args.port), Handler)


def serve(args, make):
    with server(args, make) as httpd:
        print(f"Offline AI 2 · http://127.0.0.1:{httpd.server_port}/", flush=True)
        httpd.serve_forever()
