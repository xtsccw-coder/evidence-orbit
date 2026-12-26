"""Search and reuse previous local reports without sending network requests."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from scripts import history
from scripts.form_view import fit_window

INK, DIM, ACCENT = "#1c2f31", "#5b6c6a", "#1f6b5c"
PAPER, RULE = "#fffefa", "#dde2d8"


class HistoryDialog:
    def __init__(self, app, open_file):
        self.app, self.open_file = app, open_file
        self.items = {}
        self.search_text = {}
        self.scanning = True
        self.pending = queue.Queue()
        self.stop = threading.Event()
        w = self.window = tk.Toplevel(app.root)
        w.title("历史简报 · 证据轨道")
        w.configure(bg=PAPER)
        w.transient(app.root)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda _: self.close())
        frame = tk.Frame(w, padx=24, pady=18, bg=PAPER)
        frame.pack(fill="both", expand=True)
        app.label(frame, "历史简报", 15, INK, True).pack(anchor="w")
        app.label(frame, "按话题或日期查找，双击打开。查更新时可以先修改话题，再开始检索。", 10, DIM).pack(
            anchor="w", pady=(4, 12)
        )
        self.term = tk.StringVar(w)
        search = tk.Frame(frame, bg=PAPER)
        search.pack(fill="x", pady=(0, 12))
        app.label(search, "查找", 10, DIM).pack(side="left", padx=(0, 10))
        entry = ttk.Entry(search, textvariable=self.term, font=app.input.cget("font"))
        entry.pack(side="left", fill="x", expand=True)
        entry.focus_set()
        entry.bind("<Return>", lambda _: self.open())
        row = tk.Frame(frame, bg=PAPER, highlightbackground=RULE, highlightthickness=1)
        style = ttk.Style(w)
        style.configure(
            "History.Treeview",
            rowheight=max(36, round(w.winfo_fpixels("0.32i"))),
            font=app.hint.cget("font"),
            foreground=INK,
            background=PAPER,
            fieldbackground=PAPER,
            bordercolor=PAPER,
            lightcolor=PAPER,
            darkcolor=PAPER,
        )
        style.map(
            "History.Treeview", background=[("selected", "#dcece3")], foreground=[("selected", "#124c41")]
        )
        self.tree = ttk.Treeview(
            row,
            columns=("topic", "date", "size"),
            style="History.Treeview",
            show="headings",
            selectmode="browse",
            height=8,
        )
        font = tkfont.Font(root=w, font=app.hint.cget("font"))
        date_width = max(166, font.measure("2000-12-31 23:59") + 20)
        count_width = max(54, font.measure("条数") + 20)
        for col, label, width in (
            ("topic", "话题", round(275 * app.scale)),
            ("date", "生成时间", date_width),
            ("size", "条数", count_width),
        ):
            self.tree.heading(col, text=label, anchor="w")
            self.tree.column(
                col, width=width, minwidth=80 if col == "topic" else width, stretch=col == "topic", anchor="w"
            )
        scroll = ttk.Scrollbar(row, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.open() if self.tree.identify_row(e.y) else None)
        self.tree.bind("<Return>", lambda _: self.open())
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.describe())
        self.info = app.label(frame, "正在读取本机简报…", 10, DIM)
        bottom = tk.Frame(frame, bg=PAPER)
        bottom.pack(side="bottom", fill="x")
        self.info.pack(side="bottom", anchor="w", pady=(10, 12))
        row.pack(fill="both", expand=True)
        app.button(bottom, "打开文件夹", lambda: open_file(app.folder), False, quiet=True).pack(side="left")
        self.read = app.button(bottom, "打开简报", self.open, True)
        self.read.pack(side="right")
        self.follow = app.button(bottom, "用这些话题查更新", self.follow_up, False)
        self.follow.pack(side="right", padx=8)
        self.read.configure(state="disabled")
        self.follow.configure(state="disabled")
        self.term.trace_add("write", lambda *_: self.render())
        fit_window(w)
        self.info.configure(wraplength=max(180, w.winfo_reqwidth() - 60))
        self.timer = w.after(50, self.poll)
        w.grab_set()
        threading.Thread(target=self.scan, daemon=True).start()

    def scan(self):
        try:
            for report in history.reports(self.app.folder, summaries_only=True):
                if self.stop.is_set():
                    return
                self.pending.put(report)
        except OSError:
            self.pending.put("读取文件夹失败，请检查权限。")
        finally:
            self.pending.put(None)

    def poll(self):
        term = self.term.get().strip().casefold()
        first = None
        for _ in range(200):
            try:
                report = self.pending.get_nowait()
            except queue.Empty:
                break
            if isinstance(report, str):
                self.scanning = False
                self.info.configure(text=report)
                return
            if report is None:
                self.scanning = False
                break
            key = report.path.name
            title = "、".join(report.topics)
            self.items[key] = report
            self.search_text[key] = (title + " " + report.when).casefold()
            self.tree.insert("", "end", iid=key, values=(title, report.when, report.count))
            if term not in self.search_text[key]:
                self.tree.detach(key)
            elif first is None:
                first = key
        if first and not self.selected():
            self.select(first)
        if first or not self.scanning:
            self.describe()
        if self.scanning:
            self.timer = self.window.after(15 if not self.pending.empty() else 60, self.poll)

    def selected(self):
        selected = self.tree.selection()
        return self.items.get(selected[0]) if selected else None

    def select(self, key):
        self.tree.selection_set(key)
        self.tree.focus(key)
        self.tree.see(key)

    def render(self):
        prior = self.selected()
        term = self.term.get().strip().casefold()
        rows = [key for key, text in self.search_text.items() if term in text]
        # Reattach existing rows in newest-first order instead of rebuilding every item.
        self.tree.set_children("", *rows)
        if rows:
            self.select(prior.path.name if prior and prior.path.name in rows else rows[0])
        else:
            self.tree.selection_set(())
            self.tree.focus("")
        self.describe()

    def describe(self):
        r = self.selected()
        self.follow.configure(state="normal" if r and not self.app.running else "disabled")
        self.read.configure(state="normal" if r else "disabled")
        if r:
            label = f"{'、'.join(r.topics)}   ·   近 {r.days} 天" + ("   ·   有摘要" if r.ai else "")
            self.info.configure(text=label[:90])
        elif self.scanning:
            self.info.configure(text="正在读取本机简报…")
        else:
            self.info.configure(
                text="没有匹配的简报，换个关键词试试。" if self.items else "还没有可显示的简报。"
            )

    def open(self):
        r = self.selected()
        if r:
            if r.path.is_file() and not r.path.is_symlink():
                self.open_file(r.path)
            else:
                self.info.configure(text="文件已移动，请重新打开历史简报。")

    def follow_up(self):
        r = self.selected()
        if r and not self.app.running:
            report = history.inspect(r.path)
            if not report:
                self.info.configure(text="文件已移动或无法读取，请重新打开历史简报。")
                return
            if (report.topics, report.days, report.count, report.ai) != (r.topics, r.days, r.count, r.ai):
                self.info.configure(text="简报内容已更改，请重新打开历史简报。")
                return
            self.close()
            self.app.follow_up(report)

    def close(self):
        self.stop.set()
        self.window.after_cancel(self.timer)
        self.window.destroy()
