#!/usr/bin/env python3
"""Evidence Orbit local control center.

The first screen is designed for non-technical users. They describe what they
want to follow in plain Chinese. A local classifier turns that sentence into
safe source categories and optional specialist modules, then one button runs the
pipeline and builds the reading site.
"""
from __future__ import annotations

import json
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

TOPIC_RULES = {
    "world": {
        "label": "全球新闻与社会",
        "categories": ["全球新闻"],
        "keywords": ["全球", "国际", "世界", "新闻", "政治", "地缘", "战争", "社会", "外交", "国家", "经济", "商业", "金融", "市场"],
    },
    "ai": {
        "label": "AI 与科技",
        "categories": ["AI 与科技", "AI 与开源"],
        "keywords": ["ai", "人工智能", "大模型", "模型", "智能体", "agent", "机器学习", "deepseek", "openai", "claude", "gemini", "qwen", "芯片"],
    },
    "science": {
        "label": "科学与健康",
        "categories": ["科学与航天", "科学与医学", "公共健康"],
        "keywords": ["科学", "航天", "太空", "医学", "健康", "疾病", "公共卫生", "生物", "研究", "论文"],
    },
    "security": {
        "label": "网络安全",
        "categories": ["网络安全"],
        "keywords": ["安全", "网络安全", "漏洞", "黑客", "攻击", "密码", "隐私", "cve", "防护"],
    },
    "opensource": {
        "label": "开源项目与开发者",
        "categories": ["开源与基础设施", "科技与工程"],
        "keywords": ["开源", "github", "开发者", "编程", "代码", "软件", "linux", "rust", "python", "工程", "项目"],
    },
    "environment": {
        "label": "气候与环境",
        "categories": ["气候与环境"],
        "keywords": ["气候", "环境", "环保", "能源", "碳", "气候变化", "自然", "天气", "生态"],
    },
    "hardware": {
        "label": "电脑硬件与 DIY",
        "categories": ["科技与工程"],
        "keywords": ["硬件", "显卡", "gpu", "cpu", "电脑", "装机", "主板", "内存", "ssd", "散热", "服务器"],
        "special": "pc_hardware",
    },
    "bio": {
        "label": "肿瘤与放疗期刊",
        "categories": ["科学与医学"],
        "keywords": ["肿瘤", "癌症", "放疗", "放射治疗", "质子", "mr-linac", "flash放疗", "oncology", "radiotherapy"],
        "special": "bio_oncology",
    },
}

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
.panel{margin-top:18px;padding:22px;border-radius:14px;background:#fff;border:1px solid #dce2ef;box-shadow:0 4px 16px #1624540d}.panel h2{margin:0 0 12px;font-size:20px}.hint{color:#667085;line-height:1.7;font-size:14px;margin:8px 0 14px}
textarea{width:100%;min-height:112px;padding:14px;border:1px solid #cbd5e1;border-radius:12px;font:inherit;line-height:1.6;resize:vertical;background:#fbfcff}textarea:focus{outline:2px solid #aabaf0;border-color:#6179c7}
.button-row{display:flex;flex-wrap:wrap;gap:10px;margin-top:12px}.btn{border:1px solid #b9c6e5;border-radius:10px;padding:11px 16px;background:#fff;color:#243b7a;font:inherit;cursor:pointer}.btn:hover{background:#eef3ff}.btn.primary{background:#365bb5;color:#fff;border-color:#365bb5}.btn.primary:hover{background:#294b9c}.btn:disabled{opacity:.5;cursor:wait}
.recognition{margin-top:14px;padding:14px;border-radius:12px;background:#f5f7ff;border:1px solid #dbe3ff;display:none}.recognition.show{display:block}.recognition-title{font-weight:700;color:#243b7a}.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:9px}.chip{padding:6px 10px;border-radius:999px;background:#e3eaff;color:#243b7a;font-size:13px}.chip.muted{background:#eef0f4;color:#667085}
#status{color:#566078;font-size:15px;line-height:1.6}.status-ok{color:#176b45!important}.status-busy{color:#9a6200!important}.status-error{color:#b42318!important}pre{margin:12px 0 0;padding:14px;max-height:260px;overflow:auto;border-radius:10px;background:#101827;color:#d9e2f4;font:12px/1.5 ui-monospace,Consolas,monospace;white-space:pre-wrap}
details{margin-top:14px;border-top:1px solid #e6eaf2;padding-top:12px}summary{cursor:pointer;color:#667085;font-size:14px}.links{display:flex;flex-wrap:wrap;gap:10px}.links a{color:#3457b1;text-decoration:none}
@media(max-width:680px){.wrap{padding:16px 12px 40px}.hero{padding:22px 18px}.panel{padding:17px}}
</style></head>
<body><main class="wrap">
<section class="hero"><h1>证据轨道</h1><p>你只要用一句话说“想看什么”。系统会自动识别领域、采集来源、生成阅读站。</p><span class="pill">只在本机运行 · 不上传你的文件</span></section>
<section class="panel"><h2>你想看什么？</h2><p class="hint">可以随便说，不用选菜单。例如：<br>“我想了解 AI、全球经济和网络安全，不要医疗内容。”<br>“我想看开源项目、论文和电脑硬件。”</p><textarea id="interest" placeholder="把你想关注的领域写在这里…"></textarea><div class="button-row"><button class="btn" id="recognize">先识别我的兴趣</button><button class="btn primary" id="start" disabled>开始采集并生成阅读站</button></div><div id="recognition" class="recognition"><div class="recognition-title">系统理解为</div><div id="chips" class="chips"></div><p id="recognitionNote" class="hint"></p></div></section>
<section class="panel"><h2>当前进度</h2><div id="status">还没有开始。先写下你想看的领域，再点击“开始”。</div><details><summary>进阶信息（给熟悉技术的人）</summary><pre id="output">等待操作</pre></details></section>
<section class="panel"><h2>完成后</h2><p class="hint">采集和生成完成后，点击下面的按钮进入阅读站。以后只要再次打开这个控制中心，就能重复运行。</p><div class="button-row"><button class="btn primary" id="reader" disabled>打开阅读站</button></div><div class="links" style="margin-top:14px"><a href="https://github.com/search?q=evidence+orbit&type=repositories" target="_blank">项目主页</a><a href="/docs/QUICKSTART_ZH.md" target="_blank">中文说明</a></div></section>
</main><script>
const interest=document.getElementById('interest'),recognize=document.getElementById('recognize'),start=document.getElementById('start'),reader=document.getElementById('reader'),recognition=document.getElementById('recognition'),chips=document.getElementById('chips'),note=document.getElementById('recognitionNote'),statusEl=document.getElementById('status'),output=document.getElementById('output');let selection=[];
function say(t,kind=''){statusEl.textContent=t;statusEl.className=kind?`status-${kind}`:''}
async function interpret(){if(!interest.value.trim()){say('请先写下你想看的领域。','error');recognition.classList.remove('show');start.disabled=true;return;}say('正在理解你的描述…','busy');try{const r=await fetch('/api/interpret',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:interest.value})});const x=await r.json();selection=x.topics||[];chips.innerHTML=selection.map(v=>`<span class="chip">${v.label}</span>`).join('')||'<span class="chip muted">没有识别到明确领域</span>';note.textContent=x.excluded?.length?`已排除：${x.excluded.join('、')}`:'没有发现明确排除项。专业专题只有在你主动提到时才会加入。';recognition.classList.add('show');start.disabled=!selection.length;say(selection.length?'已理解你的关注方向，可以开始了。':'没有识别到明确领域，请换一种说法。',selection.length?'ok':'error');}catch(e){say('识别失败，请再试一次。','error');}}
async function run(){if(!selection.length)await interpret();start.disabled=true;recognize.disabled=true;reader.disabled=true;say('正在检查环境，然后采集信息并生成阅读站。第一次可能需要几分钟，请不要关闭页面。','busy');output.textContent='';try{const r=await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'start',topics:selection.map(v=>v.id)})});const x=await r.json();output.textContent=x.output||x.error||'完成';if(x.ok){say('已完成。现在可以打开阅读站了。','ok');reader.disabled=false;}else say('中途遇到问题，请展开“进阶信息”查看原因。','error');}catch(e){output.textContent=String(e);say('操作失败，请展开“进阶信息”查看原因。','error');}finally{start.disabled=false;recognize.disabled=false;}}
recognize.addEventListener('click',interpret);start.addEventListener('click',run);reader.addEventListener('click',()=>window.open('/reader/','_blank'));
</script></body></html>"""


def _python() -> str:
    return sys.executable or "python"


def interpret(text: str) -> dict[str, object]:
    raw = (text or "").strip().lower()
    if not raw:
        return {"topics": [], "excluded": [], "text": text}
    negative_markers = ["不要", "不看", "排除", "不需要", "别看", "without", "exclude"]
    excluded: list[str] = []
    topics: list[dict[str, object]] = []
    for topic_id, rule in TOPIC_RULES.items():
        hits = [kw for kw in rule["keywords"] if kw.lower() in raw]
        if not hits:
            continue
        negative = any(
            marker in raw[max(0, raw.find(hit) - 10): raw.find(hit)]
            for marker in negative_markers
            for hit in hits
            if raw.find(hit) >= 0
        )
        if negative:
            excluded.append(str(rule["label"]))
            continue
        topics.append({"id": topic_id, "label": rule["label"], "hits": hits[:3]})
    if not topics:
        topics = [
            {"id": "world", "label": TOPIC_RULES["world"]["label"], "hits": []},
            {"id": "ai", "label": TOPIC_RULES["ai"]["label"], "hits": []},
        ]
    return {"topics": topics, "excluded": excluded, "text": text}


def run_command(command: list[str]) -> tuple[bool, str]:
    proc = subprocess.run(
        [_python(), "-W", "error", *command], cwd=ROOT, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
        timeout=600, check=False,
    )
    return proc.returncode == 0, (proc.stdout or "").strip()


def run_pipeline(topic_ids: list[str], progress=None) -> dict[str, object]:
    selected = [tid for tid in topic_ids if tid in TOPIC_RULES]
    if not selected:
        return {"ok": False, "output": "请先写下你想看的领域，再开始采集。"}
    categories: list[str] = []
    special_modules: list[str] = []
    for tid in selected:
        rule = TOPIC_RULES[tid]
        for category in rule["categories"]:
            if category not in categories:
                categories.append(category)
        special = rule.get("special")
        if special and special not in special_modules:
            special_modules.append(str(special))
    steps: list[str] = []
    commands = [
        ("检查环境", ["scripts/doctor.py"]),
        ("采集你关注的公开信息", ["radar_ops.py", "fetch-catalog", *sum((["--category", c] for c in categories), [])]),
        ("采集基础项目和论文", ["radar_ops.py", "fetch-feeds"]),
    ]
    for module in special_modules:
        commands.append((f"刷新{TOPIC_RULES[next(k for k,v in TOPIC_RULES.items() if v.get('special') == module)]['label']}专题", ["specials_ops.py", "fetch", "--module", module]))
    commands.append(("生成阅读站", ["build_site.py"]))
    for label, command in commands:
        if progress:
            progress(label)
        ok, output = run_command(command)
        steps.append(f"{'✓' if ok else '✗'} {label}\n{output}")
        if not ok:
            return {"ok": False, "output": "\n\n".join(steps), "failed_step": label}
    with LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] start topics={selected}\n{'\n'.join(steps)}\n")
    return {"ok": True, "output": "\n\n".join(steps), "topics": selected}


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
            self.send_bytes(200, "text/html; charset=utf-8", DASHBOARD.encode("utf-8")); return
        if path == "/reader" or path == "/reader/":
            self.send_bytes(200, "text/html; charset=utf-8", (SITE_DIR / "index.html").read_bytes()); return
        if path.startswith("/reader/"):
            relative = path[len("/reader/"):] or "index.html"
            target = (SITE_DIR / relative).resolve()
            if SITE_DIR.resolve() not in target.parents or not target.is_file(): self.send_error(404); return
            content_type = "text/plain; charset=utf-8"
            if target.suffix == ".js": content_type = "text/javascript; charset=utf-8"
            elif target.suffix == ".css": content_type = "text/css; charset=utf-8"
            elif target.suffix == ".json": content_type = "application/json; charset=utf-8"
            self.send_bytes(200, content_type, target.read_bytes()); return
        if path.startswith("/docs/"):
            target = (ROOT / "docs" / path[len("/docs/"):]).resolve()
            docs_root = (ROOT / "docs").resolve()
            if docs_root not in target.parents or not target.is_file(): self.send_error(404); return
            self.send_bytes(200, "text/plain; charset=utf-8", target.read_bytes()); return
        self.send_error(404)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
            if path == "/api/interpret":
                result = interpret(str(body.get("text") or ""))
            elif path == "/api/action" and body.get("action") == "start":
                if not ACTION_LOCK.acquire(blocking=False): result = {"ok": False, "error": "已有任务正在执行，请稍后再试"}
                else:
                    try: result = run_pipeline([str(x) for x in (body.get("topics") or [])])
                    finally: ACTION_LOCK.release()
            else:
                result = {"ok": False, "error": "不认识这个操作"}
            self.send_bytes(200, "application/json; charset=utf-8", json.dumps(result, ensure_ascii=False).encode("utf-8"))
        except Exception as exc:
            self.send_bytes(400, "application/json; charset=utf-8", json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False).encode("utf-8"))


def main() -> int:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    url = f"http://{HOST}:{PORT}/"
    print(f"证据轨道控制中心：{url}", flush=True)
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

