import os
import tempfile
import unittest
from pathlib import Path
from ptgtp.core import prepare, ProcessingCancelled


class ProcessingTests(unittest.TestCase):
    def test_multiple_sources_and_progress(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a, b = root / "a.txt", root / "b.txt"
            a.write_text("A", encoding="utf-8")
            b.write_text("B", encoding="utf-8")
            events = []
            report = prepare([a, b, a], root / "data.jsonl",
                             progress=lambda done, total: events.append((done, total)))
            self.assertEqual(report["files"], 2)
            self.assertEqual(report["accepted"], 2)
            self.assertEqual(events, [(0, 2), (1, 2), (2, 2)])

    def test_cancel_removes_partial_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, out = root / "a.txt", root / "data.jsonl"
            source.write_text("A", encoding="utf-8")
            with self.assertRaises(ProcessingCancelled):
                prepare(source, out, cancelled=lambda: True)
            self.assertFalse(out.exists())
            self.assertEqual(source.read_text(encoding="utf-8"), "A")


class DesktopSmokeTest(unittest.TestCase):
    def test_window(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("extra desktop ausente")
        from ptgtp.gui import Window
        app = QApplication.instance() or QApplication([])
        window = Window()
        window.add_paths(["a.txt", "a.txt", "b.txt"])
        self.assertEqual(window.sources.count(), 2)
        self.assertTrue(window.privacy.isChecked())
        self.assertFalse(window.cancel.isEnabled())
        window.close()
