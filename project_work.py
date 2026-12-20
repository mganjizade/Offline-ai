"""Per-directory and per-branch plans and safe undo for approved text edits."""

import fcntl
import hashlib
import json
import re
from contextlib import contextmanager
from datetime import datetime

from project_memory import branch, brief
from project_review import checked, review, save, snapshot


def digest(text):
    return None if text is None else hashlib.sha256(text.encode()).hexdigest()


class Work:
    def __init__(self, root, history):
        self.root = root
        self.branch = branch(root)
        self.cycle = None
        self.store = history / hashlib.sha256(self.branch.encode()).hexdigest()
        self.plan = self.store / "tasks.json"
        self.backups = self.store / "checkpoints"

    def guard(self):
        if branch(self.root) != self.branch:
            raise ValueError("Branch changed. Restart ai before continuing.")

    @contextmanager
    def lock(self):
        self.guard()
        self.store.mkdir(parents=True, mode=0o700, exist_ok=True)
        with (self.store / "work.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def tasks(self):
        self.guard()
        if not self.plan.exists():
            return []
        rows = json.loads(self.plan.read_text())
        if not isinstance(rows, list) or not all(
            isinstance(row, dict)
            and isinstance(row.get("text"), str)
            and isinstance(row.get("done"), bool)
            for row in rows
        ):
            raise ValueError("Invalid saved task list")
        return rows

    @staticmethod
    def show(rows):
        return (
            "\n".join(
                f"{n}. [{'x' if row['done'] else ' '}] {row['text']}"
                for n, row in enumerate(rows, 1)
            )
            or "No tasks. Use /plan GOAL or /task TEXT."
        )

    def pending(self):
        return next((row["text"] for row in self.tasks() if not row["done"]), "")

    def update(self, action, arg, expected=None):
        with self.lock():
            rows = self.tasks()
            if expected is not None and rows != expected:
                raise ValueError("Task list changed during review. Please retry.")
            if action in ("replace", "add"):
                items = arg if action == "replace" else [arg]
                if not items or any(not isinstance(s, str) or not brief(s) for s in items):
                    raise ValueError("Provide nonempty task text.")
                if action == "replace":
                    rows = []
                rows.extend(dict(text=brief(s, 350), done=False) for s in items)
            elif action in ("done", "reopen"):
                if not arg.isdecimal() or not 1 <= int(arg) <= len(rows):
                    raise ValueError("Specify a valid task number from /tasks.")
                rows[int(arg) - 1]["done"] = action == "done"
            else:
                raise ValueError("Unknown task action")
            save(self.plan, json.dumps(rows, ensure_ascii=False, indent=2))
            return self.show(rows)

    def checkpoint(self, changes):
        """Must complete before any change to the user's files."""
        self.guard()
        self.backups.mkdir(parents=True, mode=0o700, exist_ok=True)
        key = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        contents = {
            str(path.relative_to(self.root)): [before, digest(after)]
            for path, (before, after) in changes.items()
        }
        save(self.backups / (key + ".json"), json.dumps(contents, ensure_ascii=False))
        print(f"Checkpoint: {key}", flush=True)
        return key

    def keys(self):
        self.guard()
        return sorted(
            (
                p.stem
                for p in self.backups.glob("*.json")
                if re.fullmatch(r"\d{8}-\d{6}-\d{6}", p.stem)
            ),
            reverse=True,
        )

    def checkpoints(self):
        return "\n".join(self.keys()[:20]) or "No checkpoints yet."

    def rollback(self, key="", confirm=input):
        keys = self.keys()
        if not key and keys:
            key = keys[0]
        if key not in keys:
            raise ValueError("Unknown checkpoint. See /checkpoints.")
        changes = {}
        data = json.loads((self.backups / (key + ".json")).read_text())
        for name, (old, expected) in data.items():
            path = checked(self.root, self.root / name)
            if ".ai" in path.relative_to(self.root).parts:
                raise ValueError("Cannot restore .ai state")
            current = snapshot(path)
            if current == old:
                continue  # Already restored, or a previous write stopped before this file.
            if digest(current) != expected:
                raise ValueError(f"Rollback blocked. {name} has changed since that edit.")
            changes[path] = current, old
        # The reverse patch also gets a checkpoint, so undo is itself reversible.
        return review(self.root, changes, confirm, work=self, action="Rollback " + key)
