"""Free-form topic search and an offline reading page. No subprocess or server."""

from __future__ import annotations

import concurrent.futures
import html
import ipaddress
import os
import re
import tempfile
import time
import unicodedata
import urllib.parse as url
import urllib.request as http
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from pathlib import Path

MAX_TOPICS = 6
MAX_BYTES = 3_000_000
if __package__:
    from . import providers
else:
    import providers

PROVIDERS = providers.NEWS


class UserError(Exception):
    """Short, actionable message for the reader."""


def parse_request(text):
    if not isinstance(text, str) or len(text) > 240:
        raise UserError("请用 240 个字以内描述你想看的内容。")
    raw = unicodedata.normalize("NFKC", text).strip()
    raw = re.sub(r"我只想关注|我想关注|我只想看|我希望了解|我只想了解|我想要看", "想看", raw)
    if re.search(r"@|https?://|\d{11,}|(?:sk-|gh[pousr]_)[\w-]{10,}", raw, re.IGNORECASE):
        raise UserError("请只写公开话题，去掉邮箱、网址、长号码或密钥。")
    positive, negative = [], []
    # A negative instruction lasts through a list, ending at a positive verb or sentence.
    neg = False
    for chunk in re.split(
        r"([。!?！？;；\n])|[,、]|以及|还有|同时关注|(?<!共)和(?!平|谐|田|尚)|\s+and\s+",
        raw,
        flags=re.IGNORECASE,
    ):
        if not chunk:
            continue
        if chunk in "。!?！？;；\n":
            neg = False
            continue
        parts = re.split(
            r"(不感兴趣的?是|不想(?:看|了解|关注)?|不要(?:包含|看)?|不需要|不看|别看|排除|过滤掉|去掉|不含|不包括|不要包含|\bwithout\b|\bexclude\b|(?:我|还|也|但|只|另外|再|请)*(?:想看|想了解|关注|想知道|感兴趣的是|想查|想追踪|只看|想找|看看|想读|查看|帮我搜一下|帮我查一下|帮我查查|帮我查|帮我找))",
            chunk,
            flags=re.IGNORECASE,
        )
        for ix, part in enumerate(parts):
            if ix % 2:
                neg = part.startswith(("不", "别", "排除", "过滤", "去掉")) or part.lower() in (
                    "without",
                    "exclude",
                )
                continue
            part = re.sub(
                r"^(最近|近期|最新|关于|一下|有关|我对|请给我|我希望|我只|我更|我也|我想|我$|想$|只想$|只想了解|想了解|但$|只$|请$|帮我$|同时$|也$|只要|仅看|看一下|查一下|I'd like to see |show me |news about )+",
                "",
                part.strip(),
                flags=re.IGNORECASE,
            )
            part = re.sub(
                r"(?:最近|近期|的)?(?:最新消息|相关消息|相关新闻|有什么新消息|有什么新进展|最新动态|最新进展|的新闻|的消息|的内容|方面的资讯|相关内容|感兴趣|内容$|消息$|吧$|吗$)$",
                "",
                part,
            ).strip(" 的，。:：‘’“”\"'！!？?")
            if (
                positive
                and not neg
                and re.fullmatch(
                    r"(?:最好|尽量|希望|要求|必须|优先|只要|仅限)?(?:有代码的?|附代码|能下载的?|免费的?|中文的?|有源码的?|有原文的?|可商用的?|开源的?|近\d+天)",
                    part,
                )
            ):
                continue
            if not part:
                continue
            if len(part) > 60:
                raise UserError("每个话题请控制在 60 字内，多个话题可以用顿号隔开。")
            target = negative if neg else positive
            if part.casefold() not in [v.casefold() for v in target]:
                target.append(part)
    positive = [p for p in positive if p.casefold() not in {v.casefold() for v in negative}]
    if not positive:
        raise UserError("写下至少一个想看的话题，例如“城市骑行”。")
    if len(positive) > MAX_TOPICS:
        raise UserError(f"一次最多查 {MAX_TOPICS} 个话题，可以分两次查看。")
    return positive, negative


