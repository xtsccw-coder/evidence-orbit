"""Read local Orbit reports without a database or access to the network."""

from __future__ import annotations

import html
import re
import unicodedata
import urllib.parse as url
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
from functools import cached_property
from pathlib import Path

REPORT = re.compile(r"(\d{8}-\d{6})-\d{6}\.html")
ARTICLE = re.compile(r'<article(?: [^>]*)?><a [^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.DOTALL)
LABEL = re.compile(r"<(?:span|em)[^>]*>[^<]*</(?:span|em)>")
TRACKING = {"fbclid", "gclid", "msclkid", "mc_cid", "mc_eid"}
FACTS = re.compile(
    r"\d+(?:_\d+)*|取消|暂停|恢复|延期|否认|辟谣|澄清|停运|重启|关闭|下架|开放|未|不|无|撤回|反转|证实|推迟|终止|上线|[+#]+"
)
MIN_REWRITE_LENGTH = 12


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
    # 1.12 and 11.2 are different versions. Preserve decimal separators only between digits.
    text = re.sub(r"(?<=\d)\.(?=\d)", "_", text)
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

    @cached_property
    def _titles_by_facts(self):
        # Only the selected report needs an index, not every report in the history dialog.
        groups = {}
        for key in self.keys:
            if key.startswith("title:"):
                title = key[6:]
                if len(title) >= MIN_REWRITE_LENGTH:
                    groups.setdefault(tuple(FACTS.findall(title)), []).append(title)
        return groups

    def is_new(self, item):
        values = tuple(identities(item["title"], item["url"]))
        if not self.keys.isdisjoint(values):
            return False
        title = next((v[6:] for v in values if v.startswith("title:")), "")
        if len(title) < MIN_REWRITE_LENGTH:
            return True
        candidates = self._titles_by_facts.get(tuple(FACTS.findall(title)), ())
        return not any(_similar_wording(title, prior) for prior in candidates)


def similar(a, b):
    """Only merge close rewrites with the same numbers and change-of-status words."""
    return (
        min(len(a), len(b)) >= MIN_REWRITE_LENGTH
        and FACTS.findall(a) == FACTS.findall(b)
        and _similar_wording(a, b)
    )


def _similar_wording(a, b):
    if min(len(a), len(b)) < 0.78 * max(len(a), len(b)):
        return False
    if not set(a[:6]).intersection(b[:6]):
        return False
    ratio = SequenceMatcher(None, a, b, autojunk=False)
    return ratio.quick_ratio() >= 0.92 and ratio.ratio() >= 0.92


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
