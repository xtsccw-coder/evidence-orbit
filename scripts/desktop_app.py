"""Native topic reader. All network work runs outside the GUI thread."""

from __future__ import annotations

import os
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

from scripts import ai
from scripts.briefing import (
    Cancelled,
    RunControl,
    UserError,
    generate,
    parse_request,
    reports_dir,
    time_request,
)
from scripts.history_dialog import HistoryDialog
from scripts.model_dialog import ModelDialog

INK, DIM, ACCENT = "#172f34", "#52686d", "#006e60"
PAPER, BG, RULE = "#ffffff", "#f3f6f5", "#cbd9d7"
FONT = "Microsoft YaHei UI" if sys.platform == "win32" else "TkDefaultFont"


def open_file(path):
    try:
        if sys.platform == "win32":
            os.startfile(str(path))
        elif not webbrowser.open(path.resolve().as_uri()):
            raise OSError()
    except OSError:
        messagebox.showinfo("请手动打开", f"请在文件管理器中打开\n{path}")


class App:
    def __init__(self, root, folder=None):
        self.root = root
        self.folder = folder or reports_dir()
        self.running = False
        self.events = queue.Queue()
        self.report = None
        self.baseline = None
        self.suggested_days = None
        self.active = None
        self.details_open = False
        root.title("证据轨道  ·  Evidence Orbit")
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        icon = Path(__file__).with_name("orbit.ico")
        if sys.platform == "win32" and icon.exists():
            root.iconbitmap(str(icon))
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(
            "Orbit.Horizontal.TProgressbar",
            troughcolor="#e2eeeb",
            bordercolor="#e2eeeb",
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            background=ACCENT,
            thickness=6,
        )
        wrap = tk.Frame(root, bg=BG, padx=26, pady=20)
        wrap.pack(fill="both", expand=True)
        top = tk.Frame(wrap, bg=BG)
        top.pack(fill="x", pady=(0, 14))
        mark = tk.Canvas(top, width=36, height=36, bg=BG, highlightthickness=0)
        mark.pack(side="left", padx=(0, 10))
        mark.create_oval(3, 3, 33, 33, outline=ACCENT, width=2)
        mark.create_oval(12, 12, 24, 24, fill=ACCENT, outline="")
        mark.create_oval(25, 3, 33, 11, fill="#d78c2c", outline=BG, width=1)
        self.label(top, "证据轨道", 16, INK, True).pack(side="left")
        self.label(top, "EVIDENCE ORBIT", 9, DIM, True).pack(side="left", padx=12)
        self.history = self.button(top, "历史简报", self.show_history, False)
        self.history.pack(side="right")
        self.licenses = Path(__file__).with_name("licenses.txt")
        if self.licenses.is_file():
            self.button(top, "关于", self.about, False).pack(side="right")
        body = tk.Frame(wrap, bg=PAPER, padx=22, pady=18, highlightbackground=RULE, highlightthickness=1)
        body.pack(fill="both", expand=True)
        self.label(body, "想查什么？", 18, INK, True).pack(anchor="w")
        self.label(body, "多个话题用顿号隔开，也可以写想排除的内容。", 10, DIM).pack(
            anchor="w", pady=(4, 12)
        )
        self.input = tk.Text(
            body,
            width=52,
            height=3,
            wrap="word",
            font=(FONT, 12),
            bg="#fafcfc",
            fg=INK,
            relief="flat",
            padx=12,
            pady=10,
            highlightthickness=1,
            highlightbackground="#b4c7c4",
            highlightcolor=ACCENT,
            undo=True,
        )
        self.input.pack(fill="both", expand=True)
        self.input.bind("<<Modified>>", self.changed)
        self.input.bind("<Control-Return>", self.shortcut)
        self.input.bind("<Tab>", self.advance)
        self.hint = self.label(body, "比如「最近一周的城市骑行、云南咖啡，不要广告」", 10, DIM)
        self.hint.pack(anchor="w", pady=(8, 10))
        self.compare = tk.Frame(body, bg="#e8f4ef")
        self.clear_compare = self.button(self.compare, "取消对比", self.unfollow, False)
        self.clear_compare.pack(side="right")
        self.compare_text = self.label(self.compare, "", 9, ACCENT)
        self.compare_text.pack(side="left", padx=8)
        self.anchor = options = tk.Frame(body, bg=PAPER)
        options.pack(fill="x", pady=(0, 10))
        self.period = ttk.Combobox(
            options,
            values=("近 1 天", "近 3 天", "近 7 天", "近 30 天", "近 90 天"),
            width=10,
            state="readonly",
            font=(FONT, 10),
        )
        self.set_days(30)
        self.period.bind("<<ComboboxSelected>>", lambda _: self.reset_result())
        self.period.pack(side="left")
        self.enabled = tk.BooleanVar(root, False)
        self.model = None
        restore_error = False
        if folder is None:
            try:
                self.model = ai.restore()
            except (OSError, ValueError, KeyError, TypeError, ai.ModelError, AttributeError):
                restore_error = True
        self.remembered = bool(self.model)
        self.switch = tk.Checkbutton(
            options,
            text="智能整理",
            variable=self.enabled,
            command=self.toggle_ai,
            bg=PAPER,
            activebackground=PAPER,
            fg=INK,
            font=(FONT, 10),
        )
        self.switch.pack(side="left", padx=(16, 4))
        self.settings = self.button(options, "模型设置", self.setup, False)
        self.settings.pack(side="right")
        self.mode = self.label(options, "免费模式", 9, DIM)
        self.mode.pack(side="left")
        if restore_error:
            self.mode.configure(text="请重新设置模型")
        self.run_button = self.button(body, "开始生成简报", self.start, True)
        self.run_button.pack(fill="x")
        self.privacy = self.label(body, "搜索时会把关键词发给相关网站，请勿填写个人信息。", 9, DIM)
        self.privacy.pack(anchor="w", pady=(9, 0))
        info = tk.Frame(wrap, bg=BG)
        info.pack(side="bottom", before=body, fill="x", pady=(14, 0))
        self.status = self.label(info, "简报会保存在这台电脑上。", 10, INK, True)
        self.status.pack(anchor="w")
        self.bar = ttk.Progressbar(info, maximum=100, style="Orbit.Horizontal.TProgressbar")
        self.bar.pack(fill="x", pady=(8, 6))
        tools = tk.Frame(info, bg=BG)
        tools.pack(fill="x")
        self.toggle = self.button(tools, "▸  进阶信息", self.expand, False)
        self.toggle.pack(side="left")
        self.stop_button = self.button(tools, "停止生成", self.stop, False)
        self.skip_button = self.button(tools, "跳过摘要，直接保存", self.skip_notes, False)
        self.reader = self.button(tools, "打开阅读站  ↗", self.open_report, True)
        self.log = scrolledtext.ScrolledText(
            info,
            state="disabled",
            height=5,
            width=54,
            wrap="word",
            font=(FONT, 9),
            bg="#e5edeb",
            fg=INK,
            relief="flat",
            padx=8,
            pady=6,
        )
        self.input.focus_set()
        self.input.edit_modified(False)
        self.run_button.configure(state="disabled")
        root.update_idletasks()
        w, h = root.winfo_reqwidth(), root.winfo_reqheight()
        root.minsize(min(w, root.winfo_screenwidth() - 32), min(h, root.winfo_screenheight() - 80))
        root.bind("<Configure>", self.resize)
        self.timer = root.after(80, self.poll)

    def label(self, parent, text, size, color, bold=False):
        return tk.Label(
            parent,
            text=text,
            font=(FONT, size, "bold" if bold else "normal"),
            bg=parent.cget("bg"),
            fg=color,
            anchor="w",
            justify="left",
            wraplength=575,
        )

    def button(self, parent, text, command, primary):
        return tk.Button(
            parent,
            text=text,
            command=command,
            relief="flat",
            bd=0,
            highlightthickness=1,
            cursor="hand2",
            padx=12,
            pady=8 if primary else 5,
            font=(FONT, 11 if primary else 10, "bold" if primary else "normal"),
            bg=ACCENT if primary else parent.cget("bg"),
            fg="white" if primary else ACCENT,
            disabledforeground="#bbd5cf",
            activebackground="#0c514a" if primary else "#e4eeea",
            activeforeground="white" if primary else INK,
        )

    def resize(self, event):
        if event.widget == self.root:
            self.hint.configure(wraplength=max(180, event.width - 110))
            self.status.configure(wraplength=max(180, event.width - 60))

    def set_days(self, days):
        self.period.configure(values=tuple(f"近 {n} 天" for n in sorted({1, 3, 7, 30, 90, days})))
        self.period.set(f"近 {days} 天")

    def reset_result(self):
        self.reader.pack_forget()
        self.bar["value"] = 0
        self.status.configure(text="按 Ctrl + Enter 也能开始。", fg=INK)
        self.run_button.configure(text="开始生成简报")

    def unfollow(self):
        self.baseline = None
        self.compare.pack_forget()
        self.reset_result()

    def follow_up(self, report):
        self.input.edit_separator()
        self.input.delete("1.0", "end")
        self.input.insert("1.0", "、".join(report.topics))
        self.input.edit_separator()
        self.input.edit_modified(True)
        self.changed()
        self.set_days(report.days)
        self.baseline = report
        self.compare_text.configure(text=f"对比 {report.when} · 请重新填写排除词")
        self.compare.pack(before=self.anchor, fill="x", pady=(0, 8))
        self.input.focus_set()
        self.input.mark_set("insert", "end-1c")
        self.status.configure(text="可以修改话题。生成后，简报会标出新增内容。")

    def setup(self):
        return ModelDialog(self)

    def set_model(self, cfg, saved):
        self.model = cfg
        self.remembered = saved
        self.enabled.set(bool(cfg))
        self.toggle_ai()

    def toggle_ai(self):
        if self.enabled.get() and not self.model:
            self.enabled.set(False)
            self.setup()
            return
        if self.enabled.get():
            self.mode.configure(text=self.model["provider"], fg=ACCENT)
            self.privacy.configure(text="搜索词会发给相关网站。AI 服务会收到输入、标题和短摘，可能收费。")
        else:
            self.mode.configure(text="免费模式", fg=DIM)
            self.privacy.configure(text="搜索时会把关键词发给相关网站，请勿填写个人信息。")

    def about(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("证据轨道 · 0.6.5")
        self.label(dialog, "证据轨道  /  Evidence Orbit     0.6.5", 13, INK, True).pack(padx=20, pady=14)
        box = scrolledtext.ScrolledText(dialog, width=72, height=19, wrap="word", font=(FONT, 10))
        box.pack(fill="both", expand=True, padx=18, pady=(0, 18))
        box.insert("end", self.licenses.read_text(encoding="utf-8"))
        box.configure(state="disabled")
        dialog.transient(self.root)
        dialog.bind("<Escape>", lambda event: dialog.destroy())

    def advance(self, event):
        event.widget.tk_focusNext().focus_set()
        return "break"

    def shortcut(self, event):
        self.start()
        return "break"

    def changed(self, event=None):
        if not self.input.edit_modified():
            return
        self.input.edit_modified(False)
        if self.running:
            return
        self.reset_result()
        text = self.input.get("1.0", "end-1c")
        suggestion = time_request(text)[1] if len(text) <= 240 else None
        if suggestion != self.suggested_days:
            self.set_days(suggestion or 30)
        self.suggested_days = suggestion
        try:
            topics, excluded = parse_request(self.input.get("1.0", "end-1c"))
            note = "查找  " + "、".join(topics) + ("    排除  " + "、".join(excluded) if excluded else "")
            self.hint.configure(text=note if len(note) < 66 else note[:64] + "…", fg=ACCENT)
            self.run_button.configure(state="normal")
        except UserError as exc:
            self.hint.configure(text=str(exc), fg=DIM)
            self.run_button.configure(state="disabled")

    def expand(self):
        self.details_open = not self.details_open
        if self.details_open:
            self.log.pack(fill="x", pady=(6, 0))
        else:
            self.log.pack_forget()
        self.toggle.configure(text="▾  收起进阶信息" if self.details_open else "▸  进阶信息")
        self.root.update_idletasks()
        h = min(self.root.winfo_screenheight() - 80, self.root.winfo_reqheight())
        self.root.geometry(f"{self.root.winfo_width()}x{h}")

    def add_log(self, text):
        self.log.configure(state="normal")
        if text:
            self.log.insert("end", text + "\n")
            self.log.see("end")
        else:
            self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def start(self, *, fetch=None):
        if self.running:
            return
        text = self.input.get("1.0", "end-1c")
        try:
            parse_request(text)
        except UserError as exc:
            self.status.configure(text=str(exc), fg="#96451b")
            return
        days = int(self.period.get().split()[1])
        baseline = self.baseline
        control = self.active = RunControl()
        events = self.events = queue.Queue()
        self.started = time.monotonic()
        self.stop_button.pack(side="right")
        self.clear_compare.configure(state="disabled")
        model = self.model if self.enabled.get() else None
        for widget in (self.period, self.switch, self.settings):
            widget.configure(state="disabled")
        self.running = True
        self.reader.pack_forget()
        self.input.configure(state="disabled")
        self.run_button.configure(state="disabled", text="正在生成…")
        self.add_log("")
        self.latest = "正在准备…"
        self.status.configure(text=self.latest, fg=ACCENT)

        def worker():
            try:
                result = generate(
                    text,
                    lambda *args: events.put(("progress", args)),
                    folder=self.folder,
                    fetch=fetch,
                    days=days,
                    model=model,
                    baseline=baseline,
                    cancel=control,
                )
                events.put(("done", result))
            except Cancelled:
                return
            except Exception as exc:  # noqa: BLE001 - isolate remote failures, never echo response bodies
                hint = (
                    str(exc)
                    if isinstance(exc, UserError)
                    else (
                        "不能保存简报。请检查磁盘空间和文件夹权限。"
                        if isinstance(exc, OSError)
                        else "生成没有完成，请重试。仍有问题时可展开进阶信息。"
                    )
                )
                events.put(("error", (hint, type(exc).__name__)))

        threading.Thread(target=worker, daemon=True).start()

    def unlock(self):
        self.running = False
        self.active = None
        self.stop_button.pack_forget()
        self.skip_button.pack_forget()
        self.period.configure(state="readonly")
        for widget in (self.switch, self.settings, self.input, self.run_button, self.clear_compare):
            widget.configure(state="normal")

    def skip_notes(self):
        if self.active:
            self.active.skip_notes.set()
            self.skip_button.pack_forget()

    def stop(self):
        if self.active and self.active.stop():
            self.events = queue.Queue()
            self.unlock()
            self.reset_result()
            self.status.configure(text="已停止，本次没有保存简报。可以修改话题再试。", fg=INK)
            self.input.focus_set()

    def poll(self):
        while True:
            try:
                kind, data = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                percent, hint, line = data
                if percent == 80:
                    self.skip_button.pack(side="right")
                elif percent > 80:
                    self.skip_button.pack_forget()
                self.bar["value"] = percent
                self.latest = hint
                self.status.configure(text=hint)
                if line:
                    self.add_log(line)
                continue
            self.unlock()
            self.run_button.configure(state="normal", text="重新生成简报")
            if kind == "done":
                self.report = data["path"]
                self.status.configure(text=data["message"], fg=ACCENT)
                self.reader.pack(side="right")
                self.reader.focus_set()
            else:
                self.status.configure(text=data[0], fg="#96451b")
                self.add_log(data[1])
                self.bar["value"] = 0
                self.run_button.configure(text="再试一次")
        if self.running:
            seconds = int(time.monotonic() - self.started)
            if seconds >= 3:
                self.status.configure(text=f"{self.latest}  已用 {seconds} 秒")
        self.timer = self.root.after(80, self.poll)

    def open_report(self):
        if self.report and self.report.is_file():
            open_file(self.report)
        else:
            messagebox.showinfo("找不到这份简报", "文件可能被移动了，请重新生成。")

    def show_history(self):
        if self.folder.is_dir() and any(self.folder.glob("*.html")):
            return HistoryDialog(self, open_file)
        else:
            messagebox.showinfo("历史简报", "生成第一份简报后，就可以在这里回看。")

    def close(self):
        if self.running and not messagebox.askyesno("正在生成", "现在退出会中断本次整理。确定退出吗？"):
            return
        if self.active:
            self.active.stop()
        self.root.after_cancel(self.timer)
        self.root.destroy()


def main():
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    if sys.argv[1:] == ["--magpie-test"]:
        root.withdraw()
        try:
            cfg = ai.profile("Magpie", ai.magpie_address(), listing=True)
            return 0 if ai.models(cfg) else 1
        except (OSError, ValueError, RuntimeError, ai.ModelError, AttributeError, TypeError):
            return 1
        finally:
            root.destroy()
    if sys.argv[1:] in (["--self-test"], ["--live-test"]):
        root.withdraw()
        with tempfile.TemporaryDirectory() as folder:
            app = App(root, Path(folder))
            app.input.insert("1.0", "全球经济")
            root.update()

            def offline(provider, topic):
                return [
                    {
                        "title": topic + " · 示例",
                        "url": "https://example.org/story",
                        "date": "2026-01-01",
                        "source": "测试",
                        "stamp": time.time() - 60,
                    }
                ]

            app.start(fetch=offline if sys.argv[1] == "--self-test" else None)

            def finish():
                if app.running:
                    root.after(70, finish)
                else:
                    root.quit()

            root.after(100, finish)
            root.after(40000, root.quit)
            root.mainloop()
            ok = (
                app.report
                and app.report.is_file()
                and "全球经济" in app.report.read_text(encoding="utf-8")
                and app.reader.winfo_manager() == "pack"
                and not app.details_open
            )
            if ok and sys.argv[1] == "--self-test":
                dialog = app.show_history()
                deadline = time.monotonic() + 4
                while not dialog.selected() and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.02)
                ok = bool(dialog.selected() and dialog.selected().count == 1)
                if ok:
                    dialog.follow_up()
                    root.update()
                    ok = bool(app.baseline and app.baseline.topics == ("全球经济",))
            app.close()
            return 0 if ok else 1
    App(root)
    root.mainloop()
    return 0
