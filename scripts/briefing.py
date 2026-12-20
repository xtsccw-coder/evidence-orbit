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
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

MAX_TOPICS = 6
MAX_BYTES = 3_000_000
PROVIDERS = {"Bing 新闻": "www.bing.com", "Google 新闻": "news.google.com"}


class UserError(Exception):
    """Short, actionable message for the reader."""


def parse_request(text):
    if not isinstance(text, str) or len(text) > 240:
        raise UserError("请用 240 个字以内描述你想看的内容。")
    raw = unicodedata.normalize("NFKC", text).strip()
    raw = re.sub(r"我只想关注|我想关注|我只想看|我希望了解|我只想了解|我想要看", "想看", raw)
    if re.search(r"@|https?://|\b\d{11,}\b|(?:sk-|gh[pousr]_)[\w-]{10,}", raw, re.I):
        raise UserError("请只写公开话题，去掉邮箱、网址、长号码或密钥。")
    positive, negative = [], []
    # A negative instruction lasts through a list, ending at a positive verb or sentence.
    neg = False
    for chunk in re.split(r"([。!?！？;；\n])|[,、]|以及|还有|同时关注|(?<!共)和(?!平|谐|田|尚)|\s+and\s+", raw, flags=re.I):
        if not chunk:
            continue
        if chunk in "。!?！？;；\n":
            neg = False
            continue
        parts = re.split(r"(不感兴趣的?是|不想(?:看|了解|关注)?|不要(?:包含|看)?|不需要|不看|别看|排除|过滤掉|去掉|不含|不包括|不要包含|\bwithout\b|\bexclude\b|(?:我|还|也|但|只|另外|再|请)*(?:想看|想了解|关注|想知道|感兴趣的是|想查|想追踪|只看|想找|看看|想读|查看|帮我搜一下|帮我查一下|帮我查查|帮我查|帮我找))",chunk,flags=re.I)
        for ix,part in enumerate(parts):
            if ix % 2:
                neg = part.startswith(("不", "别", "排除", "过滤", "去掉")) or part.lower() in ("without","exclude")
                continue
            part = re.sub(r"^(最近|近期|最新|关于|一下|有关|我对|请给我|我希望|我只|我更|我也|我想|我$|想$|只想$|只想了解|想了解|但$|只$|请$|帮我$|同时$|也$|只要|仅看|看一下|查一下|I'd like to see |show me |news about )+", "", part.strip(), flags=re.I)
            part = re.sub(r"(?:最近|近期|的)?(?:最新消息|相关消息|相关新闻|有什么新消息|有什么新进展|最新动态|最新进展|的新闻|的消息|的内容|方面的资讯|相关内容|感兴趣|内容$|消息$|吧$|吗$)$", "", part).strip(" 的，。:：‘’“”\"'！!？?")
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
            dict(q=topic, format="rss", setlang="zh-cn"))
    return "https://news.google.com/rss/search?" + url.urlencode(
        dict(q=topic, hl="zh-CN", gl="CN", ceid="CN:zh-Hans"))


