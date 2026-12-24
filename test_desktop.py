"""Desktop protocol checks that need neither a model nor a window server."""

import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import desktop_io
import project_tools
from project_agents import context
from project_review import review
from project_search import project_sources
from project_work import Work

ROOT = Path(__file__).resolve().parent
REVIEW = "کد پیوست را بررسی کن و ایرادهای مهم را با نام فایل و شمارهٔ خط توضیح بده."


class DesktopTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source = self.root / "example.cpp"
        self.source.write_text("before")
        self.changes = {self.source: ("before", "after")}
        self.work = Work(self.root, self.root / "private")

    def apply(self, reply):
        events = io.StringIO()
        with (
            patch.object(desktop_io, "channel", events),
            patch("sys.stdin", io.StringIO(reply)),
            patch("desktop_io.secrets.token_hex", return_value="request-id"),
        ):
            result = review(self.root, self.changes, work=self.work)
        first = json.loads(events.getvalue().splitlines()[0])
        self.assertEqual(first["kind"], "approval")
        self.assertEqual(first["action"], "edit")
        self.assertIn("+after", first["text"])
        return result

    def test_denies_missing_mismatched_and_malformed_replies(self):
        for text in (
            "",
            "yes",
            "null",
            '{"yes":true,"token":"other"}',
            '{"yes":"true","token":"request-id"}',
            '{"yes":false,"token":"request-id"}',
        ):
            self.assertFalse(self.apply(text))
            self.assertEqual(self.source.read_text(), "before")
        self.assertFalse(self.work.keys())

    def test_approval_is_specific_to_one_preview(self):
        self.assertEqual(self.apply('{"yes":true,"token":"request-id"}'), {self.source})
        self.assertEqual(self.source.read_text(), "after")
        self.assertEqual(len(self.work.keys()), 1)

    def test_offline_desktop_memory(self):
        command = [ROOT / "ai", "--desktop", "--project", self.root, "--memory"]
        item = json.loads(subprocess.check_output(command))
        self.assertEqual(item["kind"], "result")
        self.assertIn("No project memory", item["text"])

    def test_inventory_recurses_safely_with_or_without_git(self):
        src = self.root / "src"
        src.mkdir()
        (src / "main.cpp").write_text("int main() {}")
        (self.root / "run").write_text("#!/bin/sh\necho hello\n")
        (src / ".gitignore").write_text("excluded.cpp\n")
        for name in ("excluded.cpp", ".env.cpp", "secrets.json", "credentials.local.json"):
            (src / name).write_text("sensitive")
        (src / "link.cpp").symlink_to(self.source)
        (src / "big.cpp").write_bytes(b"x" * (1024**2 + 1))
        (src / "binary.cpp").write_bytes(b"bin\x00data")
        (src / "key.txt").write_text("-----BEGIN PRIVATE KEY-----")
        (self.root / "build").mkdir()
        (self.root / "build" / "generated.cpp").write_text("generated")
        command = [ROOT / "ai", "--desktop", "--project", self.root, "--sources"]
        expected = ["example.cpp", "run", "src/main.cpp"]
        for git in (False, True):
            if git:
                subprocess.run(["git", "init", "-q", self.root], check=True)
            data = json.loads(subprocess.check_output(command))
            self.assertEqual(
                (data["kind"], data["files"], data["count"]), ("inventory", expected, 3)
            )
            self.assertEqual((self.root / ".git").exists(), git)
            text, _ = project_sources(self.root, self.work.store, REVIEW)
            self.assertNotIn("sensitive", text)
            self.assertNotIn("generated", text)
        nested = json.loads(subprocess.check_output(command[:-2] + [src, "--sources"]))
        self.assertEqual(nested["files"], ["main.cpp"])

    def test_broad_review_and_exact_path_are_bounded_without_embeddings(self):
        self.source.write_text("int main() {\n    return 17;\n}\n")
        (self.root / "main.cpp").write_text("int main() { return 0; }")
        for n in range(64):
            (self.root / f"module{n}.cpp").write_text(f"int run{n}();\n" * 100)
        with patch("project_search.encoder", side_effect=AssertionError):
            body, paths = project_sources(self.root, self.work.store, REVIEW)
            self.assertIn("main.cpp:1-1", paths)
            self.assertIn("module63.cpp", body)
            self.assertLessEqual(len(body), 11500)
            self.assertIn("1 | int main()", body)
            body, paths = project_sources(
                self.root, self.work.store, "فایل module63.cpp را اصلاح کن", numbered=False
            )
            self.assertTrue(paths[0].startswith("module63.cpp:"))
            self.assertIn("int run63();", body)
            self.assertNotIn("1 | ", body)

    def test_missing_encoder_still_supplies_relevant_code(self):
        self.source.write_text("void processSerialInput() { return; }\n" + "int n;\n" * 1700)
        with patch("project_search.rerank", side_effect=ValueError("incomplete model")) as rank:
            body, paths = project_sources(self.root, self.work.store, "serial input")
            rank.assert_called_once()
            self.assertIn("processSerialInput", body)
            self.assertTrue(paths[0].startswith("example.cpp:1-"))

    def test_model_receives_fresh_code_in_place_of_no_files_message(self):
        class FakeCoder:
            abs_fnames = set()
            main_model = SimpleNamespace(token_count=lambda s: len(s))
            edit_format = "ask"

            def get_read_only_files_content(self):
                return ""

            def get_chat_files_messages(self):
                return "manual" if self.abs_fnames else "no files"

            def run_one(self, message, preproc):
                return self.get_chat_files_messages()

        modules = {
            "aider.coders.base_coder": SimpleNamespace(Coder=FakeCoder),
            "aider.commands": SimpleNamespace(Commands=type("Commands", (), {})),
        }
        events = io.StringIO()
        with (
            patch.dict(sys.modules, modules),
            patch.object(desktop_io, "channel", events),
            patch("project_tools.web_context", return_value=""),
        ):
            project_tools.enable(self.work, None, "code", None, True)
            coder = FakeCoder()
            self.assertIn("1 | before", coder.run_one(REVIEW, False)[0]["content"])
            self.assertEqual(coder.get_chat_files_messages(), "no files")
            self.source.write_text("after")
            self.assertIn("1 | after", coder.run_one(REVIEW, False)[0]["content"])
            coder.abs_fnames = {str(self.source)}
            self.assertEqual(coder.run_one(REVIEW, False), "manual")
        rows = [json.loads(row) for row in events.getvalue().splitlines()]
        self.assertEqual(rows[0]["files"], ["example.cpp:1-1"])
        self.assertEqual(rows[-1]["files"], ["example.cpp"])
        self.assertNotIn("before", events.getvalue())

    def test_planner_respects_manual_selection_and_opt_out(self):
        (self.root / "second.py").write_text("def helper(): pass")
        self.assertIn("helper()", context(self.work, REVIEW, None, auto_sources=True))
        self.assertNotIn("helper()", context(self.work, REVIEW, None, auto_sources=False))
        one = context(self.work, REVIEW, None, auto_sources=True, files=[str(self.source)])
        self.assertIn("before", one)
        self.assertNotIn("helper()", one)
        self.source.unlink()
        (self.root / "second.py").unlink()
        self.assertEqual(project_sources(self.root, self.work.store, REVIEW), ("", []))

    def test_import_only_pinned_contents(self):
        import hashlib

        install = self.root / "engine"
        install.mkdir()
        (install / "examples").mkdir()
        (install / "examples/work.md").touch()
        shutil.copy(ROOT / "install.py", install)
        (install / "downloads.json").write_text(
            json.dumps([[], ["models/toy.gguf", "", 4, hashlib.sha256(b"test").hexdigest()]])
        )
        shutil.copy(ROOT / "embedding.json", install)
        local = self.root / "toy.gguf"
        local.write_bytes(b"fail")
        command = [install / "install.py", "--from-dir", self.root]
        self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
        self.assertFalse((install / "models/toy.gguf").exists())
        local.write_bytes(b"test")
        subprocess.run(command, check=True)
        self.assertEqual((install / "models/toy.gguf").read_bytes(), local.read_bytes())
        self.assertNotEqual((install / "models/toy.gguf").stat().st_ino, local.stat().st_ino)
