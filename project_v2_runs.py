"""Private per-branch checkpoints, short-lived leases and non-replayable grants."""

import hashlib
import fcntl
import json
import secrets
import time
from contextlib import closing, contextmanager


def key(name, arg):
    return hashlib.sha256((name + "\0" + arg.strip()).encode()).hexdigest()


def prepare(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,thread TEXT,updated REAL,state TEXT,data TEXT)"
    )
    db.execute("CREATE TABLE IF NOT EXISTS notes(thread TEXT PRIMARY KEY,body TEXT)")


def listing(mem):
    with closing(mem.db()) as db:
        return [
            dict(id=i, phase=s, step=d["step"], goal=d["goal"][:120], tool=d.get("tool", ""))
            for i, s, data in db.execute(
                "SELECT id,state,data FROM runs WHERE thread=? ORDER BY updated DESC LIMIT 20",
                (mem.thread,),
            )
            for d in [json.loads(data)]
        ]


class Run:
    def __init__(self, a, goal):
        self.agent = a
        self.mem = a.memory
        self.id = secrets.token_hex(10)
        self.phase = "plan"
        self.data = dict(
            goal=goal,
            step=0,
            steps=a.steps,
            deadline=time.time() + 1800,
            model=str(getattr(a.model, "model", "")),
            engine=str(getattr(a.model, "engine", "")),
            offline=a.offline,
            seen=[],
            web_count=0,
            records=[],
            sources=[],
            previous=[],
            checklist="",
        )

    @contextmanager
    def lease(self, resume):
        if not self.mem:
            if resume:
                raise ValueError("برای ادامه، حافظه باید فعال باشد.")
            yield
            return
        with closing(self.mem.db()) as db:
            if resume:
                row = db.execute(
                    "SELECT id,state,data FROM runs WHERE thread=? AND (?='' OR id=?) ORDER BY updated DESC LIMIT 1",
                    (self.mem.thread, resume[1], resume[1]),
                ).fetchone()
                if not row:
                    raise ValueError("کار ناتمامی برای این گفتگو پیدا نشد.")
                self.id = row[0]
            with (self.mem.path.parent / ("run-" + self.id + ".lock")).open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ValueError("این اجرا هنوز فعال است.")
                if resume:
                    row = db.execute(
                        "SELECT state,data FROM runs WHERE thread=? AND id=?",
                        (self.mem.thread, self.id),
                    ).fetchone()
                    if not row:
                        raise ValueError("اجرا پایان یافته است.")
                    self.phase, raw = row
                    self.data = json.loads(raw)
                    if self.phase in ("executing", "denied", "uncertain"):
                        raise ValueError(
                            "وضعیت اقدام را ابتدا بررسی کنید. برای جلوگیری از تکرار، این اجرا قابل ادامه نیست."
                        )
                    self.check()
                try:
                    yield
                finally:
                    if not db.execute("SELECT 1 FROM runs WHERE id=?", (self.id,)).fetchone():
                        (self.mem.path.parent / ("run-" + self.id + ".lock")).unlink(
                            missing_ok=True
                        )

    def check(self):
        if time.time() > self.data["deadline"]:
            raise TimeoutError("مهلت ۳۰ دقیقه‌ای اجرا پایان یافته است.")
        self.agent.work.guard()

    def save(self, phase, **fields):
        self.phase = phase
        a = self.agent
        self.data.update(
            fields,
            files=a.files,
            web_count=a.web_count,
            checklist=a.checklist,
            records=a.records,
            sources=a.sources,
            previous=a.previous,
        )
        if self.mem:
            with closing(self.mem.db()) as db, db:
                db.execute("DELETE FROM runs WHERE updated<?", (time.time() - 86400,))
                db.execute(
                    "INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?)",
                    (
                        self.id,
                        self.mem.thread,
                        time.time(),
                        phase,
                        json.dumps(self.data, ensure_ascii=False),
                    ),
                )

    def delete(self):
        if self.mem:
            with closing(self.mem.db()) as db, db:
                db.execute("DELETE FROM runs WHERE id=? AND thread=?", (self.id, self.mem.thread))
