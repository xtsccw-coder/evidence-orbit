"""Exercise the actual Windows history list without network or saved preferences."""
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import briefing, history


@unittest.skipUnless(sys.platform == "win32", "Requires a Windows Tk display")
class HistoryDialogTests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk

        from scripts.desktop_app import App
        from scripts.history_dialog import HistoryDialog

        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = App(self.root, self.folder)
        self.addCleanup(self.app.close)
        self.opened = []
        self.scan = patch.object(HistoryDialog, "scan")
        self.scan.start()
        self.addCleanup(self.scan.stop)
        self.dialog = HistoryDialog(self.app, self.opened.append)
        self.dialog.window.attributes("-alpha", 0)
        self.addCleanup(self.close_dialog)

    def close_dialog(self):
        if self.dialog.window.winfo_exists():
            self.dialog.close()

    def add(self, n, topic):
        path = self.folder / f"20260601-113000-{n:06d}.html"
        item = dict(title=topic, source="日报", url=f"https://example.org/{n}", date="2026-06-01")
        path.write_text(briefing.page({topic: [item]}, days=7), encoding="utf-8")
        self.dialog.pending.put(history.inspect(path))
        return path

    def wait_for(self, count):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            self.root.update()
            if len(self.dialog.items) == count:
                return
            time.sleep(0.005)
        self.fail(f"Expected {count} history entries")

    def test_filter_while_loading_never_reinserts_existing_rows(self):
        dialog = self.dialog
        dialog.term.set("茶园")
        with patch.object(dialog.tree, "insert", wraps=dialog.tree.insert) as insert:
            self.add(3, "博物馆")
            second = self.add(2, "茶园")
            self.wait_for(2)
            self.assertEqual(dialog.tree.get_children(), (second.name,))
            self.add(1, "茶园日报")
            dialog.pending.put(None)
            self.wait_for(3)
            self.assertEqual(dialog.selected().path, second)
            dialog.term.set("无结果")
            self.assertIsNone(dialog.selected())
            self.assertEqual(str(dialog.follow["state"]), "disabled")
            dialog.open()
            self.assertFalse(self.opened)
            dialog.term.set("2026-06")
            self.assertEqual(len(dialog.tree.get_children()), 3)
            self.assertEqual(insert.call_count, 3)
            dialog.term.set("茶园日报")
            dialog.follow_up()
            self.root.update_idletasks()
            self.assertEqual(self.app.baseline.topics, ("茶园日报",))
            self.assertTrue(self.app.baseline.keys)

    def test_moved_report_cannot_be_used_as_a_baseline(self):
        path = self.add(1, "城市骑行")
        self.dialog.pending.put(None)
        self.wait_for(1)
        path.unlink()
        self.dialog.follow_up()
        self.assertIsNone(self.app.baseline)
        self.assertTrue(self.dialog.window.winfo_exists())
        self.assertIn("移动", self.dialog.info["text"])
