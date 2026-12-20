#!/usr/bin/env python3
"""Evidence Orbit operational CLI (Python 3 stdlib only, Asia/Shanghai UTC+8)."""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import html
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

CST = timezone(timedelta(hours=8))
REPO_ROOT = Path(__file__).resolve().parent
DATA_DIR = REPO_ROOT / "data"
CHECKPOINTS_DIR = REPO_ROOT / "checkpoints"
BRIEFINGS_DIR = REPO_ROOT / "briefings"

EVENTS_JSON = DATA_DIR / "events.json"
EVENTS_CSV = DATA_DIR / "events.csv"
SOURCES_JSON = DATA_DIR / "sources.json"
SOURCES_CSV = DATA_DIR / "sources.csv"
CANDIDATES_JSON = DATA_DIR / "candidates.json"
CHECKPOINT_FINAL_JSON = CHECKPOINTS_DIR / "checkpoint_final.json"
SOURCE_CATALOG_JSON = REPO_ROOT / "sources" / "catalog.json"

ALLOWED_EVIDENCE_STATUS = (
    "有原始依据",
    "多源支持",
    "单一来源",
    "存在争议",
    "尚未证实",
)

REQUIRED_EVENT_FIELDS = (
    "event_id",
    "title",
    "category",
    "region",
    "event_time",
    "event_time_precision",
    "first_discovered_at",
    "last_verified_at",
    "primary_sources",
    "evidence_status",
    "core_facts",
    "uncertainties",
    "shown_to_user",
)

EVENTS_CSV_FIELDS = (
    "event_id",
    "title",
    "category",
    "briefing_section",
    "is_ai",
    "deep_dive",
    "window_tag",
    "region",
    "event_time",
    "event_time_precision",
    "first_discovered_at",
    "last_verified_at",
    "evidence_status",
    "primary_sources",
    "core_facts",
    "uncertainties",
    "reading_depth",
    "engagement_note",
    "shown_to_user",
    "has_unshown_update",
    "corrections_unshown",
    "corrections_history",
)

SOURCES_CSV_FIELDS = (
    "source_id",
    "url",
    "domain",
    "publisher",
    "language",
    "status",
    "http_status",
    "access_note",
    "checked_at_cst",
    "event_ids",
)

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) GlobalInfoRadar/1.0"
)


def now_cst() -> datetime:
    return datetime.now(CST)


def fmt_cst(dt: datetime) -> str:
    return dt.astimezone(CST).isoformat(timespec="seconds")


def parse_iso_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CST)
    return dt.astimezone(CST)


def normalize_url(url: str) -> str:
    raw = url.strip()
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
        scheme = parsed.scheme.lower()
        netloc = parsed.netloc.lower()
        path = parsed.path.rstrip("/") or "/"
        query = parsed.query
        return urllib.parse.urlunsplit((scheme, netloc, path, query, ""))
    except ValueError:
        return raw.rstrip("/")


def load_json_file(path: Path) -> tuple[Any, str | None]:
    if not path.exists():
        return None, f"missing file: {path.relative_to(REPO_ROOT)}"
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh), None
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON in {path.relative_to(REPO_ROOT)}: {exc}"
    except OSError as exc:
        return None, f"failed to read {path.relative_to(REPO_ROOT)}: {exc}"


def write_json_atomic(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".tmp")
    with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp_path, path)


def extract_urls_from_sources(primary_sources: Any) -> list[str]:
    urls: list[str] = []
    if isinstance(primary_sources, list):
        for item in primary_sources:
            if isinstance(item, str) and item.strip():
                urls.append(item.strip())
            elif isinstance(item, dict):
                u = item.get("url")
                if isinstance(u, str) and u.strip():
                    urls.append(u.strip())
    return urls


def collect_seen_urls(events: list[dict[str, Any]], candidates: list[Any]) -> set[str]:
    seen: set[str] = set()
    for ev in events:
        if isinstance(ev, dict):
            for u in extract_urls_from_sources(ev.get("primary_sources")):
                norm = normalize_url(u)
                if norm:
                    seen.add(norm)
    for item in candidates:
        if isinstance(item, str):
            norm = normalize_url(item)
            if norm:
                seen.add(norm)
        elif isinstance(item, dict):
            for key in ("url", "link", "canonical_url"):
                val = item.get(key)
                if isinstance(val, str) and val.strip():
                    norm = normalize_url(val)
                    if norm:
                        seen.add(norm)
    return seen


def event_is_ai(ev: dict[str, Any]) -> bool:
    if isinstance(ev.get("is_ai"), bool):
        return ev["is_ai"]
    cat = str(ev.get("category", "")).lower()
    sec = str(ev.get("briefing_section", "")).lower()
    return ("ai" in cat and "非ai" not in cat) or sec == "c_ai_tech"


def event_has_unshown_update(ev: dict[str, Any]) -> bool:
    if ev.get("has_unshown_update") is True:
        return True
    corr = ev.get("corrections_unshown")
    if isinstance(corr, list) and len(corr) > 0:
        return True
    return False


def is_failed_source(src: Any) -> bool:
    if not isinstance(src, dict):
        return False
    status = str(src.get("status", "")).strip().lower()
    if status and status not in ("ok", "success", "fetched", "verified"):
        return True
    http_status = src.get("http_status")
    if isinstance(http_status, int) and http_status >= 400:
        return True
    return False


def serialize_csv_value(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, str):
        return val
    if isinstance(val, list):
        if all(isinstance(x, str) for x in val):
            return " | ".join(val)
        if all(isinstance(x, dict) and "url" in x for x in val):
            return " | ".join(str(x["url"]) for x in val)
        return json.dumps(val, ensure_ascii=False)
    return json.dumps(val, ensure_ascii=False)


