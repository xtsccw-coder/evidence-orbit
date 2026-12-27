"""Free-form topic search and an offline reading page. No subprocess or server."""

from __future__ import annotations

import concurrent.futures
import errno
import html
import ipaddress
import os
import re
import tempfile
import threading
import time
import unicodedata
import urllib.parse as url
import urllib.request as http
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from itertools import count, zip_longest
from pathlib import Path

MAX_TOPICS = 6
MAX_BYTES = 3_000_000
SEARCH_SECONDS = 15.0
RETRY_SECONDS = 7.0
if __package__:
    from . import history, intent, providers
else:
    import history
    import intent
    import providers

PROVIDERS = providers.NEWS


class Cancelled(Exception):
    """Stopped by the local reader."""


class RunControl:
    """Serialize stop requests with the last atomic step that publishes a file."""

    def __init__(self):
        self.lock = threading.Lock()
        self.stopped = False
        self.saved = False
        self.skip_notes = threading.Event()

    def stop(self):
        with self.lock:
            if self.saved:
                return False
            self.stopped = True
            return True

    def check(self):
        if self.stopped:
            raise Cancelled()

    def wait_for_notes(self, write):
        """A skipped request may finish, but it cannot change the saved report."""
        result = concurrent.futures.Future()

        def run():
            try:
                self.check()
                result.set_result(None if self.skip_notes.is_set() else write())
            except Exception as exc:  # noqa: BLE001 - deliver errors to the caller
                result.set_exception(exc)

        threading.Thread(target=run, daemon=True).start()
        while not self.skip_notes.is_set():
            self.check()
            if result.done():
                return result.result()
            self.skip_notes.wait(0.08)
        return None

    def publish(self, src, dest):
        with self.lock:
            self.check()
            _publish_new(src, dest)
            self.saved = True


def _publish_new(src, dest):
    """Publish a complete, closed staging file without replacing an existing report."""
    if os.name == "nt":
        os.rename(src, dest)  # Windows rename refuses to overwrite the destination.
        return
    try:
        os.link(src, dest)  # The caller removes the staging name in its finally block.
    except OSError as exc:
        if exc.errno not in (errno.EPERM, errno.ENOTSUP, errno.ENOSYS):
            raise
        # Some removable drives lack hard links. Reserve the filename exclusively.
        with dest.open("xb"):
            pass
        try:
            os.replace(src, dest)
        except OSError:
            dest.unlink(missing_ok=True)
            raise


class UserError(Exception):
    """Short, actionable message for the reader."""


# A bounded rolling window. A date in prose is a suggestion, the UI can override it.
_NUMBER = r"(?:[0-9]{1,3}|[一二三四五六七八九]?十[一二三四五六七八九]?|[一两二三四五六七八九])"
_DURATION = rf"{_NUMBER}\s*(?:天|日|周|个?星期|个?月)"
PERIOD = re.compile(
    rf"(?:(?:最近|过去|近)\s*(?P<cn>{_DURATION}|半个?月)"
    rf"|(?P<within>(?<![0-9一二三四五六七八九十]){_DURATION})(?=以?内)"
    r"|(?P<single>这周(?!末)|本周(?!末)|这一周(?!末)|这一个月|这个月|今天|今日(?!头条))"
    r"|(?<![a-z0-9])(?:in\s+|over\s+|from\s+)?(?:the\s+)?(?:last|past)\s+"
    r"(?P<en>(?:[0-9]{1,3}\s+)?(?:days?|weeks?|months?))(?![a-z0-9]))"
    r"(?:以?内)?(?:的)?(?!无理由)",
    re.IGNORECASE,
)
DIGITS = {c: i for i, c in enumerate("零一二三四五六七八九")}
DIGITS["两"] = 2


def _duration_days(value):
    number, unit = re.fullmatch(r"([0-9一二三四五六七八九两十半]*)\s*(.+)", value.lower()).groups()
    if not number:
        n = 1
    elif number == "半":
        return 15
    elif number.isdecimal():
        n = int(number)
    elif "十" in number:
        tens, _, ones = number.partition("十")
        n = 10 * DIGITS.get(tens, 1) + DIGITS.get(ones, 0)
    else:
        n = DIGITS[number]
    if unit in ("周", "个星期", "星期", "week", "weeks"):
        return n * 7
    if unit in ("个月", "月", "month", "months"):
        return n * 30
    return n


