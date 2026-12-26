"""Compare six-topic follow-ups with synthetic results, never contacting an information source."""
from __future__ import annotations

import argparse
import hashlib
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import briefing, history

TOPICS = ("成都周末徒步", "上海亲子展览", "武汉马拉松", "杭州地铁", "云南咖啡", "广州图书馆")


def benchmark(folder, rounds):
    now = time.time()

    def item(topic, n):
        return dict(
            title=f"{topic}专题第{n}期正在筹备发布",
            url=f"https://example.org/{topic}/{n}",
            stamp=now - 120 - n,
            date="2026-06-01",
            source="日报" + str(n % 12),
            excerpt="当地活动和安排线路介绍",
        )

    def fetch(provider, query):
        if query not in TOPICS or provider not in briefing.PROVIDERS:
            return []
        start = 0 if provider == "Bing 新闻" else 50
        return [item(query, n) for n in range(start, start + 50)]

    path = folder / "20260601-150000-123456.html"
    previous = {q: [item(q, n + 200) for n in range(12)] for q in TOPICS}
    path.write_text(briefing.page(previous), encoding="utf-8")
    prior = history.inspect(path)
    samples = []
    results = set()
    for i in range(rounds + 1):
        t = time.perf_counter()
        report = briefing.generate("、".join(TOPICS), folder=folder, fetch=fetch, baseline=prior)
        saved = history.inspect(report["path"])
        digest = hashlib.sha256("\n".join(sorted(saved.keys)).encode()).hexdigest()[:16]
        results.add(digest)
        if i:
            samples.append((time.perf_counter() - t) * 1000)
        assert saved.count == 72 and saved.topics == TOPICS
    assert len(results) == 1
    print(f"6 个话题，600 条候选，选出 72 条；{rounds} 次中位数 {statistics.median(samples):.2f} ms，"
          f"结果摘要 {results.pop()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=9)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("Use at least one round.")
    with tempfile.TemporaryDirectory() as root:
        benchmark(Path(root), args.rounds)
