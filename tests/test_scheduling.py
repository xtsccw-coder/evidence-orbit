import tempfile
import time
import unittest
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
        with patch.object(b, "_FEEDS", {}), patch.object(b, "_request", side_effect=TimeoutError()):
            b._FEEDS["NASA"] = (time.monotonic() - 240, [story("太空", 1)])
            self.assertTrue(b.download("NASA", "").stale)
            b._FEEDS["NASA"] = (time.monotonic() - 1900, [story("太空", 1)])
            with self.assertRaises(TimeoutError):
                b.download("NASA", "")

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
