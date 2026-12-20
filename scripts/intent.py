"""Extract explicit search constraints locally, before contacting a provider."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from urllib.parse import urlsplit

QUOTED = re.compile(r'“[^”\n]+”|「[^」\n]+」|《[^》\n]+》|"[^"\n]+"|『[^』\n]+』')
ONLY = re.compile(
    r"(?:我只想看|只看|只要|仅看|仅限|只想看|只搜|只查)\s*"
    r"(?P<language>中文|英文)?(?:的)?\s*"
    r"(?P<kind>学术论文|论文|开源项目|代码仓库|GitHub(?:\s*项目)?|新闻|资讯|模型权重|模型)?"
    r"(?:就好|即可)?",
    re.IGNORECASE,
)
KINDS = {
    "学术论文": "论文",
    "论文": "论文",
    "开源项目": "开源项目",
    "代码仓库": "开源项目",
    "github": "开源项目",
    "github项目": "开源项目",
    "新闻": "资讯",
    "资讯": "资讯",
    "模型权重": "模型",
    "模型": "模型",
}


@dataclass(frozen=True)
class Filters:
    kind: str = ""
    language: str = ""

    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()

    def accepts_source(self, row):
        if not self.include and not self.exclude:
            return True
        source = row["source"].strip().casefold()
        channel = row.get("channel", "").casefold()
        host = (urlsplit(row["url"]).hostname or "").lower().rstrip(".")

        def matches(name):
            if "." in name and " " not in name:
                return (
                    host == name
                    or host.endswith("." + name)
                    or source == name
                    or source.endswith("." + name)
                )
            if name in (source, channel):
                return True
            return any(name in group and (source in group or channel in group) for group in ALIASES)

        return (not self.include or any(map(matches, self.include))) and not any(map(matches, self.exclude))

    def allows(self, title, kind):
        if self.kind and self.kind != kind:
            return False
        if not self.language:
            return True
        # Titles are available consistently, unlike full-text language metadata.
        han = bool(re.search(r"[\u3400-\u9fff]", title))
        if self.language == "中文":
            return han and not re.search(r"[\u3040-\u30ff]", title)
        letters = [c for c in title if c.isalpha()]
        return not han and bool(letters) and sum(c.isascii() for c in letters) >= 0.8 * len(letters)


ALIASES = (
    {"新浪", "新浪网", "新浪财经", "手机新浪网", "sina", "新浪新闻"},
    {"腾讯", "腾讯网", "腾讯新闻", "qq news"},
    {"搜狐", "搜狐网", "搜狐新闻", "sohu"},
    {"新华网", "新华网客户端", "新华网财经", "xinhuanet"},
    {"新华社", "xinhua"},
    {"人民网", "人民网客户端"},
    {"中新网", "中国新闻网", "中国新闻网客户端", "www.chinanews.com.cn"},
    {"36氪", "36kr"},
)


def extract(raw, restore=None):
    """Keep source names local to the result filter, never use them as endpoints."""
    include, exclude = [], []
    clauses = []
    for clause in re.split(r"([,。;!?\n])", raw):
        m = re.fullmatch(r"(只看|仅看|仅限|排除|屏蔽|不要)(?:来源|媒体)\s*[:：]\s*(.*)", clause.strip())
        if not m:
            clauses.append(clause)
            continue
        dest = exclude if m[1] in ("排除", "屏蔽", "不要") else include
        for value in m[2].split("、"):
            name = value.translate(restore or {}).strip().casefold()
            if not 1 <= len(name) <= 80 or re.search(r"[/\\@?#:\x00-\x1f]", name):
                raise ValueError("来源请填写媒体名或域名，多个来源用顿号隔开。")
            if name not in dest:
                dest.append(name)
    if set(include) & set(exclude):
        raise ValueError("同一来源不能同时指定和排除。")
    rest, filters = _scope("".join(clauses).strip(" ,;。"))
    return rest, replace(filters, include=tuple(include), exclude=tuple(exclude))


def _scope(raw):
    """Only interpret a whole clause. '只看新闻传播史' is still a subject."""
    # "只看固态电池论文" and "固态电池，只看论文" have the same scope.
    prefix = re.fullmatch(
        r"(?:我只想看|只看|仅看|只想看|只搜|只查)\s*([^,、。!?;\n]+?)(?:的)?(学术论文|论文|开源项目|代码仓库|新闻|模型权重)[。!?]?",
        raw,
    )
    if (
        prefix
        and not ONLY.fullmatch(raw.rstrip("。!?"))
        and prefix[1] not in ("中文", "英文", "中文的", "英文的")
        and not prefix[1].endswith(("中文", "英文"))
    ):
        return prefix[1].strip(), Filters(kind=KINDS[prefix[2]])
    kinds, languages = set(), set()
    clauses = []
    for clause in re.split(r"([,、。;!?\n])", raw):
        matched = ONLY.fullmatch(clause.strip())
        if not matched or not (matched["language"] or matched["kind"]):
            clauses.append(clause)
            continue
        if matched["language"]:
            languages.add(matched["language"])
        if matched["kind"]:
            kinds.add(KINDS[re.sub(r"\s+", "", matched["kind"].casefold())])
    if len(kinds) > 1 or len(languages) > 1:
        raise ValueError("一次只能限定一种资料类型和一种语言，请分开查。")
    return "".join(clauses), Filters(next(iter(kinds), ""), next(iter(languages), ""))


def protect(raw):
    """Keep punctuation and conjunctions inside quoted names intact."""
    saved = {}

    def sub(match):
        marker = chr(0xE000 + len(saved))
        while marker in raw or marker in saved:
            marker = chr(ord(marker) + 1)
        saved[marker] = match[0][1:-1]
        return marker

    return QUOTED.sub(sub, raw), str.maketrans(saved)


# Split common local search phrases without changing the displayed topic.
PLACE = re.compile(
    r"^(?:呼和浩特|石家庄|哈尔滨|乌鲁木齐|拉萨|上海|北京|天津|重庆|广州|深圳|杭州|南京|武汉|成都|西安|苏州|福州|厦门|青岛|大连|沈阳|长沙|昆明|南宁|海口|三亚|贵阳|郑州|南昌|合肥|济南|太原|长春|兰州|宁波|无锡|珠海|佛山|东莞|香港|澳门|台北|云南|四川|广东|浙江|新疆|西藏|海南|贵州|福建|山东|江苏|广西|湖南|湖北|江西|河北|河南|安徽|山西|陕西|甘肃|青海|内蒙古|黑龙江|吉林|辽宁|宁夏)"
)
LOCAL = re.compile(
    r"亲子|博物馆|夜游|展览|徒步|骑行|马拉松|地铁|音乐节|露营|演唱会|咖啡|美食|周末|图书馆|公园|市集|旅行|旅游"
)
ACTIVITIES = {
    "徒步": r"徒步|登山|爬山|健行|步道|hiking|trekking",
    "亲子": r"亲子|带娃|孩子|小朋友|儿童|少年|全家|家庭|kids|family",
    "马拉松": r"马拉松|半马|全马|marathon",
    "咖啡": r"咖啡|coffee",
    "地铁": r"地铁|轨道交通|metro|subway",
    "音乐节": r"音乐节|音乐季|music festival",
    "演唱会": r"演唱会|演唱會|巡演|演出|concert",
    "露营": r"露营|营地|野营|camping",
    "图书馆": r"图书馆|图书室|书房|library",
    "博物馆": r"博物馆|博物院|美术馆|museum",
    "公园": r"公园|郊野园|park",
    "市集": r"市集|大集|集市|市民集|market",
    "展览": r"展览|特展|大展|画展|展出|巡展|新展|看展|展厅|展品|精品展|陈列|摄影展|邀请展|展会|美术馆|exhibition",
}


def local_parts(topic):
    place = PLACE.match(topic)
    if not place:
        return None
    rest = topic[place.end() :].lstrip(" 的")
    if not LOCAL.search(rest):
        return None
    return place[0], rest


def local_query(topic):
    parts = local_parts(topic)
    if not parts:
        return ""
    place, subject = parts
    subject = re.sub(r"(?:本|这)?周末|适合|好去处|推荐|有哪些", "", subject).strip(" 的")
    subject = re.sub(r"(亲子|博物馆|徒步|骑行|展览|夜游)", r" \1 ", subject)
    return " ".join([place, *subject.split()]) if subject.strip() else ""


def local_match(topic, body):
    parts = local_parts(topic)
    if not parts:
        return True
    place, subject = parts
    if place not in body:
        # A small set of bilingual place names also covers English-language feeds.
        english = {
            "北京": "beijing",
            "上海": "shanghai",
            "广州": "guangzhou",
            "深圳": "shenzhen",
            "南京": "nanjing",
            "成都": "chengdu",
            "杭州": "hangzhou",
            "云南": "yunnan",
            "武汉": "wuhan",
            "香港": "hong kong",
            "重庆": "chongqing",
        }.get(place)
        if not english or english not in body:
            return False
    if "徒步" in subject and re.search(r"周末|一日|路线|线路|去哪|推荐|短途", subject):
        if not re.search(
            r"路线|线路|周末|步道|游线|山路|徒步攻略|环线|自驾|一日游|打卡|登山口|户外攻略|trail", body
        ):
            return False
        if re.search(r"历时\s*\d{2,}\s*天|失联|搜救", body):
            return False
    return all(re.search(pattern, body) for term, pattern in ACTIVITIES.items() if term in subject)