def sync_events_csv(events: list[dict[str, Any]]) -> None:
    EVENTS_CSV.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = EVENTS_CSV.with_name(EVENTS_CSV.name + ".tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=EVENTS_CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        for ev in events:
            row = {field: serialize_csv_value(ev.get(field)) for field in EVENTS_CSV_FIELDS}
            writer.writerow(row)
    os.replace(tmp_path, EVENTS_CSV)


def sync_sources_csv(sources: list[dict[str, Any]]) -> None:
    SOURCES_CSV.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = SOURCES_CSV.with_name(SOURCES_CSV.name + ".tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SOURCES_CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        for src in sources:
            if not isinstance(src, dict):
                continue
            row = {field: serialize_csv_value(src.get(field)) for field in SOURCES_CSV_FIELDS}
            writer.writerow(row)
    os.replace(tmp_path, SOURCES_CSV)


# ---------------------------------------------------------------------------
# Subcommand: status
# ---------------------------------------------------------------------------
def cmd_status(args: argparse.Namespace) -> int:
    current = now_cst()
    cp, cp_err = load_json_file(CHECKPOINT_FINAL_JSON)
    events, ev_err = load_json_file(EVENTS_JSON)
    sources, src_err = load_json_file(SOURCES_JSON)
    candidates, cand_err = load_json_file(CANDIDATES_JSON)

    load_errors = [e for e in (cp_err, ev_err, src_err, cand_err) if e]
    cp_dict = cp if isinstance(cp, dict) else {}
    events_list = events if isinstance(events, list) else []
    sources_list = sources if isinstance(sources, list) else []
    candidates_list = candidates if isinstance(candidates, list) else []

    last_cp_str = cp_dict.get("last_successful_checkpoint_cst")
    last_cp_dt = parse_iso_dt(last_cp_str)
    hours_since_cp: float | None = None
    overlap_start_cst: str | None = None
    if last_cp_dt is not None:
        hours_since_cp = round((current - last_cp_dt).total_seconds() / 3600.0, 2)
        overlap_start_cst = fmt_cst(last_cp_dt - timedelta(minutes=args.overlap_minutes))

    unshown_count = sum(1 for e in events_list if isinstance(e, dict) and e.get("shown_to_user") is False)
    updated_count = sum(
        1
        for e in events_list
        if isinstance(e, dict) and e.get("shown_to_user") is True and event_has_unshown_update(e)
    )
    deferred_queue = cp_dict.get("deferred_verified_queue")
    deferred_count = len(deferred_queue) if isinstance(deferred_queue, list) else 0
    existing_ids = [
        str(e.get("event_id"))
        for e in events_list
        if isinstance(e, dict) and e.get("event_id")
    ]

    payload = {
        "now_cst": fmt_cst(current),
        "last_successful_checkpoint_cst": last_cp_str,
        "hours_since_checkpoint": hours_since_cp,
        "overlap_minutes": args.overlap_minutes,
        "overlap_lookback_start_cst": overlap_start_cst,
        "last_briefing_sent_at_cst": cp_dict.get("last_briefing_sent_at_cst"),
        "last_briefing_file": cp_dict.get("last_briefing_file"),
        "counts": {
            "total_events": len(events_list),
            "unshown_events": unshown_count,
            "updated_or_corrected_events": updated_count,
            "sources": len(sources_list),
            "failed_sources": sum(1 for s in sources_list if is_failed_source(s)),
            "candidates": len(candidates_list),
            "deferred_verified_queue": deferred_count,
        },
        "existing_event_ids": existing_ids,
        "load_errors": load_errors,
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("=== Global Info Radar Status (Asia/Shanghai) ===")
        print(f"Current CST Time           : {payload['now_cst']}")
        print(f"Last Checkpoint CST        : {last_cp_str or 'MISSING'}")
        if hours_since_cp is not None:
            print(f"Hours Since Checkpoint     : {hours_since_cp:.2f}h")
            print(
                f"Overlap Lookback (-{args.overlap_minutes}m)   : {overlap_start_cst}"
            )
        else:
            print("Hours Since Checkpoint     : N/A")
            print(f"Overlap Lookback (-{args.overlap_minutes}m)   : N/A")
        print(f"Last Briefing Sent CST     : {payload['last_briefing_sent_at_cst'] or 'N/A'}")
        print(f"Total Events               : {len(events_list)}")
        print(f"Unshown New Events         : {unshown_count}")
        print(f"Updated/Corrected Unshown  : {updated_count}")
        print(f"Deferred Verified Queue    : {deferred_count}")
        print(f"Sources / Candidates       : {len(sources_list)} / {len(candidates_list)}")
        print(f"Existing Event IDs ({len(existing_ids)})    : {', '.join(existing_ids) if existing_ids else '(none)'}")
        if load_errors:
            print("Load Errors:")
            for err in load_errors:
                print(f"  - {err}")

    return 1 if load_errors else 0


# ---------------------------------------------------------------------------
# Subcommand: fetch-feeds
# ---------------------------------------------------------------------------
def http_get_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, application/atom+xml, text/html;q=0.9, */*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


def fetch_hn(limit: int, seen_urls: set[str]) -> dict[str, Any]:
    result: dict[str, Any] = {
        "source": "hacker_news",
        "endpoint": "https://hacker-news.firebaseio.com/v0/topstories.json",
        "status": "failed",
        "error": None,
        "count": 0,
        "new_count": 0,
        "items": [],
    }
    try:
        top_ids_raw = http_get_text(result["endpoint"], timeout=15)
        top_ids = json.loads(top_ids_raw)
        if not isinstance(top_ids, list):
            raise ValueError("unexpected HN topstories payload type")
        target_ids = top_ids[: max(0, limit)]

        def _fetch_item(item_id: int) -> dict[str, Any] | None:
            raw = http_get_text(
                f"https://hacker-news.firebaseio.com/v0/item/{item_id}.json", timeout=12
            )
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else None

        items: list[dict[str, Any]] = []
        item_errors = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(_fetch_item, int(i)): int(i) for i in target_ids}
            fetched_map: dict[int, dict[str, Any]] = {}
            for fut in concurrent.futures.as_completed(futures):
                iid = futures[fut]
                try:
                    data = fut.result()
                    if data:
                        fetched_map[iid] = data
                except Exception:
                    item_errors += 1

        for iid in target_ids:
            obj = fetched_map.get(int(iid))
            if not obj:
                continue
            hn_url = f"https://news.ycombinator.com/item?id={iid}"
            url = str(obj.get("url") or hn_url)
            ts = obj.get("time")
            time_cst_str = (
                fmt_cst(datetime.fromtimestamp(ts, tz=timezone.utc))
                if isinstance(ts, (int, float))
                else None
            )
            seen = normalize_url(url) in seen_urls or normalize_url(hn_url) in seen_urls
            items.append(
                {
                    "id": iid,
                    "title": obj.get("title", ""),
                    "url": url,
                    "hn_url": hn_url,
                    "score": obj.get("score"),
                    "descendants": obj.get("descendants"),
                    "by": obj.get("by"),
                    "time_cst": time_cst_str,
                    "already_seen": seen,
                }
            )

        if target_ids and not items:
            result["error"] = f"fetched 0/{len(target_ids)} HN items ({item_errors} item errors)"
            return result

        result["status"] = "ok"
        result["items"] = items
        result["count"] = len(items)
        result["new_count"] = sum(1 for x in items if not x["already_seen"])
        if item_errors:
            result["partial_warnings"] = f"{item_errors} individual HN item fetches failed"
    except Exception as exc:
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def _arxiv_seen(entry_url: str, seen_urls: set[str]) -> bool:
    candidates = [entry_url]
    if entry_url.startswith("http://"):
        candidates.append(entry_url.replace("http://", "https://", 1))
    elif entry_url.startswith("https://"):
        candidates.append(entry_url.replace("https://", "http://", 1))
    for u in list(candidates):
        stripped = re.sub(r"v\d+$", "", u)
        if stripped != u:
            candidates.append(stripped)
    return any(normalize_url(u) in seen_urls for u in candidates)


def _fetch_arxiv_rss(limit: int, seen_urls: set[str]) -> tuple[str, list[dict[str, Any]]]:
    rss_endpoint = "https://rss.arxiv.org/rss/cs.AI+cs.CL+cs.SE"
    xml_text = http_get_text(rss_endpoint, timeout=20)
    root = ET.fromstring(xml_text)
    dc_creator_tag = "{http://purl.org/dc/elements/1.1/}creator"
    announce_tag = "{http://arxiv.org/schemas/atom}announce_type"

    raw_items = root.findall("./channel/item")
    # Prioritize brand-new announcements before replacements/cross-lists
    raw_items.sort(
        key=lambda el: 0 if (el.findtext(announce_tag) or "").strip().lower() == "new" else 1
    )

    items: list[dict[str, Any]] = []
    for item in raw_items[: max(0, limit)]:
        link = (item.findtext("link") or "").strip()
        title = re.sub(r"\s+", " ", item.findtext("title") or "").strip()
        desc_raw = (item.findtext("description") or "").strip()
        summary = re.sub(
            r"^arXiv:\S+\s+Announce\s+Type:\s*\S+\s*Abstract:\s*",
            "",
            desc_raw,
            flags=re.IGNORECASE | re.DOTALL,
        )
        summary = re.sub(r"\s+", " ", summary).strip()
        creator_raw = (item.findtext(dc_creator_tag) or "").strip()
        authors = [a.strip() for a in creator_raw.split(",") if a.strip()]
        categories = [
            (c.text or "").strip()
            for c in item.findall("category")
            if (c.text or "").strip()
        ]
        pub_raw = (item.findtext("pubDate") or "").strip()
        published = pub_raw
        if pub_raw:
            try:
                published = (
                    parsedate_to_datetime(pub_raw)
                    .astimezone(timezone.utc)
                    .strftime("%Y-%m-%dT%H:%M:%SZ")
                )
            except Exception:
                published = pub_raw
        items.append(
            {
                "id": link,
                "url": link,
                "title": title,
                "summary": summary,
                "authors": authors,
                "categories": categories,
                "published": published,
                "updated": published,
                "already_seen": _arxiv_seen(link, seen_urls),
            }
        )
    return rss_endpoint, items


def fetch_arxiv(limit: int, seen_urls: set[str]) -> dict[str, Any]:
    endpoint = (
        "https://export.arxiv.org/api/query?"
        f"search_query=cat:cs.AI+OR+cat:cs.CL+OR+cat:cs.SE"
        f"&sortBy=submittedDate&sortOrder=descending&max_results={max(1, limit)}"
    )
    result: dict[str, Any] = {
        "source": "arxiv",
        "endpoint": endpoint,
        "status": "failed",
        "error": None,
        "count": 0,
        "new_count": 0,
        "items": [],
    }
    primary_exc: Exception | None = None
    try:
        xml_text = http_get_text(endpoint, timeout=20)
        root = ET.fromstring(xml_text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        items: list[dict[str, Any]] = []
        for entry in root.findall("atom:entry", ns)[: max(0, limit)]:
            entry_id = (entry.findtext("atom:id", default="", namespaces=ns) or "").strip()
            title = re.sub(
                r"\s+", " ", entry.findtext("atom:title", default="", namespaces=ns) or ""
            ).strip()
            summary = re.sub(
                r"\s+", " ", entry.findtext("atom:summary", default="", namespaces=ns) or ""
            ).strip()
            published = (entry.findtext("atom:published", default="", namespaces=ns) or "").strip()
            updated = (entry.findtext("atom:updated", default="", namespaces=ns) or "").strip()
            authors = [
                (a.findtext("atom:name", default="", namespaces=ns) or "").strip()
                for a in entry.findall("atom:author", ns)
            ]
            categories = [
                c.attrib.get("term", "")
                for c in entry.findall("atom:category", ns)
                if c.attrib.get("term")
            ]
            items.append(
                {
                    "id": entry_id,
                    "url": entry_id,
                    "title": title,
                    "summary": summary,
                    "authors": [a for a in authors if a],
                    "categories": categories,
                    "published": published,
                    "updated": updated,
                    "already_seen": _arxiv_seen(entry_id, seen_urls),
                }
            )
        if not items:
            raise ValueError("arXiv Atom response contained 0 entries")
        result["status"] = "ok"
        result["items"] = items
        result["count"] = len(items)
        result["new_count"] = sum(1 for x in items if not x["already_seen"])
        return result
    except Exception as exc:
        primary_exc = exc

    # Official arXiv RSS fallback when export.arxiv.org returns 403/429/5xx
    try:
        rss_endpoint, rss_items = _fetch_arxiv_rss(limit, seen_urls)
        if not rss_items:
            raise ValueError("arXiv RSS response contained 0 items")
        result["status"] = "ok"
        result["endpoint"] = rss_endpoint
        result["fallback_note"] = (
            f"Primary Atom API failed ({type(primary_exc).__name__}: {primary_exc}); "
            f"fell back to official arXiv RSS"
        )
        result["items"] = rss_items
        result["count"] = len(rss_items)
        result["new_count"] = sum(1 for x in rss_items if not x["already_seen"])
    except Exception as rss_exc:
        result["status"] = "failed"
        result["error"] = (
            f"{type(primary_exc).__name__}: {primary_exc}; "
            f"RSS fallback also failed ({type(rss_exc).__name__}: {rss_exc})"
        )
    return result


def fetch_github_trending(limit: int, seen_urls: set[str]) -> dict[str, Any]:
    endpoint = "https://github.com/trending?since=daily"
    result: dict[str, Any] = {
        "source": "github_trending",
        "endpoint": endpoint,
        "status": "failed",
        "error": None,
        "count": 0,
        "new_count": 0,
        "items": [],
    }
    try:
        page_html = http_get_text(endpoint, timeout=20)
        articles = re.findall(
            r'<article[^>]*class="[^"]*Box-row[^"]*"[^>]*>(.*?)</article>',
            page_html,
            flags=re.DOTALL,
        )
        items: list[dict[str, Any]] = []
        for art in articles[: max(0, limit)]:
            repo_match = re.search(
                r'<h2[^>]*>.*?<a[^>]*href="(/[^/"]+/[^/"]+)"',
                art,
                flags=re.DOTALL,
            )
            if not repo_match:
                continue
            repo_path = repo_match.group(1).strip()
            repo_name = repo_path.lstrip("/")
            url = f"https://github.com/{repo_name}"

            desc_match = re.search(r"<p[^>]*>(.*?)</p>", art, flags=re.DOTALL)
            description = ""
            if desc_match:
                description = html.unescape(
                    re.sub(r"<[^>]+>", "", desc_match.group(1))
                )
                description = re.sub(r"\s+", " ", description).strip()

            lang_match = re.search(
                r'itemprop="programmingLanguage"[^>]*>(.*?)</span>',
                art,
                flags=re.DOTALL,
            )
            language = (
                html.unescape(re.sub(r"\s+", " ", lang_match.group(1)).strip())
                if lang_match
                else None
            )

            stars_today_match = re.search(
                r"([\d,]+)\s+stars\s+today", art, flags=re.IGNORECASE
            )
            stars_today = (
                stars_today_match.group(1).replace(",", "")
                if stars_today_match
                else None
            )

            seen = normalize_url(url) in seen_urls
            items.append(
                {
                    "repo": repo_name,
                    "url": url,
                    "description": description,
                    "language": language,
                    "stars_today": int(stars_today) if stars_today and stars_today.isdigit() else None,
                    "already_seen": seen,
                }
            )

        if not items:
            result["error"] = "parsed 0 trending repositories from GitHub Trending HTML"
            return result

        result["status"] = "ok"
        result["items"] = items
        result["count"] = len(items)
        result["new_count"] = sum(1 for x in items if not x["already_seen"])
    except Exception as exc:
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


def _xml_text(node: ET.Element, names: tuple[str, ...]) -> str:
    for name in names:
        found = node.find(name)
        if found is not None and (found.text or "").strip():
            return re.sub(r"\s+", " ", found.text or "").strip()
    for child in list(node):
        local = child.tag.rsplit("}", 1)[-1].lower()
        if local in {n.lower() for n in names}:
            value = " ".join(child.itertext()).strip()
            if value:
                return re.sub(r"\s+", " ", value)
    return ""


def _xml_link(node: ET.Element) -> str:
    direct = _xml_text(node, ("link", "guid", "id"))
    if direct.startswith("http://") or direct.startswith("https://"):
        return direct
    for child in list(node):
        if child.tag.rsplit("}", 1)[-1].lower() == "link":
            href = (child.attrib.get("href") or "").strip()
            if href.startswith(("http://", "https://")):
                return href
    return ""


def _parse_catalog_feed(xml_text: str, entry: dict[str, Any], seen_urls: set[str], limit: int) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    nodes = [node for node in root.iter() if node.tag.rsplit("}", 1)[-1].lower() in {"item", "entry"}]
    items: list[dict[str, Any]] = []
    for node in nodes[: max(1, limit)]:
        url = _xml_link(node)
        title = _xml_text(node, ("title",))
        summary = _xml_text(node, ("description", "summary", "content", "encoded"))
        published = _xml_text(node, ("pubDate", "published", "updated", "date"))
        if not url or not title:
            continue
        items.append(
            {
                "id": normalize_url(url),
                "url": url,
                "title": title,
                "summary": summary[:1000],
                "published": published,
                "source_id": str(entry.get("id") or ""),
                "source_name": str(entry.get("name") or entry.get("id") or ""),
                "category": str(entry.get("category") or "综合"),
                "language": str(entry.get("language") or ""),
                "already_seen": normalize_url(url) in seen_urls,
            }
        )
    return items


def fetch_catalog(
    limit: int,
    seen_urls: set[str],
    categories: set[str] | None = None,
) -> dict[str, Any]:
    catalog, err = load_json_file(SOURCE_CATALOG_JSON)
    if err or not isinstance(catalog, dict):
        return {"status": "failed", "error": err or "invalid source catalog", "sources": {}}
    entries = catalog.get("sources") if isinstance(catalog.get("sources"), list) else []
    results: dict[str, Any] = {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("enabled") is False:
            continue
        if categories and str(entry.get("category") or "") not in categories:
            continue
        source_id = str(entry.get("id") or "").strip() or "unknown"
        url = str(entry.get("url") or "").strip()
        result: dict[str, Any] = {"source": source_id, "endpoint": url, "status": "failed", "error": None, "count": 0, "new_count": 0, "items": []}
        try:
            if not url.startswith(("http://", "https://")):
                raise ValueError("source URL must use http or https")
            raw = http_get_text(url, timeout=20)
            items = _parse_catalog_feed(raw, entry, seen_urls, limit)
            result["status"] = "ok"
            result["items"] = items
            result["count"] = len(items)
            result["new_count"] = sum(1 for item in items if not item.get("already_seen"))
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        results[source_id] = result
    return {"status": "ok", "sources": results}


def cmd_fetch_catalog(args: argparse.Namespace) -> int:
    current = now_cst()
    events, _ = load_json_file(EVENTS_JSON)
    candidates, _ = load_json_file(CANDIDATES_JSON)
    seen_urls = collect_seen_urls(events if isinstance(events, list) else [], candidates if isinstance(candidates, list) else [])
    categories = {str(value).strip() for value in (args.category or []) if str(value).strip()}
    payload_sources = fetch_catalog(args.limit, seen_urls, categories or None)
    sources_map = payload_sources.get("sources", {})
    failed = [key for key, value in sources_map.items() if value.get("status") != "ok"]
    payload = {
        "fetched_at_cst": fmt_cst(current),
        "summary": {
            "total_items": sum(int(value.get("count", 0)) for value in sources_map.values()),
            "new_unseen_items": sum(int(value.get("new_count", 0)) for value in sources_map.values()),
            "ok_sources": [key for key, value in sources_map.items() if value.get("status") == "ok"],
            "failed_sources": failed,
            "all_failed": bool(sources_map) and len(failed) == len(sources_map),
        },
        "sources": sources_map,
    }
    out_path = Path(args.out) if args.out else DATA_DIR / f"catalog_feeds_{current.strftime('%Y%m%d_%H%M%S')}.json"
    if not out_path.is_absolute():
        out_path = REPO_ROOT / out_path
    write_json_atomic(out_path, payload)
    print(f"Fetched catalog feeds at {payload['fetched_at_cst']} -> {out_path}")
    for key, value in sources_map.items():
        print(f"  [{key}] status={value.get('status')} | items={value.get('count', 0)} | new={value.get('new_count', 0)}")
    return 1 if payload["summary"]["all_failed"] else 0


def cmd_fetch_feeds(args: argparse.Namespace) -> int:
    current = now_cst()
    events, _ = load_json_file(EVENTS_JSON)
    candidates, _ = load_json_file(CANDIDATES_JSON)
    seen_urls = collect_seen_urls(
        events if isinstance(events, list) else [],
        candidates if isinstance(candidates, list) else [],
    )

    hn_res = fetch_hn(args.hn_limit, seen_urls)
    arxiv_res = fetch_arxiv(args.arxiv_limit, seen_urls)
    gh_res = fetch_github_trending(args.gh_limit, seen_urls)

    sources_map = {
        "hacker_news": hn_res,
        "arxiv": arxiv_res,
        "github_trending": gh_res,
    }
    failed_sources = [k for k, v in sources_map.items() if v["status"] != "ok"]
    total_items = sum(v["count"] for v in sources_map.values())
    total_new = sum(v["new_count"] for v in sources_map.values())

    out_path = (
        Path(args.out)
        if args.out
        else DATA_DIR / f"feeds_{current.strftime('%Y%m%d_%H%M%S')}.json"
    )
    if not out_path.is_absolute():
        out_path = REPO_ROOT / out_path

    payload = {
        "fetched_at_cst": fmt_cst(current),
        "summary": {
            "total_items": total_items,
            "new_unseen_items": total_new,
            "ok_sources": [k for k, v in sources_map.items() if v["status"] == "ok"],
            "failed_sources": failed_sources,
            "all_failed": len(failed_sources) == len(sources_map),
        },
        "sources": sources_map,
    }
    write_json_atomic(out_path, payload)

    print(f"Fetched feeds at {payload['fetched_at_cst']} -> {out_path}")
    for key, res in sources_map.items():
        if res["status"] == "ok":
            note = " (rss-fallback)" if res.get("fallback_note") else ""
            print(f"  [{key}] status=ok{note} | items={res['count']} | new={res['new_count']}")
        else:
            print(f"  [{key}] status=failed | error={res['error']}")

    return 1 if payload["summary"]["all_failed"] else 0


# ---------------------------------------------------------------------------
# Subcommand: validate
# ---------------------------------------------------------------------------
def cmd_validate(args: argparse.Namespace) -> int:
    errors: list[str] = []
    warnings: list[str] = []

    events, ev_err = load_json_file(EVENTS_JSON)
    sources, src_err = load_json_file(SOURCES_JSON)
    candidates, cand_err = load_json_file(CANDIDATES_JSON)
    cp, cp_err = load_json_file(CHECKPOINT_FINAL_JSON)

    for err in (ev_err, src_err, cand_err, cp_err):
        if err:
            errors.append(err)

    if events is not None and not isinstance(events, list):
        errors.append("data/events.json must be a JSON array")
        events = None
    if sources is not None and not isinstance(sources, list):
        errors.append("data/sources.json must be a JSON array")
        sources = None
    if candidates is not None and not isinstance(candidates, list):
        errors.append("data/candidates.json must be a JSON array")
        candidates = None
    if cp is not None and not isinstance(cp, dict):
        errors.append("checkpoints/checkpoint_final.json must be a JSON object")
        cp = None

    events_list: list[dict[str, Any]] = events or []
    sources_list: list[dict[str, Any]] = sources or []
    candidates_list: list[Any] = candidates or []

    seen_ids: set[str] = set()
    ai_count = 0
    non_ai_count = 0

    for idx, ev in enumerate(events_list):
        if not isinstance(ev, dict):
            errors.append(f"events[{idx}] is not a JSON object")
            continue

        eid = ev.get("event_id")
        label = str(eid) if eid else f"events[{idx}]"

        # Required fields
        for field in REQUIRED_EVENT_FIELDS:
            if field not in ev or ev[field] is None:
                errors.append(f"{label}: missing required field '{field}'")

        # Duplicate event_id check
        if isinstance(eid, str) and eid.strip():
            if eid in seen_ids:
                errors.append(f"{label}: duplicate event_id '{eid}'")
            seen_ids.add(eid)
        else:
            errors.append(f"{label}: 'event_id' must be a non-empty string")

        # String fields non-empty
        for sfield in ("title", "category", "event_time", "event_time_precision"):
            val = ev.get(sfield)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"{label}: '{sfield}' must be a non-empty string")

        # Timestamps
        for tfield in ("first_discovered_at", "last_verified_at"):
            val = ev.get(tfield)
            if parse_iso_dt(val) is None:
                errors.append(f"{label}: '{tfield}' must be a valid ISO-8601 timestamp")

        # Region
        region = ev.get("region")
        if isinstance(region, str):
            if not region.strip():
                errors.append(f"{label}: 'region' string must not be empty")
        elif isinstance(region, list):
            if not region or not all(isinstance(r, str) and r.strip() for r in region):
                errors.append(f"{label}: 'region' list must contain non-empty strings")
        else:
            errors.append(f"{label}: 'region' must be a string or list of strings")

        # Primary sources
        ps = ev.get("primary_sources")
        urls = extract_urls_from_sources(ps)
        if not isinstance(ps, list) or not urls:
            errors.append(f"{label}: 'primary_sources' must be a non-empty list with valid URLs")

        # Evidence status strictly 5 tiers
        status = ev.get("evidence_status")
        if status not in ALLOWED_EVIDENCE_STATUS:
            errors.append(
                f"{label}: invalid evidence_status '{status}' "
                f"(allowed: {', '.join(ALLOWED_EVIDENCE_STATUS)})"
            )

        # core_facts
        cf = ev.get("core_facts")
        if isinstance(cf, str):
            if not cf.strip():
                errors.append(f"{label}: 'core_facts' must not be empty")
        elif isinstance(cf, list):
            if not cf or not all(isinstance(x, str) and x.strip() for x in cf):
                errors.append(f"{label}: 'core_facts' list must contain non-empty strings")
        else:
            errors.append(f"{label}: 'core_facts' must be a non-empty string or list of strings")

        # uncertainties
        unc = ev.get("uncertainties")
        if unc is not None and not isinstance(unc, (list, str)):
            errors.append(f"{label}: 'uncertainties' must be a list or string")

        # shown_to_user boolean
        if not isinstance(ev.get("shown_to_user"), bool):
            errors.append(f"{label}: 'shown_to_user' must be a boolean")

        if "has_unshown_update" in ev and not isinstance(ev.get("has_unshown_update"), bool):
            errors.append(f"{label}: 'has_unshown_update' must be a boolean when present")

        if "corrections_unshown" in ev and not isinstance(ev.get("corrections_unshown"), list):
            errors.append(f"{label}: 'corrections_unshown' must be a list when present")

        if event_is_ai(ev):
            ai_count += 1
        else:
            non_ai_count += 1

    # Non-AI ratio check (<50% warning)
    total_events = len(events_list)
    non_ai_pct = (non_ai_count / total_events * 100.0) if total_events > 0 else 100.0
    if total_events > 0 and non_ai_pct < 50.0:
        warnings.append(
            f"Non-AI event share is {non_ai_count}/{total_events} ({non_ai_pct:.1f}%), below 50% target"
        )

    # Checkpoint cumulative_metrics check
    if isinstance(cp, dict):
        if parse_iso_dt(cp.get("last_successful_checkpoint_cst")) is None:
            errors.append(
                "checkpoint_final.json: 'last_successful_checkpoint_cst' missing or invalid ISO timestamp"
            )
        metrics = cp.get("cumulative_metrics")
        if not isinstance(metrics, dict):
            errors.append("checkpoint_final.json: missing 'cumulative_metrics' object")
        else:
            declared_total = metrics.get("final_independent_events")
            if declared_total != total_events:
                errors.append(
                    f"checkpoint_final.json: cumulative_metrics.final_independent_events="
                    f"{declared_total} does not match actual events count={total_events}"
                )
            if "shown_events" in metrics:
                actual_shown = sum(
                    1 for e in events_list if isinstance(e, dict) and e.get("shown_to_user") is True
                )
                if metrics["shown_events"] != actual_shown:
                    errors.append(
                        f"checkpoint_final.json: cumulative_metrics.shown_events="
                        f"{metrics['shown_events']} != actual {actual_shown}"
                    )
            if "unshown_events" in metrics:
                actual_unshown = sum(
                    1 for e in events_list if isinstance(e, dict) and e.get("shown_to_user") is False
                )
                if metrics["unshown_events"] != actual_unshown:
                    errors.append(
                        f"checkpoint_final.json: cumulative_metrics.unshown_events="
                        f"{metrics['unshown_events']} != actual {actual_unshown}"
                    )
            if "non_ai_events" in metrics and metrics["non_ai_events"] != non_ai_count:
                errors.append(
                    f"checkpoint_final.json: cumulative_metrics.non_ai_events="
                    f"{metrics['non_ai_events']} != actual {non_ai_count}"
                )
            if "ai_events" in metrics and metrics["ai_events"] != ai_count:
                errors.append(
                    f"checkpoint_final.json: cumulative_metrics.ai_events="
                    f"{metrics['ai_events']} != actual {ai_count}"
                )
            if "deferred_queue_count" in metrics:
                dq = cp.get("deferred_verified_queue")
                actual_dq = len(dq) if isinstance(dq, list) else 0
                if metrics["deferred_queue_count"] != actual_dq:
                    errors.append(
                        f"checkpoint_final.json: cumulative_metrics.deferred_queue_count="
                        f"{metrics['deferred_queue_count']} != actual {actual_dq}"
                    )

    if args.sync_csv and events is not None and sources is not None:
        sync_events_csv(events_list)
        sync_sources_csv(sources_list)
        print(
            f"Synced CSV files: {EVENTS_CSV.relative_to(REPO_ROOT).as_posix()}, "
            f"{SOURCES_CSV.relative_to(REPO_ROOT).as_posix()}"
        )

    if errors:
        print("Validation Errors:")
        for e in errors:
            print(f"  [ERROR] {e}")
    if warnings:
        print("Validation Warnings:")
        for w in warnings:
            print(f"  [WARN]  {w}")

    print(
        f"Validation Summary: Events={total_events} (Non-AI={non_ai_count}/{total_events}, "
        f"{non_ai_pct:.1f}%) | Sources={len(sources_list)} | Candidates={len(candidates_list)} | "
        f"Errors: {len(errors)} | Warnings: {len(warnings)}"
    )
    return 1 if errors else 0


# ---------------------------------------------------------------------------
# Subcommand: prepare-brief (strictly read-only, zero network requests)
# ---------------------------------------------------------------------------
def cmd_prepare_brief(args: argparse.Namespace) -> int:
    current = now_cst()
    cp, cp_err = load_json_file(CHECKPOINT_FINAL_JSON)
    events, ev_err = load_json_file(EVENTS_JSON)
    sources, src_err = load_json_file(SOURCES_JSON)

    alerts: list[dict[str, Any]] = []
    cp_dict = cp if isinstance(cp, dict) else None
    events_list = events if isinstance(events, list) else []
    sources_list = sources if isinstance(sources, list) else []

    last_cp_str = cp_dict.get("last_successful_checkpoint_cst") if cp_dict else None
    last_cp_dt = parse_iso_dt(last_cp_str)
    hours_since_cp: float | None = None

    if cp_err or cp_dict is None or last_cp_dt is None:
        alerts.append(
            {
                "code": "MISSING_CHECKPOINT",
                "message": cp_err or "last_successful_checkpoint_cst is missing or invalid",
            }
        )
    else:
        hours_since_cp = round((current - last_cp_dt).total_seconds() / 3600.0, 2)
        if hours_since_cp > args.hours_stale:
            alerts.append(
                {
                    "code": "STALE_CHECKPOINT",
                    "message": (
                        f"Last successful patrol checkpoint was {hours_since_cp:.2f}h ago "
                        f"(threshold: {args.hours_stale}h); do NOT report 'no major news' without warning."
                    ),
                    "hours_since_checkpoint": hours_since_cp,
                    "threshold_hours": args.hours_stale,
                }
            )

    if ev_err:
        alerts.append({"code": "EVENTS_LOAD_ERROR", "message": ev_err})
    if src_err:
        alerts.append({"code": "SOURCES_LOAD_ERROR", "message": src_err})

    new_unshown = [
        ev for ev in events_list if isinstance(ev, dict) and ev.get("shown_to_user") is False
    ]
    updated_or_corrected = [
        ev
        for ev in events_list
        if isinstance(ev, dict)
        and ev.get("shown_to_user") is True
        and event_has_unshown_update(ev)
    ]
    deferred_queue = (
        cp_dict.get("deferred_verified_queue", [])
        if isinstance(cp_dict, dict) and isinstance(cp_dict.get("deferred_verified_queue"), list)
        else []
    )
    recent_failed_sources = [s for s in sources_list if is_failed_source(s)]

    new_non_ai = sum(1 for ev in new_unshown if not event_is_ai(ev))
    new_non_ai_pct = round(new_non_ai / len(new_unshown) * 100.0, 1) if new_unshown else None

    packet = {
        "mode": "read_only_morning_brief_packet",
        "generated_at_cst": fmt_cst(current),
        "last_successful_checkpoint_cst": last_cp_str,
        "hours_since_checkpoint": hours_since_cp,
        "stale_threshold_hours": args.hours_stale,
        "last_briefing_sent_at_cst": cp_dict.get("last_briefing_sent_at_cst") if cp_dict else None,
        "last_briefing_file": cp_dict.get("last_briefing_file") if cp_dict else None,
        "alerts": alerts,
        "counts": {
            "total_events": len(events_list),
            "new_unshown_events": len(new_unshown),
            "updated_or_corrected_events": len(updated_or_corrected),
            "deferred_verified_queue": len(deferred_queue),
            "recent_failed_sources": len(recent_failed_sources),
            "new_unshown_non_ai_pct": new_non_ai_pct,
        },
        "new_unshown_events": new_unshown,
        "updated_or_corrected_events": updated_or_corrected,
        "deferred_verified_queue": deferred_queue,
        "recent_failed_sources": recent_failed_sources,
    }

    output_json = json.dumps(packet, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        if not out_path.is_absolute():
            out_path = REPO_ROOT / out_path
        write_json_atomic(out_path, packet)
        print(f"Wrote read-only brief packet to {out_path}")
    else:
        print(output_json)
    return 0


# ---------------------------------------------------------------------------
# Subcommand: mark-shown
# ---------------------------------------------------------------------------
def cmd_mark_shown(args: argparse.Namespace) -> int:
    current = now_cst()
    now_str = fmt_cst(current)

    events, ev_err = load_json_file(EVENTS_JSON)
    cp, cp_err = load_json_file(CHECKPOINT_FINAL_JSON)
    if ev_err or not isinstance(events, list):
        print(f"[ERROR] Cannot load events.json: {ev_err}", file=sys.stderr)
        return 1
    if cp_err or not isinstance(cp, dict):
        print(f"[ERROR] Cannot load checkpoint_final.json: {cp_err}", file=sys.stderr)
        return 1

    target_ids = list(dict.fromkeys(args.event_ids))
    event_map: dict[str, dict[str, Any]] = {
        str(ev["event_id"]): ev
        for ev in events
        if isinstance(ev, dict) and ev.get("event_id")
    }

    missing_ids = [eid for eid in target_ids if eid not in event_map]
    if missing_ids:
        print(
            f"[ERROR] Unknown event_id(s): {', '.join(missing_ids)}",
            file=sys.stderr,
        )
        return 1

    archived_corrections = 0
    for eid in target_ids:
        ev = event_map[eid]
        ev["shown_to_user"] = True
        ev["has_unshown_update"] = False
        history = ev.get("corrections_history")
        if not isinstance(history, list):
            history = []
        unshown_corr = ev.get("corrections_unshown")
        if isinstance(unshown_corr, list) and unshown_corr:
            for item in unshown_corr:
                if isinstance(item, dict):
                    archived_entry = dict(item)
                    archived_entry.setdefault("archived_at_cst", now_str)
                    if args.briefing_file:
                        archived_entry.setdefault("briefing_file", args.briefing_file)
                    history.append(archived_entry)
                else:
                    history.append(
                        {
                            "note": str(item),
                            "archived_at_cst": now_str,
                            "briefing_file": args.briefing_file,
                        }
                    )
                archived_corrections += 1
        ev["corrections_unshown"] = []
        ev["corrections_history"] = history

    cp["last_briefing_sent_at_cst"] = now_str
    if args.briefing_file:
        cp["last_briefing_file"] = args.briefing_file

    metrics = cp.get("cumulative_metrics")
    if isinstance(metrics, dict):
        metrics["final_independent_events"] = len(events)
        if "shown_events" in metrics:
            metrics["shown_events"] = sum(
                1 for e in events if isinstance(e, dict) and e.get("shown_to_user") is True
            )
        if "unshown_events" in metrics:
            metrics["unshown_events"] = sum(
                1 for e in events if isinstance(e, dict) and e.get("shown_to_user") is False
            )

    write_json_atomic(EVENTS_JSON, events)
    write_json_atomic(CHECKPOINT_FINAL_JSON, cp)
    sync_events_csv(events)

    print(
        f"[OK] Marked {len(target_ids)} event(s) as shown "
        f"(archived_corrections={archived_corrections}); "
        f"updated checkpoint_final.json and synced data/events.csv."
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="radar_ops.py",
        description="Global Info Radar state & automation CLI (Asia/Shanghai UTC+8).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show radar state, checkpoint age, and event IDs")
    p_status.add_argument(
        "--overlap-minutes",
        type=int,
        default=60,
        help="Overlap lookback window in minutes before last checkpoint (default: 60)",
    )
    p_status.add_argument("--json", action="store_true", help="Output status as JSON")
    p_status.set_defaults(func=cmd_status)

    p_feeds = sub.add_parser(
        "fetch-feeds",
        help="Fetch HN Top, arXiv cs.AI/cs.CL/cs.SE, and GitHub Daily Trending feeds",
    )
    p_feeds.add_argument("--hn-limit", type=int, default=25, help="HN Top stories limit (default: 25)")
    p_feeds.add_argument(
        "--arxiv-limit", type=int, default=15, help="arXiv latest papers limit (default: 15)"
    )
    p_feeds.add_argument(
        "--gh-limit", type=int, default=15, help="GitHub Daily Trending repos limit (default: 15)"
    )
    p_feeds.add_argument("--out", type=str, default=None, help="Optional output JSON path")
    p_feeds.set_defaults(func=cmd_fetch_feeds)

    p_catalog = sub.add_parser(
        "fetch-catalog",
        help="Fetch the configurable multi-topic RSS catalog in sources/catalog.json",
    )
    p_catalog.add_argument(
        "--limit", type=int, default=12, help="Maximum items per source (default: 12)"
    )
    p_catalog.add_argument(
        "--category",
        action="append",
        default=[],
        help="Only fetch a catalog category. Repeat this option to select multiple categories.",
    )
    p_catalog.add_argument("--out", type=str, default=None, help="Optional output JSON path")
    p_catalog.set_defaults(func=cmd_fetch_catalog)

    p_val = sub.add_parser("validate", help="Validate state JSON files and optionally sync CSV exports")
    p_val.add_argument(
        "--sync-csv",
        action="store_true",
        help="Synchronize data/events.csv and data/sources.csv from JSON",
    )
    p_val.set_defaults(func=cmd_validate)

    p_brief = sub.add_parser(
        "prepare-brief",
        help="Strictly read-only (zero network) morning brief packet generator",
    )
    p_brief.add_argument(
        "--hours-stale",
        type=float,
        default=12.0,
        help="Stale checkpoint alert threshold in hours (default: 12)",
    )
    p_brief.add_argument("--out", type=str, default=None, help="Optional output JSON path")
    p_brief.set_defaults(func=cmd_prepare_brief)

    p_mark = sub.add_parser(
        "mark-shown",
        help="Mark events as shown, archive unshown corrections, update checkpoint & events.csv",
    )
    p_mark.add_argument(
        "--event-ids",
        nargs="+",
        required=True,
        help="Event IDs included in the published briefing",
    )
    p_mark.add_argument(
        "--briefing-file",
        type=str,
        default=None,
        help="Relative path to archived briefing markdown file",
    )
    p_mark.set_defaults(func=cmd_mark_shown)

    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())

