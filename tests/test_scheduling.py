import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from scripts import briefing as b


def story(title, n):
    return {
        "title": title,
        "url": f"https://example.org/{n}",
        "source": "测试报",
        "stamp": time.time() - 20,
        "date": "2026-01-01",
    }


class SchedulingTests(unittest.TestCase):
    def test_precise_topic_keeps_story_and_original_position(self):
        def fetch(provider, q):
            if not q:
                return []
            shared = story("云南咖啡迎来采收季", 1)
            return [shared, story("咖啡的新工艺", 2)] if q == "咖啡" else [shared]

        with tempfile.TemporaryDirectory() as tmp:
            result = b.generate("咖啡、云南咖啡", folder=Path(tmp), fetch=fetch)
            self.assertEqual(result["missing"], [])
            text = result["path"].read_text(encoding="utf-8")
            self.assertEqual(text.count("云南咖啡迎来采收季"), 1)
            self.assertLess(text.index("咖啡的新工艺"), text.index("云南咖啡迎来采收季"))

    def test_feed_cache_is_copied_and_cannot_include_searches(self):
        with (
            patch.object(b, "_FEEDS", {}),
            patch.object(b, "_request", side_effect=lambda *a: [story("作品", 1)]) as request,
        ):
            rows = b.download("NASA", "")
            rows[0]["title"] = "changed"
            self.assertEqual(b.download("NASA", "")[0]["title"], "作品")
            b.download("Bing 新闻", "茶园")
            b.download("Bing 新闻", "茶园")
            self.assertEqual(request.call_count, 3)
            self.assertEqual(list(b._FEEDS), ["NASA"])

    def test_stale_feed_expires(self):
        with (
            patch.object(b, "_FEEDS", {}),
            patch.object(b, "_request", side_effect=[[story("太空", 1)], TimeoutError(), TimeoutError()]),
            patch.object(b.time, "monotonic", return_value=0) as clock,
        ):
            b.download("NASA", "")
            clock.return_value = 240
            self.assertTrue(b.download("NASA", "").stale)
            clock.return_value = 1900
            with self.assertRaises(TimeoutError):
                b.download("NASA", "")

    def test_late_feed_does_not_overwrite_newer_refresh(self):
        waiting = threading.Event()
        release = threading.Event()

        def request(*args):
            if waiting.is_set():
                return [story("新订阅", 2)]
            waiting.set()
            self.assertTrue(release.wait(3))
            return [story("旧订阅", 1)]

        with (
            patch.object(b, "_FEEDS", {}),
            patch.object(b, "_request", side_effect=request) as fetch,
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            slow = pool.submit(b.download, "NASA", "")
            try:
                self.assertTrue(waiting.wait(3))
                self.assertEqual(b.download("NASA", "")[0]["title"], "新订阅")
            finally:
                release.set()
            slow.result(timeout=3)
            self.assertEqual(b.download("NASA", "")[0]["title"], "新订阅")
            self.assertEqual(fetch.call_count, 2)

    def test_each_topic_gets_first_turn(self):
        order = []

        def fetch(name, q):
            order.append(q)
            return [story(q, ord(q[0]))] if q else []

        pool = b.concurrent.futures.ThreadPoolExecutor
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(
                b.concurrent.futures, "ThreadPoolExecutor", side_effect=lambda **kw: pool(max_workers=1)
            ),
        ):
            b.generate("电影、茶园、古琴", folder=Path(tmp), fetch=fetch)
        self.assertEqual(order[:3], ["电影", "茶园", "古琴"])
