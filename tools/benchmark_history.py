"""Benchmark a real, hidden Tk history dialog on synthetic local reports, without network access."""
from __future__ import annotations

import argparse
import statistics
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import briefing, history
from scripts.desktop_app import App
from scripts.history_dialog import HistoryDialog


def prepare(folder, count):
    groups = {}
    for subject in ("茶园", "博物馆"):
        groups[subject] = [
            dict(title=f"{subject}的专题展览第 {n} 期将在本周六开放",
                 source="示例日报", url=f"https://example.org/{len(groups)}/{n}", date="2026-01-01")
            for n in range(12)
        ]
    page = briefing.page(groups)
    for n in range(count):
        html = page if n % 2 else page.replace("茶园", "茶山")
        (folder / f"20260101-120000-{n:06d}.html").write_text(html, encoding="utf-8")


def benchmark(folder, count, rounds):
    root = tk.Tk()
    root.withdraw()
    app = App(root, folder)
    try:
        with patch.object(history, "identities", count_identities):
            start = time.perf_counter()
            dialog = HistoryDialog(app, lambda _: None)
            dialog.window.attributes("-alpha", 0)
            while len(dialog.items) < count:
                root.update()
                if time.perf_counter() - start > 120:
                    raise TimeoutError("History did not load in two minutes")
                time.sleep(0.002)
            loaded = time.perf_counter() - start
            assert len(dialog.tree.get_children()) == count
            print(f"{count} 份简报，每份 24 条；加载 {loaded * 1000:.1f} ms，"
                  f"比对键计算 {count_identities.calls} 次")
            samples = []
            for _ in range(rounds):
                start = time.perf_counter()
                dialog.term.set("茶园")
                root.update_idletasks()
                assert len(dialog.tree.get_children()) == count // 2
                dialog.term.set("")
                root.update_idletasks()
                assert len(dialog.tree.get_children()) == count
                samples.append((time.perf_counter() - start) * 1000)
            print(f"筛选再清空，{rounds} 次中位数 {statistics.median(samples):.2f} ms")
            dialog.follow_up()
            assert app.baseline.count == 24 and app.baseline.keys
    finally:
        app.close()


original = history.identities


def count_identities(*args):
    count_identities.calls += 1
    return original(*args)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=int, default=1000)
    parser.add_argument("--rounds", type=int, default=9)
    args = parser.parse_args()
    if not 2 <= args.records <= 1_000_000 or args.rounds < 1:
        parser.error("Use at least two records and one round.")
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)
        prepare(path, args.records)
        count_identities.calls = 0
        benchmark(path, args.records, args.rounds)
