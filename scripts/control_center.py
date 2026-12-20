#!/usr/bin/env python3
"""Evidence Orbit local control center.

A tiny standard-library-only browser dashboard for first-time users. It runs only
on 127.0.0.1 and launches the existing safe CLI commands.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = ROOT / "site"
HOST = "127.0.0.1"
PORT = 18420
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / "control_center.log"
ACTION_LOCK = threading.Lock()

DASHBOARD = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>证据轨道 · 控制中心</title>
<style>
:root{font-family:system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;color:#182033;background:#f5f7fb}
*{box-sizing:border-box}body{margin:0}.wrap{max-width:1040px;margin:0 auto;padding:28px 18px 60px}
.hero{padding:28px 30px;border-radius:18px;background:linear-gradient(135deg,#1d2b64,#3e5bb5);color:#fff;box-shadow:0 12px 32px #1d2b6428}
h1{margin:0 0 8px;font-size:clamp(28px,5vw,46px)}.hero p{margin:0;line-height:1.7;color:#e5ebff}.pill{display:inline-block;margin-top:16px;padding:6px 10px;border-radius:99px;background:#ffffff22;font-size:13px}
.panel{margin-top:18px;padding:22px;border-radius:14px;background:#fff;border:1px solid #dce2ef;box-shadow:0 4px 16px #1624540d}.panel h2{margin:0 0 16px;font-size:20px}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.action{display:flex;align-items:center;gap:12px;min-height:70px;padding:14px;border:1px solid #dce2ef;border-radius:12px;background:#fafbfe;text-align:left;cursor:pointer}.action:hover{border-color:#6179c7;background:#f2f5ff}.action strong{display:block;font-size:16px}.action span{display:block;margin-top:3px;color:#667085;font-size:13px;line-height:1.45}.icon{font-size:25px;width:36px;text-align:center}.primary{background:#edf2ff;border-color:#aabaf0}.danger{background:#fff8ed;border-color:#f3d29c}
#status{color:#566078;font-size:14px;line-height:1.6}pre{margin:12px 0 0;padding:14px;max-height:260px;overflow:auto;border-radius:10px;background:#101827;color:#d9e2f4;font:12px/1.5 ui-monospace,Consolas,monospace;white-space:pre-wrap}.links{display:flex;flex-wrap:wrap;gap:10px}.links a{color:#3457b1;text-decoration:none}.hint{color:#667085;line-height:1.7;font-size:14px}
@media(max-width:680px){.wrap{padding:16px 12px 40px}.hero{padding:22px 18px}.grid{grid-template-columns:1fr}.panel{padding:17px}}
</style></head>
<body><main class="wrap">
<section class="hero"><h1>证据轨道</h1><p>把公开信息变成可追溯的中文简报。这里是第一次使用时的控制中心，按按钮就能完成检查、采集和生成。</p><span class="pill">只在本机运行 · 不上传你的文件</span></section>
<section class="panel"><h2>第一次使用</h2><p class="hint">建议按这个顺序操作。每一步完成后都会显示结果。采集需要网络，生成阅读站不需要网络。</p><div class="grid">
<button class="action primary" data-action="doctor"><span class="icon">✅</span><span><strong>1. 检查环境</strong><span>确认 Python、数据和页面都正常</span></span></button>
<button class="action" data-action="catalog"><span class="icon">📰</span><span><strong>2. 采集多频道信息</strong><span>新闻、科学、AI、网络安全、气候等 RSS</span></span></button>
<button class="action" data-action="collect"><span class="icon">🔭</span><span><strong>3. 采集基础来源</strong><span>Hacker News、arXiv、GitHub 热门项目</span></span></button>
<button class="action" data-action="specials"><span class="icon">🧩</span><span><strong>4. 刷新专题</strong><span>AI、肿瘤放疗、电脑硬件</span></span></button>
<button class="action" data-action="build"><span class="icon">🏗️</span><span><strong>5. 生成阅读站</strong><span>把最新数据编译成可以阅读的页面</span></span></button>
<button class="action primary" data-action="reader"><span class="icon">📖</span><span><strong>6. 打开阅读站</strong><span>进入日报、检索、档案和透明审计</span></span></button>
</div></section>
<section class="panel"><h2>当前状态</h2><div id="status">正在读取状态…</div><pre id="output">等待操作</pre></section>
<section class="panel"><h2>需要模型吗？</h2><p class="hint">不需要。采集、校验和浏览来源可以直接使用。配置自己的模型后，才会生成中文摘要和日报。API Key 只保存在本机的 <code>llm_config.local.json</code>，不会进入公开仓库。</p><div class="links"><a href="/reader/" target="_blank">打开阅读站</a><a href="https://github.com/search?q=evidence+orbit&type=repositories" target="_blank">查看项目主页</a><a href="/docs/QUICKSTART_ZH.md" target="_blank">查看中文说明</a></div></section>
</main><script>
const statusEl=document.getElementById('status'),outputEl=document.getElementById('output');
async function refresh(){try{const r=await fetch('/api/status');const x=await r.json();statusEl.textContent=x.ok?'已连接本地控制中心 · '+x.time:'控制中心在线';}catch(e){statusEl.textContent='状态读取失败，但可以继续尝试操作';}}
async function act(name){statusEl.textContent='正在执行，请稍候…';outputEl.textContent='';document.querySelectorAll('button').forEach(b=>b.disabled=true);try{const r=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:name})});const x=await r.json();outputEl.textContent=x.output||x.error||'完成';statusEl.textContent=x.ok?'操作完成':'操作失败，请看下方详情';if(x.url)window.open(x.url,'_blank');}catch(e){outputEl.textContent=String(e);statusEl.textContent='操作失败';}finally{document.querySelectorAll('button').forEach(b=>b.disabled=false);refresh();}}
document.querySelectorAll('[data-action]').forEach(b=>b.addEventListener('click',()=>act(b.dataset.action)));refresh();
</script></body></html>"""

