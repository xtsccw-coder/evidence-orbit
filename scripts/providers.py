"""Topic routing and public metadata adapters. No credentials or user-defined URLs."""

from __future__ import annotations

import json
import re
import urllib.parse as url
from datetime import datetime, timedelta, timezone

NEWS = ("Bing 新闻", "Google 新闻")
FEEDS = {
    "IT之家": (
        r"科技|数码|手机|硬件|显卡|芯片|电脑|游戏|安卓|苹果|Windows|Android",
        "https://www.ithome.com/rss/",
    ),
    "量子位": (r"人工智能|大模型|机器人|深度学习|\bAI\b|LLM", "https://www.qbitai.com/feed"),
    "OpenAI": (r"OpenAI|ChatGPT|\bGPT", "https://openai.com/news/rss.xml"),
    "DeepMind": (r"DeepMind|Gemini|谷歌模型", "https://deepmind.google/blog/rss.xml"),
    "NVIDIA": (r"NVIDIA|英伟达|显卡|GPU|CUDA", "https://blogs.nvidia.com/feed/"),
    "NASA": (
        r"航天|天文|行星|火星|太空|空间站|NASA|space|astronomy",
        "https://www.nasa.gov/rss/dyn/breaking_news.rss",
    ),
    "ScienceDaily": (
        r"科研|研究|科学|气候|生态|物理|生物|地质|research|science|climate",
        "https://www.sciencedaily.com/rss/top/science.xml",
    ),
    "BBC World": (
        r"国际|全球|世界(?!杯)|外交|地缘|world(?! cup)|global",
        "https://feeds.bbci.co.uk/news/world/rss.xml",
    ),
    "The Hacker News": (
        r"网络安全|信息安全|数据泄露|cybersecurity|data breach",
        "https://feeds.feedburner.com/TheHackersNews",
    ),
    "Steam": (r"Steam|游戏|电竞|gaming", "https://store.steampowered.com/feeds/news.xml"),
}
KINDS = {
    "GitHub": "开源项目",
    "Hacker News": "技术社区",
    "Hugging Face": "模型",
    "OpenAlex": "论文",
    "Crossref": "论文",
}
# Fixed RSS requests carry no query string. Keep all seven sections under one publisher.
CHINA_NEWS = {
    "财经": ("finance", r"经济|财经|货币|消费|商业|物价|产业|外贸|就业|营商|制造业"),
    "教育": ("edu", r"教育|中小学|高考|中考|留学|升学|大学生|校园|考研|教师|课程"),
    "生活": ("life", r"生活|旅行|旅游|文旅|美食|咖啡|亲子|户外|消费|节气|出游"),
    "文化": ("culture", r"文化|艺术|文学|诗词|博物馆|考古|非遗|文物|美术|展览|戏剧|音乐|电影|古窑|陶瓷"),
    "体育": ("sports", r"体育|运动会|骑行|羽毛球|象棋|网球|游泳|篮球|足球|马拉松|奥运|世界杯|乒乓"),
    "国际": ("world", r"国际|全球|世界(?!杯)|外交|地区局势|地缘"),
    "社会": ("society", r"民生|社会|住房|就业|养老|交通|出行|城市更新|公共服务|铁路|地铁|环保"),
}
FEEDS.update(
    {
        "中新网·" + name: (pattern, "https://www.chinanews.com.cn/rss/" + slug + ".xml")
        for name, (slug, pattern) in CHINA_NEWS.items()
    }
)
RELEASES = {
    "Python 发布": (r"(?<![a-z])(?:c?python)(?![a-z])", "python/cpython"),
    "VS Code 发布": (r"vs ?code|visual studio code", "microsoft/vscode"),
    "pandas 发布": (r"(?<![a-z])pandas(?![a-z])", "pandas-dev/pandas"),
    "Ollama 发布": (r"ollama", "ollama/ollama"),
    "Transformers 发布": (
        r"hugging ?face transformers|(?<![a-z])transformers\s*(?:库|版本|更新|发布|release|v?\d+\.\d+)",
        "huggingface/transformers",
    ),
    "Godot 发布": (r"godot", "godotengine/godot"),
    "Blender 发布": (r"blender", "blender/blender"),
    "uv 发布": (
        r"python.{0,12}uv|uv.{0,10}python|(?<![a-z])uv\s*(?:包管理器|版本|发布|更新|release|v?\d+\.\d+)",
        "astral-sh/uv",
    ),
}
SPECIAL_FEEDS = {
    "Rust 博客": (r"(?<![a-z])rust(?![a-z])|cargo|crates\.io", "https://blog.rust-lang.org/feed.xml"),
    "Python 博客": (r"python", "https://blog.python.org/feeds/posts/default"),
    "Nature": (
        r"nature|自然杂志|自然期刊|科学|天文|气候|物理|生态|科研|quantum|climate",
        "https://www.nature.com/nature.rss",
    ),
}
SECTIONS = {
    "BBC 体育": (
        "体育|足球|网球|篮球|英超|世界杯|sport|football|tennis|basketball",
        "https://feeds.bbci.co.uk/sport/rss.xml",
    ),
    "BBC 文艺": (
        r"电影|艺术|音乐|娱乐|戏剧|\bart\b|film|music|theatre",
        "https://feeds.bbci.co.uk/news/entertainment_and_arts/rss.xml",
    ),
    "BBC 科学与环境": (
        "科学|环境|气候|生态|天文|science|climate|environment",
        "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
    ),
    "卫报 图书": (
        "图书|文学|新书|书评|小说|fiction|books|literature",
        "https://www.theguardian.com/books/rss",
    ),
    "卫报 电影": ("电影|影评|导演|film|movie|cinema", "https://www.theguardian.com/film/rss"),
    "卫报 音乐": ("音乐|乐队|专辑|演唱会|music|concert|album", "https://www.theguardian.com/music/rss"),
    "卫报 环境": ("环境|气候|生态|环保|climate|environment", "https://www.theguardian.com/environment/rss"),
    "卫报 商业": ("商业|经济|财经|贸易|business|economy|trade", "https://www.theguardian.com/business/rss"),
}
FEEDS.update(SECTIONS)
FEEDS.update(SPECIAL_FEEDS)
FEEDS.update(
    {
        label: (pattern, "https://github.com/" + repo + "/releases.atom")
        for label, (pattern, repo) in RELEASES.items()
    }
)
ALIASES = {
    "气候": "climate",
    "生态": "ecology",
    "物理": "physics",
    "电影": "film",
    "音乐": "music",
    "书评": "book review",
    "足球": "football",
    "网球": "tennis",
    "篮球": "basketball",
    "世界杯": "World Cup",
    "全固态电池": "all solid state battery",
    "固态电池": "solid state battery",
    "锂离子电池": "lithium ion battery",
    "钠离子电池": "sodium ion battery",
    "钙钛矿太阳能电池": "perovskite solar cell",
    "钙钛矿": "perovskite",
    "开源大模型": "open source LLM",
    "大语言模型": "LLM",
    "语音识别": "speech recognition",
    "语音合成": "speech synthesis",
    "开源语音模型": "speech",
    "数据分析": "data analysis",
    "数据可视化": "data visualization",
    "图像识别": "image recognition",
    "目标检测": "object detection",
    "自然语言处理": "natural language processing",
    "文本分类": "text classification",
    "机器翻译": "machine translation",
    "自动驾驶": "autonomous driving",
    "无人机": "drone",
    "光伏发电": "photovoltaic power",
    "太阳能电池": "solar cell",
    "海洋微塑料": "marine microplastics",
    "微塑料": "microplastics",
    "碳捕集": "carbon capture",
    "气候变暖": "global warming",
    "海洋酸化": "ocean acidification",
    "全球变暖": "global warming",
    "光伏": "photovoltaic",
    "风力发电": "wind power",
    "电池回收": "battery recycling",
    "储能": "energy storage",
    "可再生能源": "renewable energy",
    "材料科学": "materials science",
    "图神经网络": "graph neural network",
    "强化学习": "reinforcement learning",
    "推荐系统": "recommender systems",
    "开源软件": "open source software",
    "量子纠错": "quantum error correction",
    "量子通信": "quantum communication",
    "数据库": "database",
    "图像生成": "image generation",
    "向量数据库": "vector database",
    "大模型": "LLM",
    "通义千问": "Qwen",
    "人工智能": "AI",
    "机器人": "robotics",
    "计算机视觉": "computer vision",
    "量子计算": "quantum computing",
    "机器学习": "machine learning",
    "深度学习": "deep learning",
    "气候变化": "climate change",
    "全球经济": "global economy",
    "网络安全": "cybersecurity",
    "英伟达": "NVIDIA",
    "航天": "space",
    "天文": "astronomy",
    "火星": "Mars",
    "游戏": "gaming",
}
TECH = r"编译器|编程|开源|软件开发|开发工具|程序设计|代码|数据库|操作系统|GitHub|\b(?:Rust|Python|Linux|JavaScript|TypeScript|Golang|compiler|programming)\b|open.source"
MODELS = r"语音识别模型|语音合成模型|大模型|语言模型|语音模型|视频模型|图像模型|扩散模型|开源模型|模型权重|Hugging Face|LLM|(?<![a-z])(?:Qwen|DeepSeek|Llama)"
PAPERS = (
    r"论文|期刊|研究进展|学术|科研|文献|实验研究|预印本|\b(?:papers?|journals?|research|preprint|arxiv)\b"
)
VERSION = re.compile(r"(?<!\d)(?<!\d\.)\d+(?:\.\d+)+")


