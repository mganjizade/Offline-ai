"""Regression cases for interrupted writes and local project sessions."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from types import SimpleNamespace

from project_context import compact
from project_cycle import Cycle
from project_memory import Memory
from project_review import review, save, snapshot
from project_runtime import profile_for, select_model
from project_work import Work


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.root = home / "repo"
        self.root.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=self.root, check=True)
        self.work = Work(self.root, home / "private")
        self.memory = Memory(self.root, home / "private")
        self.a = self.root / "a"
        self.b = self.root / "b"
        self.a.write_bytes(b"dirty\r\n")
        self.a.chmod(0o750)
        self.changes = {self.a: ("dirty\r\n", "fixed"), self.b: (None, "new")}

    def apply(self, changes=None, answer="yes"):
        return review(self.root, changes or self.changes, lambda _: answer, work=self.work)

    def test_second_write_fails_restore_content_and_mode(self):
        def fail(path, content):
            if path == self.b:
                raise OSError("disk full")
            return save(path, content)

        with patch("project_review.save", fail), self.assertRaises(OSError):
            self.apply()
        self.assertEqual(self.a.read_bytes(), b"dirty\r\n")
        self.assertEqual(self.a.stat().st_mode & 0o777, 0o750)
        self.assertFalse(self.b.exists())
        self.assertFalse((self.root / ".ai/PLAN.md").exists())

    def test_log_write_fails_restores_plan_and_new_files(self):
        plan = self.root / ".ai/PLAN.md"
        save(plan, "existing")

        def fail(path, content):
            if path.name == "CHANGES.md":
                raise OSError("log failed")
            save(path, content)

        with patch("project_review.save", fail), self.assertRaises(OSError):
            self.apply()
        self.assertEqual(snapshot(plan), "existing")
        self.assertFalse(self.b.exists())
        self.assertEqual(snapshot(self.a), "dirty\r\n")

    def test_concurrent_change_not_clobbered(self):
        def fail(path, content):
            if path == self.b:
                self.a.write_text("external")
                raise OSError("failure")
            return save(path, content)

        with (
            patch("project_review.save", fail),
            self.assertRaisesRegex(OSError, "Incomplete recovery"),
        ):
            self.apply()
        self.assertEqual(snapshot(self.a), "external")

    def test_cycle_passes_after_repair(self):
        cycle = Cycle(self.work, 2, self.memory)
        test = Mock(side_effect=[(1, "bad output"), (0, "OK")])
        clear = Mock()

        def turn(msg):
            if msg is None:
                self.apply()
            else:
                self.assertIn("bad output", msg)
                self.apply({self.a: ("fixed", "repaired")})

        self.assertTrue(cycle.run(turn, test, clear))
        self.assertEqual(snapshot(self.a), "repaired")
        self.assertEqual(test.call_count, 2)
        clear.assert_not_called()
        self.assertIn("PASS", self.memory.describe())
        self.assertNotIn("bad output", (self.root / ".ai/TESTS.md").read_text())

    def test_cycle_exhaustion_restores_all_approved_edits(self):
        cycle = Cycle(self.work, 1)
        test = Mock(return_value=(1, "fail"))

        def turn(msg):
            if msg is None:
                self.apply()
            else:
                self.apply({self.a: ("fixed", "changed"), self.b: ("new", "again")})

        self.assertFalse(cycle.run(turn, test, Mock()))
        self.assertEqual(snapshot(self.a), "dirty\r\n")
        self.assertFalse(self.b.exists())
        self.assertEqual(test.call_count, 2)
        self.assertEqual(len(self.work.keys()), 3)
        self.assertIsNone(self.work.cycle)

    def test_rejected_repair_and_noop(self):
        test = Mock(return_value=(1, "failed"))
        cycle = Cycle(self.work, 3)
        self.assertIsNone(cycle.run(lambda _: self.apply(answer="n"), test, Mock()))
        test.assert_not_called()

        def turn(msg):
            if msg is None:
                self.apply()
            else:
                self.apply({self.a: ("fixed", "another")}, "n")

        self.assertFalse(Cycle(self.work, 3).run(turn, test, Mock()))
        self.assertEqual(test.call_count, 1)
        self.assertEqual(snapshot(self.a), "dirty\r\n")

    def test_test_runner_crash_restores_changes(self):
        with self.assertRaises(KeyboardInterrupt):
            Cycle(self.work, 2).run(
                lambda _: self.apply(), Mock(side_effect=KeyboardInterrupt), Mock()
            )
        self.assertEqual(snapshot(self.a), "dirty\r\n")
        self.assertIsNone(self.work.cycle)

    def test_test_modified_source_blocks_auto_undo(self):
        def test():
            self.a.write_text("manual edit")
            return 1, ""

        with self.assertRaisesRegex(ValueError, "outside the cycle"):
            Cycle(self.work, 1).run(lambda _: self.apply(), test, Mock())
        self.assertEqual(snapshot(self.a), "manual edit")
        self.assertEqual(snapshot(self.b), "new")

    def test_durable_decisions(self):
        for i in range(7):
            self.memory.decision(f"decision-{i}")
        self.memory.decision("decision-6")
        self.assertNotIn("decision-0", self.memory.describe())
        self.assertEqual(len(self.memory.decisions().splitlines()), 7)
        self.memory.forget_decision("4")
        self.assertNotIn("decision-3", self.memory.decisions())
        with self.assertRaises(ValueError):
            self.memory.forget_decision("0")
        self.memory.clear()
        self.assertFalse(self.memory.load())

    def test_compaction_preserves_current_request(self):
        question = dict(role="user", content="current " * 34)
        coder = SimpleNamespace(
            done_messages=[dict(role="user", content="old " * 200)] * 14,
            cur_messages=[dict(role="assistant", content="old answer"), question],
            io=Mock(),
            summarize_end=Mock(),
            main_model=SimpleNamespace(token_count=lambda msgs: len(str(msgs))),
        )
        self.assertTrue(compact(coder, pending=True, budget=600))
        self.assertEqual(coder.cur_messages, [question])
        self.assertLessEqual(len(str(coder.done_messages)), 600)
        self.assertIn("old answer", str(coder.done_messages))

    def test_profiles_and_routing(self):
        (self.root / "CMakeLists.txt").write_text("find_package(Qt6 COMPONENTS Gui)")
        self.assertEqual(profile_for(self.root, ""), "qt")
        self.assertEqual(profile_for(self.root, "Yocto driver"), "yocto")
        self.assertEqual(profile_for(self.root, "Qt", "kernel"), "kernel")
        models = ["code", "general", "nemotron", "code-uncensored"]
        self.assertEqual(select_model(models, "Explain this", True), "code")
        self.assertEqual(select_model(models, "خلاصه کن", False), "general")
        self.assertEqual(select_model(models, "Short question", False), "nemotron")
        self.assertEqual(select_model(["code-uncensored", "general"], "fix", True), "general")

    def test_cli_shortcut_and_guards(self):
        ai = Path(__file__).resolve().with_name("ai")
        self.assertEqual(subprocess.call([ai, self.root, "--tasks"]), 0)
        result = subprocess.run([ai, self.root, "--auto-fix", "1"], capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--test", result.stderr)

    def test_write_raises_after_replacement(self):
        def late_failure(path, value):
            save(path, value)
            if path == self.b:
                raise OSError("failure after replace")

        with patch("project_review.save", late_failure), self.assertRaises(OSError):
            self.apply()
        self.assertEqual(snapshot(self.a), "dirty\r\n")
        self.assertFalse(self.b.exists())

    def test_timeout_does_not_send_another_request(self):
        turn = Mock(side_effect=lambda _: self.apply())
        clear = Mock()
        outcome = Cycle(self.work, 3).run(turn, lambda: (124, "timeout"), clear)
        self.assertFalse(outcome)
        turn.assert_called_once_with(None)
        clear.assert_called_once()
        self.assertEqual(snapshot(self.a), "dirty\r\n")

    def test_diagnostics_bounded(self):
        messages = []

        def turn(msg):
            if msg is None:
                self.apply()
            else:
                messages.append(msg)

        self.assertFalse(
            Cycle(self.work, 1).run(turn, lambda: (1, "SECRET" + "x" * 6000 + "end"), Mock())
        )
        self.assertLess(len(messages[0]), 3500)
        self.assertTrue(messages[0].endswith("end"))
        self.assertNotIn("SECRET", messages[0])

    def test_branch_decision_isolation(self):
        self.memory.decision("Only main")
        subprocess.run(
            ["git", "symbolic-ref", "HEAD", "refs/heads/topic"], cwd=self.root, check=True
        )
        with self.assertRaises(ValueError):
            self.memory.decisions()
        with self.assertRaises(ValueError):
            self.memory.decision("Wrong branch")
        self.assertNotIn("Only main", Memory(self.root, self.memory.path.parent).decisions())
