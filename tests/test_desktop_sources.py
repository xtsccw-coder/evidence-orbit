import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import ai
from scripts import briefing as b
from scripts import providers as p


def article(topic="茶园", n=0, age=0.1, source="示例日报"):
    return {
        "title": f"{topic} 事件 {n}",
        "source": source,
        "date": "2026-01-02",
        "stamp": time.time() - age * 86400,
        "url": f"https://example.org/story/{n}",
    }


class SourceTests(unittest.TestCase):
    def test_any_topic(self):
        self.assertEqual(p.routes("古琴修复"), [(x, "古琴修复") for x in p.NEWS])
        self.assertIn(("GitHub", "Rust compiler"), p.routes("Rust 编译器发布"))
        self.assertIn(("Hugging Face", "LLM"), p.routes("开源大模型", "open source LLM advances"))
        self.assertIn(("OpenAlex", "perovskite solar cell"), p.routes("钙钛矿太阳能电池论文"))
        self.assertIn(("Crossref", "battery"), p.routes("电池论文", "battery"))
        self.assertEqual(b.parse_request("开源大模型，只看有代码的，最好免费")[0], ["开源大模型"])

    def test_age_diversity_and_relevance(self):
        items = [article(n=i) for i in range(10)]
        items.extend(
            [
                article("天气", 10, source="甲"),
                article(n=11, age=31, source="乙"),
                article(n=12, age=-2, source="丙"),
                article(n=13, age=3, source="丁"),
            ]
        )
        self.assertEqual(len(b.select(items, "茶园", [], set())), 3)
        self.assertEqual(len(b.select(items, "茶园", [], set(), days=90)), 4)
        self.assertFalse(b.select([article("城市猫咪")], "城市骑行", [], set()))
        self.assertFalse(
            b.select([article("Rust 发布游戏")], "Rust 编译器发布", [], set(), english="Rust compiler")
        )
        a = article("茶园全新步道今天对外开放", 1)
        c = dict(a, title=a["title"] + "（图）", url="https://example.org/b")
        self.assertEqual(len(b.select([a, c], "茶园", [], set())), 1)

    def test_atom(self):
        raw = b"""<feed xmlns="http://www.w3.org/2005/Atom">
          <entry><title>Version 2</title><link rel="self" href="https://example.org/api"/>
          <link rel="alternate" href="https://example.org/v2"/>
          <published>2026-05-12T13:00:00Z</published><updated>2026-06-02T13:00:00Z</updated>
          <summary>&lt;p&gt;Now shipping&lt;/p&gt;</summary></entry>
          <entry><title>Bad</title><link href="file:///secret"/></entry></feed>"""
        result = b.parse_feed(raw)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["url"], "https://example.org/v2")
        self.assertEqual(result[0]["excerpt"], "Now shipping")
        self.assertGreater(result[0]["stamp"], 0)

    def test_publication_dates_and_abstracts(self):
        raw = b'<rdf:RDF xmlns:rdf="urn:rdf" xmlns:dc="urn:dc"><item><title>News</title><link>https://example.org/story</link><dc:date>2026-01-02</dc:date></item></rdf:RDF>'
        self.assertTrue(b.parse_feed(raw)[0]["stamp"])
        self.assertEqual(
            p.abstract_excerpt({"word": [0, 2, 999999999], "another": [1], "bad": [-3]}),
            "word another word",
        )
        self.assertFalse(p.abstract_excerpt(None))

    def test_release_intent_is_not_a_repository_or_model_query(self):
        names = {name for name, _ in p.routes("Ollama 版本发布")}
        self.assertIn("Ollama 发布", names)
        self.assertNotIn("Hugging Face", names)
        self.assertIn(("Hugging Face", "Llama"), p.routes("Llama"))
        self.assertNotIn("GitHub", dict(p.routes("Python 版本更新")))
        self.assertFalse(b.relevance(article("Python 入门教程"), "Python 版本更新", "Python"))
        self.assertTrue(b.relevance(article("Python 3.15 is now available"), "Python 版本更新", "Python"))

    def test_releases(self):
        self.assertIn(("Ollama 发布", ""), p.routes("Ollama 版本更新"))
        self.assertNotIn(("Python 发布", ""), p.routes("Python 数据分析"))
        self.assertIn(("卫报 电影", ""), p.routes("电影"))
        self.assertIn(("Nature", ""), p.routes("科研"))
        self.assertEqual(len(p.FEEDS), 36)
        self.assertFalse(
            b.relevance(dict(article("Python 3.12.1"), channel="Python 发布"), "Python 3.13 版本", "")
        )
        self.assertTrue(
            b.relevance(dict(article("Python 3.13.1"), channel="Python 发布"), "Python 3.13 版本", "")
        )

    def test_indexes(self):
        url = "https://example.org/test"
        date = "2026-01-01"
        cases = {
            "GitHub": {"items": [{"full_name": "org/tool", "html_url": url, "pushed_at": date}]},
            "Hugging Face": [
                {"id": "org/model", "lastModified": date},
                {"id": "hidden", "private": True, "lastModified": date},
            ],
            "Hacker News": {"hits": [{"title": "News", "created_at": date, "objectID": "123"}]},
            "OpenAlex": {"results": [{"title": "Solar", "doi": url, "publication_date": date}]},
            "Crossref": {
                "message": {
                    "items": [
                        {"title": ["Science"], "URL": url, "published": {"date-parts": [[2026, 1, 1]]}}
                    ]
                }
            },
        }
        for name, sample in cases.items():
            with self.subTest(name=name):
                self.assertTrue(p.endpoint(name, "test", 7).startswith("https://"))
                rows = p.parse_index(name, json.dumps(sample), b.safe_link, b.clean)
                self.assertEqual(len(rows), 1)
                self.assertGreater(rows[0]["stamp"], 0)

    def test_rdf(self):
        raw = b'<rdf:RDF xmlns:rdf="urn:rdf" xmlns="urn:feed"><item><title>Game</title><link>https://example.org/</link><pubDate>Tue, 15 Dec 2026 17:39:00 -0800</pubDate></item></rdf:RDF>'
        self.assertEqual(b.parse_feed(raw)[0]["title"], "Game")


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.cfg = ai.profile("Magpie", ai.PRESETS["Magpie"][1], "example/model")

    def test_local_and_credentials(self):
        for provider, address in [
            ("Magpie", "https://example.org/v1"),
            ("Ollama", "http://192.168.1.2"),
            ("自定义 OpenAI 兼容", "http://example.org"),
            ("DeepSeek", "https://example.org"),
            ("自定义 OpenAI 兼容", "https://example.org/v1?key=x"),
        ]:
            with self.subTest(address=address), self.assertRaises(ai.ModelError):
                ai.profile(provider, address, "demo", "secret")
        self.assertNotIn("secret", ai.friendly(RuntimeError("secret")))

    def test_magpie_models_and_protocol(self):
        with patch.object(
            ai, "get_json", side_effect=[{"name": "magpie"}, {"data": [{"id": "p/model"}]}]
        ) as get:
            self.assertEqual(ai.models(self.cfg), ["p/model"])
            self.assertTrue(get.call_args_list[0].args[0].endswith("/api/hello"))
            self.assertTrue(get.call_args.args[0].endswith("/v1/models"))
        with patch.object(
            ai.llm_client,
            "_post_json",
            return_value=(200, {"choices": [{"message": {"content": '{"ok":true}'}}]}),
        ) as post:
            self.assertTrue(ai.ask(self.cfg, "prompt", {}, 500)["ok"])
            address, headers, payload, _ = post.call_args.args
            self.assertTrue(address.endswith("/v1/chat/completions"))
            self.assertEqual(payload["model"], "example/model")
            self.assertNotIn("temperature", payload)
            self.assertTrue(headers["Authorization"].startswith("Bearer magpie-"))

    def test_partial_plan_keeps_original_order_and_constraints(self):
        response = {
            "topics": [
                {"query": "云南咖啡", "english": "Yunnan coffee"},
                {"query": "无关话题", "english": "sports"},
                {"query": "量子计算", "english": "recipe book"},
            ],
            "exclude": ["咖啡"],
        }
        topics = ["量子计算", "云南咖啡", "茶园"]
        with patch.object(ai, "check_gateway"), patch.object(ai, "ask", return_value=response):
            plan, excluded = ai.plan(self.cfg, "", topics, ["广告"])
        self.assertEqual(list(plan), topics)
        self.assertEqual(list(plan.values()), ["", "Yunnan coffee", ""])
        self.assertEqual(excluded, ["广告"])

    def test_model_cannot_inject_search_operators(self):
        for suggestion in ("site:example.org", "coffee example.com", "coffee @user", "https://example.org"):
            with (
                self.subTest(suggestion=suggestion),
                patch.object(ai, "check_gateway"),
                patch.object(
                    ai, "ask", return_value={"topics": [{"query": "咖啡", "english": suggestion}]}
                ),
            ):
                self.assertEqual(ai.plan(self.cfg, "", ["咖啡"], [])[0], {"咖啡": ""})

    def test_missing_topic_is_searched_even_when_others_succeed(self):
        calls = []

        def fetch(provider, query):
            calls.append((provider, query))
            if not query or query.isascii():
                return []
            return [article(query, int(query == "花园")), article(query + "广告", 4)]

        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(ai, "plan", return_value=({"茶园": "tea garden", "无关话题": "football"}, [])),
            patch.object(ai, "digest", return_value={}),
        ):
            report = b.generate("茶园、花园，不要广告", folder=Path(d), fetch=fetch, model=self.cfg)
            self.assertEqual(report["count"], 2)
            self.assertFalse(report["missing"])
            self.assertEqual({q for _, q in calls}, {"茶园", "花园", "tea garden"})
            self.assertNotIn("广告", report["path"].read_text(encoding="utf-8"))

    def test_plan_safety(self):
        answer = {
            "topics": [
                {"query": "茶园", "english": "tea garden"},
                {"query": "广告"},
                {"query": "https://example.org"},
            ]
        }
        with patch.object(ai, "check_gateway"), patch.object(ai, "ask", return_value=answer):
            self.assertEqual(
                ai.plan(self.cfg, "茶园，不要广告", ["茶园"], ["广告"]), ({"茶园": "tea garden"}, ["广告"])
            )
        with patch.object(
            ai.llm_client, "call_llm_text", return_value={"text": '<think>{}</think> answer {"ok":true}'}
        ):
            self.assertTrue(ai.ask(self.cfg, "", {}, 50)["ok"])
        with (
            patch.object(ai.llm_client, "call_llm_text", return_value={"text": '{"topics":['}),
            self.assertRaises(ai.ModelError),
        ):
            ai.ask(self.cfg, "", {}, 50)

    def test_natural_editor_language(self):
        for raw, expected in (
            ("值得关注的是：版本支持本地运行。", "版本支持本地运行。"),
            ("总体来看，这项变化仍待核实。", "这项变化仍待核实。"),
            ("有消息称，新版本可能推迟。", "有消息称，新版本可能推迟。"),
            ("据报道，厂商计划试点。", "据报道，厂商计划试点。"),
            ("何时开放？", "何时开放？"),
            ("作为AI研究工具，版本仍不稳定。", "作为AI研究工具，版本仍不稳定。"),
            ("他问“值得关注的是谁？”", "他问“值得关注的是谁？”"),
        ):
            self.assertEqual(ai.naturalize(raw), expected)

    def test_references(self):
        groups = {"茶园": [article()], "咖啡": [article("咖啡", 1)]}
        data = {
            "events": [
                {"refs": [3], "brief": "越界"},
                {"refs": [True], "brief": "布尔"},
                {"refs": [1, 2], "brief": "串组"},
                {"refs": [2], "brief": "https://example.org/"},
                {"refs": [1], "brief": "<script>", "limit": "待核实"},
                {"refs": [1], "brief": "重复"},
            ]
        }
        with patch.object(ai, "check_gateway"), patch.object(ai, "ask", return_value=data):
            notes = ai.digest(self.cfg, "", groups)
        self.assertEqual(notes, {"茶园": [("<script>", "待核实", [1])], "咖啡": []})
        html = b.page(groups, notes=notes)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn('href="#r1"', html)
        self.assertIn('id="r1"', html)

    def test_caveats_and_disclosure(self):
        rows = {"茶园": [article(), article("茶园", 1)], "咖啡": [article("咖啡", 2)]}
        data = {
            "events": [
                {"refs": [1], "brief": "有消息称，茶园可能在周六开放。", "limit": "园方尚未公布开放时间。"},
                {"refs": [2], "brief": "有消息称，茶园可能在周六开放。"},
                {"refs": [3], "brief": "咖啡馆周日开门。", "limit": "无。"},
            ]
        }
        with patch.object(ai, "check_gateway"), patch.object(ai, "ask", return_value=data):
            notes = ai.digest(self.cfg, "", rows)
        self.assertEqual(len(notes["茶园"]), 1)
        self.assertEqual(notes["咖啡"][0][1], "")
        doc = b.page(rows, notes=notes)
        self.assertEqual(doc.count("重点由 AI"), 1)
        self.assertIn("园方尚未公布开放时间。", doc)
        self.assertNotIn("还需确认", doc)
        self.assertNotIn("重点由 AI", b.page(rows))

    def test_skip_does_not_replace_report(self):
        cancel = b.RunControl()
        release = threading.Event()
        done = threading.Event()

        def digest(*args):
            cancel.skip_notes.set()
            release.wait(3)
            done.set()
            return {"茶园": [("晚到的摘要", "", [1])]}

        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(ai, "plan", return_value=({"茶园": ""}, [])),
            patch.object(ai, "digest", side_effect=digest),
        ):
            report = b.generate(
                "茶园", folder=Path(d), fetch=lambda p, t: [article()], model=self.cfg, cancel=cancel
            )
            self.assertFalse(done.is_set())
            release.set()
            self.assertTrue(done.wait(1))
            self.assertIn("已跳过摘要", report["message"])
            self.assertNotIn("晚到的摘要", report["path"].read_text(encoding="utf-8"))
            self.assertEqual(len(list(Path(d).glob("*.html"))), 1)

    def test_optional_and_failure(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(ai, "plan", side_effect=TimeoutError("secret")) as plan,
        ):
            kw = {"folder": Path(d), "fetch": lambda p, t: [article(t)]}
            b.generate("茶园", **kw)
            plan.assert_not_called()
            report = b.generate("茶园", model=self.cfg, **kw)
            self.assertIn("普通模式", report["message"])
            self.assertNotIn("secret", str(report))
            plan.side_effect = None
            plan.return_value = ({"茶园": "tea"}, [])
            with patch.object(ai, "digest", side_effect=ValueError("secret")):
                report = b.generate("茶园", model=self.cfg, **kw)
                self.assertIn("已保留原文列表", report["message"])
                self.assertNotIn("secret", report["path"].read_text(encoding="utf-8"))

    @unittest.skipUnless(sys.platform == "win32", "Windows DPAPI")
    def test_persistence(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, LOCALAPPDATA=temp):
            ai.remember(self.cfg)
            self.assertNotIn(b"example/model", ai.config_file().read_bytes())
            self.assertEqual(ai.restore(), self.cfg)
            ai.remember(None)
            self.assertIsNone(ai.restore())