def translation(topic):
    if "编译器" in topic and "rust" in topic.casefold():
        return "Rust compiler"
    names = re.findall(r"[a-zA-Z][a-zA-Z0-9.+#-]*", topic)
    names = [n for n in names if n.lower() not in {"github", "arxiv"}]
    # Preserve a separately written release line in translated repository/news searches.
    if names and VERSION.search(topic) and any(re.search(p, topic, re.I) for p, _ in RELEASES.values()):
        included = set(VERSION.findall(" ".join(names)))
        names.extend(v for v in dict.fromkeys(VERSION.findall(topic)) if v not in included)
    # Prefer the most specific complete phrase, even in mixed-language queries.
    # Generic cultural terms do not stand in for the title, artist or place requested.
    phrase = max(
        (
            k
            for k in ALIASES
            if k in topic and (k not in {"电影", "音乐", "足球", "篮球", "网球", "书评"} or topic == k)
        ),
        key=len,
        default="",
    )
    if phrase and ALIASES[phrase].casefold() not in " ".join(names).casefold():
        names.append(ALIASES[phrase])
    return " ".join(names)


def version_query(topic):
    return bool(
        re.search(r"版本|发行说明|更新日志|releases?|changelog|version|更新|发布", topic, re.IGNORECASE)
        and any(re.search(pattern, topic, re.IGNORECASE) for pattern, _ in RELEASES.values())
    )


