"""Optional browser view of the same topic reader as EvidenceOrbit.pyw."""
from __future__ import annotations

import json
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .briefing import UserError, generate, parse_request
else:
    from briefing import UserError, generate, parse_request

HOST = "127.0.0.1"
LOCK = threading.Lock()
TOKEN = secrets.token_urlsafe(24)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_body(self, data, mime="text/html", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        return self.headers.get("Host") == f"{HOST}:{self.server.server_port}"

    def do_GET(self):
        if not self.local():
            return self.send_error(403)
        path = urlsplit(self.path).path
        if path == "/":
            body = Path(__file__).with_name("control.html").read_text(encoding="utf-8")
            return self.send_body(body.replace("{{token}}", TOKEN).encode())
        if path.startswith("/reader/"):
            report = self.server.reports.get(path)
            if report and report.is_file():
                return self.send_body(report.read_bytes())
        self.send_error(404)

    def do_POST(self):
        if (not self.local() or self.headers.get("X-Orbit") != TOKEN
                or self.headers.get_content_type() != "application/json"):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if not 0 < length <= 4096:
                return self.send_error(413)
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload,dict):
                return self.send_error(400)
            text = payload.get("text", "")
            topics, excluded = parse_request(text)
            if self.path == "/api/interpret":
                result = dict(ok=True, topics=topics, excluded=excluded)
            elif self.path == "/api/action":
                if not LOCK.acquire(blocking=False):
                    raise UserError("上一份简报仍在生成，请稍后再试。")
                try:
                    report = generate(text)
                    route = "/reader/" + secrets.token_urlsafe(16)
                    self.server.reports[route] = report["path"]
                    result = dict(ok=True, url=route, message=report["message"], logs=report["logs"])
                finally:
                    LOCK.release()
            else:
                return self.send_error(404)
        except UserError as exc:
            result = dict(ok=False, message=str(exc))
        except Exception as exc:
            result = dict(ok=False, message="生成失败，请检查网络和保存位置。", logs=[type(exc).__name__])
        self.send_body(json.dumps(result,ensure_ascii=False).encode(),"application/json")


def main():
    with ThreadingHTTPServer((HOST, 0),Handler) as server:
        server.reports = {}
        address = f"http://{HOST}:{server.server_port}/"
        print(address,flush=True)
        if "--no-browser" not in sys.argv:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
