"""Desktop protocol checks that need neither a model nor a window server."""

import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import desktop_io
from project_review import review
from project_work import Work

ROOT = Path(__file__).resolve().parent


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
