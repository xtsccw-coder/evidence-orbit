import errno
import re
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from scripts import briefing as b
from scripts import demo, history, intent, providers


def item(title="云南咖啡", n=1, age=0):
    return {
        "title": title,
        "url": f"https://example.org/story/{n}",
        "source": "示例日报",
        "date": "2026-06-01",
        "stamp": time.time() - age * 86400 - 60,
    }


class RequestTests(unittest.TestCase):
    def test_time_and_noise(self):
        for text, topic, days in [
            ("帮我看看这周的开源模型，有什么新消息？", "开源模型", 7),
            ("给我看看最近三天的云南咖啡", "云南咖啡", 3),
            ("想了解过去一个月的博物馆夜游活动", "博物馆夜游活动", 30),
            ("近两周 AI 的最新进展", "AI", 14),
            ("我想看一周内的杭州周末亲子游，最好是免费的", "杭州周末亲子游", 7),
            ("最近7天有哪些关于人工智能的新闻？", "人工智能", 7),
            ("今日头条", "今日头条", None),
            ("本周末上海亲子展览", "本周末上海亲子展览", None),
            ("Python 3.13", "Python 3.13", None),
        ]:
            with self.subTest(text=text):
                self.assertEqual(b.time_request(text)[1], days)
                self.assertEqual(b.parse_request(text), ([topic], []))
        self.assertEqual(
            b.parse_request("我想知道最近一周新能源车和固态电池有哪些进展，不看广告"),
            (["新能源车", "固态电池"], ["广告"]),
        )

    def test_duration_phrases(self):
        for text, days in [
            ("近十四天的茶园", 14),
            ("过去半个月的茶园", 15),
            ("最近两个星期的茶园", 14),
            ("近八十九日的茶园", 89),
            ("21天以内的茶园", 21),
            ("茶园 in the past 2 weeks", 14),
            ("past month 茶园", 30),
            ("茶园 last 48 days", 48),
            ("过去十天的茶园", 10),
        ]:
            with self.subTest(text=text):
                self.assertEqual(b.time_request(text)[1], days)
                self.assertEqual(b.parse_request(text)[0], ["茶园"])

    def test_keep_numbers_and_ambiguous_periods(self):
        for text in (
            "《过去十四天》",
            "近91天",
            "Python 3.14",
            "7天无理由退货",
            "近两周和近三天",
            "last weekend",
            "《The Last Days》",
            "今日头条",
        ):
            self.assertEqual(b.time_request(text), (text, None))

    def test_manual_override(self):
        def fetch(provider, topic):
            self.assertEqual(topic, "云南咖啡")
            return [item(age=5)]

        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(b.UserError):
                b.generate("最近三天的云南咖啡", folder=Path(d), fetch=fetch)
            report = b.generate("最近三天的云南咖啡", folder=Path(d), fetch=fetch, days=7)
            self.assertEqual(history.inspect(report["path"]).days, 7)

    def test_topic_mixups(self):
        self.assertNotIn(("BBC World", ""), providers.routes("世界杯"))
        self.assertFalse(b.relevance(item("世界各国文化交流活动开幕"), "世界杯", ""))
        self.assertFalse(
            b.relevance(
                dict(item("Large data rooms model"), channel="Hacker News"), "开源大模型", "large model"
            )
        )
        self.assertFalse(b.relevance(item("Coffee expo"), "云南咖啡", "Yunnan coffee"))
        self.assertTrue(b.relevance(item("Yunnan coffee expo"), "云南咖啡", "Yunnan coffee"))

    def test_avoid_promotional_titles_and_off_topic_items(self):
        self.assertFalse(b.select([item("夜游攻略+FAQ，闭眼选")], "夜游", ["广告"], set()))
        self.assertFalse(b.select([item("博物馆春季开幕")], "博物馆夜游", [], set()))
        self.assertTrue(b.select([item("博物馆夜间开放至零点")], "博物馆夜游", [], set()))

    def test_fixed_feeds(self):
        for topic, name in [("博物馆", "文化"), ("世界杯", "体育"), ("咖啡", "生活"), ("高考", "教育")]:
            self.assertIn(("中新网·" + name, ""), providers.routes(topic))
        self.assertEqual(b.publisher("www.chinanews.com.cn"), b.publisher("中国新闻网"))


