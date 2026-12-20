"""Model-free coverage of planning, source retrieval, isolation and rollback."""

import subprocess
import tempfile
import unittest
from array import array
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from project_agents import plan, team
from project_review import review
from project_sandbox import run, stage
from project_search import search
from project_work import Work


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "source"
        self.root.mkdir()
        self.history = base / "private"
        self.file = self.root / "logic.cpp"
        self.file.write_bytes(b"int x;\r\n")
        self.created = self.root / "include/new.hpp"
        self.batch = {self.file: ("int x;\r\n", "int y;\n"), self.created: (None, "int z;")}
        self.git("init", "-q", "-b", "main")
        self.work = Work(self.root, self.history)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root)

    def apply(self):
        review(self.root, self.batch, lambda _: "yes", self.work)

    def test_round_trip_including_uncommitted_and_new_files(self):
        self.git("add", "logic.cpp")
        index = self.git("ls-files", "--stage")
        self.apply()
        self.assertEqual(len(self.work.keys()), 1)
        key = self.work.keys()[0]
        self.assertFalse(self.work.rollback(key, lambda _: "no"))
        self.assertEqual(self.file.read_bytes(), b"int y;\n")
        self.work.rollback(key, lambda _: "y")
        self.assertEqual(self.file.read_bytes(), b"int x;\r\n")
        self.assertFalse(self.created.exists())
        self.assertEqual(index, self.git("ls-files", "--stage"))
        self.assertIn("Rollback " + key, (self.root / ".ai/CHANGES.md").read_text())
        self.work.rollback(confirm=lambda _: "y")
        self.assertEqual(self.created.read_text(), "int z;")

    def test_rollback_preflights_every_path(self):
        self.apply()
        self.created.write_text("user edit")
        with self.assertRaises(ValueError):
            self.work.rollback(confirm=lambda _: "yes")
        self.assertEqual(self.file.read_text(), "int y;\n")
        self.assertEqual(self.created.read_text(), "user edit")
        with self.assertRaises(ValueError):
            self.work.rollback("../other", lambda _: "yes")

    def test_declined_and_failed_snapshot(self):
        review(self.root, self.batch, lambda _: "", self.work)
        self.assertFalse(self.work.keys())
        with patch.object(self.work, "checkpoint", side_effect=OSError("full")):
            with self.assertRaises(OSError):
                self.apply()
        self.assertEqual(self.file.read_bytes(), b"int x;\r\n")
        self.assertFalse(self.created.exists())

    def test_tasks_are_persistent_and_branch_specific(self):
        self.work.update("add", "test")
        self.work.update("add", "ship")
        self.work.update("done", "1")
        self.assertEqual(Work(self.root, self.history).pending(), "ship")
        self.work.update("reopen", "1")
        self.assertEqual(self.work.pending(), "test")
        with self.assertRaises(ValueError):
            self.work.update("done", "0")
        self.git("symbolic-ref", "HEAD", "refs/heads/other")
        self.assertFalse(Work(self.root, self.history).tasks())
        with self.assertRaises(ValueError):
            self.work.update("add", "wrong branch")

    @patch("project_agents.search", return_value="test")
    @patch("project_agents.chat", return_value='{"steps":["one","two"]}')
    def test_plan_requires_approval(self, chat, find):
        self.work.update("add", "old")
        plan(self.work, "goal", "code", None, lambda _: "n")
        self.assertEqual(self.work.pending(), "old")
        plan(self.work, "goal", "code", None, lambda _: "y")
        self.assertEqual(self.work.pending(), "one")

        def change(_):
            self.work.update("add", "concurrent")
            return "yes"

        with self.assertRaises(ValueError):
            plan(self.work, "goal", "code", None, change)
        chat.return_value = '{"steps":["incomplete"]}'
        with self.assertRaises(ValueError):
            plan(self.work, "goal", "code", None, lambda _: "y")
        self.assertEqual(len(self.work.tasks()), 3)

    @patch("project_agents.search", return_value="sources")
    @patch("project_agents.chat", side_effect=["review-1", "review-2", "summary"])
    def test_independent_reviews(self, chat, find):
        self.assertEqual(team(self.work, "goal", "code", None), "summary")
        self.assertNotIn("review-1", chat.call_args_list[1].args[2])
        for item in ["review-1", "review-2"]:
            self.assertIn(item, chat.call_args_list[2].args[2])

    def test_hidden_and_ignored_sources(self):
        (self.root / ".gitignore").write_text("ignored.cpp\n")
        for path in [".env", "credentials.json", "ignored.cpp", ".secret.cpp", "key.pem"]:
            (self.root / path).write_text("SECRET")
        (self.root / "bad.cpp").symlink_to(self.root / ".env")
        self.file.write_text("void processInput() {}")
        self.assertIn(
            "logic.cpp:1-1", search(self.root, self.history, "process input", semantic=False)
        )
        self.assertFalse(search(self.root, self.history, "SECRET", semantic=False))
        target = self.root.parent / "sandbox"
        stage(self.root, target)
        self.assertEqual(list(target.iterdir()), [target / "logic.cpp"])

    def test_docs_do_not_hide_source(self):
        for name in ("one.md", "two.md", "three.md"):
            (self.root / name).write_text("serial connection")
        self.file.write_text("void serialConnection() {}")
        result = search(self.root, self.history, "serial connection", 2, semantic=False)
        self.assertIn("logic.cpp", result)
        self.assertEqual(result.count(".md:"), 1)

    def test_embedding_cache_invalidation(self):
        calls = []

        @contextmanager
        def encoder(_):
            def encode(items):
                calls.extend(s for s in items if s.startswith("passage:"))
                return [array("f", [1, 0]) for s in items]

            yield encode

        model = self.root.parent / "test.gguf"
        model.write_bytes(b"x")
        with (
            patch("project_search.encoder", encoder),
            patch("project_search.json.loads", return_value=[str(model), "", 1, "digest"]),
        ):
            for _ in range(2):
                search(self.root, self.history, "سوال")
            self.assertEqual(len(calls), 1)
            self.file.write_text("int z;")
            self.assertIn("int z;", search(self.root, self.history, "سوال"))
            self.assertEqual(len(calls), 2)

    def test_no_host_execution_on_sandbox_failure(self):
        with patch("project_sandbox.subprocess.Popen", side_effect=OSError("not allowed")):
            with self.assertRaises((ValueError, OSError)):
                run(self.root, "echo fail > accidental")
        self.assertFalse((self.root / "accidental").exists())

    def test_offline_cli(self):
        ai = Path(__file__).resolve().with_name("ai")
        for arg in ["--checkpoints", "--tasks"]:
            subprocess.run([ai, "--project", self.root, arg], check=True, capture_output=True)