class SearchRedirect(http.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = url.urlsplit(newurl)
        if dest.scheme != "https" or dest.netloc != url.urlsplit(req.full_url).netloc:
            raise ValueError("unexpected feed redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(provider, topic):
    req = http.Request(search_url(provider, topic), headers={
        "User-Agent": "EvidenceOrbit/0.3", "Accept": "application/rss+xml, application/xml, text/xml"})
    with http.build_opener(SearchRedirect()).open(req, timeout=10) as response:
        raw = response.read(MAX_BYTES + 1)
    return parse_feed(raw)


def safe_link(value):
    try:
        p = url.urlsplit(value)
        if p.hostname == "www.bing.com" and p.path == "/news/apiclick.aspx":
            value = url.parse_qs(p.query).get("url", [""])[0]
            p = url.urlsplit(value)
        host = (p.hostname or "").lower().rstrip(".")
        if (p.scheme not in ("https", "http") or "." not in host or p.username is not None
                or p.port not in (None, 80, 443) or host.endswith((".localhost",".local",".internal"))
                or re.search(r"[\s\\\x00-\x1f]", value) or len(value) > 4096):
            return ""
        try:
            if not ipaddress.ip_address(host).is_global:
                return ""
        except ValueError:
            if not re.search(r"[A-Za-z]",host) or "%" in host:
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
    if root.tag.lower() != "rss" or root.find("channel") is None:
        raise ValueError("not RSS")
    items = []
    for node in root.findall("./channel/item")[:100]:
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
        items.append(dict(title=title, source=source[:80], url=link, date=date, stamp=stamp))
    return items


def contains(text, term):
    if term.isascii() and term.isalnum():
        return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", text, re.I) is not None
    return term.casefold() in text.casefold()


def select(items, topic, excluded, seen):
    blocked = list(excluded)
    for term in excluded:
        if term in ("医学","医疗","医药"):
            blocked.extend(["医疗","医学","药物","医院","临床","癌症","肿瘤","放疗"])
    def rank(item):
        return (contains(item["title"], topic), item["stamp"], "news.google.com/" not in item["url"])
    chosen = []
    for row in sorted(items, key=rank, reverse=True):
        title = row["title"]
        if any(contains(title + " " + row["source"], t) for t in blocked):
            continue
        key = re.sub(r"\W", "", title).casefold()
        if not key or key in seen or row["url"] in seen:
            continue
        seen.update([key, row["url"]])
        chosen.append(row)
        if len(chosen) == 12:
            break
    return chosen


def page(groups):
    template = Path(__file__).with_name("reader.html").read_text(encoding="utf-8")
    esc = html.escape
    nav, sections = [], []
    for num, (topic, rows) in enumerate(groups.items(), 1):
        nav.append(f'<a href="#t{num}">{esc(topic)} <b>{len(rows)}</b></a>')
        articles = []
        for item in rows:
            link = safe_link(item["url"])
            if not link:
                continue
            articles.append(f'<article><a href="{esc(link)}" target="_blank" rel="noopener noreferrer">'
                            f'{esc(item["title"])} <span>↗</span></a>'
                            f'<small>{esc(item["source"])}　·　{esc(item["date"])}</small></article>')
        body = "".join(articles) or "<p>本次没有可显示的报道。稍后再试，或换个更短的说法。</p>"
        sections.append(f'<section id="t{num}"><h2>{esc(topic)}</h2>{body}</section>')
    return template.format(date=datetime.now().strftime("%Y.%m.%d　%H:%M"),
                           total=sum(map(len, groups.values())), nav="".join(nav), sections="".join(sections))


def generate(text, progress=lambda *args: None, *, folder=None, fetch=None):
    topics, excluded = parse_request(text)
    progress(4, "正在检查保存位置和阅读模板…", "")
    folder = folder or reports_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=folder):
        pass
    if not Path(__file__).with_name("reader.html").is_file():
        raise UserError("缺少阅读模板，请重新下载完整的程序。")
    gathered = {topic: [] for topic in topics}
    logs = []
    failed = 0
    progress(12, "正在查找相关报道…", "、".join(topics))
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        pending = {pool.submit(fetch or download, provider, topic): (provider, topic)
                   for topic in topics for provider in PROVIDERS}
        for i, task in enumerate(concurrent.futures.as_completed(pending), 1):
            provider, topic = pending[task]
            try:
                rows = task.result()
                gathered[topic].extend(rows)
                detail = f"{provider} · {topic} · 收到 {len(rows)} 条"
            except Exception as exc:
                failed += 1
                detail = f"{provider} · {topic} · {type(exc).__name__} {getattr(exc, 'code', '')}"
            logs.append(detail)
            progress(12 + 68 * i // len(pending), f"正在查找报道，已完成 {i}/{len(pending)} 次查询。", detail)
    if failed == len(pending):
        raise UserError("暂时连不上新闻服务。请检查网络，稍后再试。")
    progress(86, "正在去掉重复报道，整理出处…", "")
    seen = set()
    groups = {topic: select(items, topic, excluded, seen) for topic, items in gathered.items()}
    count = sum(map(len, groups.values()))
    if not count:
        raise UserError("没有找到符合条件的报道。试试更短的关键词，或减少排除项。")
    progress(94, "正在保存阅读页…", "")
    content = page(groups)
    path = folder / (datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1_000_000:06d}.html")
    with tempfile.NamedTemporaryFile("w", dir=folder, encoding="utf-8", delete=False) as tmp:
        tmp.write(content)
    os.replace(tmp.name, path)
    missing = [topic for topic in topics if not groups[topic]]
    message = f"已整理好 {count} 条报道。"
    if missing:
        message += f"其中 {len(missing)} 个话题暂无结果。"
    elif failed:
        message += "部分来源暂时无法访问。"
    progress(100, message, "")
    return {"path": path, "count": count, "message": message, "logs": logs, "missing": missing}