COMMANDS = {
    "doctor": ["scripts/doctor.py"],
    "catalog": ["radar_ops.py", "fetch-catalog"],
    "collect": ["radar_ops.py", "fetch-feeds"],
    "specials": ["specials_ops.py", "fetch", "--module", "all"],
    "build": ["build_site.py"],
}


def _python() -> str:
    return sys.executable or "python"


def run_action(action: str) -> dict[str, object]:
    if action == "reader":
        return {"ok": True, "url": f"http://{HOST}:{PORT}/reader/", "output": "已打开阅读站"}
    command = COMMANDS.get(action)
    if not command:
        return {"ok": False, "error": "不认识这个操作"}
    if not ACTION_LOCK.acquire(blocking=False):
        return {"ok": False, "error": "已有操作正在执行，请等它完成"}
    try:
        proc = subprocess.run(
            [_python(), "-W", "error", *command],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            check=False,
        )
        output = (proc.stdout or "").strip()
        with LOG_FILE.open("a", encoding="utf-8") as fh:
            fh.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] {action} rc={proc.returncode}\n{output}\n")
        return {"ok": proc.returncode == 0, "output": output or "操作完成", "code": proc.returncode}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        ACTION_LOCK.release()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:
        return

    def send_bytes(self, status: int, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self.send_bytes(200, "text/html; charset=utf-8", DASHBOARD.encode("utf-8"))
            return
        if path == "/api/status":
            data = json.dumps({"ok": True, "time": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False).encode("utf-8")
            self.send_bytes(200, "application/json; charset=utf-8", data)
            return
        if path == "/reader" or path == "/reader/":
            data = (SITE_DIR / "index.html").read_bytes()
            self.send_bytes(200, "text/html; charset=utf-8", data)
            return
        if path.startswith("/reader/"):
            relative = path[len("/reader/"):] or "index.html"
            target = (SITE_DIR / relative).resolve()
            if SITE_DIR.resolve() not in target.parents and target != SITE_DIR.resolve():
                self.send_error(404)
                return
            if not target.is_file():
                self.send_error(404)
                return
            content_type = "text/plain; charset=utf-8"
            if target.suffix == ".js": content_type = "text/javascript; charset=utf-8"
            elif target.suffix == ".css": content_type = "text/css; charset=utf-8"
            elif target.suffix == ".json": content_type = "application/json; charset=utf-8"
            self.send_bytes(200, content_type, target.read_bytes())
            return
        if path.startswith("/docs/"):
            relative = path[len("/docs/"):]
            target = (ROOT / "docs" / relative).resolve()
            docs_root = (ROOT / "docs").resolve()
            if docs_root not in target.parents or not target.is_file():
                self.send_error(404)
                return
            self.send_bytes(200, "text/plain; charset=utf-8", target.read_bytes())
            return
        self.send_error(404)

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/action":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            result = run_action(str(body.get("action") or ""))
            data = json.dumps(result, ensure_ascii=False).encode("utf-8")
            self.send_bytes(200, "application/json; charset=utf-8", data)
        except Exception as exc:
            data = json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False).encode("utf-8")
            self.send_bytes(400, "application/json; charset=utf-8", data)


def main() -> int:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}/"
    print(f"证据轨道控制中心：{url}", flush=True)
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
