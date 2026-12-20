"""Native Windows-friendly Evidence Orbit app.

Double-click this .pyw file. It opens a small Tk window, so ordinary users do
not need to see or use a command prompt.
"""
from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, scrolledtext, ttk
from http.server import ThreadingHTTPServer
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from scripts.control_center import HOST, PORT, Handler, interpret, run_pipeline  # noqa: E402


class EvidenceOrbitApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("证据轨道 · Evidence Orbit")
        self.root.geometry("760x680")
        self.root.minsize(620, 560)
        self.root.configure(bg="#f5f7fb")
        self.server = None
        self.selected_topics: list[dict[str, object]] = []
        self._build_styles()
        self._build_ui()
        self._start_reader_server()

    def _build_styles(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        style.configure("Hero.TFrame", background="#1d2b64")
        style.configure("Hero.TLabel", background="#1d2b64", foreground="white")
        style.configure("Title.TLabel", font=("Segoe UI", 25, "bold"))
        style.configure("Sub.TLabel", font=("Segoe UI", 11), foreground="#667085")
        style.configure("Status.TLabel", font=("Segoe UI", 11), foreground="#344054")
        style.configure("Primary.TButton", font=("Segoe UI", 11, "bold"))

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=18)
        outer.pack(fill="both", expand=True)

        hero = ttk.Frame(outer, style="Hero.TFrame", padding=20)
        hero.pack(fill="x")
        ttk.Label(hero, text="证据轨道", style="Hero.TLabel", font=("Segoe UI", 26, "bold")).pack(anchor="w")
        ttk.Label(hero, text="用一句话说你想看什么，系统会自动识别并生成阅读站。", style="Hero.TLabel", wraplength=680).pack(anchor="w", pady=(6, 0))
        ttk.Label(hero, text="只在本机运行 · 不上传你的文件", style="Hero.TLabel", font=("Segoe UI", 9)).pack(anchor="w", pady=(12, 0))

        card = ttk.LabelFrame(outer, text="1. 你想看什么？", padding=14)
        card.pack(fill="x", pady=(14, 0))
        ttk.Label(card, text="可以随便说，例如：我想看 AI、全球经济和网络安全，不要医疗内容。", style="Sub.TLabel", wraplength=680).pack(anchor="w")
        self.interest = tk.Text(card, height=4, wrap="word", font=("Segoe UI", 11), relief="solid", borderwidth=1)
        self.interest.pack(fill="x", pady=(10, 8))
        row = ttk.Frame(card)
        row.pack(fill="x")
        self.recognize_btn = ttk.Button(row, text="识别我的兴趣", command=self.recognize)
        self.recognize_btn.pack(side="left")
        self.start_btn = ttk.Button(row, text="开始采集并生成阅读站", command=self.start, state="disabled", style="Primary.TButton")
        self.start_btn.pack(side="left", padx=(10, 0))
        self.recognized = ttk.Label(card, text="", style="Sub.TLabel", wraplength=680)
        self.recognized.pack(anchor="w", pady=(10, 0))

        progress = ttk.LabelFrame(outer, text="2. 当前进度", padding=14)
        progress.pack(fill="both", expand=True, pady=(14, 0))
        self.status = ttk.Label(progress, text="还没有开始。先写下你想看的领域。", style="Status.TLabel", wraplength=680)
        self.status.pack(anchor="w")
        self.details = scrolledtext.ScrolledText(progress, height=9, font=("Consolas", 9), state="disabled", wrap="word")
        self.details.pack(fill="both", expand=True, pady=(10, 0))

        bottom = ttk.Frame(outer)
        bottom.pack(fill="x", pady=(14, 0))
        self.reader_btn = ttk.Button(bottom, text="打开阅读站", command=self.open_reader, state="disabled", style="Primary.TButton")
        self.reader_btn.pack(side="left")
        ttk.Label(bottom, text="技术用户也可以展开输出详情排查问题。", style="Sub.TLabel").pack(side="right")

    def _start_reader_server(self) -> None:
        try:
            self.server = ThreadingHTTPServer((HOST, PORT), Handler)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
        except OSError:
            self.server = None

    def _set_details(self, text: str) -> None:
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("end", text)
        self.details.configure(state="disabled")

    def recognize(self) -> None:
        text = self.interest.get("1.0", "end").strip()
        result = interpret(text)
        self.selected_topics = list(result.get("topics") or [])
        if not text:
            self.recognized.configure(text="请先写下你想看的领域。", foreground="#b42318")
            self.start_btn.configure(state="disabled")
            return
        labels = "、".join(str(item.get("label")) for item in self.selected_topics)
        excluded = result.get("excluded") or []
        suffix = f"。已排除：{'、'.join(excluded)}" if excluded else "。"
        self.recognized.configure(text=f"系统理解为：{labels or '没有识别到明确领域'}{suffix}", foreground="#176b45")
        self.start_btn.configure(state="normal" if self.selected_topics else "disabled")

    def start(self) -> None:
        if not self.selected_topics:
            self.recognize()
            if not self.selected_topics:
                return
        self.start_btn.configure(state="disabled")
        self.recognize_btn.configure(state="disabled")
        self.reader_btn.configure(state="disabled")
        self._set_details("")
        self.status.configure(text="正在检查环境，然后采集信息并生成阅读站。第一次可能需要几分钟，请不要关闭窗口。", foreground="#9a6200")
        ids = [str(item.get("id")) for item in self.selected_topics]
        threading.Thread(target=self._run_worker, args=(ids,), daemon=True).start()

    def _run_worker(self, ids: list[str]) -> None:
        def progress(label: str) -> None:
            self.root.after(0, lambda: self.status.configure(text=f"正在进行：{label}…", foreground="#9a6200"))
        result = run_pipeline(ids, progress=progress)
        self.root.after(0, lambda: self._finish(result))

    def _finish(self, result: dict[str, object]) -> None:
        self._set_details(str(result.get("output") or result))
        self.recognize_btn.configure(state="normal")
        self.start_btn.configure(state="normal")
        if result.get("ok"):
            self.status.configure(text="已经完成。现在可以打开阅读站。", foreground="#176b45")
            self.reader_btn.configure(state="normal")
        else:
            self.status.configure(text="中途遇到问题。请查看下方详情，普通用户也可以先重试一次。", foreground="#b42318")

    def open_reader(self) -> None:
        if self.server is None:
            self._start_reader_server()
        webbrowser.open(f"http://{HOST}:{PORT}/reader/")


def main() -> None:
    root = tk.Tk()
    EvidenceOrbitApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
