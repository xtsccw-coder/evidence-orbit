"""Search and reuse previous local reports without sending network requests."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import ttk

from scripts import history


class HistoryDialog:
    def __init__(self, app, open_file):
        self.app, self.open_file = app, open_file
        self.items = {}
        self.pending = queue.Queue()
        self.stop = threading.Event()
        w = self.window = tk.Toplevel(app.root)
        w.title("历史简报 · 证据轨道")
        w.configure(bg="white")
        w.transient(app.root)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda _: self.close())
        frame = tk.Frame(w, padx=20, pady=16, bg="white")
        frame.pack(fill="both", expand=True)
        app.label(frame, "历史简报", 15, "#172f34", True).pack(anchor="w")
        app.label(
            frame, "按话题或日期查找，双击打开。查更新时可以先修改话题，再开始检索。", 10, "#52686d"
        ).pack(anchor="w", pady=(5, 10))
        self.term = tk.StringVar(w)
        entry = ttk.Entry(frame, textvariable=self.term, font=app.input.cget("font"))
        entry.pack(fill="x", pady=(0, 12))
        entry.focus_set()
        entry.bind("<Return>", lambda _: self.open())
        row = tk.Frame(frame, bg="white")
        row.pack(fill="both", expand=True)
        style = ttk.Style(w)
        style.configure(
            "History.Treeview",
            rowheight=max(36, round(w.winfo_fpixels("0.32i"))),
            font=app.hint.cget("font"),
            foreground="#172f34",
            background="white",
            fieldbackground="white",
        )
        style.map(
            "History.Treeview", background=[("selected", "#d7efe8")], foreground=[("selected", "#064a42")]
        )
        self.tree = ttk.Treeview(
            row,
            columns=("topic", "date", "size"),
            style="History.Treeview",
            show="headings",
            selectmode="browse",
            height=8,
        )
        for col, label, width in (("topic", "话题", 275), ("date", "生成时间", 166), ("size", "条数", 54)):
            self.tree.heading(col, text=label, anchor="w")
            self.tree.column(col, width=width, stretch=col == "topic", anchor="w")
        scroll = ttk.Scrollbar(row, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.open() if self.tree.identify_row(e.y) else None)
        self.tree.bind("<Return>", lambda _: self.open())
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.describe())
        self.info = app.label(frame, "正在读取本机简报…", 10, "#52686d")
        self.info.pack(anchor="w", pady=10)
        bottom = tk.Frame(frame, bg="white")
        bottom.pack(fill="x")
        app.button(bottom, "打开文件夹", lambda: open_file(app.folder), False).pack(side="left")
        self.read = app.button(bottom, "打开简报", self.open, True)
        self.read.pack(side="right")
        self.follow = app.button(bottom, "用这些话题查更新", self.follow_up, False)
        self.follow.pack(side="right", padx=8)
        self.read.configure(state="disabled")
        self.follow.configure(state="disabled")
        self.term.trace_add("write", lambda *_: self.render())
        self.timer = w.after(50, self.poll)
        w.grab_set()
        threading.Thread(target=self.scan, daemon=True).start()

    def scan(self):
        try:
            for report in history.reports(self.app.folder):
                if self.stop.is_set():
                    return
                self.pending.put(report)
        except OSError:
            self.pending.put("读取文件夹失败，请检查权限。")
        finally:
            self.pending.put(None)

    def poll(self):
        changed = False
        for _ in range(100):
            try:
                report = self.pending.get_nowait()
            except queue.Empty:
                break
            if isinstance(report, str):
                self.info.configure(text=report)
                return
            if report is None:
                self.render()
                return
            self.items[report.path.name] = report
            changed = True
        if changed:
            self.render()
        self.timer = self.window.after(80, self.poll)

    def selected(self):
        selected = self.tree.selection()
        return self.items.get(selected[0]) if selected else None

    def render(self):
        prior = self.selected()
        self.tree.delete(*self.tree.get_children())
        term = self.term.get().strip().casefold()
        for key, r in self.items.items():
            title = "、".join(r.topics)
            if term in (title + " " + r.when).casefold():
                self.tree.insert("", "end", iid=key, values=(title, r.when, r.count))
        rows = self.tree.get_children()
        if rows:
            key = prior.path.name if prior and prior.path.name in rows else rows[0]
            self.tree.selection_set(key)
            self.tree.focus(key)
            self.tree.see(key)
        self.describe()

    def describe(self):
        r = self.selected()
        self.follow.configure(state="normal" if r and not self.app.running else "disabled")
        self.read.configure(state="normal" if r else "disabled")
        if r:
            label = f"{'、'.join(r.topics)}   ·   近 {r.days} 天" + ("   ·   含 AI 导读" if r.ai else "")
            self.info.configure(text=label[:90])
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
            self.close()
            self.app.follow_up(r)

    def close(self):
        self.stop.set()
        self.window.after_cancel(self.timer)
        self.window.destroy()