def time_request(text):
    """Interpret a single rolling period. Never remove a number from a quoted work."""
    raw = unicodedata.normalize("NFKC", text)
    protected = intent.QUOTED.sub(lambda m: " " * len(m[0]), raw)
    matches = list(PERIOD.finditer(protected))
    if len(matches) != 1:
        return raw, None
    match = matches[0]
    if match["single"]:
        days = {"今天": 1, "今日": 1, "这周": 7, "这一周": 7, "本周": 7}.get(match["single"], 30)
    else:
        days = _duration_days(match["cn"] or match["within"] or match["en"])
    if not 1 <= days <= 90:
        return raw, None
    return raw[: match.start()] + raw[match.end() :], days


def parse_request(text):
    topics, excluded, _ = interpret(text)
    return topics, excluded


def interpret(text):
    if not isinstance(text, str) or len(text) > 240:
        raise UserError("请用 240 个字以内描述你想看的内容。")
    if re.search(
        r"@|https?://|\d{11,}|(?:sk-|gh[pousr]_)[\w-]{10,}",
        unicodedata.normalize("NFKC", text),
        re.IGNORECASE,
    ):
        raise UserError("请只写公开话题，去掉邮箱、网址、长号码或密钥。")
    raw, restore = intent.protect(time_request(text)[0].strip())
    try:
        raw, filters = intent.extract(raw, restore)
    except ValueError as exc:
        raise UserError(str(exc)) from exc
    raw = re.sub(
        r"(?:请)?(?:帮我|给我)(?:看看|查一查|查一下|搜一下|找找|找一下|追踪|搜索|查找|搜搜|整理一下|整理)",
        "想看",
        raw,
    )
    raw = re.sub(
        r"(?:都?有哪些|有什(?:么|麼))(?:新的?|最新的?)?(?:消息|动态|进展|新闻|变化|成果|更新|突破|报道)(?=[?？!！。；,\n]|$)",
        "",
        raw,
    )
    raw = re.sub(r"我只想关注|我想关注|我只想看|我希望了解|我只想了解|我想要看", "想看", raw)
    positive, negative = [], []
    # A negative instruction lasts through a list, ending at a positive verb or sentence.
    neg = False
    for chunk in re.split(
        r"([。!?！？;；\n])|[,、]|以及|还有|同时关注|(?<![共颐协饱调融])(?<!碳中)和(?!平|谐|田|尚|弦|睦|浩特)|\s+and\s+",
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
                r"^(最近|近期|最新|关于|有哪些|有什么|请推荐|推荐一下|一下|有关|我对|请给我|我希望|我只|我更|我也|我想|我$|想$|只想$|只想了解|想了解|但$|只$|请$|帮我$|同时$|也$|只要|仅看|看一下|查一下|I'd like to see |show me |news about )+",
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
                    r"(?:最好|尽量|希望|要求|必须|优先|只要|仅限)?(?:是)?(?:有代码的?|附代码|能下载的?|免费的?|中文的?|有源码的?|有原文的?|可商用的?|开源的?|近\d+天)",
                    part,
                )
            ):
                continue
            part = part.translate(restore).strip()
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
    return positive, negative, filters


def follow_up_text(topics):
    """Rebuild an editable query without turning literal titles into search instructions."""
    parts = []
    for index, topic in enumerate(topics):
        candidate = "、".join([*parts, topic])
        try:
            if interpret(candidate) == (list(topics[: index + 1]), [], intent.Filters()):
                parts.append(topic)
                continue
        except UserError:
            pass
        # A title may itself contain a closing quote from another pair.
        for left, right in ("“”", "「」", "《》", "『』", '""'):
            if right not in topic:
                topic = left + topic + right
                break
        parts.append(topic)
    return "、".join(parts)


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


@dataclass(frozen=True)
class _FeedEntry:
    request_id: int
    saved_at: float
    rows: tuple[dict, ...]


# Cache only the fixed public feeds, never query strings or model responses.
FEED_TTL = 180
FEED_GRACE = 1800
_FEEDS: dict[str, _FeedEntry] = {}
_FEED_LOCK = threading.Lock()
_FEED_REQUESTS = count()


class FeedRows(list):
    def __init__(self, rows, stale=False):
        super().__init__(dict(row) for row in rows)
        self.stale = stale


