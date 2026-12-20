"""Read local Orbit reports without a database or access to the network."""

from __future__ import annotations

import html
import re
import unicodedata
import urllib.parse as url
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

REPORT = re.compile(r"(\d{8}-\d{6})-\d{6}\.html")
ARTICLE = re.compile(r'<article(?: [^>]*)?><a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL)
LABEL = re.compile(r"<(?:span|em)[^>]*>[^<]*</(?:span|em)>")
TRACKING = {"fbclid", "gclid", "msclkid", "mc_cid", "mc_eid"}


def identities(title, link):
    """Use either a normalized headline or the same URL, ignoring common campaign tags."""
    text = unicodedata.normalize("NFKC", title).casefold()
    # Drop syndicated headline decorations without treating different years as duplicates.
    text = re.sub(r"^(?:【(?:图集|视频|组图|快讯|图文|图解)】\s*)+", "", text)
    text = re.sub(
        r"(?:\s*[-|_]\s*(?:中国新闻网|中新网|新华网|中国日报网?|新浪新闻|中国评论新闻|人民网|央视网|腾讯新闻|搜狐新闻)|\s*[（(](?:图|组图|视频)[）)])+$",
        "",
        text,
    )
    # Keep punctuation that distinguishes terms such as C, C++ and C#.
    words = re.sub(r"[^\w+#]+", "", text)
    if words:
        yield "title:" + words
    try:
        p = url.urlsplit(link)
        if p.scheme not in ("http", "https") or not p.hostname:
            return
        if p.hostname in ("doi.org", "dx.doi.org", "www.doi.org") and p.path.lower().startswith("/10."):
            yield "doi:" + url.unquote(p.path).casefold()
            return
        params = [
            (k, v)
            for k, v in url.parse_qsl(p.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in TRACKING
        ]
        yield "link:" + url.urlunsplit(("", p.netloc.lower(), p.path or "/", url.urlencode(params), ""))
    except ValueError:
        return


@dataclass(frozen=True)
class Report:
    path: Path
    when: str
    topics: tuple[str, ...]
    count: int
    days: int
    keys: frozenset[str]
    ai: bool

    def is_new(self, item):
        return self.keys.isdisjoint(identities(item["title"], item["url"]))


def inspect(path):
    """Only recognize our own bounded, timestamp-named documents. Ignore unrelated files."""
    match = REPORT.fullmatch(path.name)
    if not match:
        return None
    try:
        when = datetime.strptime(match[1], "%Y%m%d-%H%M%S").strftime("%Y-%m-%d %H:%M")
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2_000_000:
            return None
        with path.open("rb") as f:
            data = f.read(2_000_001).decode("utf-8")
        if len(data) > 2_000_000 or "证据轨道" not in data[:1200]:
            return None
        topics = tuple(
            html.unescape(t) for t in re.findall(r'<section id="t\d+"><h2>([^<]{1,400})</h2>', data)
        )
        articles = ARTICLE.findall(data)
        if not 1 <= len(topics) <= 6 or not 1 <= len(articles) <= 72:
            return None
        keys = set()
        for link, title in articles:
            keys.update(identities(html.unescape(LABEL.sub("", title).strip()), html.unescape(link)))
        days = re.search(r"近 (\d{1,2}) 天", data.partition("<body")[2][:4000])
        return Report(
            path,
            when,
            topics,
            len(articles),
            int(days[1]) if days else 30,
            frozenset(keys),
            "<aside>" in data,
        )
    except (OSError, ValueError):
        return None


def reports(folder):
    for path in sorted(folder.glob("*.html"), reverse=True):
        report = inspect(path)
        if report:
            yield report
