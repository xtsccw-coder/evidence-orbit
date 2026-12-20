"""Keep desktop forms accessible on short screens and at large font sizes."""

import tkinter as tk
from tkinter import ttk


def fit_window(window):
    """Reserve space for the taskbar and the window frame before showing a form."""
    window.update_idletasks()
    width = min(window.winfo_reqwidth(), window.winfo_screenwidth() - 32)
    height = min(window.winfo_reqheight(), window.winfo_screenheight() - 100)
    window.minsize(width, height)
    window.geometry(f"{width}x{height}")


class FormView(tk.Frame):
    """Only show a scrollbar when the form cannot fit at its natural height."""

    def __init__(self, parent, color):
        super().__init__(parent, bg=color)
        self.canvas = tk.Canvas(self, bg=color, highlightthickness=0, width=1, height=1)
        self.scroll = ttk.Scrollbar(self, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll.set)
        self.canvas.pack(fill="both", expand=True)
        self.content = tk.Frame(self.canvas, bg=color)
        self.item = self.canvas.create_window(0, 0, anchor="nw", window=self.content)
        self.canvas.bind("<Configure>", self.layout)
        self.content.bind("<Configure>", self.layout)
        window = self.winfo_toplevel()
        window.bind("<MouseWheel>", self.wheel, add="+")
        window.bind("<FocusIn>", self.reveal, add="+")

    def layout(self, event=None):
        height = self.content.winfo_reqheight()
        width = self.canvas.winfo_width()
        available = self.canvas.winfo_height()
        self.canvas.configure(
            width=self.content.winfo_reqwidth(), height=height, scrollregion=(0, 0, width, height)
        )
        self.canvas.itemconfigure(self.item, width=width, height=available if available > height else 0)
        if 1 < available < height:
            if not self.scroll.winfo_manager():
                self.scroll.pack(side="right", fill="y", before=self.canvas)
        else:
            self.scroll.pack_forget()
            self.canvas.yview_moveto(0)

    def wheel(self, event):
        if self.scroll.winfo_ismapped() and not isinstance(
            event.widget, (ttk.Combobox, tk.Text, ttk.Treeview)
        ):
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def reveal(self, event):
        # Tab navigation should bring the focused field into view.
        if not self.scroll.winfo_ismapped() or not str(event.widget).startswith(str(self.content) + "."):
            return
        y = event.widget.winfo_rooty() - self.canvas.winfo_rooty()
        bottom = y + event.widget.winfo_height() - self.canvas.winfo_height()
        if y < 0 or bottom > 0:
            offset = self.canvas.canvasy(0) + (y - 4 if y < 0 else bottom + 4)
            self.canvas.yview_moveto(offset / self.content.winfo_reqheight())

    def fit(self):
        window = self.winfo_toplevel()
        window.update_idletasks()
        self.layout()
        fit_window(window)