class HistoryTests(unittest.TestCase):
    def test_no_hardlink_drive_reserves_names_and_cleans_failed_writes(self):
        with tempfile.TemporaryDirectory() as d:
            src, dest = Path(d) / "temp", Path(d) / "report.html"
            src.write_bytes(b"new")
            dest.write_bytes(b"old")
            with (
                patch.object(b.os, "name", "posix"),
                patch.object(b.os, "link", side_effect=OSError(errno.ENOTSUP, "unsupported")),
            ):
                with self.assertRaises(FileExistsError):
                    b._publish_new(src, dest)
                self.assertEqual(dest.read_bytes(), b"old")
                dest.unlink()
                with patch.object(b.os, "replace", side_effect=PermissionError()), self.assertRaises(PermissionError):
                    b._publish_new(src, dest)
                self.assertFalse(dest.exists())
                b._publish_new(src, dest)
                self.assertEqual(dest.read_bytes(), b"new")

    def test_simultaneous_saves_never_replace_existing_reports(self):
        class FrozenClock(datetime):
            @classmethod
            def now(cls):
                return cls(2026, 6, 1, 11, 30, 0, 999999)

        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(b, "datetime", FrozenClock),
            patch.object(b.time, "time_ns", return_value=999999),
            ThreadPoolExecutor(max_workers=3) as pool,
        ):
            folder = Path(d)
            previous = folder / "20260601-113000-999999.html"
            previous.write_text("保留已有文件", encoding="utf-8")

            def save(topic):
                return b.generate(topic, folder=folder, fetch=lambda *args: [item(topic)])["path"]

            topics = ["茶园", "古琴", "书展"]
            paths = list(pool.map(save, topics))
            self.assertEqual(previous.read_text(encoding="utf-8"), "保留已有文件")
            self.assertEqual(len(set(paths)), 3)
            self.assertEqual(set(folder.iterdir()), {previous, *paths})
            self.assertEqual([history.inspect(p).topics for p in paths], [(t,) for t in topics])

    def test_title_cannot_change_the_report_period(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "20260601-113000-000001.html"
            for title in ("近 7 天的上海", "近 99 天", "近 00 天"):
                with self.subTest(title=title):
                    path.write_text(b.page({title: [item(title)]}, days=14), encoding="utf-8")
                    self.assertEqual(history.inspect(path).days, 14)
                    self.assertEqual(history.inspect(path, summary_only=True).days, 14)

            for summary, expected in (
                ('<div class="summary"><div>近 3 天　·　<b>1</b> 条资料</div></div>', 3),
                ("<p>近 90 天　·　1 条资料</p>", 90),
                ("<p>近 99 天　·　1 条资料</p>", 30),
            ):
                path.write_text(
                    '<title>证据轨道</title><body><h1>我的专题简报</h1>' + summary
                    + '<section id="t1"><h2>茶园</h2><article><a href="https://example.org/a">茶园</a></article></section>',
                    encoding="utf-8",
                )
                self.assertEqual(history.inspect(path).days, expected)

    def test_history_listing_defers_comparison_keys_until_follow_up(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            path = folder / "20260601-113000-000001.html"
            path.write_text(b.page({"茶园": [item("茶园采收季")]}, days=14), encoding="utf-8")
            (folder / "20260601-113000-000002.html").write_text(
                b.page({"不应出现": [item("无效", n) for n in range(73)]}), encoding="utf-8"
            )
            with patch.object(history, "identities", wraps=history.identities) as identities:
                listing, = history.reports(folder, summaries_only=True)
                identities.assert_not_called()
                self.assertEqual((listing.topics, listing.days, listing.count), (("茶园",), 14, 1))
                self.assertFalse(hasattr(listing, "keys"))
                prior = history.inspect(listing.path)
                self.assertEqual(identities.call_count, 1)
                self.assertFalse(prior.is_new(item("茶园采收季")))

    def test_follow_up_keeps_literal_titles_and_does_not_add_filters(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "20260601-113000-000001.html"
            for query in (
                "“Rick and Morty”和颐和园",
                "《过去十四天》",
                "「甲、乙」、全球经济",
                "“只看新闻”、茶园",
                "茶园、“免费的”",
                "「甲”和乙」、茶园",
            ):
                with self.subTest(query=query):
                    topics, _ = b.parse_request(query)
                    path.write_text(b.page({t: [item(t)] for t in topics}, days=7), encoding="utf-8")
                    prior = history.inspect(path)
                    restored = b.follow_up_text(prior.topics)
                    self.assertEqual(b.interpret(restored), (topics, [], intent.Filters()))
                    self.assertIsNone(b.time_request(restored)[1])
            self.assertEqual(b.follow_up_text(("城市骑行", "茶园")), "城市骑行、茶园")

    def test_fresh_before_limits(self):
        old = [item("茶园旧闻" + str(n), n) for n in range(2)]
        added = item("茶园采收季", 5, age=12)
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            first = b.generate("茶园", folder=folder, fetch=lambda *args: old)
            baseline = history.inspect(first["path"])
            second = b.generate("茶园", folder=folder, baseline=baseline, fetch=lambda *args: old + [added])
            self.assertEqual(second["count"], 2)
            self.assertIn("新增 1 条", second["message"])
            self.assertIn("茶园采收季", second["path"].read_text(encoding="utf-8"))

    def test_syndication_and_updates(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "20260601-113000-000001.html"
            path.write_text(b.page({"地铁": [item("城市地铁北延线周五正式开始试运行")]}), encoding="utf-8")
            prior = history.inspect(path)
            self.assertFalse(prior.is_new(item("城市地铁北延线于周五正式开始试运行", 2)))
            self.assertTrue(prior.is_new(item("城市地铁北延线周五暂停试运行", 3)))
            self.assertTrue(prior.is_new(item("城市地铁北延线周五正式开始试运行后暂停", 4)))

    def test_follow_up_only_compares_rewrites_with_matching_facts(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "20260601-113000-000001.html"
            rows = [item(f"城市地铁{n}号线周五正式开始试运行", n) for n in range(1, 13)]
            path.write_text(b.page({"地铁": rows}), encoding="utf-8")
            prior = history.inspect(path)
            with patch.object(history, "_similar_wording", wraps=history._similar_wording) as compare:
                self.assertFalse(prior.is_new(item("城市地铁3号线于周五正式开始试运行", 30)))
                self.assertTrue(prior.is_new(item("城市地铁13号线周五正式开始试运行", 31)))
                self.assertTrue(prior.is_new(item("城市地铁3号线周五暂停试运行", 32)))
                # The same URL still takes precedence over an entirely different headline.
                self.assertFalse(prior.is_new(item("另一则消息", 1)))
                self.assertEqual(compare.call_count, 1)

    def test_versions_and_numbers(self):
        rows = [item("公开工具正式版本 v1.12 发布", 1), item("公开工具正式版本 v11.2 发布", 2)]
        self.assertEqual(len(b.select(rows, "公开工具", [], set())), 2)
        self.assertFalse(
            history.similar("本周六城市马拉松将有3000人参加", "本周六城市马拉松将有3001人参加")
        )

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            path = folder / "20260601-113000-000001.html"
            path.write_text(b.page({"咖啡 & 茶": [item("茶 & 咖啡")]}, days=14), encoding="utf-8")
            r = history.inspect(path)
            self.assertEqual(r.topics, ("咖啡 & 茶",))
            self.assertEqual((r.days, r.count), (14, 1))
            self.assertFalse(r.is_new(item("茶、咖啡", 3)))
            self.assertFalse(
                r.is_new(dict(item("改了标题"), url="https://example.org/story/1?utm_medium=rss#link"))
            )
            self.assertTrue(r.is_new(item("咖啡新品", 2)))
            s = b.page({"咖啡": [item("茶 & 咖啡"), item("咖啡新品", 2)]}, baseline=r)
            self.assertEqual(s.count('class="fresh"'), 1)
            self.assertIn("只看新增", s)
            path.write_text(s, encoding="utf-8")
            self.assertFalse(history.inspect(path).is_new(item("咖啡新品", 3)))

    def test_legacy_and_unrelated(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            legacy = folder / "20260529-120000-000000.html"
            legacy.write_text(
                '<title>我的专题简报 · 证据轨道</title><section id="t1"><h2>开源软件</h2>'
                '<article><a href="https://example.org/a" target="_blank">示例软件 <span>↗</span></a></article></section>',
                encoding="utf-8",
            )
            (folder / "20260531-112200-000000.html").write_bytes(b"\xff")
            (folder / "20260531-120000-000000.html").write_text("<p>other</p>")
            (folder / "other.html").write_bytes(legacy.read_bytes())
            reports = list(history.reports(folder))
            self.assertEqual([x.path for x in reports], [legacy])
            self.assertFalse(reports[0].is_new(item("示例软件")))

    def test_cancel_during_fetch_and_save(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            for stage in ("fetch", "save"):
                control = b.RunControl()

                def fetch(*args, stage=stage, control=control):
                    if stage == "fetch":
                        control.stop()
                    return [item()]

                def progress(percent, *args, stage=stage, control=control):
                    if stage == "save" and percent == 94:
                        control.stop()

                with self.assertRaises(b.Cancelled):
                    b.generate("云南咖啡", progress, folder=folder, fetch=fetch, cancel=control)
                self.assertFalse(list(folder.iterdir()))

    def test_cancel_during_planning(self):
        with tempfile.TemporaryDirectory() as d:
            control = b.RunControl()

            def plan(*args):
                control.stop()
                return {"云南咖啡": ""}, []

            with (
                patch("scripts.ai.plan", side_effect=plan),
                patch.object(b, "download") as download,
                self.assertRaises(b.Cancelled),
            ):
                b.generate("云南咖啡", folder=Path(d), model={"provider": "demo"}, cancel=control)
            download.assert_not_called()

    def test_demo(self):
        s = demo.preview()
        self.assertIn("虚构示例", s)
        self.assertIn("<h1>阅读站体验版</h1>", s)
        self.assertIn('<i class="logo"', s)
        self.assertIn('<div class="compare">', s)
        self.assertIn("<aside><strong>", s)
        self.assertNotIn("example.org", s)
        self.assertEqual(s.count('data-demo="'), 5)
        self.assertEqual(s.count('class="fresh"'), 3)
        for target in re.findall(r'(?:href="#|data-demo=")([^"]+)"', s.split("<script>")[0]):
            self.assertIn('id="' + target + '"', s)

    def test_download_examples_match_reader(self):
        landing = (Path(__file__).resolve().parents[1] / "site/download.html").read_text(encoding="utf-8")
        reader = demo.preview()
        cards = re.findall(r'<div class="story( new)?">(.*?)<small>(.*?)</small></div>', landing)
        self.assertTrue(cards)
        for is_new, heading, meta in cards:
            title = re.sub(r"<[^>]+>新增</span>", "", heading)
            with self.subTest(title=title):
                article = next(a for a in re.findall(r"<article>(.*?)</article>", reader) if title in a)
                self.assertEqual(bool(is_new), 'class="fresh"' in article)
                self.assertEqual(bool(is_new), 'class="fresh"' in heading)
                kind, source, month, day = re.fullmatch(
                    r"<span[^>]*>([^<]+)</span>(.+?)\s*·\s*(\d+) 月 (\d+) 日", meta
                ).groups()
                self.assertIn(f"{kind} · {source} · 2026-{month}-{day}</small>", article)