def reports_dir():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    return base / "EvidenceOrbit" / "Reports"


def search_url(provider, topic):
    if provider == "Bing 新闻":
        return "https://www.bing.com/news/search?" + url.urlencode(
            {"q": topic, "format": "rss", "setlang": "zh-cn"}
        )
    return "https://news.google.com/rss/search?" + url.urlencode(
        {"q": topic, "hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"}
    )


class SearchRedirect(http.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = url.urlsplit(newurl)
        if dest.scheme != "https" or dest.netloc != url.urlsplit(req.full_url).netloc:
            raise ValueError("unexpected feed redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(provider, topic, days=30):
    address = (
        search_url(provider, topic) if provider in PROVIDERS else providers.endpoint(provider, topic, days)
    )
    req = http.Request(
        address,
        headers={
            "User-Agent": "EvidenceOrbit/0.4",
            "Accept": "application/json"
            if provider in providers.KINDS
            else "application/rss+xml, application/xml, text/xml",
        },
    )
    with http.build_opener(SearchRedirect()).open(req, timeout=9) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("response too large")
    if provider in providers.KINDS:
        return providers.parse_index(provider, raw, safe_link, clean)
    return parse_feed(raw)


def safe_link(value):
    try:
        p = url.urlsplit(value)
        if p.hostname == "www.bing.com" and p.path == "/news/apiclick.aspx":
            value = url.parse_qs(p.query).get("url", [""])[0]
            p = url.urlsplit(value)
        host = (p.hostname or "").lower().rstrip(".")
        if (
            p.scheme not in ("https", "http")
            or "." not in host
            or p.username is not None
            or p.port not in (None, 80, 443)
            or host.endswith((".localhost", ".local", ".internal"))
            or re.search(r"[\s\\\x00-\x1f]", value)
            or len(value) > 4096
        ):
            return ""
        try:
            if not ipaddress.ip_address(host).is_global:
                return ""
        except ValueError:
            if not re.search(r"[A-Za-z]", host) or "%" in host:
                return ""
        return p._replace(fragment="").geturl()
    except (ValueError, UnicodeError):
        return ""


def clean(s):
    return " ".join(re.sub("<[^>]*>", " ", html.unescape(s)).split())


def parse_feed(raw):
    if len(raw) > MAX_BYTES or b"<!ENTITY" in raw.upper() or b"<!DOCTYPE" in raw.upper():
        raise ValueError("unsupported feed")
    root = ET.fromstring(raw)
    if root.tag.endswith("}RDF"):
        for node in root.iter():
            node.tag = node.tag.split("}")[-1]
        nodes = root.findall("./item")
    elif root.tag.lower() == "rss" and root.find("channel") is not None:
        nodes = root.findall("./channel/item")
    else:
        raise ValueError("not RSS")
    items = []
    for node in nodes[:100]:
        link = safe_link((node.findtext("link") or "").strip())
        title = clean(node.findtext("title") or "")[:220]
        if not link or not title:
            continue
        source = next((clean(c.text or "") for c in node if c.tag.split("}")[-1].lower() == "source"), "")
        if source:
            title = title.removesuffix(" - " + source)
        else:
            source = url.urlsplit(link).hostname
        try:
            dt = parsedate_to_datetime(node.findtext("pubDate") or "")
            stamp = dt.timestamp()
            date = dt.astimezone().strftime("%Y-%m-%d")
        except (ValueError, TypeError, OverflowError, OSError):
            stamp, date = 0, "日期未提供"
        items.append(
            {
                "title": title,
                "source": source[:80],
                "url": link,
                "date": date,
                "stamp": stamp,
                "excerpt": clean(node.findtext("description") or "")[:240],
            }
        )
    return items


def contains(text, term):
    if term.isascii() and term.isalnum():
        return (
            re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text, re.IGNORECASE) is not None
        )
    return term.casefold() in text.casefold()


def keywords(query):
    words = re.findall(r"[a-z0-9]+(?:[+#]+)?|[\u3400-\u9fff]+", query.casefold())
    for word in words:
        if word.isascii() or len(word) <= 2:
            yield word
        else:
            yield from (word[i : i + 2] for i in range(len(word) - 1))


def relevance(row, topic, alt):
    title = row["title"].casefold()
    excerpt = row.get("excerpt", "").casefold()
    body = title + " " + excerpt
    if topic == "游戏" and row.get("channel") == "Steam":
        return 0.7
    if "骑行" in topic and not re.search(r"骑行|单车|自行车|骑游|骑友|cycling|bicycle", body):
        return 0
    if "编译器" in topic and not re.search(
        r"编译|compiler|rustc|llvm", title if row.get("channel") not in providers.KINDS else body
    ):
        return 0
    if "展览" in topic and not re.search(r"展|博物馆|美术馆|exhibition", body):
        return 0
    # Free queries often contain an entity plus a generic noun. Keep the entity.
    names = re.findall(r"[A-Za-z][A-Za-z0-9.+#-]{1,}", topic)
    if names and re.search(r"[\u3400-\u9fff]", topic) and not any(contains(body, n) for n in names):
        return 0
    score = 0
    ignore = {
        "最新",
        "发布",
        "进展",
        "论文",
        "研究",
        "相关",
        "新闻",
        "开源",
        "近期",
        "recent",
        "new",
        "open",
        "source",
        "the",
        "of",
        "and",
        "for",
        "research",
    }
    for query in filter(None, (topic, alt)):
        if contains(title, query):
            score = max(score, 1)
            continue
        words = set(keywords(query))
        words = words - ignore or words
        if not words:
            continue
        hits = {w for w in words if contains(title, w)}
        extra = {w for w in words - hits if contains(excerpt, w)}
        if not hits and (not extra or row.get("channel") not in ("GitHub", "Hugging Face")):
            continue
        if len(words) >= 5 and len(hits | extra) < 2:
            continue
        score = max(score, (len(hits) + 0.55 * len(extra)) / len(words))
    return score


def publisher(source):
    name = re.sub(r"^(手机|www\.)|(?:新闻中心|财经|科技|新闻|网)$", "", source.casefold().strip())
    return {"sohu": "搜狐", "sina": "新浪", "36kr": "36氪", "baidu ai cloud": "百度", "腾讯网": "腾讯"}.get(
        name, name
    )


def select(items, topic, excluded, seen, *, days=30, english="", now=None):
    now = time.time() if now is None else now
    blocked = list(excluded)
    for term in excluded:
        if term in ("医学", "医疗", "医药"):
            blocked.extend(["医疗", "医学", "药物", "医院", "临床", "癌症", "肿瘤", "放疗"])
        if term == "广告":
            blocked.extend(["推广", "赞助", "sponsored", "优惠券", "限时抢购"])
    ranked = []
    for row in items:
        age = (now - row["stamp"]) / 86400
        if not row["stamp"] or not 0 <= age <= days or not safe_link(row["url"]):
            continue
        title = row["title"]
        if any(contains(title + " " + row["source"], t) for t in blocked):
            continue
        rel = relevance(row, topic, english)
        if not rel:
            continue
        channel = row.get("channel")
        bonus = 0.2 if channel in ("OpenAlex", "Crossref") else 0
        if channel in ("Hacker News", "Hugging Face", "GitHub"):
            bonus = -0.25
        if channel in providers.FEEDS:
            bonus = 0.10
        ranked.append((rel + bonus - 0.48 * age / days, row))
    chosen, keys, counts = [], [], Counter()
    for _, row in sorted(
        ranked, key=lambda pair: (pair[0], pair[1]["stamp"], pair[1]["url"]), reverse=True
    ):
        source = publisher(row["source"])
        key = re.sub(r"\W", "", row["title"]).casefold()
        if not key or key in seen or row["url"] in seen or counts[source] >= 2:
            continue
        if len(key) >= 10 and any(
            (
                SequenceMatcher(None, key, prev).ratio() >= 0.88
                or (len(prev) >= 10 and (key.startswith(prev) or prev.startswith(key)))
            )
            and re.findall(r"\d+", key) == re.findall(r"\d+", prev)
            for prev in keys
        ):
            continue
        counts[source] += 1
        keys.append(key)
        seen.update([key, row["url"]])
        chosen.append(row)
        if len(chosen) == 12:
            break
    return chosen


def page(groups, *, notes=None, days=30, notice=""):
    template = Path(__file__).with_name("reader.html").read_text(encoding="utf-8")
    esc = html.escape
    nav, sections = [], []
    sources = set()
    number = 0
    for num, (topic, rows) in enumerate(groups.items(), 1):
        nav.append(f'<a href="#t{num}">{esc(topic)} <b>{len(rows)}</b></a>')
        articles, events = [], []
        for item in rows:
            number += 1
            link = safe_link(item["url"])
            if not link:
                continue
            sources.add(publisher(item["source"]))
            channel = item.get("channel", "")
            kind = providers.KINDS.get(channel, "资讯")
            stamp = "更新于 " if channel in ("GitHub", "Hugging Face") else ""
            context = ""
            if channel in ("GitHub", "Hugging Face") and item.get("excerpt"):
                context = f"<small>{esc(item['excerpt'][:145])}</small>"
            origin = " · " + channel if channel and channel != item["source"] else ""
            articles.append(
                f'<article><a id="r{number}" href="{esc(link)}" target="_blank" rel="noopener noreferrer">'
                f"<span>[{number}]</span> {esc(item['title'])} <span>↗</span></a>"
                f'{context}<small class="meta">{kind} · {esc(item["source"] + origin)} · {stamp}{esc(item["date"])}</small></article>'
            )
        for brief, limit, ids in (notes or {}).get(topic, []):
            refs = " ".join(f'<a href="#r{i}" aria-label="查看来源 {i}">[{i}]</a>' for i in ids)
            caution = f"<small>还需确认　{esc(limit)}</small>" if limit else ""
            events.append(f"<div>{esc(brief)} {refs}{caution}</div>")
        intro = (
            (
                "<aside><strong>AI 导读</strong>"
                + "".join(events)
                + "<small>根据标题和短摘整理，可能有误。点击编号核对来源。</small></aside>"
            )
            if events
            else ""
        )
        body = "".join(articles) or f"<p>近 {days} 天没有找到匹配内容。可以扩大时间范围或缩短关键词。</p>"
        sections.append(f'<section id="t{num}"><h2>{esc(topic)}</h2>{intro}{body}</section>')
    return template.format(
        date=datetime.now().strftime("%Y.%m.%d　%H:%M"),
        days=days,
        sources=len(sources),
        notice=esc(notice),
        total=sum(map(len, groups.values())),
        nav="".join(nav),
        sections="".join(sections),
    )


def generate(text, progress=lambda *args: None, *, folder=None, fetch=None, days=30, model=None):
    topics, excluded = parse_request(text)
    if days not in (7, 30, 90):
        raise UserError("请选择近 7、30 或 90 天。")
    progress(4, "正在检查保存位置和阅读模板…", "")
    folder = folder or reports_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=folder):
        pass
    if not Path(__file__).with_name("reader.html").is_file():
        raise UserError("缺少阅读模板，请重新下载完整的程序。")
    logs, notes, notice = [], {}, ""
    queries = dict.fromkeys(topics, "")
    if model:
        from scripts import ai

        progress(8, "AI 正在整理话题和检索词…", "")
        try:
            queries, excluded = ai.plan(model, text, topics, excluded)
        except Exception as exc:  # noqa: BLE001 - isolate remote failures, never echo response bodies
            notice = "AI 暂不可用，已用普通模式整理。"
            logs.append(ai.friendly(exc))
            progress(10, notice, logs[-1])
            model = None

    def gather(queries, start, end):
        gathered = {topic: [] for topic in queries}
        jobs = {}
        for topic, alt in queries.items():
            for job in providers.routes(topic, alt):
                jobs.setdefault(job, []).append(topic)
        failed = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            pending = {}
            for name, q in jobs:
                args = (name, q) if fetch or days == 30 else (name, q, days)
                pending[pool.submit(fetch or download, *args)] = (name, q)
            for i, task in enumerate(concurrent.futures.as_completed(pending), 1):
                name, q = pending[task]
                try:
                    rows = task.result()
                    for topic in jobs[name, q]:
                        gathered[topic].extend(dict(row, channel=name) for row in rows)
                    detail = f"{name} · {q or '公开订阅'} · 收到 {len(rows)} 条"
                except Exception as exc:  # noqa: BLE001 - isolate remote failures, never echo response bodies
                    failed += 1
                    detail = f"{name} · {type(exc).__name__} {getattr(exc, 'code', '')}"
                logs.append(detail)
                progress(
                    start + (end - start) * i // len(pending),
                    f"正在查找资料，已完成 {i}/{len(pending)} 次查询。",
                    detail,
                )
        return gathered, failed, len(jobs)

    progress(12, "正在查找相关资料…", "、".join(queries))
    gathered, failed, total = gather(queries, 12, 68)
    if failed == total and not model:
        raise UserError("暂时连不上信息源。请检查网络，稍后再试。")
    progress(70, "正在排除过期、无关和重复内容…", "")
    seen = set()
    groups = {
        t: select(rows, t, excluded, seen, days=days, english=queries[t] or providers.translation(t))
        for t, rows in gathered.items()
    }
    if model and not any(groups.values()) and set(queries) != set(topics):
        progress(71, "AI 检索没有结果，正在用原话题再找一次…", "")
        original, more, extra_total = gather(dict.fromkeys(topics, ""), 71, 78)
        failed += more
        total += extra_total
        groups = {
            t: select(rows, t, excluded, seen, days=days, english=providers.translation(t))
            for t, rows in original.items()
        }
    count = sum(map(len, groups.values()))
    if not count and failed == total:
        raise UserError("暂时连不上信息源。请检查网络，稍后再试。")
    if not count:
        raise UserError(f"近 {days} 天没有找到匹配内容。试试更短的关键词或更大的时间范围。")
    if model:
        progress(80, "已找到资料，AI 正在整理导读和出处…", "")
        try:
            notes = ai.digest(model, text, groups)
        except Exception as exc:  # noqa: BLE001 - isolate remote failures, never echo response bodies
            notice = "AI 导读暂不可用，已保留原文列表。"
            logs.append(ai.friendly(exc))
            progress(90, notice, logs[-1])
    progress(94, "正在保存阅读页…", "")
    content = page(groups, notes=notes, days=days, notice=notice)
    path = folder / (datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1_000_000:06d}.html")
    with tempfile.NamedTemporaryFile("w", dir=folder, encoding="utf-8", delete=False) as tmp:
        tmp.write(content)
    os.replace(tmp.name, path)
    missing = [topic for topic in groups if not groups[topic]]
    message = f"已整理好 {count} 条资料。" + (notice or ("已附 AI 导读。" if notes else ""))
    if missing:
        message += f"{len(missing)} 个话题暂无结果。"
    elif failed:
        message += "部分来源暂时无法访问。"
    progress(100, message, "")
    return {"path": path, "count": count, "message": message, "logs": logs, "missing": missing}
