#!/usr/bin/env python3
"""Global Info Radar — Static Website Data Compiler.

Zero third-party dependencies (Python 3 standard library only).
Zero network requests during build.

Reads:
  - briefings/*brief*.md
  - data/events.json
  - data/sources.json
  - checkpoints/checkpoint_final.json

Writes:
  - site/data/site_data.json
  - site/data/site_data.js
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
BRIEFINGS_DIR = REPO_ROOT / "briefings"
DATA_DIR = REPO_ROOT / "data"
CHECKPOINT_FILE = REPO_ROOT / "checkpoints" / "checkpoint_final.json"
SITE_DATA_DIR = REPO_ROOT / "site" / "data"

CST = dt.timezone(dt.timedelta(hours=8))
WEEKDAYS_ZH = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
EVIDENCE_STATUSES = ["有原始依据", "多源支持", "单一来源", "存在争议", "尚未证实"]


def now_cst_iso() -> str:
    return dt.datetime.now(CST).replace(microsecond=0).isoformat()


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def strip_md(text: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"[`*_]", "", s).strip()


def extract_links(text: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in re.finditer(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", text):
        url = m.group(2).strip()
        if url in seen:
            continue
        seen.add(url)
        out.append({"label": m.group(1).strip(), "url": url})
    return out


def extract_event_id(text: str) -> str:
    m = re.search(r"(EVT-\d{8}-\d{3,})", text)
    return m.group(1) if m else ""


def extract_evidence(text: str) -> str:
    for st in EVIDENCE_STATUSES:
        if st in text:
            return st
    return ""


def parse_h3_blocks(section_text: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    matches = list(re.finditer(r"^###\s+(.+)$", section_text, re.MULTILINE))
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(section_text)
        raw_h = m.group(1).strip()
        body = section_text[start:end].strip()

        # Supports "1. Title" or "深挖 1｜Title"
        m_num = re.match(r"^(?:深挖\s*)?(\d+)\s*[\.\、｜|]\s*(.+)$", raw_h)
        index_num = m_num.group(1) if m_num else str(i + 1)
        title_part = m_num.group(2).strip() if m_num else raw_h

        event_id = extract_event_id(title_part) or extract_event_id(body)
        clean_title = re.sub(
            r"[（(]\s*(?:(?:原\s*ID\s*[：:]\s*)?`?EVT-\d{8}-\d{3,}`?|对应\s*[A-C]-\d+)\s*[）)]\s*$",
            "",
            title_part,
        ).strip()
        blocks.append(
            {
                "index": index_num,
                "title": clean_title,
                "event_id": event_id,
                "raw_body": body,
            }
        )
    return blocks


def parse_labeled_bullets(body: str) -> dict[str, list[str]]:
    fields: dict[str, list[str]] = {}
    current_key: str | None = None
    for line in body.splitlines():
        m_top = re.match(r"^-\s+\*\*([^*]+?)\*\*\s*[：:]\s*(.*)$", line.strip())
        if m_top and not line.startswith("  "):
            current_key = m_top.group(1).strip()
            val = m_top.group(2).strip()
            fields.setdefault(current_key, [])
            if val:
                fields[current_key].append(val)
        elif line.startswith("  -") and current_key:
            fields[current_key].append(line.strip()[1:].strip())
        elif line.strip().startswith("-") and current_key and not line.strip().startswith("- **"):
            fields[current_key].append(line.strip()[1:].strip())
        elif line.strip() and current_key:
            if fields[current_key]:
                fields[current_key][-1] += " " + line.strip()
            else:
                fields[current_key].append(line.strip())
    return fields


def first_field(fields: dict[str, list[str]], *keys: str) -> str:
    for k in keys:
        if fields.get(k):
            return " ".join(fields[k]).strip()
    return ""


def parse_section_b(section_text: str) -> list[dict[str, Any]]:
    """Supports both single-line Morning Brief format and 2-line Round 1 format."""
    items: list[dict[str, Any]] = []
    # Split into numbered entries starting with `N. **`
    entry_matches = list(re.finditer(r"(?m)^(\d+)[\.\、]\s+\*\*(.+)$", section_text))
    for i, m in enumerate(entry_matches):
        start = m.start()
        end = entry_matches[i + 1].start() if i + 1 < len(entry_matches) else len(section_text)
        chunk = section_text[start:end].strip()
        lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()]
        first_line = lines[0]
        extra_body = " ".join(lines[1:]).strip()

        idx = m.group(1)
        m_head = re.match(
            r"^\d+[\.\、]\s+\*\*([^*]+)\*\*\s*(?:[（(]([^）)]+)[）)])?\s*(?:[：:]\s*(.*))?$",
            first_line,
        )
        if not m_head:
            continue

        raw_title = m_head.group(1).strip()
        meta_raw = (m_head.group(2) or "").strip()
        rest_first = (m_head.group(3) or "").strip()
        rest = (rest_first + (" " + extra_body if extra_body else "")).strip()

        # Round 1 bracket prefix like `[北美·文化气象] Title`
        bracket_region = ""
        m_br = re.match(r"^\[([^\]]+)\]\s*(.+)$", raw_title)
        if m_br:
            bracket_region = m_br.group(1).split("·")[0].strip()
            title = m_br.group(2).strip()
        else:
            title = raw_title

        event_id = extract_event_id(meta_raw) or extract_event_id(rest)
        evidence = extract_evidence(meta_raw) or extract_evidence(rest)

        region_str = bracket_region
        date_str = ""
        for part in [strip_md(x) for x in re.split(r"[｜|]", meta_raw) if x.strip()]:
            if part.startswith("EVT-") or part in EVIDENCE_STATUSES or "热度" in part:
                continue
            if re.search(r"\d{4}-\d{2}-\d{2}|\d{1,2}-\d{2}", part):
                if not date_str:
                    date_str = part
            elif not region_str:
                region_str = part

        src_split = re.split(r"来源\s*[：:]\s*", rest, maxsplit=1)
        summary = src_split[0].strip().rstrip("。") + ("。" if src_split[0].strip() else "")
        sources = extract_links(src_split[1]) if len(src_split) > 1 else extract_links(rest)

        items.append(
            {
                "index": idx,
                "title": title,
                "event_id": event_id,
                "region_str": region_str,
                "date_str": date_str,
                "evidence_status": evidence,
                "summary": summary,
                "sources": sources,
            }
        )
    return items


def parse_section_e(section_text: str) -> list[dict[str, Any]]:
    subblocks = parse_h3_blocks(section_text)
    out: list[dict[str, Any]] = []
    for blk in subblocks:
        items = []
        for raw in blk["raw_body"].splitlines():
            if not raw.strip():
                continue
            is_sub = raw.startswith("  -") or raw.startswith("    -")
            text = re.sub(r"^(?:-\s+|\d+\.\s+)", "", raw.strip())
            items.append({"text": text, "sub": is_sub})
        out.append({"index": blk["index"], "title": blk["title"], "items": items})
    if not out and section_text.strip():
        items = [
            {"text": re.sub(r"^(?:-\s+|\d+\.\s+)", "", ln.strip()), "sub": ln.startswith("  -")}
            for ln in section_text.splitlines()
            if ln.strip()
        ]
        out.append({"index": "1", "title": "覆盖与限制说明", "items": items})
    return out


def match_event_id_by_sources(
    sources: list[dict[str, str]],
    url_to_eid: dict[str, str],
) -> str:
    for s in sources:
        u = s.get("url", "").rstrip("/")
        if u in url_to_eid:
            return url_to_eid[u]
    return ""


def parse_edition(
    md_path: Path,
    events_map: dict[str, dict[str, Any]],
    url_to_eid: dict[str, str],
) -> dict[str, Any]:
    md_text = md_path.read_text(encoding="utf-8")
    doc_title = "全球信息雷达 · 每日早报"
    for ln in md_text.splitlines():
        if ln.startswith("# "):
            doc_title = ln[2:].strip()
            break

    date_m = re.search(r"(\d{4}-\d{2}-\d{2})", md_path.name) or re.search(r"(\d{4}-\d{2}-\d{2})", doc_title)
    edition_date = date_m.group(1) if date_m else dt.date.today().isoformat()
    try:
        d_obj = dt.date.fromisoformat(edition_date)
        date_display = f"{d_obj.year} 年 {d_obj.month} 月 {d_obj.day} 日 · {WEEKDAYS_ZH[d_obj.weekday()]}"
    except ValueError:
        date_display = edition_date

    h2_matches = list(re.finditer(r"^##\s+(.+)$", md_text, re.MULTILINE))
    preamble = md_text[: h2_matches[0].start()].strip() if h2_matches else md_text

    sections: dict[str, str] = {}
    for i, m in enumerate(h2_matches):
        heading = m.group(1).strip()
        end = h2_matches[i + 1].start() if i + 1 < len(h2_matches) else len(md_text)
        body = re.sub(r"\n---\s*$", "", md_text[m.end() : end].strip()).strip()
        if any(k in heading for k in ("元信息", "健康状态", "头部")):
            sections["meta"] = body
        elif any(k in heading for k in ("追踪", "更正")):
            sections["tracking"] = body
        elif re.match(r"^A[\.\s、]", heading) or "最值得知道" in heading:
            sections["A"] = body
        elif re.match(r"^B[\.\s、]", heading) or "边角料" in heading:
            sections["B"] = body
        elif re.match(r"^C[\.\s、]", heading) or "AI" in heading or "科技雷达" in heading:
            sections["C"] = body
        elif re.match(r"^D[\.\s、]", heading) or "深挖" in heading:
            sections["D"] = body
        elif re.match(r"^E[\.\s、]", heading) or "覆盖与限制" in heading:
            sections["E"] = body

    meta_source = sections.get("meta", "") or preamble
    alerts: list[str] = []
    for m in re.finditer(r"^>\s*(.+)$", preamble + "\n" + sections.get("meta", ""), re.MULTILINE):
        content = re.sub(r"^\[!(?:WARNING|CAUTION|IMPORTANT|ALERT)\]\s*", "", m.group(1).strip())
        if content:
            alerts.append(content)

    watermark = ""
    cutoff = ""
    window = ""
    for ln in meta_source.splitlines():
        m = re.match(r"^-\s+\*\*([^*]+?)\*\*\s*[：:]\s*(.+)$", ln.strip())
        if not m:
            continue
        k, v = m.group(1).strip(), strip_md(m.group(2).strip())
        if "水位线" in k:
            watermark = v
        elif "截止" in k or "生成" in k:
            cutoff = v
        elif "窗口" in k or "时间范围" in k:
            window = v
        if ("健康" in k or "告警" in k) and any(tok in v for tok in ("异常", "超时", "失败", "停更", "滞后")) and "正常" not in v[:12]:
            alerts.append(f"{k}：{v}")

    subtitle = cutoff
    if window:
        subtitle = f"{cutoff} ｜ 覆盖窗口：{window}" if cutoff else window

    # Tracking
    tracking_items = []
    for blk in parse_h3_blocks(sections.get("tracking", "")):
        fields = parse_labeled_bullets(blk["raw_body"])
        src_text = "\n".join(fields.get("新增与关联来源", []) + fields.get("新来源", []) + fields.get("来源", []))
        sources = extract_links(src_text) or extract_links(blk["raw_body"])
        eid = blk["event_id"] or match_event_id_by_sources(sources, url_to_eid)
        tracking_items.append(
            {
                "index": blk["index"],
                "title": blk["title"],
                "event_id": eid,
                "region_str": "",
                "evidence_status": extract_evidence(blk["raw_body"]),
                "updates": fields.get("最新进展与更正说明", []) or fields.get("最新进展", []) or [blk["raw_body"]],
                "sources": sources,
            }
        )

    # Section A
    section_a = []
    for blk in parse_h3_blocks(sections.get("A", "")):
        fields = parse_labeled_bullets(blk["raw_body"])
        meta_line = first_field(fields, "地区与日期", "所在地区与时间", "地区与时间")
        meta_parts = [p.strip(" `") for p in re.split(r"[｜|]", strip_md(meta_line)) if p.strip()]
        src_block = "\n".join(fields.get("已读原始来源", []) + fields.get("已读来源", []) + fields.get("来源", []))
        sources = extract_links(src_block) or extract_links(blk["raw_body"])
        eid = blk["event_id"] or match_event_id_by_sources(sources, url_to_eid)
        note_m = re.search(r"[（(](注[：:][^）)]+)[）)]", src_block)

        date_str = ""
        if len(meta_parts) > 1:
            dm = re.search(r"(\d{4}-\d{2}-\d{2}(?:\s*至\s*\d{4}-\d{2}-\d{2})?)", meta_parts[1])
            date_str = dm.group(1) if dm else meta_parts[1][:24]

        section_a.append(
            {
                "index": blk["index"],
                "title": blk["title"],
                "event_id": eid,
                "core_facts": first_field(fields, "核心事实", "发生了什么"),
                "judgement": first_field(fields, "一句话价值判断", "为什么值得看", "价值判断"),
                "region_str": meta_parts[0] if meta_parts else "",
                "date_str": date_str,
                "evidence_status": extract_evidence(blk["raw_body"]),
                "sources": sources,
                "source_note": note_m.group(1) if note_m else "",
            }
        )

    # Section B
    section_b = parse_section_b(sections.get("B", ""))
    for it in section_b:
        if not it["event_id"]:
            it["event_id"] = match_event_id_by_sources(it["sources"], url_to_eid)

    # Section C
    section_c = []
    for blk in parse_h3_blocks(sections.get("C", "")):
        fields = parse_labeled_bullets(blk["raw_body"])
        ev_heat = first_field(fields, "证据状态与热度", "证据状态与关注度")
        heat = re.split(r"[｜|]", ev_heat, maxsplit=1)[1].strip() if ("｜" in ev_heat or "|" in ev_heat) else "热度未知"
        src_block = "\n".join(fields.get("来源", []) + fields.get("已读来源", []) + fields.get("已读原始来源", []))
        sources = extract_links(src_block) or extract_links(blk["raw_body"])
        eid = blk["event_id"] or match_event_id_by_sources(sources, url_to_eid)
        section_c.append(
            {
                "index": blk["index"],
                "title": blk["title"],
                "event_id": eid,
                "whats_new": first_field(fields, "新在哪里"),
                "impact": first_field(fields, "潜在影响", "对谁有影响"),
                "limits": first_field(fields, "局限/限制与阅读深度", "局限与阅读深度", "重要限制"),
                "evidence_status": extract_evidence(ev_heat or blk["raw_body"]),
                "heat": heat,
                "sources": sources,
            }
        )

    # Section D
    section_d = []
    for blk in parse_h3_blocks(sections.get("D", "")):
        fields = parse_labeled_bullets(blk["raw_body"])
        eid = blk["event_id"]
        if not eid:
            # Try matching "(对应 A-1)" or "(对应 C-2)" from raw heading
            m_ref = re.search(r"对应\s*([AC])-(\d+)", md_text)
            # Match by section index in title of current block
            for m_h in re.finditer(r"^###\s+(.+)$", sections.get("D", ""), re.MULTILINE):
                if blk["title"][:12] in m_h.group(1):
                    r_m = re.search(r"对应\s*([AC])-(\d+)", m_h.group(1))
                    if r_m:
                        sec_ref, idx_ref = r_m.group(1), int(r_m.group(2)) - 1
                        pool = section_a if sec_ref == "A" else section_c
                        if 0 <= idx_ref < len(pool):
                            eid = pool[idx_ref].get("event_id", "")
                    break
        ev = events_map.get(eid, {})
        section_d.append(
            {
                "index": blk["index"],
                "title": blk["title"],
                "event_id": eid,
                "evidence_status": str(ev.get("evidence_status", "")),
                "background": first_field(fields, "背景", "必要背景"),
                "known_facts": first_field(fields, "已知事实", "当前已知事实"),
                "disputes": first_field(fields, "争议或缺失证据"),
                "watch_next": first_field(fields, "后续关注点", "接下来应关注的具体变化"),
            }
        )

    # Enrich & compute edition stats
    shown_items = tracking_items + section_a + section_b + section_c
    ai_count = non_ai_count = 0
    region_counts: dict[str, int] = {}
    langs: set[str] = set()

    for it in shown_items:
        ev = events_map.get(it.get("event_id", ""))
        if ev:
            it["is_ai"] = bool(ev.get("is_ai", False))
            if not it.get("region_str") and ev.get("region"):
                it["region_str"] = " / ".join(str(r) for r in ev["region"])
            if not it.get("evidence_status") and ev.get("evidence_status"):
                it["evidence_status"] = str(ev["evidence_status"])
            for r in ev.get("region", []):
                region_counts[str(r)] = region_counts.get(str(r), 0) + 1
            for s in ev.get("primary_sources", []):
                if isinstance(s, dict) and s.get("language"):
                    langs.add(str(s["language"]).upper())
        else:
            it["is_ai"] = it in section_c
            for r in re.split(r"[/、,，]", it.get("region_str", "")):
                if r.strip():
                    region_counts[r.strip()] = region_counts.get(r.strip(), 0) + 1

        if it.get("is_ai"):
            ai_count += 1
        else:
            non_ai_count += 1

    total = len(shown_items)
    non_ai_pct = round((non_ai_count / total) * 100, 1) if total else 0.0
    sorted_regs = sorted(region_counts.items(), key=lambda x: (-x[1], x[0]))

    return {
        "id": md_path.stem,
        "filename": md_path.name,
        "doc_title": doc_title,
        "edition_date": edition_date,
        "date_display": date_display,
        "subtitle": subtitle,
        "watermark": watermark[:25] if watermark else edition_date,
        "alerts": alerts,
        "tracking": tracking_items,
        "A": section_a,
        "B": section_b,
        "C": section_c,
        "D": section_d,
        "E": parse_section_e(sections.get("E", "")),
        "stats": {
            "total_items": total,
            "ai_count": ai_count,
            "non_ai_count": non_ai_count,
            "non_ai_pct": non_ai_pct,
            "languages_display": " / ".join(sorted(langs)) if langs else "多语种",
            "region_counts": sorted_regs,
        },
    }


def build_site_data() -> dict[str, Any]:
    events = load_json(DATA_DIR / "events.json", [])
    sources = load_json(DATA_DIR / "sources.json", [])
    checkpoint = load_json(CHECKPOINT_FILE, {})

    events_map: dict[str, dict[str, Any]] = {}
    url_to_eid: dict[str, str] = {}
    for ev in events:
        if not isinstance(ev, dict) or not ev.get("event_id"):
            continue
        eid = str(ev["event_id"])
        events_map[eid] = ev
        for src in ev.get("primary_sources", []):
            if isinstance(src, dict) and src.get("url"):
                url_to_eid[str(src["url"]).rstrip("/")] = eid

    # Discover all markdown briefings
    md_files = sorted(
        p for p in BRIEFINGS_DIR.glob("*.md") if p.is_file() and not p.name.startswith(".")
    )
    editions = [parse_edition(p, events_map, url_to_eid) for p in md_files]
    # Sort oldest -> newest to assign issue numbers, then reverse so newest is first
    editions.sort(key=lambda e: (e["edition_date"], e["id"]))
    for idx, ed in enumerate(editions, 1):
        ed["issue_number"] = idx
    editions.reverse()

    # Global stats across all events
    all_regions: dict[str, int] = {}
    all_evidence: dict[str, int] = {}
    all_langs: set[str] = set()
    non_ai_all = 0
    shown_all = 0
    for ev in events:
        if not isinstance(ev, dict):
            continue
        if not ev.get("is_ai", False):
            non_ai_all += 1
        if ev.get("shown_to_user") is True:
            shown_all += 1
        for r in ev.get("region", []):
            all_regions[str(r)] = all_regions.get(str(r), 0) + 1
        st = str(ev.get("evidence_status", ""))
        if st:
            all_evidence[st] = all_evidence.get(st, 0) + 1
        for s in ev.get("primary_sources", []):
            if isinstance(s, dict) and s.get("language"):
                all_langs.add(str(s["language"]).upper())

    total_ev = len(events)
    all_non_ai_pct = round((non_ai_all / total_ev) * 100, 1) if total_ev else 0.0

    # Checkpoint freshness
    is_stale = False
    hours_since = None
    last_cp_str = checkpoint.get("last_successful_checkpoint_cst")
    if isinstance(last_cp_str, str) and last_cp_str:
        try:
            cp_dt = dt.datetime.fromisoformat(last_cp_str)
            hours_since = round((dt.datetime.now(CST) - cp_dt).total_seconds() / 3600.0, 2)
            is_stale = hours_since > 12.0
        except ValueError:
            is_stale = True
    else:
        is_stale = True

    return {
        "schema_version": "1.0",
        "generated_at_cst": now_cst_iso(),
        "health": {
            "last_successful_checkpoint_cst": last_cp_str,
            "hours_since_checkpoint": hours_since,
            "is_stale": is_stale,
        },
        "checkpoint": checkpoint,
        "editions": editions,
        "events": events,
        "sources": sources,
        "stats": {
            "total_events": total_ev,
            "shown_events": shown_all,
            "unshown_events": total_ev - shown_all,
            "all_non_ai_pct": all_non_ai_pct,
            "languages_display": " / ".join(sorted(all_langs)) if all_langs else "多语种",
            "all_region_counts": sorted(all_regions.items(), key=lambda x: (-x[1], x[0])),
            "all_evidence_counts": [
                (st, all_evidence[st]) for st in EVIDENCE_STATUSES if all_evidence.get(st, 0) > 0
            ],
        },
    }


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    os.replace(tmp, path)


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(
        prog="build_site.py",
        description="Build Global Info Radar static portal data files (site/data/site_data.json & .js).",
    )
    parser.add_argument(
        "--out-dir",
        default=str(SITE_DATA_DIR),
        help="Target directory for site_data.json and site_data.js (default: site/data)",
    )
    args = parser.parse_args(argv)

    payload = build_site_data()
    json_str = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    # Safely escape </script> inside inline JS wrapper
    compact_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace(
        "</", "<\\/"
    )
    js_str = f"window.__RADAR_SITE_DATA__ = {compact_json};\n"

    out_dir = Path(args.out_dir)
    write_atomic(out_dir / "site_data.json", json_str)
    write_atomic(out_dir / "site_data.js", js_str)

    print(
        f"[OK] Built Global Info Radar site data -> {out_dir} "
        f"(editions={len(payload['editions'])}, events={len(payload['events'])}, "
        f"sources={len(payload['sources'])})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
