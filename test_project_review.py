"""Approval and scope checks without contacting a model."""
import tempfile
import unittest
from pathlib import Path
from project_review import review, checked


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.file = self.root/'main.cpp'
        self.file.write_text('old\n')
        self.new = self.root/'src/new.cpp'
        self.batch = {self.file: ('old\n', 'new\n'), self.new: (None, 'created\n')}

    def test_denied(self):
        for answer in ('', 'n', 'no'):
            self.assertFalse(review(self.root, self.batch, lambda _: answer))
        self.assertEqual(self.file.read_text(), 'old\n')
        self.assertFalse(self.new.exists())
        self.assertFalse((self.root/'.ai').exists())

    def test_approved(self):
        self.assertEqual(review(self.root, self.batch, lambda _: 'y'), set(self.batch))
        self.assertEqual(self.new.read_text(), 'created\n')
        self.assertEqual(self.file.read_text(), 'new\n')
        log = self.root/'.ai/CHANGES.md'
        self.assertIn('+created', log.read_text())
        self.assertIn('-old', log.read_text())
        self.assertTrue((self.root/'.ai/PLAN.md').is_file())
        review(self.root, {self.file: ('new\n', 'again\n')}, lambda _: 'بله')
        self.assertIn('+again', log.read_text())
        self.assertIn('-old', log.read_text())

    def test_stale(self):
        self.file.write_text('external\n')
        with self.assertRaises(ValueError):
            review(self.root, self.batch, lambda _: 'yes')
        self.assertEqual(self.file.read_text(), 'external\n')
        self.assertFalse(self.new.exists())

    def test_scope(self):
        (self.root/'link').symlink_to(self.file)
        for name in ('link','../escape','.git/config','.env'):
            with self.assertRaises(ValueError):
                checked(self.root, self.root/name)


if __name__ == '__main__':
    unittest.main()
