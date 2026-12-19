#!/usr/bin/env python3
"""Open the Global Info Radar static portal locally (offline file URI or local HTTP server).

Usage:
  python scripts/open_portal.py                       # Open site/index.html directly
  python scripts/open_portal.py --no-browser          # Print target file URI without launching browser
  python scripts/open_portal.py --serve [--port 8080] # Serve site/ on 127.0.0.1:<port>
"""

from __future__ import annotations

import argparse
import functools
import http.server
import sys
import webbrowser
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
SITE_DIR = REPO_DIR / "site"
INDEX_HTML = SITE_DIR / "index.html"


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="open_portal.py",
        description="Open or locally serve the Global Info Radar static portal.",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Start a local HTTP server on 127.0.0.1:<port> serving site/.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8080,
        help="TCP port for --serve mode (default: 8080).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Print the target URI/URL without opening a web browser.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    if not INDEX_HTML.is_file():
        print(
            f"[ERR] Portal entry not found: {INDEX_HTML}\n"
            "      Run 'python build_site.py' first to generate the static portal.",
            file=sys.stderr,
        )
        return 1

    if not args.serve:
        uri = INDEX_HTML.resolve().as_uri()
        if args.no_browser:
            print(uri, flush=True)
            return 0
        print(f"[INFO] Opening offline portal: {uri}", flush=True)
        if not webbrowser.open(uri):
            print(
                f"[WARN] Could not launch default browser automatically. Open manually: {uri}",
                file=sys.stderr,
            )
        return 0

    if not (0 <= args.port <= 65535):
        print(f"[ERR] Invalid port number: {args.port} (expected 0-65535).", file=sys.stderr)
        return 2

    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler,
        directory=str(SITE_DIR.resolve()),
    )
    try:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    except OSError as exc:
        print(f"[ERR] Failed to bind 127.0.0.1:{args.port}: {exc}", file=sys.stderr)
        return 1

    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}"
    print(f"[INFO] Serving {SITE_DIR} at {url} (Ctrl+C to stop)...", flush=True)
    if args.no_browser:
        print(url, flush=True)
    else:
        if not webbrowser.open(url):
            print(
                f"[WARN] Could not launch default browser automatically. Open manually: {url}",
                file=sys.stderr,
            )

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[INFO] Local portal server stopped.", flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