def routes(topic, english="", *, kind="", language=""):
    """Restrict upstream requests as well as results when an explicit type is requested."""
    alt = english or translation(topic)
    combined = topic + " " + alt
    release = version_query(topic)
    jobs = [] if kind and kind != "资讯" else [(name, topic) for name in NEWS]
    news_alt = alt if language == "英文" else english
    if jobs and news_alt and language != "中文" and news_alt.casefold() != topic.casefold():
        jobs.append(("Bing 新闻", news_alt))
    if kind == "论文" or (not kind and re.search(PAPERS, combined, re.IGNORECASE)):
        query = alt or re.sub("论文|期刊|学术|文献|研究进展", "", topic).strip() or topic
        if language == "中文" and re.search(r"[\u3400-\u9fff]", topic):
            query = re.sub("论文|期刊|学术|文献|研究进展", "", topic).strip() or topic
        jobs.extend((name, query) for name in ("OpenAlex", "Crossref"))
    if kind == "模型" or (not kind and not release and re.search(MODELS, combined, re.IGNORECASE)):
        model = re.search(
            r"(?<![a-z])(?:qwen|llama|deepseek|gemma|mistral|whisper|glm)[\w.-]*",
            combined,
            re.IGNORECASE | re.ASCII,
        )
        if model:
            jobs.append(("Hugging Face", model[0]))
        elif re.search(r"语音识别|speech recognition", combined, re.IGNORECASE):
            jobs.append(("Hugging Face", "whisper"))
        else:
            jobs.append(
                (
                    "Hugging Face",
                    "LLM"
                    if re.search(r"LLM|大模型|语言模型", combined, re.IGNORECASE)
                    else (alt or topic).split()[0],
                )
            )
    if kind == "开源项目" or (
        not kind and not release and re.search(TECH, combined, re.IGNORECASE)
    ):
        tech_query = re.sub(
            r"\b(?:recent|new|latest|advances|open[- ]source)\b", "", alt, flags=re.IGNORECASE
        ).strip()
        jobs.append(("GitHub", tech_query or topic))
        if not kind:
            jobs.append(("Hacker News", tech_query or topic))
    if kind and kind != "资讯":
        return jobs
    for name, (pattern, _) in FEEDS.items():
        if name in RELEASES and not re.search(
            r"版本|发布|更新|发行|release|update|version|changelog", combined, re.IGNORECASE
        ):
            continue
        if re.search(pattern, combined, re.IGNORECASE):
            jobs.append((name, ""))
    return list(dict.fromkeys(jobs))[:10]


