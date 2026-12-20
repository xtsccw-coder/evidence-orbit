"""A small, opt-in model picker. Network callbacks never touch Tk from a worker."""

import queue
import sys
import threading
import tkinter as tk
from tkinter import ttk

from scripts import ai


class ModelDialog:
    def __init__(self, app):
        self.app = app
        w = self.window = tk.Toplevel(app.root)
        w.title("AI 增强 · 模型设置")
        w.configure(bg="white")
        w.transient(app.root)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda _: self.close())
        box = tk.Frame(w, bg="white", padx=22, pady=16)
        box.pack(fill="both", expand=True)
        box.columnconfigure(1, weight=1)
        self.pending = queue.Queue()
        self.version = 0
        self.busy = False
        old = app.model or {}
        self.provider = tk.StringVar(w, old.get("provider", "Magpie"))
        self.address = tk.StringVar(w)
        self.key = tk.StringVar(w)
        self.name = tk.StringVar(w)
        self.save = tk.BooleanVar(w, app.remembered)
        font = app.input.cget("font")

        def label(text, row):
            app.label(box, text, 10, "#52686d").grid(row=row, column=0, sticky="w", padx=(0, 10), pady=7)

        app.label(box, "让 AI 帮你找重点", 15, "#172f34", True).grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        app.label(
            box,
            "开启后会把你的输入、标题和短摘交给所选服务。Magpie 也可能转发到云端，测试和使用都可能产生费用。",
            10,
            "#52686d",
        ).grid(row=1, column=0, columnspan=3, sticky="ew", pady=(4, 12))
        label("服务", 2)
        self.service = ttk.Combobox(
            box, textvariable=self.provider, values=list(ai.PRESETS), state="readonly", font=font
        )
        self.service.grid(row=2, column=1, columnspan=2, sticky="ew")
        self.service.bind("<<ComboboxSelected>>", lambda _: self.choose())
        label("接口地址", 3)
        self.endpoint = ttk.Entry(box, textvariable=self.address, width=34, font=font)
        self.endpoint.grid(row=3, column=1, columnspan=2, sticky="ew")
        label("API Key", 4)
        self.secret = ttk.Entry(box, textvariable=self.key, show="•", font=font)
        self.secret.grid(row=4, column=1, columnspan=2, sticky="ew")
        label("模型", 5)
        self.combo = ttk.Combobox(box, textvariable=self.name, width=30, font=font)
        self.combo.grid(row=5, column=1, sticky="ew")
        self.refresh = app.button(box, "获取模型", lambda: self.run("list"), False)
        self.refresh.grid(row=5, column=2)
        self.status = app.label(box, "", 10, "#006e60")
        self.status.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(6, 10))
        check = tk.Checkbutton(
            box,
            text="在本机记住设置（Windows 当前账户加密）",
            variable=self.save,
            bg="white",
            activebackground="white",
            font=app.hint.cget("font"),
        )
        check.grid(row=7, column=0, columnspan=3, sticky="w")
        if sys.platform != "win32":
            check.configure(state="disabled")
        bottom = tk.Frame(box, bg="white")
        bottom.grid(row=8, column=0, columnspan=3, sticky="ew", pady=(12, 0))
        app.button(bottom, "清除设置", self.clear, False).pack(side="left")
        self.apply = app.button(bottom, "使用这个模型", self.accept, True)
        self.apply.pack(side="right")
        self.test = app.button(bottom, "测试连接", lambda: self.run("test"), False)
        self.test.pack(side="right", padx=6)
        self.address.trace_add("write", self.address_changed)
        self.key.trace_add("write", self.invalidate)
        self.name.trace_add("write", self.invalidate)
        self.timer = w.after(80, self.poll)
        self.choose(old)
        w.grab_set()

    def invalidate(self, *args):
        self.version += 1
        self.status.configure(text="")

    def address_changed(self, *args):
        self.key.set("")
        self.name.set("")
        self.combo.configure(values=())

    def choose(self, old=None):
        old = old or {}
        provider = self.provider.get()
        _, default, required = ai.PRESETS[provider]
        magpie = provider == "Magpie"
        self.address.set(old.get("base_url") or (ai.magpie_address() if magpie else default))
        self.endpoint.configure(state="readonly" if required else "normal")
        self.secret.configure(state="disabled" if magpie else "normal")
        if not magpie:
            self.key.set(old.get("api_key", ""))
        self.name.set(old.get("model", ""))
        self.status.configure(
            text="填写密钥后获取模型，也可直接填写模型名称。"
            if required
            else "请先启动本机服务，再获取模型。使用本机服务通常无需密钥。"
            if default
            else "仅连接可信服务。填写基础地址，远程服务须使用 HTTPS。"
        )
        if magpie and not self.busy:
            self.run("list")

    def current(self, listing=False):
        return ai.profile(
            self.provider.get(), self.address.get(), self.name.get(), self.key.get(), listing=listing
        )

    def run(self, action):
        if self.busy:
            return
        try:
            cfg = self.current(action == "list")
        except ai.ModelError as exc:
            self.status.configure(text=str(exc))
            return
        version = self.version
        self.busy = True
        for button in (self.test, self.refresh, self.apply, self.service):
            button.configure(state="disabled")
        self.status.configure(text="正在获取模型…" if action == "list" else "正在测试连接…")

        def work():
            try:
                result = ai.models(cfg) if action == "list" else ai.test(cfg)
                self.pending.put((version, result, ""))
            except Exception as exc:  # noqa: BLE001 - isolate remote failures, never echo response bodies
                msg = ai.friendly(exc)
                if cfg["provider"] == "Magpie" and action == "list":
                    msg = "请先打开 Magpie 并启用本机服务，再点击「获取模型」。"
                self.pending.put((version, None, msg))

        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        self.timer = self.window.after(80, self.poll)
        try:
            version, result, error = self.pending.get_nowait()
        except queue.Empty:
            return
        self.busy = False
        for button in (self.test, self.refresh, self.apply):
            button.configure(state="normal")
        self.service.configure(state="readonly")
        if version != self.version:
            return
        if error:
            self.status.configure(text=error)
        elif result:
            self.combo.configure(values=result)
            if not self.name.get():
                free = next((x for x in result if x.startswith("auto/") and x.endswith("-free")), None)
                if free:
                    self.name.set(free)
                elif len(result) == 1:
                    self.name.set(result[0])
            self.status.configure(
                text=f"已找到 {len(result)} 个模型。请确认模型及费用，再点击「使用这个模型」。"
            )
        else:
            self.status.configure(text="连接成功。点击「使用这个模型」即可开启。")

    def accept(self):
        try:
            cfg = self.current()
            ai.remember(cfg if self.save.get() else None)
        except ai.ModelError as exc:
            self.status.configure(text=str(exc))
            return
        except OSError:
            self.status.configure(text="无法更新本机设置，请检查用户目录权限。")
            return
        self.app.set_model(cfg, self.save.get())
        self.close()

    def clear(self):
        try:
            ai.remember(None)
        except OSError:
            self.status.configure(text="无法删除保存的设置，请检查文件权限。")
            return
        self.app.set_model(None, False)
        self.close()

    def close(self):
        self.window.after_cancel(self.timer)
        self.window.destroy()
