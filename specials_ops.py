#!/usr/bin/env python3
"""Global Info Radar — Specialized Vertical Radars (特化模块) operational engine.

Pure Python 3.12 standard library only (zero third-party dependencies).
Strictly isolated inside `specials/` — NEVER reads or modifies serious radar
(`data/`, `checkpoints/`, `briefings/`, `site/`) or Tabloid Studio (`tabloid/`).

Reuses Codex-audited SSRF validation, safe redirects, bounded HTTP reads,
path containment, and atomic UTF-8 LF writers from `tabloid_ops`.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import html
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import tabloid_ops  # noqa: E402

SPECIALS_DIR = REPO_ROOT / "specials"
SOURCES_JSON = SPECIALS_DIR / "sources.json"
FEEDS_DIR = SPECIALS_DIR / "feeds"
BRIEFS_DIR = SPECIALS_DIR / "briefs"
EXPORTS_DIR = SPECIALS_DIR / "exports"
PROMPTS_DIR = SPECIALS_DIR / "prompts"

ALLOWED_MODULES = frozenset({"ai_frontier", "bio_oncology", "pc_hardware"})
ALLOWED_SOURCE_MODES = frozenset({"rss", "pubmed_api", "hf_papers_api", "hf_models_api", "agy_search"})
ALLOWED_EXPORT_FORMATS = frozenset({"share_html", "markdown"})

VALID_ID_RE = re.compile(r"^[a-z0-9_-]{1,64}$")
VALID_REPORT_ID_RE = re.compile(r"^rep_[a-z0-9_]{6,96}$")

FETCH_TIMEOUT_SECONDS = 22
MAX_ITEMS_PER_SOURCE = 24
MAX_FEED_FILES_PER_MODULE = 5
SUMMARY_MAX_CHARS = 340

_PUBMED_LOCK = threading.Lock()
_LAST_PUBMED_CALL_MONO = 0.0
_PUBMED_MIN_INTERVAL_SEC = 0.45

# Subtopic auto-classification rules (checked against title + summary + source_name)
SUBTOPIC_KEYWORDS: dict[str, dict[str, tuple[str, ...]]] = {
    "ai_frontier": {
        "big3": (
            "openai", "chatgpt", "gpt-4", "gpt-5", "gpt-6", "sora", "codex", "o1", "o3", "o4",
            "anthropic", "claude", "opus", "sonnet", "haiku",
            "deepmind", "gemini", "google ai", "veo", "imagen", "gemma", "notebooklm",
        ),
        "domestic": (
            "minimax", "海螺", "deepseek", "深度求索", "qwen", "通义", "千问", "阿里",
            "智谱", "glm", "zhipu", "zai", "kimi", "moonshot", "月之暗面",
            "豆包", "doubao", "bytedance", "字节", "seed", "阶跃", "stepfun",
            "混元", "hunyuan", "腾讯", "文心", "ernie", "百度", "零一万物", "yi-*",
            "百川", "baichuan", "讯飞", "星火", "书生", "internlm", "国产大模型", "国产模型",
        ),
        "opensource": (
            "hugging face", "huggingface", "open source", "open-source", "open weights",
            "开源", "权重", "vllm", "llama.cpp", "ollama", "gguf", "mlx", "sglang",
            "lora", "fine-tun*", "quantiz*", "量化", "本地部署", "github", "release", "checkpoint",
        ),
        "industry": (
            "paper", "arxiv", "benchmark", "eval", "funding", "valuation", "agent",
            "论文", "融资", "评测", "基准", "算力", "监管", "政策",
        ),
    },
    "bio_oncology": {
        "radiotherapy": (
            "radiotherapy", "radiation therapy", "radiation oncology", "radiosurgery",
            "brachytherapy", "dosimetry", "imrt", "vmat", "linac", "ijrobp", "estro", "astro",
            "fractionat*", "hypofractionat*", "放疗", "放射治疗", "剂量",
        ),
        "rt_tech": (
            "flash", "ultra-high dose", "proton", "carbon ion", "heavy ion", "hadron",
            "mr-linac", "mri-guided", "adaptive radiotherapy", "sbrt", "sabr", "stereotactic",
            "bnct", "immunotherapy", "abscopal", "radiomics", "radiopharmaceutical", "theranostic",
            "质子", "重离子", "放免", "立体定向",
        ),
        "top_oncology": (
            "lancet", "jco", "journal of clinical oncology", "nejm", "nature cancer",
            "nature medicine", "nature reviews cancer", "cancer cell", "cancer discovery",
            "jama oncology", "phase ii", "phase iii", "phase 2", "phase 3", "randomized",
            "overall survival", "progression-free", "car-t", "adc", "antibody-drug", "checkpoint",
        ),
        "preprints": (
            "biorxiv", "medrxiv", "preprint", "预印本",
        ),
    },
    "pc_hardware": {
        "gpu": (
            "gpu", "graphics", "geforce", "rtx*", "gtx*", "radeon", "rx ", "rdna", "udna",
            "intel arc", "battlemage", "celestial", "dlss", "fsr", "xess", "ray tracing",
            "vram", "gddr", "display", "monitor", "oled", "driver", "显卡", "显示器", "驱动", "光追",
        ),
        "cpu_mobo": (
            "cpu", "processor", "ryzen", "epyc", "threadripper", "zen ", "core ultra",
            "arrow lake", "lunar lake", "panther lake", "nova lake", "xeon", "snapdragon",
            "oryon", "apple silicon", "m4", "m5", "motherboard", "chipset", "am5", "lga",
            "bios", "agesa", "处理器", "锐龙", "酷睿", "主板", "芯片组",
        ),
        "storage_mem": (
            "ssd", "nvme", "pcie 5", "pcie 4", "pcie 6", "nand", "dram", "ddr5", "ddr6",
            "lpddr", "camm2", "hdd", "nas", "storage", "memory", "ram", "kioxia", "wd",
            "samsung 9", "crucial", "固态", "内存", "硬盘", "存储",
        ),
        "reviews_cooling": (
            "review", "benchmark", "teardown", "architecture", "microarchitecture",
            "cooler", "cooling", "aio", "liquid", "psu", "power supply", "case", "chassis",
            "laptop", "notebook", "handheld", "mini pc", "steam deck", "rog ally",
            "评测", "实测", "散热", "水冷", "电源", "机箱", "笔记本", "掌机", "迷你主机",
        ),
        "ai_silicon": (
            "nvidia", "blackwell", "rubin", "hopper", "gb200", "gb300", "b200", "mi300",
            "mi350", "mi400", "instinct", "rocm", "cuda", "npu", "tpu", "hbm", "tsmc",
            "foundry", "wafer", "lithography", "server", "datacenter", "rack", "算力", "台积电", "晶圆",
        ),
    },
}


def is_valid_id(value: Any) -> bool:
    return isinstance(value, str) and bool(VALID_ID_RE.match(value))


def is_valid_module_id(value: Any) -> bool:
    return isinstance(value, str) and value in ALLOWED_MODULES


def is_valid_report_id(value: Any) -> bool:
    return isinstance(value, str) and bool(VALID_REPORT_ID_RE.match(value))


def load_config() -> dict[str, Any]:
    """Load `specials/sources.json` strictly inside `specials/`."""
    cfg_path = tabloid_ops.ensure_path_contained(SPECIALS_DIR, SOURCES_JSON)
    data = tabloid_ops.read_json_file_strict(cfg_path)
    if not isinstance(data, dict):
        raise ValueError("specials/sources.json must be a JSON object")
    data.setdefault("schema_version", "1.0")
    if not isinstance(data.get("modules"), list):
        data["modules"] = []
    if not isinstance(data.get("sources"), list):
        data["sources"] = []
    return data


def get_module_meta(module_id: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    if not is_valid_module_id(module_id):
        raise ValueError(f"Invalid module_id: {module_id!r}")
    cfg = config if isinstance(config, dict) else load_config()
    for mod in cfg.get("modules", []):
        if isinstance(mod, dict) and mod.get("id") == module_id:
            return mod
    raise KeyError(f"Module definition not found in specials/sources.json: {module_id}")


_ASCII_TOKEN_RE = re.compile(r"^[A-Za-z0-9._+-]+$")


def _keyword_matches(haystack: str, kw: str) -> bool:
    if not kw:
        return False
    raw_low = kw.lower()
    require_right_sep = raw_low.endswith(" ")
    clean = raw_low.strip()
    if not clean:
        return False
    is_prefix = clean.endswith("*") or clean.endswith("-")
    core = clean.rstrip("*")
    if not core:
        return False
    # Use ASCII word boundaries for pure ASCII tokens so "ai" never matches "Corsair" or "detail",
    # while supporting explicit prefix stems ("fine-tun*", "quantiz*", "rtx*", "yi-*") and
    # trailing-space model series markers ("rx ", "zen ").
    if _ASCII_TOKEN_RE.match(core):
        esc = re.escape(core)
        if is_prefix:
            return bool(re.search(rf"(?<![a-z0-9]){esc}", haystack))
        if require_right_sep:
            return bool(re.search(rf"(?<![a-z0-9]){esc}(?=\s*-?[0-9])", haystack))
        return bool(re.search(rf"(?<![a-z0-9]){esc}(?![a-z0-9])", haystack))
    return core in haystack


def _classify_subtopics(
    module_id: str,
    default_subtopic: str,
    title: str,
    summary: str,
    source_name: str,
) -> list[str]:
    tags: list[str] = []
    if default_subtopic:
        tags.append(default_subtopic)
    haystack = f"{title} {summary} {source_name}".lower()
    rules = SUBTOPIC_KEYWORDS.get(module_id, {})
    for sub_id, keywords in rules.items():
        if sub_id in tags:
            continue
        if any(_keyword_matches(haystack, kw) for kw in keywords):
            tags.append(sub_id)
    return tags[:3]


def _matches_include_keywords(source: dict[str, Any], title: str, summary: str) -> bool:
    kws = source.get("include_keywords")
    ex_kws = source.get("exclude_keywords")
    haystack = f"{title} {summary}".lower()
    if isinstance(ex_kws, list) and ex_kws:
        if any(isinstance(k, str) and _keyword_matches(haystack, k) for k in ex_kws):
            return False
    if not isinstance(kws, list) or not kws:
        return True
    for kw in kws:
        if isinstance(kw, str) and _keyword_matches(haystack, kw):
            return True
    return False


def _compute_recency_score(pub_dt: datetime | None, now_dt: datetime, weight: float, extra_boost: float = 0.0) -> float:
    if pub_dt is not None:
        age_hours = max(0.0, (now_dt - pub_dt).total_seconds() / 3600.0)
        recency = 100.0 / (1.0 + (age_hours / 36.0))
    else:
        recency = 28.0
    return round((recency + extra_boost) * max(0.2, min(weight, 3.0)), 2)


def _extract_xml_text(elem: ET.Element | None) -> str:
    if elem is None:
        return ""
    return "".join(elem.itertext()).strip()


def _parse_rss_or_atom(
    raw_bytes: bytes,
    source: dict[str, Any],
    now_dt: datetime,
    *,
    base_url: str = "",
) -> list[dict[str, Any]]:
    if not raw_bytes or not raw_bytes.strip():
        return []
    root = tabloid_ops._parse_xml_tolerant(raw_bytes)

    # Collect <item> (RSS 2.0 & RDF 1.0) or <entry> (Atom)
    entries: list[ET.Element] = []
    for node in root.iter():
        lname = tabloid_ops._local_tag(node.tag)
        if lname in ("item", "entry"):
            entries.append(node)

    module_id = str(source.get("module") or "")
    src_id = str(source.get("id") or "")
    src_name = str(source.get("name") or src_id)
    default_sub = str(source.get("subtopic") or "")
    weight = float(source.get("weight") or 1.0)
    out: list[dict[str, Any]] = []

    for node in entries:
        title = ""
        link = ""
        summary = ""
        pub_raw = ""
        journal = ""
        doi = ""
        authors: list[str] = []

        for child in node:
            cname = tabloid_ops._local_tag(child.tag)
            if cname == "title" and not title:
                title = tabloid_ops._strip_html(_extract_xml_text(child), max_chars=260)
            elif cname == "link":
                href = (child.attrib.get("href") or "").strip()
                rel = (child.attrib.get("rel") or "alternate").strip().lower()
                if href and (not link or rel == "alternate"):
                    link = href
                elif not link:
                    txt = _extract_xml_text(child)
                    if txt:
                        link = txt
            elif cname in ("description", "summary", "content", "encoded") and not summary:
                cand = tabloid_ops._strip_html(_extract_xml_text(child), max_chars=SUMMARY_MAX_CHARS)
                if cand:
                    summary = cand
            elif cname in ("pubdate", "published", "updated", "date") and not pub_raw:
                pub_raw = _extract_xml_text(child)
            elif cname in ("publicationname", "source") and not journal:
                journal = _extract_xml_text(child)[:100]
            elif cname == "doi" and not doi:
                doi = _extract_xml_text(child)[:120]
            elif cname == "identifier" and not doi:
                ident = _extract_xml_text(child)
                if ident.lower().startswith("doi:") or ident.startswith("10."):
                    doi = ident.replace("doi:", "").replace("DOI:", "").strip()[:120]
            elif cname in ("creator", "author"):
                if len(child) > 0:
                    for sub in child:
                        if tabloid_ops._local_tag(sub.tag) == "name":
                            nm = _extract_xml_text(sub)
                            if nm:
                                authors.append(nm)
                else:
                    nm = _extract_xml_text(child)
                    if nm:
                        authors.append(nm)

        if not title:
            continue
        if link and base_url and not link.lower().startswith(("http://", "https://")):
            link = urllib.parse.urljoin(base_url, link)
        if link and not tabloid_ops.is_safe_public_url(link):
            link = ""
        if not link:
            # Some RDF feeds place url in rdf:about attribute
            for attr_k, attr_v in node.attrib.items():
                if tabloid_ops._local_tag(attr_k) == "about":
                    cand_about = attr_v.strip()
                    if cand_about and base_url and not cand_about.lower().startswith(("http://", "https://")):
                        cand_about = urllib.parse.urljoin(base_url, cand_about)
                    if tabloid_ops.is_safe_public_url(cand_about):
                        link = cand_about
                        break
        if not link:
            continue

        if not _matches_include_keywords(source, title, summary):
            continue

        pub_dt = tabloid_ops._clamp_future_dt(tabloid_ops._parse_any_datetime(pub_raw), now_dt)
        subtopics = _classify_subtopics(module_id, default_sub, title, summary, src_name)
        meta: dict[str, Any] = {}
        if journal:
            meta["journal"] = journal
        elif module_id == "bio_oncology":
            meta["journal"] = src_name
        if doi:
            meta["doi"] = doi
        if authors:
            dedup_authors = list(dict.fromkeys(a.strip() for a in authors if a.strip()))
            meta["authors"] = ", ".join(dedup_authors[:3]) + (" et al." if len(dedup_authors) > 3 else "")

        out.append(
            {
                "id": f"{src_id}_{len(out) + 1}",
                "module": module_id,
                "source_id": src_id,
                "source_name": src_name,
                "subtopic": default_sub,
                "subtopics": subtopics,
                "title": title,
                "url": link,
                "summary": summary,
                "published_at_cst": tabloid_ops.fmt_cst(pub_dt) if pub_dt else "",
                "score": _compute_recency_score(pub_dt, now_dt, weight),
                "meta": meta,
            }
        )
        if len(out) >= MAX_ITEMS_PER_SOURCE:
            break
    return out


def _pubmed_get_json(url: str, timeout: int) -> dict[str, Any]:
    global _LAST_PUBMED_CALL_MONO
    with _PUBMED_LOCK:
        elapsed = time.monotonic() - _LAST_PUBMED_CALL_MONO
        if elapsed < _PUBMED_MIN_INTERVAL_SEC:
            time.sleep(_PUBMED_MIN_INTERVAL_SEC - elapsed)
        try:
            raw, _ = tabloid_ops._http_get_bytes_with_url(
                url,
                timeout=timeout,
                accept="application/json",
                allowed_hosts=frozenset({"eutils.ncbi.nlm.nih.gov"}),
            )
        finally:
            _LAST_PUBMED_CALL_MONO = time.monotonic()
    data = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        raise ValueError("PubMed API returned non-object JSON")
    return data


def _parse_pubmed_date(raw_sort: str, raw_pub: str, now_dt: datetime) -> datetime | None:
    for cand in (raw_sort, raw_pub):
        s = str(cand or "").strip()
        if not s:
            continue
        # sortpubdate format: "2026/12/03 00:00"
        m = re.match(r"^(\d{4})/(\d{1,2})/(\d{1,2})", s)
        if m:
            try:
                dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), 8, 0, tzinfo=tabloid_ops.CST)
                return tabloid_ops._clamp_future_dt(dt, now_dt)
            except ValueError:
                pass
        # pubdate format: "2026 Dec 3" or "2026 Dec"
        for fmt in ("%Y %b %d", "%Y %b", "%Y"):
            try:
                dt = datetime.strptime(" ".join(s.split()[:3]), fmt).replace(tzinfo=tabloid_ops.CST)
                return tabloid_ops._clamp_future_dt(dt, now_dt)
            except ValueError:
                continue
    return None


def _fetch_pubmed_source(source: dict[str, Any], timeout: int, now_dt: datetime) -> list[dict[str, Any]]:
    query = str(source.get("query") or "").strip()
    if not query:
        raise ValueError("pubmed_api source missing 'query'")
    qs1 = urllib.parse.urlencode(
        {
            "db": "pubmed",
            "term": query,
            "retmode": "json",
            "retmax": str(min(MAX_ITEMS_PER_SOURCE, 20)),
            "sort": "pub+date",
        }
    )
    esearch = _pubmed_get_json(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?{qs1}", timeout)
    id_list = (esearch.get("esearchresult") or {}).get("idlist") or []
    pmids = [str(pid).strip() for pid in id_list if str(pid).strip().isdigit()]
    if not pmids:
        return []

    qs2 = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(pmids), "retmode": "json"})
    esummary = _pubmed_get_json(f"https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?{qs2}", timeout)
    result_map = esummary.get("result") if isinstance(esummary.get("result"), dict) else {}

    module_id = str(source.get("module") or "bio_oncology")
    src_id = str(source.get("id") or "")
    src_name = str(source.get("name") or src_id)
    default_sub = str(source.get("subtopic") or "radiotherapy")
    weight = float(source.get("weight") or 1.3)
    out: list[dict[str, Any]] = []

    for pid in pmids:
        rec = result_map.get(pid)
        if not isinstance(rec, dict):
            continue
        title = tabloid_ops._strip_html(str(rec.get("title") or "").strip().rstrip("."), max_chars=260)
        if not title:
            continue
        journal = str(rec.get("fulljournalname") or rec.get("source") or "").strip()
        short_journal = str(rec.get("source") or journal).strip()
        pubdate_raw = str(rec.get("pubdate") or "").strip()
        sortpub_raw = str(rec.get("sortpubdate") or "").strip()
        pub_dt = _parse_pubmed_date(sortpub_raw, pubdate_raw, now_dt)

        raw_authors = rec.get("authors") if isinstance(rec.get("authors"), list) else []
        author_names = [
            str(a.get("name") or "").strip()
            for a in raw_authors
            if isinstance(a, dict) and str(a.get("name") or "").strip()
        ]
        authors_str = ", ".join(author_names[:3]) + (" et al." if len(author_names) > 3 else "")

        doi = ""
        for aid in rec.get("articleids") or []:
            if isinstance(aid, dict) and str(aid.get("idtype") or "").lower() == "doi":
                doi = str(aid.get("value") or "").strip()
                break

        pubtypes = [str(pt) for pt in (rec.get("pubtype") or []) if isinstance(pt, str)]
        summary_parts = [p for p in (journal, pubdate_raw, authors_str, f"PMID: {pid}") if p]
        if doi:
            summary_parts.append(f"DOI: {doi}")
        if pubtypes:
            summary_parts.append(" / ".join(pubtypes[:2]))
        summary = " · ".join(summary_parts)

        subtopics = _classify_subtopics(module_id, default_sub, title, f"{journal} {summary}", src_name)
        out.append(
            {
                "id": f"{src_id}_{pid}",
                "module": module_id,
                "source_id": src_id,
                "source_name": src_name,
                "subtopic": default_sub,
                "subtopics": subtopics,
                "title": title,
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pid}/",
                "summary": summary[:SUMMARY_MAX_CHARS],
                "published_at_cst": tabloid_ops.fmt_cst(pub_dt) if pub_dt else "",
                "score": _compute_recency_score(pub_dt, now_dt, weight, extra_boost=6.0),
                "meta": {
                    "journal": short_journal or journal,
                    "full_journal": journal,
                    "pmid": pid,
                    "doi": doi,
                    "authors": authors_str,
                    "pubdate": pubdate_raw,
                },
            }
        )
    return out


def _fetch_hf_papers_source(source: dict[str, Any], timeout: int, now_dt: datetime) -> list[dict[str, Any]]:
    url = str(source.get("url") or "https://huggingface.co/api/daily_papers?limit=20").strip()
    raw, _ = tabloid_ops._http_get_bytes_with_url(
        url,
        timeout=timeout,
        accept="application/json",
        allowed_hosts=frozenset({"huggingface.co"}),
    )
    items = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(items, list):
        return []

    module_id = str(source.get("module") or "ai_frontier")
    src_id = str(source.get("id") or "")
    src_name = str(source.get("name") or src_id)
    default_sub = str(source.get("subtopic") or "industry")
    weight = float(source.get("weight") or 1.15)
    out: list[dict[str, Any]] = []

    for idx, entry in enumerate(items[:MAX_ITEMS_PER_SOURCE]):
        if not isinstance(entry, dict):
            continue
        paper = entry.get("paper") if isinstance(entry.get("paper"), dict) else entry
        pid = str(paper.get("id") or "").strip()
        title = tabloid_ops._strip_html(str(entry.get("title") or paper.get("title") or ""), max_chars=240)
        if not title or not pid:
            continue
        summary = tabloid_ops._strip_html(
            str(entry.get("summary") or paper.get("summary") or ""),
            max_chars=SUMMARY_MAX_CHARS,
        )
        upvotes = tabloid_ops._safe_int(paper.get("upvotes"), 0) or 0
        pub_dt = tabloid_ops._clamp_future_dt(
            tabloid_ops._parse_any_datetime(entry.get("publishedAt") or paper.get("publishedAt")),
            now_dt,
        )
        subtopics = _classify_subtopics(module_id, default_sub, title, summary, src_name)
        out.append(
            {
                "id": f"{src_id}_{idx + 1}",
                "module": module_id,
                "source_id": src_id,
                "source_name": src_name,
                "subtopic": default_sub,
                "subtopics": subtopics,
                "title": title,
                "url": f"https://huggingface.co/papers/{urllib.parse.quote(pid, safe='')}",
                "summary": summary or f"Hugging Face Daily Paper · {upvotes} upvotes",
                "published_at_cst": tabloid_ops.fmt_cst(pub_dt) if pub_dt else "",
                "score": _compute_recency_score(pub_dt, now_dt, weight, extra_boost=min(25.0, upvotes * 0.4)),
                "meta": {"upvotes": upvotes, "arxiv_id": pid},
            }
        )
    return out


def _fetch_hf_models_source(source: dict[str, Any], timeout: int, now_dt: datetime) -> list[dict[str, Any]]:
    url = str(source.get("url") or "https://huggingface.co/api/models?sort=likes7d&direction=-1&limit=20").strip()
    raw, _ = tabloid_ops._http_get_bytes_with_url(
        url,
        timeout=timeout,
        accept="application/json",
        allowed_hosts=frozenset({"huggingface.co"}),
    )
    items = json.loads(raw.decode("utf-8", errors="replace"))
    if not isinstance(items, list):
        return []

    module_id = str(source.get("module") or "ai_frontier")
    src_id = str(source.get("id") or "")
    src_name = str(source.get("name") or src_id)
    default_sub = str(source.get("subtopic") or "opensource")
    weight = float(source.get("weight") or 1.25)
    out: list[dict[str, Any]] = []

    for idx, entry in enumerate(items[:MAX_ITEMS_PER_SOURCE]):
        if not isinstance(entry, dict):
            continue
        model_id = str(entry.get("id") or entry.get("modelId") or "").strip()
        if not model_id:
            continue
        pipeline = str(entry.get("pipeline_tag") or "").strip()
        lib = str(entry.get("library_name") or "").strip()
        likes = tabloid_ops._safe_int(entry.get("likes"), 0) or 0
        downloads = tabloid_ops._safe_int(entry.get("downloads"), 0) or 0
        tags_raw = [str(t) for t in (entry.get("tags") or []) if isinstance(t, str)][:6]
        title = f"{model_id}" + (f" ({pipeline})" if pipeline else "")
        summary_parts = [
            f"Likes: {likes}",
            f"Downloads: {downloads}",
            f"Framework: {lib}" if lib else "",
            f"Tags: {', '.join(tags_raw)}" if tags_raw else "",
        ]
        summary = " · ".join(p for p in summary_parts if p)
        pub_dt = tabloid_ops._clamp_future_dt(
            tabloid_ops._parse_any_datetime(entry.get("lastModified") or entry.get("createdAt")),
            now_dt,
        )
        subtopics = _classify_subtopics(module_id, default_sub, title, summary, src_name)
        safe_path = "/".join(urllib.parse.quote(seg, safe="") for seg in model_id.split("/"))
        out.append(
            {
                "id": f"{src_id}_{idx + 1}",
                "module": module_id,
                "source_id": src_id,
                "source_name": src_name,
                "subtopic": default_sub,
                "subtopics": subtopics,
                "title": title,
                "url": f"https://huggingface.co/{safe_path}",
                "summary": summary[:SUMMARY_MAX_CHARS],
                "published_at_cst": tabloid_ops.fmt_cst(pub_dt) if pub_dt else "",
                "score": _compute_recency_score(pub_dt, now_dt, weight, extra_boost=min(28.0, likes * 0.08)),
                "meta": {"likes": likes, "downloads": downloads, "pipeline_tag": pipeline},
            }
        )
    return out


def _fetch_single_source(source: dict[str, Any], timeout: int, now_dt: datetime) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    src_id = str(source.get("id") or "")
    src_name = str(source.get("name") or src_id)
    mode = str(source.get("mode") or "rss").strip().lower()
    url = str(source.get("url") or "").strip()

    if mode == "agy_search":
        return (
            {
                "id": src_id,
                "name": src_name,
                "mode": mode,
                "status": "agy_search_only",
                "count": 0,
                "note": str(source.get("note") or "生成中文专题速报时结合公开来源按需补全"),
            },
            [],
        )

    started = time.monotonic()
    try:
        if mode == "pubmed_api":
            items = _fetch_pubmed_source(source, timeout, now_dt)
        elif mode == "hf_papers_api":
            items = _fetch_hf_papers_source(source, timeout, now_dt)
        elif mode == "hf_models_api":
            items = _fetch_hf_models_source(source, timeout, now_dt)
        elif mode == "rss":
            raw, final_url = tabloid_ops._http_get_bytes_with_url(url, timeout=timeout)
            items = _parse_rss_or_atom(raw, source, now_dt, base_url=final_url or url)
        else:
            raise ValueError(f"Unsupported source mode: {mode!r}")

        elapsed_ms = int((time.monotonic() - started) * 1000)
        return (
            {
                "id": src_id,
                "name": src_name,
                "mode": mode,
                "status": "ok",
                "count": len(items),
                "elapsed_ms": elapsed_ms,
            },
            items,
        )
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return (
            {
                "id": src_id,
                "name": src_name,
                "mode": mode,
                "status": "failed",
                "count": 0,
                "elapsed_ms": elapsed_ms,
                "error": str(exc)[:220],
            },
            [],
        )


def _prune_old_feeds(module_id: str) -> None:
    if not FEEDS_DIR.is_dir():
        return
    prefix = f"feed_{module_id}_"
    files = [
        p
        for p in FEEDS_DIR.glob(f"{prefix}*.json")
        if p.is_file() and not tabloid_ops.is_symlink_or_reparse(p)
    ]
    files.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    for stale in files[MAX_FEED_FILES_PER_MODULE:]:
        try:
            stale.unlink()
        except OSError:
            pass


def fetch_module_feeds(module_id: str, *, timeout: int = FETCH_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Fetch all enabled public sources for a specialized module concurrently (zero quota)."""
    if not is_valid_module_id(module_id):
        raise ValueError(f"Invalid module_id: {module_id!r}")
    cfg = load_config()
    mod_meta = get_module_meta(module_id, cfg)
    now_dt = tabloid_ops.now_cst()

    enabled_sources = [
        s
        for s in cfg.get("sources", [])
        if isinstance(s, dict) and s.get("module") == module_id and bool(s.get("enabled", True))
    ]
    fetchable = [s for s in enabled_sources if str(s.get("mode") or "rss") != "agy_search"]
    order_index = {str(s.get("id") or ""): i for i, s in enumerate(enabled_sources)}

    source_statuses: list[dict[str, Any]] = []
    all_items: list[dict[str, Any]] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_fetch_single_source, s, timeout, now_dt) for s in enabled_sources]
        for fut in futs:
            st, items = fut.result()
            source_statuses.append(st)
            all_items.extend(items)

    source_statuses.sort(key=lambda s: order_index.get(str(s.get("id") or ""), 9999))

    # Deduplicate by normalized URL (and fallback normalized title)
    dedup: dict[str, dict[str, Any]] = {}
    seen_titles: dict[str, str] = {}
    for entry in all_items:
        norm_u = tabloid_ops.normalize_url(str(entry.get("url") or ""))
        norm_t = re.sub(r"\s+", " ", str(entry.get("title") or "").strip().lower())
        key = norm_u or f"title:{norm_t}"
        if norm_t and norm_t in seen_titles and seen_titles[norm_t] in dedup:
            key = seen_titles[norm_t]
        existing = dedup.get(key)
        if existing is None:
            dedup[key] = entry
            if norm_t:
                seen_titles[norm_t] = key
        else:
            # Merge subtopic tags while keeping higher-scored / newer record
            merged_tags = list(dict.fromkeys((existing.get("subtopics") or []) + (entry.get("subtopics") or [])))[:4]
            new_k = (float(entry.get("score") or 0.0), str(entry.get("published_at_cst") or ""))
            old_k = (float(existing.get("score") or 0.0), str(existing.get("published_at_cst") or ""))
            if new_k > old_k:
                entry["subtopics"] = merged_tags
                dedup[key] = entry
            else:
                existing["subtopics"] = merged_tags

    merged_items = list(dedup.values())
    merged_items.sort(
        key=lambda x: (
            str(x.get("published_at_cst") or ""),
            float(x.get("score") or 0.0),
            str(x.get("title") or ""),
        ),
        reverse=True,
    )

    ok_count = sum(1 for s in source_statuses if s["status"] == "ok")
    failed_count = sum(1 for s in source_statuses if s["status"] == "failed")
    agy_only_count = sum(1 for s in source_statuses if s["status"] == "agy_search_only")
    all_failed = len(fetchable) > 0 and ok_count == 0

    FEEDS_DIR.mkdir(parents=True, exist_ok=True)
    fname = f"feed_{module_id}_{now_dt.strftime('%Y%m%d_%H%M%S')}.json"
    target_path = tabloid_ops.ensure_path_contained(FEEDS_DIR, FEEDS_DIR / fname)

    payload: dict[str, Any] = {
        "schema_version": "1.0",
        "module_id": module_id,
        "module_name": str(mod_meta.get("name") or module_id),
        "fetched_at_cst": tabloid_ops.fmt_cst(now_dt),
        "summary": {
            "total_enabled": len(enabled_sources),
            "fetchable_sources": len(fetchable),
            "ok": ok_count,
            "failed": failed_count,
            "agy_search_only": agy_only_count,
            "items": len(merged_items),
            "all_failed": all_failed,
        },
        "sources": source_statuses,
        "items": merged_items,
    }
    tabloid_ops.write_json_atomic(target_path, payload)
    _prune_old_feeds(module_id)
    payload["_output_path"] = str(target_path)
    payload["_filename"] = fname
    return payload


