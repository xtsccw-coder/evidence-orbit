#!/usr/bin/env python3
"""Simple entry point for Evidence Orbit."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run(*args: str) -> int:
    return subprocess.call([sys.executable, *args], cwd=ROOT)


def menu() -> int:
    print("\n证据轨道 · Evidence Orbit")
    print("把公开信息变成可追溯的中文简报。\n")
    print("1  打开阅读站")
    print("2  校验数据")
    print("3  重建阅读站")
    print("4  采集基础来源（HN / arXiv / GitHub）")
    print("5  采集多频道 RSS 目录")
    print("6  刷新 AI / 肿瘤放疗 / 硬件专题")
    print("7  运行完整自检")
    print("0  退出")
    choice = input("请选择 [1]: ").strip() or "1"
    actions = {
        "1": ("scripts/open_portal.py", "--serve"),
        "2": ("radar_ops.py", "validate", "--sync-csv"),
        "3": ("build_site.py",),
        "4": ("radar_ops.py", "fetch-feeds"),
        "5": ("radar_ops.py", "fetch-catalog"),
        "6": ("specials_ops.py", "fetch", "--module", "all"),
        "7": ("scripts/doctor.py",),
    }
    if choice == "0":
        return 0
    command = actions.get(choice)
    if not command:
        print("未识别的选项。")
        return 2
    return run(*command)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evidence Orbit simple launcher")
    parser.add_argument("command", nargs="?", choices=["menu", "preview", "build", "validate", "collect", "catalog", "specials", "doctor"], default="menu")
    args = parser.parse_args(argv)
    commands = {
        "preview": ("scripts/open_portal.py", "--serve"),
        "build": ("build_site.py",),
        "validate": ("radar_ops.py", "validate", "--sync-csv"),
        "collect": ("radar_ops.py", "fetch-feeds"),
        "catalog": ("radar_ops.py", "fetch-catalog"),
        "specials": ("specials_ops.py", "fetch", "--module", "all"),
        "doctor": ("scripts/doctor.py",),
    }
    return menu() if args.command == "menu" else run(*commands[args.command])


if __name__ == "__main__":
    raise SystemExit(main())