def endpoint(name, query, days):
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=days)
    if name in FEEDS:
        return FEEDS[name][1]
    if name == "GitHub":
        base = "https://api.github.com/search/repositories"
        params = {"q": f"{query} pushed:>={start} stars:>=5", "per_page": 20}
    elif name == "Hacker News":
        base = "https://hn.algolia.com/api/v1/search_by_date"
        params = {"query": query, "tags": "story", "hitsPerPage": 25}
    elif name == "Hugging Face":
        base = "https://huggingface.co/api/models"
        params = {"search": query, "sort": "lastModified", "limit": 25}
    elif name == "OpenAlex":
        base = "https://api.openalex.org/works"
        params = {
            "search": query,
            "per_page": 20,
            "select": "id,doi,title,publication_date,primary_location,type,is_retracted,abstract_inverted_index",
            "filter": f"from_publication_date:{start},to_publication_date:{today}",
        }
    elif name == "Crossref":
        base = "https://api.crossref.org/works"
        params = {
            "query.bibliographic": query,
            "rows": 20,
            "filter": f"from-pub-date:{start},until-pub-date:{today}",
        }
    else:
        raise ValueError("unknown source")
    return base + "?" + url.urlencode(params)


def abstract_excerpt(index):
    """Reconstruct only a short prefix, with no allocation based on untrusted offsets."""
    if not isinstance(index, dict):
        return ""
    prefix = {}
    for word, positions in index.items():
        if isinstance(positions, list):
            for pos in positions:
                if type(pos) is int and 0 <= pos < 60:
                    prefix[pos] = word[:80]
    return " ".join(prefix[i] for i in sorted(prefix))[:240]


def parse_index(name, raw, safe_link, clean):
    data = json.loads(raw)
    if name == "Crossref":
        records = data["message"]["items"]
    elif name == "Hugging Face":
        records = data
    else:
        records = data[{"OpenAlex": "results", "GitHub": "items", "Hacker News": "hits"}[name]]
    if not isinstance(records, list):
        raise TypeError("invalid index")
    rows = []
    for r in records[:50]:
        try:
            source, excerpt = name, ""
            if name == "GitHub":
                title, link, date = r["full_name"], r["html_url"], r["pushed_at"]
                excerpt = r.get("description") or ""
            elif name == "Hacker News":
                title, link, date = (
                    r["title"],
                    r.get("url") or "https://news.ycombinator.com/item?id=" + r["objectID"],
                    r["created_at"],
                )
            elif name == "Hugging Face":
                if r.get("private"):
                    continue
                title, date = r["id"], r["lastModified"]
                link = "https://huggingface.co/" + url.quote(title)
                excerpt = r.get("pipeline_tag") or ""
            elif name == "OpenAlex":
                if r.get("type") in {
                    "book",
                    "book-chapter",
                    "paratext",
                    "editorial",
                    "erratum",
                    "retraction",
                } or r.get("is_retracted"):
                    continue
                excerpt = abstract_excerpt(r.get("abstract_inverted_index"))
                loc = r.get("primary_location") or {}
                source = (loc.get("source") or {}).get("display_name") or name
                title, link, date = (
                    r["title"],
                    r.get("doi") or loc.get("landing_page_url") or r["id"],
                    r["publication_date"],
                )
            else:
                if r.get("type") in {
                    "book",
                    "book-chapter",
                    "reference-entry",
                    "monograph",
                    "book-section",
                    "book-part",
                    "component",
                }:
                    continue
                if isinstance(r.get("abstract"), str):
                    excerpt = r["abstract"][:2000]
                parts = r["published"]["date-parts"][0]
                if len(parts) != 3:
                    continue
                date = datetime(*parts).date().isoformat()
                title, link = r["title"][0], r["URL"]
                source = (r.get("container-title") or [name])[0] or name
            dt = datetime.fromisoformat(date.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            link = safe_link(link)
            title = clean(title)[:220]
            if title and link:
                rows.append(
                    {
                        "title": title,
                        "source": clean(source)[:80],
                        "url": link,
                        "stamp": dt.timestamp(),
                        "date": dt.astimezone().strftime("%Y-%m-%d"),
                        "excerpt": clean(excerpt)[:240],
                    }
                )
        except (IndexError, KeyError, ValueError, TypeError, AttributeError, OverflowError, OSError):
            continue
    return rows