def find_latest_feed_file(module_id: str) -> Path | None:
    if not is_valid_module_id(module_id):
        return None
    if not FEEDS_DIR.is_dir() or tabloid_ops.is_symlink_or_reparse(FEEDS_DIR):
        return None
    candidates = [
        p
        for p in FEEDS_DIR.glob(f"feed_{module_id}_*.json")
        if p.is_file() and not tabloid_ops.is_symlink_or_reparse(p)
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return candidates[0]


def prepare_report_request(
    module_id: str,
    *,
    focus_query: str = "",
    subtopic: str = "",
    selected_items: list[Any] | None = None,
) -> dict[str, Any]:
    """Allocate a fresh specialist report folder and write atomic `request.json` inside `specials/briefs/`."""
    if not is_valid_module_id(module_id):
        raise ValueError(f"Invalid module_id: {module_id!r}")
    cfg = load_config()
    mod_meta = get_module_meta(module_id, cfg)

    cleaned_items: list[dict[str, Any]] = []
    if isinstance(selected_items, list):
        for idx, item in enumerate(selected_items[:12]):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            summary = str(item.get("summary") or "").strip()
            if not (title or url):
                continue
            if url:
                ok_u, reason = tabloid_ops.validate_public_http_url(url, resolve_dns=False)
                if not ok_u:
                    raise ValueError(f"selected_items[{idx}].url rejected ({reason}): {url!r}")
            cleaned_items.append(
                {
                    "title": title[:260],
                    "url": url,
                    "summary": summary[:500],
                    "source_name": str(item.get("source_name") or "").strip()[:100],
                    "published_at_cst": str(item.get("published_at_cst") or "").strip()[:40],
                    "subtopics": item.get("subtopics") if isinstance(item.get("subtopics"), list) else [],
                    "meta": item.get("meta") if isinstance(item.get("meta"), dict) else {},
                }
            )

    # Also attach top latest feed context (up to 18 items) when user didn't hand-pick specific items
    feed_context: list[dict[str, Any]] = []
    latest_path = find_latest_feed_file(module_id)
    if latest_path is not None:
        feed_data = tabloid_ops.read_json_file(latest_path)
        if isinstance(feed_data, dict) and isinstance(feed_data.get("items"), list):
            for it in feed_data["items"]:
                if not isinstance(it, dict):
                    continue
                if subtopic and subtopic != "all":
                    stags = it.get("subtopics") if isinstance(it.get("subtopics"), list) else []
                    if subtopic not in stags and it.get("subtopic") != subtopic:
                        continue
                feed_context.append(
                    {
                        "title": str(it.get("title") or "")[:240],
                        "url": str(it.get("url") or ""),
                        "summary": str(it.get("summary") or "")[:300],
                        "source_name": str(it.get("source_name") or ""),
                        "published_at_cst": str(it.get("published_at_cst") or ""),
                        "subtopics": it.get("subtopics") or [],
                        "meta": it.get("meta") or {},
                    }
                )
                if len(feed_context) >= 18:
                    break

    now_dt = tabloid_ops.now_cst()
    mod_briefs_dir = tabloid_ops.ensure_path_contained(BRIEFS_DIR, BRIEFS_DIR / module_id)
    mod_briefs_dir.mkdir(parents=True, exist_ok=True)

    report_id = ""
    report_dir: Path | None = None
    for _ in range(8):
        cand_id = f"rep_{module_id}_{now_dt.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(4)}"
        cand_dir = tabloid_ops.ensure_path_contained(mod_briefs_dir, mod_briefs_dir / cand_id)
        try:
            cand_dir.mkdir(parents=False, exist_ok=False)
            report_id = cand_id
            report_dir = cand_dir
            break
        except FileExistsError:
            continue
    if report_dir is None or not report_id:
        raise OSError("Unable to allocate unique specialist report directory")

    req_path = tabloid_ops.ensure_path_contained(report_dir, report_dir / "request.json")
    request_payload: dict[str, Any] = {
        "schema_version": "1.0",
        "report_id": report_id,
        "module_id": module_id,
        "module_name": str(mod_meta.get("name") or module_id),
        "module_description": str(mod_meta.get("description") or ""),
        "disclaimer": str(mod_meta.get("disclaimer") or ""),
        "created_at_cst": tabloid_ops.fmt_cst(now_dt),
        "subtopic_filter": str(subtopic or "all").strip(),
        "focus_query": str(focus_query or "").strip(),
        "mode": "deep_read_selected" if cleaned_items else "module_briefing",
        "selected_items": cleaned_items,
        "latest_feed_snapshot": feed_context if not cleaned_items else [],
        "writer_prompt_path": "prompts/specials_writer.md",
    }
    tabloid_ops.write_json_atomic(req_path, request_payload)
    return {
        "report_id": report_id,
        "module_id": module_id,
        "report_dir": str(report_dir),
        "request_path": str(req_path),
        "request": request_payload,
    }


def _md_clean(value: Any) -> str:
    return tabloid_ops._strip_local_leaks(str(value or "")).strip()


def _md_escape_label(label: str) -> str:
    return _md_clean(label).replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def _md_escape_url(url: str) -> str:
    return str(url or "").strip().replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def _render_report_markdown(report: dict[str, Any], mod_meta: dict[str, Any]) -> str:
    lines: list[str] = []
    title = _md_clean(report.get("title") or f"{mod_meta.get('name', '专题速报')}")
    lines.append(f"# {title}")
    lines.append("")
    lines.append(
        f"> 模块：{_md_clean(report.get('module_name') or mod_meta.get('name') or report.get('module_id'))} · "
        f"生成时间：{_md_clean(report.get('created_at_cst'))}"
    )
    lines.append("")
    exec_sum = _md_clean(report.get("executive_summary"))
    if exec_sum:
        lines.append("## 核心速览")
        lines.append("")
        lines.append(exec_sum)
        lines.append("")

    highlights = report.get("highlights") if isinstance(report.get("highlights"), list) else []
    if highlights:
        lines.append("## 重点进展")
        lines.append("")
        for idx, h in enumerate(highlights, 1):
            if not isinstance(h, dict):
                continue
            htitle = _md_clean(h.get("title"))
            tag = _md_clean(h.get("tag"))
            entity = _md_clean(h.get("entity"))
            stage = _md_clean(h.get("stage"))
            pub = _md_clean(h.get("published_date"))
            depth = _md_clean(h.get("reading_depth"))
            meta_bits = [b for b in (tag, entity, stage, pub, depth) if b]
            lines.append(f"### {idx}. {htitle}")
            if meta_bits:
                lines.append(f"- **标签与状态**：{' | '.join(meta_bits)}")
            if h.get("summary"):
                lines.append(f"- **核心事实**：{_md_clean(h['summary'])}")
            if h.get("significance"):
                lines.append(f"- **为什么重要**：{_md_clean(h['significance'])}")
            srcs = h.get("sources") if isinstance(h.get("sources"), list) else []
            valid_srcs = [
                s for s in srcs
                if isinstance(s, dict) and tabloid_ops.is_safe_public_url(s.get("url"))
            ]
            if valid_srcs:
                src_links = "；".join(
                    f"[{_md_escape_label(str(s.get('label') or s['url']))}]({_md_escape_url(str(s['url']))})"
                    for s in valid_srcs
                )
                lines.append(f"- **公开来源**：{src_links}")
            lines.append("")

    watchlist = report.get("watchlist") if isinstance(report.get("watchlist"), list) else []
    if watchlist:
        lines.append("## 后续盯防节点")
        lines.append("")
        for w in watchlist:
            cleaned_w = _md_clean(w) if isinstance(w, str) else ""
            if cleaned_w:
                lines.append(f"- {cleaned_w}")
        lines.append("")

    notes = _md_clean(report.get("notes"))
    if notes:
        lines.append("## 核查说明")
        lines.append("")
        lines.append(notes)
        lines.append("")

    disclaimer = _md_clean(mod_meta.get("disclaimer"))
    if disclaimer:
        lines.append("---")
        lines.append(disclaimer)
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def _render_report_share_html(report: dict[str, Any], mod_meta: dict[str, Any]) -> str:
    accent = tabloid_ops.sanitize_accent_color(mod_meta.get("accent"), default="#4338ca")
    accent_tint = tabloid_ops._tint_hex(accent, 0.92)
    title_esc = html.escape(tabloid_ops._strip_local_leaks(str(report.get("title") or "专题速报")), quote=True)
    mod_name_esc = html.escape(str(report.get("module_name") or mod_meta.get("name") or ""), quote=True)
    date_esc = html.escape(str(report.get("created_at_cst") or "")[:16].replace("T", " "), quote=True)
    exec_sum = html.escape(tabloid_ops._strip_local_leaks(str(report.get("executive_summary") or "")), quote=True)

    cards: list[str] = []
    for idx, h in enumerate(report.get("highlights") or [], 1):
        if not isinstance(h, dict):
            continue
        htitle = html.escape(tabloid_ops._strip_local_leaks(str(h.get("title") or "")), quote=True)
        hsum = html.escape(tabloid_ops._strip_local_leaks(str(h.get("summary") or "")), quote=True)
        hsig = html.escape(tabloid_ops._strip_local_leaks(str(h.get("significance") or "")), quote=True)
        pills = []
        for k in ("tag", "entity", "stage", "published_date", "reading_depth"):
            v = str(h.get(k) or "").strip()
            if v:
                pills.append(f'<span class="pill">{html.escape(v, quote=True)}</span>')
        src_items = []
        for s in h.get("sources") or []:
            if isinstance(s, dict) and tabloid_ops.is_safe_public_url(s.get("url")):
                lbl = html.escape(str(s.get("label") or s["url"]).strip(), quote=True)
                u = html.escape(str(s["url"]).strip(), quote=True)
                src_items.append(f'<a href="{u}" target="_blank" rel="noopener noreferrer">{lbl} ↗</a>')
        src_html = f'<div class="srcs">来源：{" · ".join(src_items)}</div>' if src_items else ""
        sig_html = f'<div class="sig"><strong>关键意义：</strong>{hsig}</div>' if hsig else ""
        cards.append(
            f"""<article class="card">
  <div class="card-head"><span class="num">{idx:02d}</span><h2>{htitle}</h2></div>
  <div class="pills">{"".join(pills)}</div>
  <p class="sum">{hsum}</p>
  {sig_html}
  {src_html}
</article>"""
        )

    watch_items = [
        f"<li>{html.escape(tabloid_ops._strip_local_leaks(w), quote=True)}</li>"
        for w in (report.get("watchlist") or [])
        if isinstance(w, str) and w.strip()
    ]
    watch_html = (
        f'<section class="watch"><h3>后续盯防节点</h3><ul>{"".join(watch_items)}</ul></section>'
        if watch_items
        else ""
    )
    notes_txt = tabloid_ops._strip_local_leaks(str(report.get("notes") or "").strip())
    notes_html = f'<section class="notes"><strong>核查说明：</strong>{html.escape(notes_txt, quote=True)}</section>' if notes_txt else ""
    disc_txt = str(mod_meta.get("disclaimer") or "声明：本速报基于公开信息源整理，仅供资讯追踪与研究参考。").strip()

    return f"""<!DOCTYPE html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<meta name="robots" content="noindex, nofollow, noarchive" />
<title>{title_esc}</title>
<style>
:root {{ --bg:#f8fafc; --surface:#ffffff; --ink:#0f172a; --muted:#475569; --border:#e2e8f0; --accent:{accent}; --tint:{accent_tint}; }}
html[data-theme="dark"] {{ --bg:#0f172a; --surface:#1e293b; --ink:#f1f5f9; --muted:#94a3b8; --border:#334155; --tint:rgba(99,102,241,0.16); }}
* {{ box-sizing:border-box; }}
body {{ margin:0; padding:24px 14px 48px; background:var(--bg); color:var(--ink); font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif; line-height:1.75; }}
.wrap {{ max-width:780px; margin:0 auto; background:var(--surface); border:1px solid var(--border); border-radius:14px; padding:26px 24px; }}
.top {{ display:flex; justify-content:space-between; align-items:center; gap:10px; font-size:12.5px; color:var(--muted); margin-bottom:14px; }}
.badge {{ padding:3px 10px; border-radius:999px; background:var(--tint); color:var(--accent); font-weight:700; }}
.btn {{ border:1px solid var(--border); background:transparent; color:var(--ink); border-radius:999px; padding:4px 12px; font-size:12px; cursor:pointer; }}
h1 {{ margin:0 0 14px; font-size:24px; line-height:1.35; }}
.lead {{ background:var(--tint); border-left:4px solid var(--accent); border-radius:8px; padding:14px 16px; margin-bottom:22px; font-size:15px; }}
.card {{ border:1px solid var(--border); border-radius:10px; padding:16px 18px; margin-bottom:14px; }}
.card-head {{ display:flex; align-items:baseline; gap:10px; margin-bottom:8px; }}
.num {{ font-size:12px; font-weight:700; padding:2px 7px; border-radius:5px; background:var(--accent); color:#fff; flex-shrink:0; }}
.card h2 {{ margin:0; font-size:17px; line-height:1.4; }}
.pills {{ display:flex; flex-wrap:wrap; gap:6px; margin-bottom:10px; }}
.pill {{ font-size:11.5px; padding:2px 8px; border-radius:999px; background:var(--tint); color:var(--accent); font-weight:600; }}
.sum {{ margin:0 0 8px; font-size:15px; }}
.sig {{ font-size:14px; color:var(--muted); background:rgba(148,163,184,0.1); padding:8px 12px; border-radius:6px; margin-bottom:8px; }}
.srcs {{ font-size:12.5px; color:var(--muted); }}
.srcs a {{ color:var(--accent); text-decoration:underline; }}
.watch {{ border-top:1px solid var(--border); margin-top:18px; padding-top:14px; }}
.watch h3 {{ margin:0 0 8px; font-size:15px; }}
.watch ul {{ margin:0; padding-left:20px; font-size:14.5px; }}
.notes {{ margin-top:14px; font-size:13px; color:var(--muted); }}
.footer {{ margin-top:20px; padding-top:12px; border-top:1px solid var(--border); font-size:12px; color:var(--muted); }}
</style>
</head>
<body>
<main class="wrap">
  <div class="top">
    <div><span class="badge">{mod_name_esc}</span> · <span>{date_esc}</span></div>
    <button class="btn" id="themeBtn" type="button">深色阅读</button>
  </div>
  <h1>{title_esc}</h1>
  <div class="lead">{exec_sum}</div>
  {"".join(cards)}
  {watch_html}
  {notes_html}
  <footer class="footer">{html.escape(disc_txt, quote=True)}</footer>
</main>
<script>
(function(){{
  var r=document.documentElement,b=document.getElementById("themeBtn");
  function set(m){{ r.setAttribute("data-theme",m); if(b) b.textContent=m==="dark"?"浅色阅读":"深色阅读"; }}
  if(b) b.addEventListener("click",function(){{ set(r.getAttribute("data-theme")==="dark"?"light":"dark"); }});
}})();
</script>
</body>
</html>
"""


def export_report(module_id: str, report_id: str, fmt: str = "share_html") -> dict[str, Any]:
    if not is_valid_module_id(module_id):
        raise ValueError(f"Invalid module_id: {module_id!r}")
    if not is_valid_report_id(report_id):
        raise ValueError(f"Invalid report_id: {report_id!r}")
    norm_fmt = str(fmt or "share_html").strip().lower()
    if norm_fmt not in ALLOWED_EXPORT_FORMATS:
        raise ValueError(f"Unsupported format: {fmt!r}")

    mod_meta = get_module_meta(module_id)
    report_path = tabloid_ops.ensure_path_contained(
        BRIEFS_DIR,
        BRIEFS_DIR / module_id / report_id / "report.json",
    )
    if not report_path.is_file():
        raise FileNotFoundError(f"Report JSON not found: {module_id}/{report_id}")
    report = tabloid_ops.read_json_file_strict(report_path)
    if not isinstance(report, dict):
        raise ValueError("Corrupt report.json")

    if norm_fmt == "markdown":
        content = _render_report_markdown(report, mod_meta)
        ext = ".md"
    else:
        content = _render_report_share_html(report, mod_meta)
        ext = ".html"

    filename = f"特化速报_{report_id}{ext}"
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    target_out = tabloid_ops.ensure_path_contained(EXPORTS_DIR, EXPORTS_DIR / filename)
    tabloid_ops.write_text_atomic(target_out, content)
    return {
        "ok": True,
        "module_id": module_id,
        "report_id": report_id,
        "format": norm_fmt,
        "filename": filename,
        "path": str(target_out),
        "size": target_out.stat().st_size,
        "content": content,
        "download_url": f"/api/specials/exports/{urllib.parse.quote(filename)}",
    }


def _cmd_fetch(args: argparse.Namespace) -> int:
    target = str(args.module or "all").strip().lower()
    modules = ["ai_frontier", "bio_oncology", "pc_hardware"] if target == "all" else [target]
    any_all_failed = False
    for mod in modules:
        res = fetch_module_feeds(mod, timeout=args.timeout)
        s = res["summary"]
        print(
            f"[{mod}] ok={s['ok']}, failed={s['failed']}, agy_only={s['agy_search_only']}, "
            f"items={s['items']} -> {res.get('_filename', '')}"
        )
        for src in res["sources"]:
            st = src["status"]
            if st == "ok":
                print(f"  [OK] {src['id']} ({src['mode']}) items={src['count']}")
            elif st == "agy_search_only":
                print(f"  [AGY] {src['id']} ({src['mode']})")
            else:
                print(f"  [FAIL] {src['id']} ({src['mode']}) {src.get('error', '')}")
        if s["all_failed"]:
            any_all_failed = True
    return 1 if any_all_failed else 0


def _cmd_export(args: argparse.Namespace) -> int:
    res = export_report(args.module, args.report, args.format)
    print(f"Exported {res['module_id']}/{res['report_id']} ({res['format']}) size={res['size']} -> {res['path']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="specials_ops.py", description="Specials Radar (特化模块) CLI.")
    sub = p.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="Fetch enabled public sources for one or all specialized modules.")
    p_fetch.add_argument("--module", type=str, default="all", choices=["all", "ai_frontier", "bio_oncology", "pc_hardware"])
    p_fetch.add_argument("--timeout", type=int, default=FETCH_TIMEOUT_SECONDS)
    p_fetch.set_defaults(func=_cmd_fetch)

    p_exp = sub.add_parser("export", help="Export a generated specialist report to HTML or Markdown.")
    p_exp.add_argument("--module", type=str, required=True, choices=["ai_frontier", "bio_oncology", "pc_hardware"])
    p_exp.add_argument("--report", type=str, required=True)
    p_exp.add_argument("--format", type=str, default="share_html", choices=["share_html", "markdown"])
    p_exp.set_defaults(func=_cmd_export)
    return p


def main(argv: list[str] | None = None) -> int:
    tabloid_ops._ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
