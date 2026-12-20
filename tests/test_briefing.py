import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import briefing as b


def sample(topic, n=0):
    return {
        "title": f"{topic} · {n}",
        "source": f"示例媒体{n % 8}",
        "date": "2026-01-01",
        "stamp": time.time() - 200 + n,
        "url": f"https://example.org/{n}",
    }


class ReaderTest(unittest.TestCase):
    def test_free_form(self):
        self.assertEqual(
            b.parse_request("我想看城市骑行、云南咖啡，不要广告和招聘"),
            (["城市骑行", "云南咖啡"], ["广告", "招聘"]),
        )
        self.assertEqual(b.parse_request("我只想关注博物馆夜游")[0], ["博物馆夜游"])
        self.assertEqual(b.parse_request("AI、ai、C++")[0], ["AI", "C++"])
        self.assertEqual(b.parse_request("我想看全球经济和网络安全，不要医疗内容")[1], ["医疗"])

    def test_no_fallback(self):
        for text in ("", "   ", "只想看", "不要科技", "x@example.org", "a" * 250, "1、2、3、4、5、6、7"):
            with self.subTest(text=text), self.assertRaises(b.UserError):
                b.parse_request(text)

    def test_feed_and_links(self):
        body = b"""<rss><channel><item><title>Title - Press</title><source>Press</source>
        <link>https://www.bing.com/news/apiclick.aspx?url=https%3A%2F%2Fexample.org%2Fa</link>
        <pubDate>Wed, 16 Dec 2026 13:09:00 GMT</pubDate></item></channel></rss>"""
        item = b.parse_feed(body)[0]
        self.assertEqual(item["url"], "https://example.org/a")
        self.assertEqual(item["title"], "Title")
        for u in [
            "file:///tmp/path",
            "javascript:alert(1)",
            "https://localhost/",
            "https://127.0.0.1",
            "https://login@example.com",
            "https://example.org:8000/",
        ]:
            self.assertFalse(b.safe_link(u))
        for value in (b"<html></html>", b"<!DOCTYPE rss><rss/>", b"a" * (b.MAX_BYTES + 1)):
            with self.assertRaises(ValueError):
                b.parse_feed(value)

    def test_escapes_titles_and_input(self):
        result = b.page({"<unsafe>": [sample("<iframe>")]})
        self.assertNotIn("<unsafe>", result)
        self.assertNotIn("<iframe>", result)
        self.assertIn("&lt;iframe&gt;", result)

    def test_partial_success_and_limits(self):
        def fake(provider, topic):
            if provider == "Bing 新闻":
                raise TimeoutError()
            return [sample("广告", 100)] + [sample(topic, n) for n in range(20)] + [sample(topic, 19)]

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            updates = []
            report = b.generate(
                "城市骑行，不要广告", lambda n, *args: updates.append(n), folder=folder, fetch=fake
            )
            self.assertEqual(updates[-1], 100)
            self.assertEqual(report["count"], 12)
            self.assertIn("部分来源", report["message"])
            data = report["path"].read_text(encoding="utf-8")
            self.assertNotIn("广告", data)
            self.assertIn("城市骑行", data)
            self.assertNotIn("城市骑行", report["path"].name)
            self.assertEqual(data.count("<article>"), 12)
            self.assertEqual(list(folder.iterdir()), [report["path"]])

    def test_duplicates_and_exclusion(self):
        seen = set()
        chosen = b.select([sample("出行"), sample("出行"), sample("医院开业", 1)], "出行", ["医疗"], seen)
        self.assertEqual(len(chosen), 1)
        self.assertFalse(b.select([sample("出行")], "出行", [], seen))

    def test_failure_keeps_previous(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            saved = b.generate("图书馆", folder=folder, fetch=lambda p, t: [sample(t)])["path"]

            def offline(*args):
                raise TimeoutError()

            for fail in (offline, lambda *args: []):
                with self.assertRaises(b.UserError):
                    b.generate("城市更新", folder=folder, fetch=fail)
                self.assertEqual(list(folder.iterdir()), [saved])

    def test_explicit_queries_only(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(b, "download", side_effect=lambda p, t: [sample(t)]) as get,
        ):
            b.generate("古琴修复，不要广告", folder=Path(temp))
            self.assertEqual([c.args[1] for c in get.call_args_list], ["古琴修复"] * 2)

    def test_empty_topic_does_not_block_other_topics(self):
        with tempfile.TemporaryDirectory() as temp:

            def fake(provider, topic):
                return [] if topic == "骑行" else [sample("印刷术")]

            r = b.generate("骑行、印刷术", folder=Path(temp), fetch=fake)
            self.assertEqual(r["missing"], ["骑行"])
            self.assertEqual(r["count"], 1)


if __name__ == "__main__":
    unittest.main()
