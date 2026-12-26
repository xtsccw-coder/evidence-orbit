import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import ai, history, intent, providers
from scripts import briefing as b


def row(title, number=0, **extra):
    return {
        "title": title,
        "date": "2026-01-01",
        "stamp": time.time() - 15,
        "url": f"https://example.org/item/{number}",
        "source": "示例日报",
        **extra,
    }


class SearchQualityTests(unittest.TestCase):
    def test_explicit_version_applies_to_news_and_project_feeds(self):
        topic = "Python 3.13 版本更新"
        for channel in ("Bing 新闻", "Google 新闻", "Python 博客", "Python 发布"):
            for version in ("3.13", "3.13.2", "3.13rc1", "v3.13.0"):
                with self.subTest(channel=channel, version=version):
                    self.assertTrue(b.relevance(row(f"Python {version} 发布", channel=channel), topic, "Python"))
            for version in ("3.12.1", "3.130", "13.13", "1.3.13", ""):
                with self.subTest(channel=channel, version=version):
                    self.assertFalse(b.relevance(row(f"Python {version} 发布", channel=channel), topic, "Python"))
        self.assertFalse(b.relevance(row("Python 入门指南"), "Python 3.13", "Python"))
        self.assertFalse(b.relevance(row("其他软件 3.13 发布"), "Python 3.13", "Python"))
        self.assertFalse(b.relevance(row("VS Code 1.80 更新"), "VS Code 1.95 版本", "VS Code"))
        for name in ("uv", "Transformers"):
            topic = f"{name} 1.20 版本发布"
            self.assertIn((name + " 发布", ""), providers.routes(topic))
            self.assertFalse(b.relevance(row(f"{name} 1.2 发布"), topic, name))
            self.assertTrue(b.relevance(row(f"{name} v1.20.1 已发布"), topic, name))
        self.assertNotIn("Hugging Face", dict(providers.routes("Hugging Face Transformers 4.55 更新")))
        self.assertTrue(b.relevance(row("Python v3.13 已发布"), "Python 3.13", "Python"))
        self.assertEqual(providers.routes("Python 3.13", kind="开源项目"), [("GitHub", "Python 3.13")])
        self.assertEqual(providers.translation("Ollama v0.6.1 更新"), "Ollama v0.6.1")
        self.assertTrue(b.relevance(row("Python 维护通知", excerpt="3.13.1 修复多个问题"), "Python 3.13", "Python"))
        self.assertTrue(b.relevance(row("Python 新版发布"), "Python 版本更新", "Python"))
        self.assertTrue(b.relevance(row("城市自行车活动"), "城市骑行", ""))
        self.assertTrue(b.relevance(row("多个开源语言模型落地"), "开源大模型", "open source LLM"))

    def test_generic_fragments_do_not_stand_in_for_a_whole_subject(self):
        for topic, other, relevant in [
            ("量子计算", "云计算峰会开幕", "量子计算新进展"),
            ("图神经网络", "社交网络引发关注", "Graph neural network training"),
            ("大语言模型", "模型玩具新品发布", "European LLM research"),
            ("Python 机器学习", "Python 入门教程", "Machine learning with Python"),
            ("全球经济", "国内经济数据", "世界经济走向"),
            ("开源大模型", "开源工具模型外观设计", "多个开源语言模型落地"),
            ("量子计算论文", "云计算研究论文", "量子计算研究论文"),
        ]:
            with self.subTest(topic=topic):
                self.assertFalse(b.relevance(row(other), topic, providers.translation(topic)))
                self.assertTrue(b.relevance(row(relevant), topic, providers.translation(topic)))

    def test_names_and_quotes(self):
        self.assertEqual(
            b.parse_request("呼和浩特的音乐节和颐和园展览")[0], ["呼和浩特的音乐节", "颐和园展览"]
        )
        self.assertEqual(
            b.parse_request("我想看“Rick and Morty”和「甲、乙」，排除《甲和乙》"),
            (["Rick and Morty", "甲、乙"], ["甲和乙"]),
        )
        self.assertEqual(b.parse_request("《今日说法》和 C++")[0], ["今日说法", "C++"])
        self.assertIsNone(b.time_request("《今天》")[1])
        self.assertEqual(b.time_request("近两周的《今天》")[1], 14)
        self.assertEqual(b.parse_request("“只看新闻”")[0], ["只看新闻"])
        with self.assertRaises(b.UserError):
            b.parse_request("“a@example.org”")

    def test_named_sources(self):
        topics, excluded, rule = b.interpret("杭州地铁，只看中文新闻，排除来源：搜狐、腾讯网")
        self.assertEqual((topics, excluded), (["杭州地铁"], []))
        self.assertEqual((rule.kind, rule.language), ("资讯", "中文"))
        self.assertFalse(rule.accepts_source(row("地铁", source="QQ News")))
        self.assertFalse(rule.accepts_source(row("地铁", source="Sohu")))
        self.assertTrue(rule.accepts_source(row("地铁", source="本地日报")))
        with self.assertRaises(b.UserError):
            b.interpret("地铁，只看来源：日报，排除来源：日报")

    def test_domain_filter_and_subdomains(self):
        _, _, rule = b.interpret("茶园，只看来源：example.org")
        self.assertTrue(rule.accepts_source(row("茶园", url="https://news.example.org/story")))
        self.assertFalse(rule.accepts_source(row("茶园", url="https://badexample.org/story")))
        self.assertFalse(rule.accepts_source(row("茶园", url="https://example.org.other.net/story")))

    def test_publisher_filter_does_not_become_a_query(self):
        calls = []

        def fetch(name, q):
            calls.append(q)
            return [row("茶园开园", source="日报"), row("茶园开放", 1, source="晚报")]

        with tempfile.TemporaryDirectory() as d:
            result = b.generate("茶园，只看来源：日报", folder=Path(d), fetch=fetch)
            self.assertEqual(set(calls), {"茶园"})
            self.assertEqual(result["count"], 1)
            self.assertNotIn("晚报", result["path"].read_text(encoding="utf-8"))

    def test_filter_scope(self):
        for query, subject, kind, language in [
            ("固态电池，只看论文", "固态电池", "论文", ""),
            ("只看固态电池的论文", "固态电池", "论文", ""),
            ("只看中文新闻，云南咖啡", "云南咖啡", "资讯", "中文"),
            ("Python 数据分析，只看 GitHub 项目", "Python 数据分析", "开源项目", ""),
            ("量子计算，只看英文论文", "量子计算", "论文", "英文"),
            ("语音识别，只看模型", "语音识别", "模型", ""),
            ("只看新闻传播史", "新闻传播史", "", ""),
        ]:
            with self.subTest(query=query):
                self.assertEqual(b.interpret(query), ([subject], [], intent.Filters(kind, language)))
        for bad in ["只看论文", "只看学术论文", "足球，只看中文，只看英文", "数学，只看论文，只看新闻"]:
            with self.subTest(bad=bad), self.assertRaises(b.UserError):
                b.parse_request(bad)

    def test_routing(self):
        self.assertEqual(
            providers.routes("Python 数据分析", kind="开源项目"), [("GitHub", "Python data analysis")]
        )
        self.assertEqual(
            providers.routes("固态电池", kind="论文"),
            [("OpenAlex", "solid state battery"), ("Crossref", "solid state battery")],
        )
        self.assertEqual(providers.routes("固态电池", kind="论文", language="中文")[0][1], "固态电池")
        self.assertEqual(providers.routes("语音识别", kind="模型"), [("Hugging Face", "whisper")])
        self.assertIn(
            ("Bing 新闻", "quantum computing"), providers.routes("量子计算", kind="资讯", language="英文")
        )

    def test_limits_apply_even_with_a_model(self):
        calls = []

        def fetch(provider, term):
            calls.append((provider, term))
            return [
                row("固态电池研究进展"),
                row("Solid-State Batteries in Vehicles", 1),
                row("EV market forecast", 2),
            ]

        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(ai, "plan", return_value=({"电池股行情": ""}, [])),
            patch.object(ai, "digest", return_value={}),
        ):
            result = b.generate(
                "固态电池，只看英文论文", folder=Path(d), model={"provider": "test"}, fetch=fetch
            )
            self.assertEqual(result["count"], 1)
            self.assertEqual(
                set(calls), {("Crossref", "solid state battery"), ("OpenAlex", "solid state battery")}
            )
            self.assertIn("Solid-State Batteries", result["path"].read_text(encoding="utf-8"))

    def test_locality_and_activities(self):
        cases = [
            ("上海亲子展览", "北京儿童摄影展", "上海儿童摄影展"),
            ("成都周末徒步", "历时99天，从成都徒步到北京", "成都龙泉山周末徒步线路"),
            ("云南咖啡", "云南茶叶出口增长", "云南咖啡进入采收季"),
            ("武汉马拉松", "武汉今日天气", "武汉马拉松下周开跑"),
        ]
        for topic, bad, good in cases:
            with self.subTest(topic=topic):
                self.assertFalse(b.relevance(row(bad), topic, ""))
                self.assertTrue(b.relevance(row(good), topic, ""))

    def test_local_retry(self):
        calls = []

        def fetch(name, q):
            calls.append((name, q))
            if q == "成都 徒步":
                return [row("成都周末徒步线路"), row("深圳周末徒步线路", 1)]
            return []

        with tempfile.TemporaryDirectory() as d:
            report = b.generate("成都周末徒步", folder=Path(d), fetch=fetch)
            self.assertEqual(report["count"], 1)
            self.assertIn(("Bing 新闻", "成都 徒步"), calls)
            self.assertNotIn("深圳周末徒步", report["path"].read_text(encoding="utf-8"))

    def test_project_scope(self):
        rows = [
            row("python-telegram-bot/python-telegram-bot", channel="GitHub"),
            row("pandas-dev/pandas", 1, channel="GitHub", excerpt="Data analysis library for Python"),
            row("Python 之父加盟微软", 2),
        ]
        result = b.select(rows, "Python 数据分析开源项目", [], set(), english="Python data analysis")
        self.assertEqual([r["title"] for r in result], ["pandas-dev/pandas"])

    def test_doi_and_tracking_dedup(self):
        rows = [
            row("茶园气候", url="https://doi.org/10.1234/ABC"),
            row("茶园种植", url="https://dx.doi.org/10.1234/abc?utm_source=email"),
            row("茶园开放", url="https://example.org/a?item=1&utm_source=email", source="第二家"),
            row("茶园游记", url="https://example.org/a?item=1", source="第二家"),
        ]
        self.assertEqual(len(b.select(rows, "茶园", [], set())), 2)
        self.assertTrue(set(history.identities("C++", "")).isdisjoint(history.identities("C#", "")))
        self.assertTrue(
            set(history.identities("茶园扩建 - 中国日报网", "")) & set(history.identities("茶园扩建", ""))
        )

    def test_stale_promotion(self):
        self.assertFalse(b.select([row("2017武汉马拉松今天开始报名")], "武汉马拉松", [], set()))
        self.assertTrue(b.select([row("2017武汉马拉松今天开始报名")], "2017武汉马拉松", [], set()))

    def test_article_types(self):
        sample = {
            "results": [
                {
                    "type": kind,
                    "title": "Example",
                    "id": "https://example.org/paper",
                    "publication_date": "2026-05-02",
                }
                for kind in ("article", "book-chapter", "retraction")
            ]
        }
        sample["results"].append(dict(sample["results"][0], is_retracted=True))
        self.assertEqual(
            len(providers.parse_index("OpenAlex", json.dumps(sample), b.safe_link, b.clean)), 1
        )

    def test_slow_source_cannot_change_saved_result(self):
        gate = threading.Event()
        arrived = threading.Event()

        def fetch(name, q):
            if name == "Bing 新闻":
                gate.wait(3)
                arrived.set()
                return [row("茶园晚到", 2)]
            return [row("茶园新品")]

        try:
            with tempfile.TemporaryDirectory() as d, patch.object(b, "SEARCH_SECONDS", 0.3):
                result = b.generate("茶园", folder=Path(d), fetch=fetch)
                self.assertFalse(arrived.is_set())
                self.assertIn("部分来源", result["message"])
                gate.set()
                self.assertTrue(arrived.wait(1))
                self.assertNotIn("晚到", result["path"].read_text(encoding="utf-8"))
        finally:
            gate.set()
