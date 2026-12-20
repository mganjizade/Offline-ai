"""Offline regression tests for project handoffs and their CLI."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from project_memory import Memory, brief


class MemoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.history = self.root / 'private'
        self.src = self.root / 'main.cpp'
        self.src.write_text('int x;\n')
        self.git('init', '-q', '-b', 'main')
        self.mem = Memory(self.root, self.history)

    def git(self, *args):
        subprocess.run(['git', *args], cwd=self.root, check=True, capture_output=True)

    def reload(self):
        return Memory(self.root, self.history)

    def test_auto_resume_and_isolation(self):
        self.mem.request = 'implement feature'
        self.mem.edit({self.src}, 'applied')
        self.mem.tested(True)
        self.mem.turn('what did you do?', 'changed the entry point')
        self.mem.pin('next', 'test on hardware')
        for expected in ('main.cpp', 'implement feature', 'PASS', 'changed the entry point',
                         'test on hardware'):
            self.assertIn(expected, self.reload().describe())
        self.assertEqual(self.mem.path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(Memory(self.root, self.root/'elsewhere').describe())
        self.git('switch', '--orphan', 'other')
        self.assertFalse(self.reload().describe())
        with self.assertRaises(ValueError):
            self.mem.turn('this belongs elsewhere', 'ignored')
        self.git('symbolic-ref', 'HEAD', 'refs/heads/main')
        self.assertIn('test on hardware', self.reload().describe())

    def test_approval_is_distinct_from_proposed_work(self):
        self.mem.edit(set(), 'declined')
        self.assertNotIn('edit', self.mem.load())
        self.mem.edit({self.src}, 'applied')
        self.mem.tested(False)
        self.mem.edit(set(), 'declined')
        summary = self.reload().describe()
        for text in ['main.cpp', 'declined', 'FAIL']:
            self.assertIn(text, summary)
        self.mem.edit({self.src}, 'applied')
        self.assertNotIn('FAIL', self.reload().describe())

    def test_drift(self):
        self.mem.edit({self.src}, 'applied')
        self.assertNotIn('هشدار', self.reload().describe())
        self.src.write_text('int y;\n')
        self.assertIn('هشدار', self.reload().describe())
        self.git('-c','user.name=Test','-c','user.email=test@localhost',
                 'commit','--allow-empty','-qm','new head')
        self.assertIn('HEAD', self.reload().describe())
        self.src.unlink()
        self.assertIn('هشدار', self.reload().describe())

    def test_offline_project_without_git(self):
        isolated = Path(tempfile.mkdtemp(dir=self.root))
        # Isolate this folder from the parent test repository.
        from unittest.mock import patch
        with patch.dict('os.environ', {'GIT_CEILING_DIRECTORIES': str(self.root)}):
            mem = Memory(isolated, self.history)
            self.assertEqual(mem.branch, '(no Git)')
            mem.turn('Where are we?', 'waiting for review')
            self.assertIn('waiting for review', Memory(isolated, self.history).describe())
            self.assertFalse(self.mem.describe())

    def test_recorded_result_follows_stale_reply(self):
        self.mem.turn('status?', 'PASS')
        self.mem.tested(False)
        self.mem.pin('next', 'investigate')
        text = self.reload().describe()
        self.assertLess(text.index('PASS'), text.index('FAIL'))
        self.assertTrue(text.endswith('investigate'))

    def test_bounded_summary(self):
        self.assertEqual(brief('before ```cpp\nsecret\n``` after'), 'before after')
        self.assertEqual(brief('<think>test</think>hello<<<<<<< SEARCH\npatch'), 'hello')
        for n in range(6):
            self.mem.turn(f'turn-{n} ' + 'x'*900, 'y'*1200)
            self.mem.pin('remember', f'pin-{n} ' + 'z'*300)
        state = self.reload().load()
        self.assertEqual(len(state['notes']), 4)
        self.assertEqual(len(state['turns']), 2)
        self.assertNotIn('turn-3', self.mem.describe())
        self.assertLess(len(self.mem.describe()), 2300)

    def test_multiple_clients_and_clear(self):
        second = self.reload()
        self.mem.pin('remember', 'Qt 6')
        second.pin('next', 'compile')
        self.assertIn('Qt 6', self.mem.describe())
        self.mem.pin('next', '-')
        self.assertNotIn('compile', second.describe())
        self.mem.clear()
        self.assertEqual(second.describe(), '')
        self.assertFalse(self.mem.path.exists())

    def test_corrupt_summary_is_not_overwritten(self):
        self.mem.pin('remember','one')
        self.mem.path.write_text('{broken')
        with self.assertRaises(json.JSONDecodeError):
            self.mem.pin('next','two')
        self.assertEqual(self.mem.path.read_text(), '{broken')

    def test_inspect_without_server_or_model(self):
        ai = Path(__file__).resolve().with_name('ai')
        result = subprocess.run([ai, '--project', self.root, '--memory'],
                                check=True, capture_output=True, text=True)
        self.assertIn('No project memory', result.stdout)
        self.assertFalse((self.root/'.ai').exists())


if __name__ == '__main__':
    unittest.main()