def download(provider, topic, days=30):
    if provider not in providers.FEEDS:
        return _request(provider, topic, days)
    with _FEED_LOCK:
        cached = _FEEDS.get(provider)
        request_id = next(_FEED_REQUESTS)
    if cached and time.monotonic() - cached.saved_at < FEED_TTL:
        return FeedRows(cached.rows)
    try:
        rows = _request(provider, "", days)
    except (OSError, ValueError, ET.ParseError):
        with _FEED_LOCK:
            cached = _FEEDS.get(provider)
        if cached and time.monotonic() - cached.saved_at < FEED_GRACE:
            return FeedRows(cached.rows, stale=True)
        raise
    if rows:
        entry = _FeedEntry(request_id, time.monotonic(), tuple(dict(r) for r in rows))
        with _FEED_LOCK:
            # A cancelled search can finish after its replacement. Prefer the newer request.
            latest = _FEEDS.get(provider)
            if latest is None or latest.request_id < request_id:
                _FEEDS[provider] = entry
    return rows


def _request(provider, topic, days):
    address = (
        search_url(provider, topic) if provider in PROVIDERS else providers.endpoint(provider, topic, days)
    )
    req = http.Request(
        address,
        headers={
            "User-Agent": "EvidenceOrbit/0.7.1",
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
    rows = parse_feed(raw)
    if provider in providers.RELEASES:
        project = provider.removesuffix(" 发布")
        for row in rows:
            row["source"] = provider
            if not contains(row["title"], project):
                row["title"] = f"{project} · {row['title']}"
    elif provider in providers.SECTIONS:
        for row in rows:
            row["source"] = provider.split(" ")[0]
    elif provider in providers.SPECIAL_FEEDS:
        for row in rows:
            row["source"] = provider
    return rows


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
    atom = root.tag in ("{http://www.w3.org/2005/Atom}feed", "feed")
    if atom:
        for node in root.iter():
            node.tag = node.tag.split("}")[-1]
        nodes = root.findall("./entry")
    elif root.tag.endswith("}RDF"):
        for node in root.iter():
            node.tag = node.tag.split("}")[-1]
        nodes = root.findall("./item")
    elif root.tag.lower() == "rss" and root.find("channel") is not None:
        nodes = root.findall("./channel/item")
    else:
        raise ValueError("not RSS")
    items = []
    for node in nodes[:100]:
        if atom:
            link = next(
                (
                    candidate
                    for tag in node.findall("link")
                    if tag.get("rel", "alternate") == "alternate"
                    and tag.get("type", "text/html") in ("text/html", "application/xhtml+xml")
                    and (candidate := safe_link(tag.get("href", "").strip()))
                ),
                "",
            )
        else:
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
            if node.findtext("pubDate"):
                dt = parsedate_to_datetime(node.findtext("pubDate"))
            else:
                iso = node.findtext("published") or node.findtext("updated") or node.findtext("date") or ""
                dt = datetime.fromisoformat(iso.strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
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
                "excerpt": clean(
                    (
                        node.findtext("description")
                        or node.findtext("summary")
                        or node.findtext("content")
                        or node.findtext("encoded")
                        or ""
                    )[:4000]
                )[:240],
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


_FILLER = frozenset(
    "最新 发布 进展 论文 研究 相关 新闻 开源 近期 recent new open source the of and for research".split()
)


@dataclass(frozen=True)
class _SearchTerms:
    phrases: tuple[tuple[str, frozenset[str]], ...]
    names: tuple[str, ...]
    version_query: bool
    versions: tuple[str, ...]
    projects: tuple[str, ...]
    known_subject: bool


def _search_terms(topic, alt):
    phrases = []
    for query in dict.fromkeys(filter(None, (topic, alt, providers.translation(topic) if alt else ""))):
        words = frozenset(keywords(query))
        phrases.append((query, words - _FILLER or words))
    names = ()
    if re.search(r"[\u3400-\u9fff]", topic):
        names = tuple(re.findall(r"[A-Za-z][A-Za-z0-9.+#-]{1,}", topic))
    versions = tuple(providers.VERSION.findall(topic))
    projects = tuple(
        label for label, (pattern, _) in providers.RELEASES.items()
        if versions and re.search(pattern, topic, re.IGNORECASE)
    )
    subject = re.sub(r"(?:学术论文|论文|研究进展|最新进展|相关研究|开源项目)$", "", topic)
    return _SearchTerms(tuple(phrases), names, providers.version_query(topic), versions, projects,
                        subject in providers.ALIASES)


def relevance(row, topic, alt, *, terms=None):
    terms = terms or _search_terms(topic, alt)
    title = row["title"].casefold()
    excerpt = row.get("excerpt", "").casefold()
    body = title + " " + excerpt
    channel = row.get("channel", "")
    if terms.projects:
        # A specific release line also constrains news, not just the project's Atom feed.
        found = providers.VERSION.findall(title)
        if not found and channel not in providers.RELEASES:
            found = providers.VERSION.findall(excerpt)
        if not any(v == want or v.startswith(want + ".") for v in found for want in terms.versions):
            return 0
        if channel not in terms.projects and not any(
            contains(body, label.removesuffix(" 发布"))
            or re.search(providers.RELEASES[label][0], body, re.IGNORECASE)
            for label in terms.projects
        ):
            return 0
    if not intent.local_match(topic, body):
        return 0
    if "固态电池" in topic and not re.search(
        r"固态.{0,8}电池|solid[‐‑– -]state.{0,60}batter(?:y|ies)", body
    ):
        return 0
    if "数据分析" in topic and not re.search(
        r"数据分析|数据处理|data[ _-]+(?:analys|analytics|science|processing|exploration|manipulation)",
        body,
    ):
        return 0
    if "语音识别" in topic and not re.search(
        r"语音识别|语音转文|speech[-_ ](?:to[-_ ]text|recognition)|\basr\b", body
    ):
        return 0
    if channel in providers.SPECIAL_FEEDS and topic.casefold() in (
        channel.casefold(),
        channel.split(" ")[0].casefold(),
    ):
        return 0.85
    if channel in providers.SECTIONS and topic in channel.split(" ")[-1].split("与"):
        return 0.80
    if channel.startswith("中新网·") and topic == channel.split("·")[1]:
        return 0.6
    if channel in providers.RELEASES and re.search(
        "发布|更新|版本|发行|release|version|update", topic, re.IGNORECASE
    ):
        project = channel.removesuffix(" 发布")
        if project.casefold().replace(" ", "") in topic.casefold().replace(" ", ""):
            return 1
    if (
        terms.version_query
        and channel not in providers.RELEASES
        and not re.search(
            r"版本|发布|更新|升级|发行|停止支持|停止维护|预览版|正式版|测试版|上线|修复|releases?|changelog|version|update|upgrade|end.of.life|support ends|now available|are out|v?\d+\.\d+",
            title,
            re.IGNORECASE,
        )
    ):
        return 0
    if "世界杯" in topic and not re.search(r"世界杯|world cup|fifa", body):
        return 0
    if (
        "大模型" in topic
        and channel in ("Hacker News", "GitHub", "Hugging Face")
        and not re.search(
            r"大模型|\bllms?\b|language[ -]models?|large[ -]models?|deepseek|chatgpt|llama|qwen|gemma|mistral|gpt[- ]?\d",
            body,
        )
    ):
        return 0
    if topic == "游戏" and row.get("channel") == "Steam":
        return 0.7
    if "夜游" in topic and "博物馆" in topic and not re.search(r"博物馆|美术馆|museum", body):
        return 0
    if "夜游" in topic and not re.search(r"夜|延时|晚间|零点|夜场|night|evening", body):
        return 0
    if "骑行" in topic and not re.search(r"骑行|单车|自行车|骑游|骑友|cycling|bicycle", body):
        return 0
    if "编译器" in topic and not re.search(
        r"编译|compiler|rustc|llvm", title if row.get("channel") not in providers.KINDS else body
    ):
        return 0
    if "展览" in topic and not re.search(r"展|博物馆|美术馆|exhibition", body):
        return 0
    # Free queries often contain an entity plus a generic noun. Keep the entity.
    names = terms.names
    if channel == "GitHub" or channel in ("Crossref", "OpenAlex"):
        names = [n for n in names if n.casefold() not in ("github", "arxiv")]
    if names and not terms.projects and not any(contains(body, n) for n in names):
        return 0
    score = 0
    if terms.projects:
        score = 0.65
    if "全球经济" in topic and re.search(r"世界经济|world economy", body):
        score = max(score, 0.65)
    if "开源大模型" in topic and re.search(r"开源.{0,8}语言模型|open[ -]source.{0,20}language models?", body):
        score = max(score, 0.65)
    # A multi-word place name does not by itself satisfy the user's subject.
    if intent.local_parts(topic) and any(term in topic for term in intent.ACTIVITIES):
        score = 0.38
    if "固态电池" in topic or "数据分析" in topic or "语音识别" in topic:
        score = max(score, 0.52)
    if channel == "GitHub" and "数据分析" in topic and re.search(r"data[ _-]analysis", body):
        score = max(score, 0.85)
    for query, words in terms.phrases:
        if contains(title, query):
            score = max(score, 1)
            continue
        if not words:
            continue
        hits = {w for w in words if contains(title, w)}
        extra = {w for w in words - hits if contains(excerpt, w)}
        if not hits and (
            not extra
            or (
                row.get("channel") not in ("GitHub", "Hugging Face")
                and not (channel in ("Crossref", "OpenAlex") and len(extra) >= 2)
            )
        ):
            continue
        if (
            query == alt
            and channel in providers.SECTIONS
            and re.search(r"[\u3400-\u9fff]", topic)
            and topic not in providers.ALIASES
            and not any(contains(body, k) for k in keywords(topic) if not k.isascii())
        ):
            continue
        if query == alt and query.isascii() and len(words) >= 2 and len(hits | extra) < 2:
            continue
        if len(words) >= 5 and len(hits | extra) < 2:
            continue
        # A broad fragment such as “计算” in “云计算” cannot stand in for “量子计算”.
        if len(words) >= 3 and len(hits | extra) < 2 and query == topic and (terms.known_subject or names):
            continue
        score = max(score, (len(hits) + 0.55 * len(extra)) / len(words))
    return score


def publisher(source):
    if source in ("BBC World", "www.bbc.com", "www.bbc.co.uk"):
        return "bbc"
    if source in ("中国新闻网", "中新网", "中国新闻网客户端", "www.chinanews.com.cn", "www.chinanews.com"):
        return "中新网"
    name = re.sub(r"^(手机|www\.)|(?:新闻中心|财经|科技|新闻|网)$", "", source.casefold().strip())
    return {"sohu": "搜狐", "sina": "新浪", "36kr": "36氪", "baidu ai cloud": "百度", "腾讯网": "腾讯"}.get(
        name, name
    )


def select(items, topic, excluded, seen, *, days=30, english="", now=None, filters=None, baseline=None):
    filters = filters or intent.Filters()
    terms = _search_terms(topic, english)
    now = time.time() if now is None else now
    blocked = list(excluded)
    for term in excluded:
        if term in ("医学", "医疗", "医药"):
            blocked.extend(["医疗", "医学", "药物", "医院", "临床", "癌症", "肿瘤", "放疗"])
        if term == "广告":
            blocked.extend(
                [
                    "推广",
                    "赞助",
                    "sponsored",
                    "优惠券",
                    "限时抢购",
                    "上京东",
                    "领券",
                    "全网最低价",
                    "点击购买",
                    "团购价",
                ]
            )
    ranked = []
    for row in items:
        age = (now - row["stamp"]) / 86400
        if not row["stamp"] or not 0 <= age <= days or not safe_link(row["url"]):
            continue
        title = row["title"]
        channel = row.get("channel", "")
        kind = providers.KINDS.get(channel, "资讯")
        if not filters.allows(title, kind) or not filters.accepts_source(row):
            continue
        if "广告" in excluded and re.search(
            r"闭眼选|闭眼入|避坑指南|\+FAQ|必买清单|错过再等", title, re.IGNORECASE
        ):
            continue
        if any(contains(title + " " + row["source"], t) for t in blocked):
            continue
        rel = relevance(row, topic, english, terms=terms)
        if not rel:
            continue
        if (
            "开源项目" in topic
            and channel != "GitHub"
            and not re.search(
                r"开源|github|open[ -]source", title + " " + row.get("excerpt", ""), re.IGNORECASE
            )
        ):
            continue
        if (
            re.search(r"论文|期刊文献|学术文献", topic)
            and kind != "论文"
            and not re.search(
                r"论文|期刊|研究成果|研究团队|学术|预印本|journal|preprint",
                title + " " + row.get("excerpt", ""),
                re.IGNORECASE,
            )
        ):
            continue
        bonus = 0.2 if kind == "论文" else 0
        if channel in ("Hacker News", "Hugging Face", "GitHub"):
            bonus = -0.25
        if kind == "论文" and "论文" in topic:
            bonus += 0.45
        if kind == "开源项目" and re.search(r"开源项目|代码仓库|github", topic, re.IGNORECASE):
            bonus = 0.45
        if kind == "模型" and "模型" in topic:
            bonus = 0.15
        if kind == "资讯" and not re.search(r"20\d{2}", topic):
            years = re.findall(r"(?<!\d)(20\d{2})(?=年|[^\d]|$)", title)
            if years and max(map(int, years)) < datetime.fromtimestamp(now).year - 1:
                if re.search(r"开始报名|即将开幕|即将开赛|今日开售|报名入口|今日开抢", title):
                    continue
                bonus -= 0.6
        if channel in providers.FEEDS:
            bonus += 0.10
        if channel in providers.RELEASES and re.search(
            r"发布|版本|发行|更新|release|version|update", topic, re.IGNORECASE
        ):
            bonus += 0.45
        if kind == "资讯" and (
            title.count("|") >= 3 or re.search(r"\+报名入口|一文看懂|速看[！!]|不看后悔|震惊[！!]", title)
        ):
            bonus -= 0.2
        if re.search(
            r"闭眼选|闭眼入|必看攻略|错过再等|\+FAQ|避坑指南|天花板|重磅来袭", title, re.IGNORECASE
        ):
            bonus -= 0.55
        # Group unseen results before applying publisher and topic caps, preserving relevance within each group.
        unseen = bool(baseline and baseline.is_new(row))
        ranked.append(((unseen, rel + bonus - 0.48 * age / days), row))
    chosen, keys, counts = [], [], Counter()
    for _, row in sorted(
        ranked, key=lambda pair: (pair[0], pair[1]["stamp"], pair[1]["url"]), reverse=True
    ):
        source = publisher(row["source"])
        if (
            (filters.kind in ("模型", "开源项目") or "开源项目" in topic)
            and row.get("channel") in ("GitHub", "Hugging Face")
            and "/" in row["title"]
        ):
            source = row["title"].split("/", 1)[0].casefold()
        keys_for_row = list(history.identities(row["title"], row["url"]))
        key = keys_for_row[0].removeprefix("title:") if keys_for_row else ""
        cap = 4 if row.get("channel") in providers.RELEASES and terms.version_query else 2
        if not key or not seen.isdisjoint(keys_for_row) or counts[source] >= cap:
            continue
        if any(history.similar(key, prev) for prev in keys):
            continue
        counts[source] += 1
        keys.append(key)
        seen.update(keys_for_row)
        chosen.append(row)
        if len(chosen) == 12:
            break
    return chosen


def page(groups, *, notes=None, days=30, notice="", baseline=None, demo=False):
    template = Path(__file__).with_name("reader.html").read_text(encoding="utf-8")
    esc = html.escape
    nav, sections = [], []
    sources = set()
    number = new_count = 0
    has_notes = False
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
            source = item["source"]
            if channel.startswith("中新网·"):
                source = channel
            origin = " · " + channel if channel and channel != source else ""
            stamp_id = int(item.get("stamp", 0))
            fresh = baseline is not None and baseline.is_new(item)
            new_count += int(fresh)
            badge = '<em class="fresh">新增</em>' if fresh else ""
            articles.append(
                f'<article><a id="r{number}" data-date="{stamp_id}" href="{esc(link)}" target="_blank" rel="noopener noreferrer">'
                f"{badge}<span>[{number}]</span> {esc(item['title'])} <span>↗</span></a>"
                f'{context}<small class="meta">{kind} · {esc(source + origin)} · {stamp}{esc(item["date"])}</small></article>'
            )
        for brief, limit, ids in (notes or {}).get(topic, []):
            refs = " ".join(f'<a href="#r{i}" aria-label="查看来源 {i}">[{i}]</a>' for i in ids)
            caution = f"<small>{esc(limit)}</small>" if limit else ""
            events.append(f"<div>{esc(brief)} {refs}{caution}</div>")
        intro = ""
        if events:
            has_notes = True
            intro = "<aside><strong>重点整理</strong>" + "".join(events) + "</aside>"
        body = "".join(articles) or f"<p>近 {days} 天没有找到匹配内容。可以扩大时间范围或缩短关键词。</p>"
        sections.append(f'<section id="t{num}"><h2>{esc(topic)}</h2>{intro}{body}</section>')
    compare = ""
    if baseline is not None:
        compare = (
            f'<div class="compare">与 {esc(baseline.when)} 的简报相比，有 <b>{new_count}</b> 条未收录过的资料。'
            + ('<button id="fresh" aria-pressed="false">只看新增</button>' if new_count else "")
            + "</div>"
        )
    title = next(iter(groups)) if len(groups) == 1 else "我的专题简报"
    credit = "点击标题查看原文。"
    if has_notes:
        credit = "重点由 AI 根据标题和短摘整理，可能有误。点编号可查看出处。"
    if demo:
        title = "阅读站体验版"
        credit = "全部内容均为虚构示例，点击标题试读。"
    return template.format(
        credit=credit,
        mast_date='<a href="./">← 返回下载页</a>'
        if demo
        else "<time>" + datetime.now().strftime("%Y.%m.%d　%H:%M") + "</time>",
        foot="仅供体验 · 示例离线生成，不调用模型或检索服务"
        if demo
        else "仅保存在本机 · 日期来自公开索引，内容未经独立核验",
        compare=compare,
        headline=esc(title),
        days=days,
        sources=len(sources),
        notice=esc(notice),
        total=sum(map(len, groups.values())),
        nav="".join(nav),
        sections="".join(sections),
    )


def generate(
    text,
    progress=lambda *args: None,
    *,
    folder=None,
    fetch=None,
    days=None,
    model=None,
    baseline=None,
    cancel=None,
):
    cancel = cancel or RunControl()
    cancel.check()
    topics, excluded, filters = interpret(text)
    if days is None:
        days = time_request(text)[1] or 30
    if type(days) is not int or not 1 <= days <= 90:
        raise UserError("请选择近 1 至 90 天。")
    progress(4, "正在检查能否保存简报…", "")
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

        cancel.check()
        progress(8, "正在提取关键词…", "")
        cancel.check()
        try:
            plan_text = time_request(text)[0]
            constrained = bool(filters != intent.Filters() or intent.QUOTED.search(text))
            if constrained:
                plan_text = "、".join(topics)
            planned, _ = ai.plan(model, plan_text, topics, excluded)
            queries = {topic: planned.get(topic, "") for topic in topics}
        except Exception as exc:  # noqa: BLE001 - isolate remote failures, never echo response bodies
            notice = "模型暂不可用，已用普通模式整理。"
            logs.append(ai.friendly(exc))
            progress(10, notice, logs[-1])
            model = None

    def gather(queries, start, end, *, retry=False):
        cancel.check()
        gathered = {topic: [] for topic in queries}
        jobs = {}
        per_topic = {}
        for topic, alt in queries.items():
            if retry:
                routes = [(name, alt) for name in PROVIDERS]
            else:
                routes = providers.routes(topic, kind=filters.kind, language=filters.language)
                if alt:
                    # The model can add searches, never replace the user's original set.
                    additions = providers.routes(topic, alt, kind=filters.kind, language=filters.language)
                    routes = list(dict.fromkeys([*routes, *additions]))[:10]
            per_topic[topic] = routes
        # Give each topic a first request before queuing any topic's second request.
        for batch in zip_longest(*per_topic.values()):
            for topic, job in zip(per_topic, batch):
                if job is not None:
                    jobs.setdefault(job, []).append(topic)
        failed = 0

        def retrieve(*args):
            cancel.check()
            if finished.is_set() or time.monotonic() >= deadline:
                raise TimeoutError()
            rows = (fetch or download)(*args)
            if time.monotonic() > deadline:
                raise TimeoutError()
            return rows

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=6)
        pending = {}
        results = {}
        finished = threading.Event()
        deadline = time.monotonic() + (RETRY_SECONDS if retry else SEARCH_SECONDS)
        try:
            for name, q in jobs:
                args = (name, q) if fetch or days == 30 else (name, q, days)
                pending[pool.submit(retrieve, *args)] = (name, q)
            remaining = set(pending)
            i = 0
            while remaining:
                cancel.check()
                budget = deadline - time.monotonic()
                if budget <= 0:
                    # A progress callback can run past the deadline while other jobs finish on time.
                    ready = {task for task in remaining if task.done()}
                    remaining -= ready
                    if not ready:
                        break
                else:
                    ready, remaining = concurrent.futures.wait(
                        remaining, timeout=min(budget, 0.15), return_when=concurrent.futures.FIRST_COMPLETED
                    )
                for task in ready:
                    cancel.check()
                    i += 1
                    name, q = pending[task]
                    try:
                        rows = task.result()
                        results[name, q] = [dict(row, channel=name) for row in rows]
                        detail = f"{name} · {q or '公开订阅'} · 收到 {len(rows)} 条"
                        if isinstance(rows, FeedRows):
                            detail += (
                                " · 刷新失败，使用半小时内的订阅" if rows.stale else " · 复用三分钟内的订阅"
                            )
                            if rows.stale:
                                failed += 1
                    except Exception as exc:  # noqa: BLE001 - isolate remote failures, never echo response bodies
                        failed += 1
                        detail = f"{name} · {type(exc).__name__} {getattr(exc, 'code', '')}"
                    logs.append(detail)
                    progress(
                        start + (end - start) * i // len(pending),
                        f"正在查找资料…  {i}/{len(pending)}",
                        detail,
                    )
            for task in remaining:
                failed += 1
                name, _ = pending[task]
                detail = f"{name} · 等待超时"
                logs.append(detail)
                progress(end, "正在整理已收到的资料…", detail)
        finally:
            finished.set()
            # Ignore late responses. Never let abandoned work write a report.
            pool.shutdown(wait=False, cancel_futures=True)
        # The stable ranking tie-breaker is configured route order, not response speed.
        for topic, routes in per_topic.items():
            for job in routes:
                gathered[topic].extend(results.get(job, ()))
        return gathered, failed, len(jobs)

    progress(12, "正在查找相关资料…", "、".join(queries))
    gathered, failed, total = gather(queries, 12, 68)
    progress(70, "正在筛选和去重…", "")

    alternatives = {topic: query or providers.translation(topic) for topic, query in queries.items()}

    def choose(topic, rows, seen):
        cancel.check()
        return select(
            rows,
            topic,
            excluded,
            seen,
            days=days,
            english=alternatives[topic],
            filters=filters,
            baseline=baseline,
        )

    shortlist = {topic: choose(topic, rows, set()) for topic, rows in gathered.items()}
    if filters.kind in ("", "资讯") and failed < total:
        more_queries = {}
        for topic, rows in shortlist.items():
            alternative = intent.local_query(topic)
            if (
                alternative
                and alternative != topic
                and alternative != queries[topic]
                and len(rows) < 3
            ):
                more_queries[topic] = alternative
        if more_queries:
            extra, errors, requests = gather(more_queries, 70, 74, retry=True)
            failed += errors
            total += requests
            for topic, rows in extra.items():
                if rows:
                    gathered[topic].extend(rows)
                    shortlist[topic] = choose(topic, gathered[topic], set())
    # Compare the eligible shortlists, not all network results. Give each duplicate
    # to its best match. Break ties in favor of the topic with fewer alternatives.
    groups = shortlist
    if len(gathered) > 1:
        contenders = []
        for topic, rows in shortlist.items():
            terms = _search_terms(topic, alternatives[topic])
            specificity = len(set(keywords(topic)))
            for row in rows:
                score = (
                    relevance(row, topic, alternatives[topic], terms=terms),
                    -len(rows),
                    specificity,
                )
                contenders.append((score, topic, row))
        reserved = {}
        refill = set()
        for _, topic, row in sorted(contenders, key=lambda x: x[0], reverse=True):
            keys = tuple(history.identities(row["title"], row["url"]))
            if any(key in reserved for key in keys):
                refill.add(topic)
            else:
                reserved.update(dict.fromkeys(keys, topic))
        for topic in gathered:
            if topic in refill:
                seen = {key for key, owner in reserved.items() if owner != topic}
                groups[topic] = choose(topic, gathered[topic], seen)
                reserved.update(dict.fromkeys(seen - reserved.keys(), topic))
    count = sum(map(len, groups.values()))
    if not count and failed == total:
        raise UserError("暂时连不上信息源。请检查网络，稍后再试。")
    if not count:
        raise UserError(f"近 {days} 天没有找到匹配内容。试试更短的关键词或更大的时间范围。")
    cancel.check()
    if model:
        progress(80, f"找到了 {count} 条，正在写摘要…", "")
        cancel.check()
        try:
            notes = cancel.wait_for_notes(
                lambda: ai.digest(
                    dict(model, timeout_sec=75),
                    "、".join(topics) if filters.include or filters.exclude else text,
                    groups,
                )
            )
            if notes is None:
                notes = {}
                notice = "已跳过摘要。"
        except Cancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - isolate remote failures, never echo response bodies
            notice = "这次没能生成摘要，已保留原文列表。"
            logs.append(ai.friendly(exc))
            progress(90, notice, logs[-1])
    cancel.check()
    progress(94, "正在保存阅读页…", "")
    cancel.check()
    content = page(groups, notes=notes, days=days, notice=notice, baseline=baseline)
    staging = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=folder, encoding="utf-8", delete=False) as tmp:
            staging = Path(tmp.name)
            tmp.write(content)
        timestamp = datetime.now()
        while True:
            path = folder / timestamp.strftime("%Y%m%d-%H%M%S-%f.html")
            try:
                cancel.publish(staging, path)
                break
            except FileExistsError:
                timestamp += timedelta(microseconds=1)
    finally:
        if staging is not None:
            staging.unlink(missing_ok=True)
    missing = [topic for topic in groups if not groups[topic]]
    message = f"简报已保存，共 {count} 条。" + notice
    if baseline is not None:
        fresh = sum(baseline.is_new(item) for rows in groups.values() for item in rows)
        message = f"共 {count} 条资料，新增 {fresh} 条。" + notice
    if missing:
        message += f"{len(missing)} 个话题暂无结果。"
    elif failed:
        message += "部分来源暂时无法访问。"
    progress(100, message, "")
    return {"path": path, "count": count, "message": message, "logs": logs, "missing": missing}
