"""Exercise actual Tk font metrics without touching user settings or network services."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


@unittest.skipUnless(sys.platform == "win32", "Windows desktop scaling")
class DesktopLayoutTests(unittest.TestCase):
    def test_short_screen(self):
        import tkinter as tk
        from tkinter import font as tkfont

        from scripts.desktop_app import App
        from scripts.history_dialog import HistoryDialog
        from scripts.model_dialog import ModelDialog

        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(tk.Misc, "winfo_screenheight", return_value=768),
            patch.object(tk.Misc, "winfo_screenwidth", return_value=1366),
            patch("scripts.ai.magpie_address", return_value="http://127.0.0.1:10000/v1"),
            patch("scripts.ai.models", return_value=["example"]),
        ):
            for scale in (1.0, 1.25, 1.5, 2.0):
                with self.subTest(scale=scale):
                    root = tk.Tk()
                    root.attributes("-alpha", 0)
                    root.tk.call("tk", "scaling", scale * 96 / 72)
                    app = App(root, Path(folder))
                    try:
                        root.update()
                        self.assert_visible(root, app.run_button)
                        app.expand()
                        root.update()
                        self.assert_visible(root, app.run_button)
                        app.form.canvas.yview_moveto(1)
                        root.update()
                        self.assert_visible(app.form.canvas, app.settings)
                        history = HistoryDialog(app, lambda _: None)
                        history.window.attributes("-alpha", 0)
                        try:
                            root.update()
                            self.assert_visible(history.window, history.follow)
                            font = tkfont.Font(root=root, font=app.hint.cget("font"))
                            self.assertGreater(
                                history.tree.column("date", "width"), font.measure("2026-12-21 01:12")
                            )
                        finally:
                            history.close()
                        model = ModelDialog(app)
                        model.window.attributes("-alpha", 0)
                        try:
                            root.update()
                            self.assert_visible(model.window, model.apply)
                            model.form.canvas.yview_moveto(1)
                            root.update()
                            self.assert_visible(model.form.canvas, model.status)
                        finally:
                            model.close()
                    finally:
                        app.close()

    def assert_visible(self, container, widget):
        self.assertTrue(widget.winfo_ismapped())
        self.assertLessEqual(container.winfo_height(), 768 - 100)
        top = widget.winfo_rooty() - container.winfo_rooty()
        self.assertGreaterEqual(top, 0)
        self.assertLessEqual(top + widget.winfo_height(), container.winfo_height())
