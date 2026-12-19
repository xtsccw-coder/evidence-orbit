#!/usr/bin/env python3
"""Global Info Radar — Visual Daily Newspaper HTML Renderer.

Deterministically converts an archived Morning Brief Markdown file
(`briefings/YYYY-MM-DD_morning_brief.md`) into a self-contained, responsive,
newspaper-style interactive HTML edition (`briefings/YYYY-MM-DD_daily.html`).

Zero third-party dependencies (Python 3 standard library only).
Zero network requests during execution.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
DEFAULT_EVENTS_JSON = REPO_ROOT / "data" / "events.json"

WEEKDAYS_ZH = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]

EVIDENCE_STATUSES = [
    "有原始依据",
    "多源支持",
    "单一来源",
    "存在争议",
    "尚未证实",
]


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def md_inline_to_html(text: str) -> str:
    """Safely render basic inline Markdown (links, bold, code) to HTML."""
    placeholders: list[str] = []

    def _stash(raw_html: str) -> str:
        idx = len(placeholders)
        placeholders.append(raw_html)
        return f"\x00PH{idx}\x00"

    def _repl_link(m: re.Match[str]) -> str:
        label = esc(m.group(1).strip())
        url = m.group(2).strip()
        if not re.match(r"^https?://", url, re.IGNORECASE):
            return esc(m.group(0))
        return _stash(
            f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer" class="ilink">{label}</a>'
        )

    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", _repl_link, text)

    def _repl_code(m: re.Match[str]) -> str:
        return _stash(f'<code class="icode">{esc(m.group(1))}</code>')

    s = re.sub(r"`([^`]+)`", _repl_code, s)

    def _repl_bold(m: re.Match[str]) -> str:
        return _stash(f'<strong class="font-semibold text-[var(--foreground)]">{esc(m.group(1))}</strong>')

    s = re.sub(r"\*\*([^*]+)\*\*", _repl_bold, s)

    s = esc(s)
    for idx in range(len(placeholders) - 1, -1, -1):
        s = s.replace(f"\x00PH{idx}\x00", placeholders[idx])
    return s


def extract_links(text: str) -> list[dict[str, str]]:
    return [
        {"label": m.group(1).strip(), "url": m.group(2).strip()}
        for m in re.finditer(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", text)
    ]


def extract_event_id(text: str) -> str:
    m = re.search(r"(EVT-\d{8}-\d{3,})", text)
    return m.group(1) if m else ""


def extract_evidence_status(text: str) -> str:
    for status in EVIDENCE_STATUSES:
        if status in text:
            return status
    return ""


def strip_md_syntax(text: str) -> str:
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"[`*_]", "", s).strip()


def load_events_map(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, list):
        return {}
    return {str(ev["event_id"]): ev for ev in data if isinstance(ev, dict) and ev.get("event_id")}


def parse_h3_blocks(section_text: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    matches = list(re.finditer(r"^###\s+(.+)$", section_text, re.MULTILINE))
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(section_text)
        raw_heading = m.group(1).strip()
        body = section_text[start:end].strip()

        num_match = re.match(r"^(\d+)[\.\、\s]+(.+)$", raw_heading)
        index_num = num_match.group(1) if num_match else str(i + 1)
        title_part = num_match.group(2).strip() if num_match else raw_heading

        event_id = extract_event_id(title_part) or extract_event_id(body)
        clean_title = re.sub(
            r"[（(]\s*(?:原\s*ID\s*[：:]\s*)?`?EVT-\d{8}-\d{3,}`?\s*[）)]\s*$",
            "",
            title_part,
        ).strip()

        blocks.append({"index": index_num, "title": clean_title, "event_id": event_id, "raw_body": body})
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


def parse_section_b(section_text: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line in section_text.splitlines():
        line = line.strip()
        m = re.match(r"^(\d+)[\.\、]\s+\*\*([^*]+)\*\*\s*(?:[（(]([^）)]+)[）)])?\s*[：:]\s*(.+)$", line)
        if not m:
            continue
        idx, title, meta_raw, rest = m.group(1), m.group(2).strip(), (m.group(3) or "").strip(), m.group(4).strip()
        event_id = extract_event_id(meta_raw) or extract_event_id(rest)
        evidence = extract_evidence_status(meta_raw) or extract_evidence_status(rest)

        region_str, date_str = "", ""
        for p in [strip_md_syntax(x) for x in re.split(r"[｜|]", meta_raw) if x.strip()]:
            if p.startswith("EVT-") or p in EVIDENCE_STATUSES:
                continue
            if re.search(r"\d{4}-\d{2}-\d{2}", p):
                date_str = p
            elif not region_str:
                region_str = p

        src_split = re.split(r"来源\s*[：:]\s*", rest, maxsplit=1)
        summary = src_split[0].strip()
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
    parsed = [
        {"index": blk["index"], "title": blk["title"], "lines": [ln.rstrip() for ln in blk["raw_body"].splitlines() if ln.strip()]}
        for blk in parse_h3_blocks(section_text)
    ]
    if not parsed and section_text.strip():
        parsed.append({"index": "1", "title": "覆盖与限制说明", "lines": [ln.rstrip() for ln in section_text.splitlines() if ln.strip()]})
    return parsed


def parse_briefing_markdown(md_text: str, briefing_path: Path) -> dict[str, Any]:
    doc_title = "全球信息雷达 · 每日早报"
    for ln in md_text.splitlines():
        if ln.startswith("# "):
            doc_title = ln[2:].strip()
            break

    date_match = re.search(r"(\d{4}-\d{2}-\d{2})", briefing_path.name) or re.search(r"(\d{4}-\d{2}-\d{2})", doc_title)
    edition_date = date_match.group(1) if date_match else dt.date.today().isoformat()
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

    alerts: list[str] = []
    for m in re.finditer(r"^>\s*(.+)$", preamble + "\n" + sections.get("meta", ""), re.MULTILINE):
        content = re.sub(r"^\[!(?:WARNING|CAUTION|IMPORTANT|ALERT)\]\s*", "", m.group(1).strip())
        if content:
            alerts.append(content)

    meta_items: list[tuple[str, str]] = []
    for ln in sections.get("meta", "").splitlines():
        m = re.match(r"^-\s+\*\*([^*]+?)\*\*\s*[：:]\s*(.+)$", ln.strip())
        if m:
            k, v = m.group(1).strip(), m.group(2).strip()
            meta_items.append((k, v))
            if ("健康" in k or "告警" in k) and any(tok in v for tok in ("异常", "超时", "失败", "停更", "滞后")) and "正常" not in v[:12]:
                alerts.append(f"{k}：{v}")

    tracking_items = []
    for blk in parse_h3_blocks(sections.get("tracking", "")):
        fields = parse_labeled_bullets(blk["raw_body"])
        src_text = "\n".join(fields.get("新增与关联来源", []) + fields.get("新来源", []) + fields.get("来源", []))
        tracking_items.append(
            {
                "index": blk["index"],
                "title": blk["title"],
                "event_id": blk["event_id"],
                "region_str": "",
                "evidence_status": extract_evidence_status(blk["raw_body"]),
                "updates": fields.get("最新进展与更正说明", []) or fields.get("最新进展", []) or [blk["raw_body"]],
                "sources": extract_links(src_text) or extract_links(blk["raw_body"]),
            }
        )

    section_a = []
    for blk in parse_h3_blocks(sections.get("A", "")):
        fields = parse_labeled_bullets(blk["raw_body"])
        meta_line = " ".join(fields.get("地区与日期", []) or fields.get("地区与时间", []))
        meta_parts = [p.strip(" `") for p in re.split(r"[｜|]", strip_md_syntax(meta_line)) if p.strip()]
        src_block = "\n".join(fields.get("已读原始来源", []) + fields.get("来源", []))
        note_m = re.search(r"[（(](注[：:][^）)]+)[）)]", src_block)
        section_a.append(
            {
                "index": blk["index"],
                "title": blk["title"],
                "event_id": blk["event_id"],
                "core_facts": " ".join(fields.get("核心事实", [])),
                "judgement": " ".join(fields.get("一句话价值判断", []) or fields.get("价值判断", [])),
                "region_str": meta_parts[0] if meta_parts else "",
                "date_str": meta_parts[1] if len(meta_parts) > 1 and re.search(r"\d{4}", meta_parts[1]) else "",
                "evidence_status": extract_evidence_status(blk["raw_body"]),
                "sources": extract_links(src_block) or extract_links(blk["raw_body"]),
                "source_note": note_m.group(1) if note_m else "",
            }
        )

    section_c = []
    for blk in parse_h3_blocks(sections.get("C", "")):
        fields = parse_labeled_bullets(blk["raw_body"])
        ev_heat = " ".join(fields.get("证据状态与热度", []))
        heat = re.split(r"[｜|]", ev_heat, maxsplit=1)[1].strip() if ("｜" in ev_heat or "|" in ev_heat) else "热度未知"
        src_block = "\n".join(fields.get("来源", []) + fields.get("已读原始来源", []))
        section_c.append(
            {
                "index": blk["index"],
                "title": blk["title"],
                "event_id": blk["event_id"],
                "whats_new": " ".join(fields.get("新在哪里", [])),
                "impact": " ".join(fields.get("潜在影响", [])),
                "limits": " ".join(fields.get("局限/限制与阅读深度", []) or fields.get("局限与阅读深度", [])),
                "evidence_status": extract_evidence_status(ev_heat or blk["raw_body"]),
                "heat": heat,
                "sources": extract_links(src_block) or extract_links(blk["raw_body"]),
            }
        )

    section_d = []
    for blk in parse_h3_blocks(sections.get("D", "")):
        fields = parse_labeled_bullets(blk["raw_body"])
        section_d.append(
            {
                "index": blk["index"],
                "title": blk["title"],
                "event_id": blk["event_id"],
                "background": " ".join(fields.get("背景", [])),
                "known_facts": " ".join(fields.get("已知事实", [])),
                "disputes": " ".join(fields.get("争议或缺失证据", [])),
                "watch_next": " ".join(fields.get("后续关注点", [])),
            }
        )

    return {
        "doc_title": doc_title,
        "edition_date": edition_date,
        "date_display": date_display,
        "meta_items": meta_items,
        "alerts": alerts,
        "tracking": tracking_items,
        "A": section_a,
        "B": parse_section_b(sections.get("B", "")),
        "C": section_c,
        "D": section_d,
        "E": parse_section_e(sections.get("E", "")),
    }


def ev_badge(status: str) -> str:
    if not status:
        return ""
    kind = {
        "有原始依据": "ev-ok",
        "多源支持": "ev-pri",
        "单一来源": "ev-neu",
        "存在争议": "ev-warn",
        "尚未证实": "ev-err",
    }.get(status, "ev-neu")
    return f'<span class="badge {kind}">{esc(status)}</span>'


def src_chips(sources: list[dict[str, str]]) -> str:
    if not sources:
        return ""
    chips = "".join(
        f'<a href="{esc(s["url"])}" target="_blank" rel="noopener noreferrer" class="src-chip">'
        f'<span class="truncate">{esc(s["label"])}</span><span class="shrink-0 opacity-70">↗</span></a>'
        for s in sources
    )
    return f'<div class="flex flex-wrap gap-1.5">{chips}</div>'


def render_e_lines(lines: list[str]) -> str:
    parts: list[str] = []
    in_list = False
    for raw in lines:
        stripped = raw.strip()
        is_sub = raw.startswith("  -") or raw.startswith("    -")
        is_bullet = stripped.startswith("- ") or bool(re.match(r"^\d+\.\s+", stripped))
        if is_bullet:
            if not in_list:
                parts.append('<ul class="space-y-1.5 text-xs leading-relaxed text-[var(--muted-foreground)]">')
                in_list = True
            content = re.sub(r"^(?:-\s+|\d+\.\s+)", "", stripped)
            cls = "flex items-start gap-2 pl-4" if is_sub else "flex items-start gap-2"
            dot = "◦" if is_sub else "•"
            parts.append(f'<li class="{cls}"><span class="text-[var(--primary)] shrink-0">{dot}</span><span class="min-w-0 break-words">{md_inline_to_html(content)}</span></li>')
        else:
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f'<p class="text-xs leading-relaxed text-[var(--muted-foreground)]">{md_inline_to_html(stripped)}</p>')
    if in_list:
        parts.append("</ul>")
    return "\n".join(parts)


def render_html(parsed: dict[str, Any], events_map: dict[str, dict[str, Any]]) -> str:
    shown_items = parsed["tracking"] + parsed["A"] + parsed["B"] + parsed["C"]
    unique_ids = list(dict.fromkeys(it["event_id"] for it in shown_items if it.get("event_id")))

    ai_count = non_ai_count = 0
    region_counts: dict[str, int] = {}
    evidence_counts: dict[str, int] = {}
    langs: set[str] = set()

    for it in shown_items:
        ev = events_map.get(it.get("event_id", ""))
        if ev:
            it["is_ai"] = bool(ev.get("is_ai", False))
            for r in ev.get("region", []):
                region_counts[str(r)] = region_counts.get(str(r), 0) + 1
            for s in ev.get("primary_sources", []):
                if isinstance(s, dict) and s.get("language"):
                    langs.add(str(s["language"]).upper())
            if not it.get("region_str") and ev.get("region"):
                it["region_str"] = " / ".join(str(r) for r in ev["region"])
            if not it.get("date_str") and ev.get("event_time"):
                it["date_str"] = str(ev["event_time"])
            if not it.get("evidence_status") and ev.get("evidence_status"):
                it["evidence_status"] = str(ev["evidence_status"])
        else:
            it["is_ai"] = it in parsed["C"]
            for r in re.split(r"[/、,，]", it.get("region_str", "")):
                if r.strip():
                    region_counts[r.strip()] = region_counts.get(r.strip(), 0) + 1

        if it.get("is_ai"):
            ai_count += 1
        else:
            non_ai_count += 1
        st = it.get("evidence_status", "")
        if st:
            evidence_counts[st] = evidence_counts.get(st, 0) + 1

    total_shown = len(shown_items)
    non_ai_pct = round((non_ai_count / total_shown) * 100, 1) if total_shown else 0.0
    sorted_regions = sorted(region_counts.items(), key=lambda x: (-x[1], x[0]))
    langs_str = " / ".join(sorted(langs)) if langs else "多语种"

    watermark_val = cutoff_val = window_val = ""
    for k, v in parsed["meta_items"]:
        if "水位线" in k:
            watermark_val = strip_md_syntax(v)
        elif "截止" in k or "生成" in k:
            cutoff_val = strip_md_syntax(v)
        elif "窗口" in k:
            window_val = strip_md_syntax(v)

    has_alerts = bool(parsed["alerts"])
    health_pill = (
        '<span class="badge ev-warn">● 巡检存在告警</span>'
        if has_alerts
        else '<span class="badge ev-ok">● 巡检状态正常</span>'
    )

    # Operational health alerts stay in compact header pill / Audit view, not newspaper body
    alert_banner = ""

    # 1-minute index
    idx_items = []
    for it in parsed["tracking"]:
        cid = it["event_id"] or f"track-{it['index']}"
        idx_items.append(
            f'<a href="#card-{esc(cid)}" class="idx-link"><span class="font-mono font-semibold text-[var(--warning)] shrink-0">[追踪]</span>'
            f'<span class="line-clamp-1">{md_inline_to_html(it["title"])}</span></a>'
        )
    for it in parsed["A"]:
        cid = it["event_id"] or f"a-{it['index']}"
        idx_items.append(
            f'<a href="#card-{esc(cid)}" class="idx-link"><span class="font-mono font-semibold text-[var(--primary)] shrink-0">A{esc(it["index"])}</span>'
            f'<span class="line-clamp-1">{md_inline_to_html(it["title"])}</span></a>'
        )
    for it in parsed["C"][:3]:
        cid = it["event_id"] or f"c-{it['index']}"
        idx_items.append(
            f'<a href="#card-{esc(cid)}" class="idx-link"><span class="font-mono font-semibold text-[var(--link)] shrink-0">C{esc(it["index"])}</span>'
            f'<span class="line-clamp-1">{md_inline_to_html(it["title"])}</span></a>'
        )
    index_block = ""
    if idx_items:
        index_block = (
            '<div class="subpanel p-3.5 space-y-2">'
            '<div class="flex items-center justify-between text-xs">'
            '<span class="font-semibold">一分钟头版导读</span>'
            f'<span class="font-mono muted">{esc(watermark_val[:25]) if watermark_val else esc(parsed["edition_date"])}</span></div>'
            f'<div class="grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-0.5">{"".join(idx_items)}</div></div>'
        )

    # Tracking
    tracking_sec = ""
    if parsed["tracking"]:
        cards = []
        for it in parsed["tracking"]:
            cid = it["event_id"] or f"track-{it['index']}"
            lis = "".join(
                f'<li class="flex items-start gap-2 text-sm leading-relaxed"><span class="text-[var(--warning)] shrink-0">▸</span><span>{md_inline_to_html(u)}</span></li>'
                for u in it["updates"]
            )
            cards.append(
                f'<article id="card-{esc(cid)}" data-filter-item="1" data-section="tracking" data-ai="{"ai" if it.get("is_ai") else "non-ai"}" '
                f'data-evidence="{esc(it["evidence_status"])}" class="pcard border-l-4 border-l-[var(--warning)] p-4 sm:p-5 space-y-3">'
                '<div class="flex flex-wrap items-center justify-between gap-2 text-xs">'
                f'<div class="flex flex-wrap items-center gap-2"><span class="font-mono font-semibold text-[var(--warning)]">既有事件追踪</span>'
                f'<span class="id-pill">{esc(it["event_id"])}</span><span class="muted">{esc(it["region_str"])}</span></div>'
                f'{ev_badge(it["evidence_status"])}</div>'
                f'<h3 class="font-serif text-base sm:text-lg font-bold leading-snug">{md_inline_to_html(it["title"])}</h3>'
                f'<ul class="space-y-2">{lis}</ul>'
                f'<div class="pt-2 border-t border-[var(--border)]">{src_chips(it["sources"])}</div></article>'
            )
        tracking_sec = (
            '<section data-section-group="tracking" class="space-y-3">'
            '<div class="sec-hd"><h2 class="sec-title"><span class="bar bg-[var(--warning)]"></span>既有事件追踪与更正</h2>'
            f'<span class="sec-kicker">CONTINUING · {len(parsed["tracking"])}</span></div>'
            f'<div class="space-y-3">{"".join(cards)}</div></section>'
        )

    # Section A
    sec_a = ""
    if parsed["A"]:
        cards = []
        for i, it in enumerate(parsed["A"]):
            cid = it["event_id"] or f"a-{it['index']}"
            lead = i == 0
            num = f"{int(it['index']):02d}" if str(it["index"]).isdigit() else esc(it["index"])
            kicker = '<span class="px-2 py-0.5 rounded bg-[var(--primary)] text-[var(--primary-foreground)] text-xs font-semibold">头版头条</span>' if lead else ""
            judge = (
                f'<div class="subpanel border-l-3 border-l-[var(--primary)] px-3 py-2 text-xs leading-relaxed">'
                f'<span class="font-semibold text-[var(--primary)]">价值判断：</span>{md_inline_to_html(it["judgement"])}</div>'
                if it.get("judgement")
                else ""
            )
            snote = f'<p class="text-xs muted">{esc(it["source_note"])}</p>' if it.get("source_note") else ""
            date_part = f' · {esc(it["date_str"])}' if it.get("date_str") else ""
            cards.append(
                f'<article id="card-{esc(cid)}" data-filter-item="1" data-section="A" data-ai="{"ai" if it.get("is_ai") else "non-ai"}" '
                f'data-evidence="{esc(it["evidence_status"])}" class="{"md:col-span-2 " if lead else ""}pcard flex flex-col justify-between p-4 sm:p-5 space-y-3">'
                '<div class="space-y-3">'
                '<div class="flex flex-wrap items-center justify-between gap-2 text-xs">'
                f'<div class="flex flex-wrap items-center gap-2"><span class="font-mono font-bold text-[var(--primary)]">{num}</span>{kicker}'
                f'<span class="muted">{esc(it["region_str"])}{date_part}</span></div>'
                f'<div class="flex flex-wrap items-center gap-1.5">{ev_badge(it["evidence_status"])}<span class="font-mono muted">{esc(it["event_id"])}</span></div></div>'
                f'<h3 class="font-serif {"text-xl sm:text-2xl" if lead else "text-base sm:text-lg"} font-bold leading-snug">{md_inline_to_html(it["title"])}</h3>'
                f'<p class="text-sm leading-relaxed opacity-95">{md_inline_to_html(it["core_facts"])}</p>{judge}</div>'
                f'<div class="pt-3 border-t border-[var(--border)] space-y-1.5">{src_chips(it["sources"])}{snote}</div></article>'
            )
        sec_a = (
            '<section data-section-group="A" class="space-y-3">'
            '<div class="sec-hd"><h2 class="sec-title"><span class="bar bg-[var(--primary)]"></span>A. 今天最值得知道的 5 件事</h2>'
            f'<span class="sec-kicker">FRONT PAGE · {len(parsed["A"])}</span></div>'
            f'<div class="grid grid-cols-1 md:grid-cols-2 gap-3.5">{"".join(cards)}</div></section>'
        )

    # Section B
    sec_b = ""
    if parsed["B"]:
        cards = []
        for it in parsed["B"]:
            cid = it["event_id"] or f"b-{it['index']}"
            ai_pill = '<span class="badge ev-pri">AI相关</span>' if it.get("is_ai") else ""
            date_part = f' · {esc(it["date_str"])}' if it.get("date_str") else ""
            cards.append(
                f'<article id="card-{esc(cid)}" data-filter-item="1" data-section="B" data-ai="{"ai" if it.get("is_ai") else "non-ai"}" '
                f'data-evidence="{esc(it["evidence_status"])}" class="pcard flex flex-col justify-between p-4 space-y-2.5">'
                '<div class="space-y-2">'
                f'<div class="flex flex-wrap items-center justify-between gap-1.5 text-xs">'
                f'<span class="muted font-medium">{esc(it["region_str"])}{date_part}</span>'
                f'<div class="flex items-center gap-1">{ai_pill}{ev_badge(it["evidence_status"])}</div></div>'
                f'<h3 class="font-serif text-sm sm:text-base font-bold leading-snug">{md_inline_to_html(it["title"])}</h3>'
                f'<p class="text-xs sm:text-sm leading-relaxed muted">{md_inline_to_html(it["summary"])}</p></div>'
                f'<div class="pt-2 border-t border-[var(--border)] flex flex-wrap items-center justify-between gap-2">{src_chips(it["sources"])}'
                f'<span class="font-mono text-xs muted">{esc(it["event_id"])}</span></div></article>'
            )
        sec_b = (
            '<section data-section-group="B" class="space-y-3">'
            '<div class="sec-hd"><h2 class="sec-title"><span class="bar bg-[var(--chart-2)]"></span>B. 世界边角料</h2>'
            f'<span class="sec-kicker">DISPATCHES · {len(parsed["B"])}</span></div>'
            f'<div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">{"".join(cards)}</div></section>'
        )

    # Section C
    sec_c = ""
    if parsed["C"]:
        cards = []
        for it in parsed["C"]:
            cid = it["event_id"] or f"c-{it['index']}"
            domain = '<span class="badge ev-pri">AI</span>' if it.get("is_ai") else '<span class="badge ev-neu">硬核科技</span>'
            cards.append(
                f'<article id="card-{esc(cid)}" data-filter-item="1" data-section="C" data-ai="{"ai" if it.get("is_ai") else "non-ai"}" '
                f'data-evidence="{esc(it["evidence_status"])}" class="pcard p-4 sm:p-5 space-y-3">'
                '<div class="flex flex-wrap items-center justify-between gap-2 text-xs">'
                f'<div class="flex flex-wrap items-center gap-1.5"><span class="font-mono font-bold text-[var(--link)]">C{esc(it["index"])}</span>{domain}{ev_badge(it["evidence_status"])}</div>'
                f'<div class="font-mono muted">{esc(it["heat"])} · {esc(it["event_id"])}</div></div>'
                f'<h3 class="font-serif text-base sm:text-lg font-bold leading-snug">{md_inline_to_html(it["title"])}</h3>'
                '<div class="grid grid-cols-1 md:grid-cols-3 gap-2.5">'
                f'<div class="subpanel p-3 space-y-1"><div class="text-xs font-semibold text-[var(--primary)]">新在哪里</div><p class="text-xs leading-relaxed">{md_inline_to_html(it["whats_new"])}</p></div>'
                f'<div class="subpanel p-3 space-y-1"><div class="text-xs font-semibold text-[var(--link)]">潜在影响</div><p class="text-xs leading-relaxed">{md_inline_to_html(it["impact"])}</p></div>'
                f'<div class="subpanel p-3 space-y-1"><div class="text-xs font-semibold text-[var(--warning)]">局限与阅读深度</div><p class="text-xs leading-relaxed">{md_inline_to_html(it["limits"])}</p></div>'
                '</div>'
                f'<div class="pt-2 border-t border-[var(--border)]">{src_chips(it["sources"])}</div></article>'
            )
        sec_c = (
            '<section data-section-group="C" class="space-y-3">'
            '<div class="sec-hd"><h2 class="sec-title"><span class="bar bg-[var(--link)]"></span>C. AI / 科技雷达</h2>'
            f'<span class="sec-kicker">AI &amp; TECH · {len(parsed["C"])}</span></div>'
            f'<div class="space-y-3">{"".join(cards)}</div></section>'
        )

    # Section D
    sec_d = ""
    if parsed["D"]:
        cards = []
        for it in parsed["D"]:
            ev = events_map.get(it["event_id"], {})
            ai_attr = "ai" if ev.get("is_ai") else "non-ai"
            ev_st = str(ev.get("evidence_status", ""))
            cards.append(
                f'<details open data-filter-item="1" data-section="D" data-ai="{ai_attr}" data-evidence="{esc(ev_st)}" '
                'class="deep-dive-card group pcard overflow-hidden">'
                '<summary class="cursor-pointer list-none px-4 sm:px-5 py-3.5 flex items-start justify-between gap-3 hover:bg-[var(--content)]/60">'
                '<div class="space-y-1 min-w-0">'
                f'<div class="flex flex-wrap items-center gap-2 text-xs"><span class="font-mono font-bold text-[var(--primary)]">深挖 0{esc(it["index"])}</span>'
                f'{ev_badge(ev_st)}<a href="#card-{esc(it["event_id"])}" class="font-mono text-[var(--link)] hover:underline">{esc(it["event_id"])} ↑</a></div>'
                f'<h3 class="font-serif text-base sm:text-lg font-bold leading-snug">{md_inline_to_html(it["title"])}</h3></div>'
                '<span class="shrink-0 text-xs font-mono muted pt-1 group-open:rotate-180 transition-transform">▼</span></summary>'
                '<div class="px-4 sm:px-5 pb-4 pt-3 border-t border-[var(--border)] grid grid-cols-1 sm:grid-cols-2 gap-2.5">'
                f'<div class="subpanel p-3 space-y-1"><div class="text-xs font-semibold muted">01 · 背景</div><p class="text-xs sm:text-sm leading-relaxed">{md_inline_to_html(it["background"])}</p></div>'
                f'<div class="subpanel p-3 space-y-1"><div class="text-xs font-semibold text-[var(--primary)]">02 · 已知事实</div><p class="text-xs sm:text-sm leading-relaxed">{md_inline_to_html(it["known_facts"])}</p></div>'
                f'<div class="subpanel p-3 space-y-1"><div class="text-xs font-semibold text-[var(--warning)]">03 · 争议或缺失证据</div><p class="text-xs sm:text-sm leading-relaxed">{md_inline_to_html(it["disputes"])}</p></div>'
                f'<div class="subpanel p-3 space-y-1"><div class="text-xs font-semibold text-[var(--success)]">04 · 后续关注点</div><p class="text-xs sm:text-sm leading-relaxed">{md_inline_to_html(it["watch_next"])}</p></div>'
                '</div></details>'
            )
        sec_d = (
            '<section data-section-group="D" class="space-y-3">'
            '<div class="sec-hd"><h2 class="sec-title"><span class="bar bg-[var(--chart-3)]"></span>D. 3 个值得深挖的事件</h2>'
            f'<div class="flex items-center gap-2"><span class="sec-kicker">DEEP DIVES · {len(parsed["D"])}</span>'
            '<button id="toggleDeepDives" type="button" class="pill-btn">全部收起</button></div></div>'
            f'<div class="space-y-3">{"".join(cards)}</div></section>'
        )

    # Section E
    max_reg = max((c for _, c in sorted_regions), default=1)
    reg_bars = ""
    if sorted_regions:
        b = "".join(
            f'<div class="space-y-1"><div class="flex justify-between text-xs"><span>{esc(r)}</span><span class="font-mono muted">{c}</span></div>'
            f'<div class="h-1.5 rounded-full bg-[var(--content)] overflow-hidden"><div class="h-full rounded-full bg-[var(--primary)]" style="width:{max(12, int(round(c/max_reg*100)))}%"></div></div></div>'
            for r, c in sorted_regions
        )
        reg_bars = (
            '<div class="pcard p-4 space-y-3"><div class="flex justify-between items-center">'
            '<h3 class="text-sm font-semibold">本期地区覆盖分布（事件关联频次）</h3>'
            f'<span class="text-xs font-mono muted">非 AI {non_ai_count} / AI {ai_count}</span></div>'
            f'<div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-x-6 gap-y-2.5">{b}</div></div>'
        )
    e_cards = "".join(
        f'<div class="pcard p-4 space-y-2"><h3 class="text-sm font-semibold">{esc(blk["index"])}. {md_inline_to_html(blk["title"])}</h3>'
        f'{render_e_lines(blk["lines"])}</div>'
        for blk in parsed["E"]
    )
    sec_e = (
        '<section data-section-group="E" class="space-y-3">'
        '<div class="sec-hd"><h2 class="sec-title"><span class="bar bg-[var(--muted-foreground)]"></span>E. 覆盖与限制（透明披露）</h2>'
        '<span class="sec-kicker">COLOPHON &amp; AUDIT</span></div>'
        f'{reg_bars}<div class="grid grid-cols-1 md:grid-cols-2 gap-3">{e_cards}</div></section>'
    )

    ev_btns = ['<button type="button" data-ev-filter="all" class="ev-btn pill-btn is-on">全部证据档</button>']
    for st in EVIDENCE_STATUSES:
        if evidence_counts.get(st, 0) > 0:
            ev_btns.append(f'<button type="button" data-ev-filter="{esc(st)}" class="ev-btn pill-btn">{esc(st)} ({evidence_counts[st]})</button>')

    tabs = [
        '<button type="button" data-sec-tab="all" class="sec-tab tab-btn is-on">全部板块</button>',
        f'<button type="button" data-sec-tab="tracking" class="sec-tab tab-btn">追踪更新 ({len(parsed["tracking"])})</button>' if parsed["tracking"] else "",
        f'<button type="button" data-sec-tab="A" class="sec-tab tab-btn">A. 头版 ({len(parsed["A"])})</button>' if parsed["A"] else "",
        f'<button type="button" data-sec-tab="B" class="sec-tab tab-btn">B. 边角料 ({len(parsed["B"])})</button>' if parsed["B"] else "",
        f'<button type="button" data-sec-tab="C" class="sec-tab tab-btn">C. AI/科技 ({len(parsed["C"])})</button>' if parsed["C"] else "",
        f'<button type="button" data-sec-tab="D" class="sec-tab tab-btn">D. 深挖 ({len(parsed["D"])})</button>' if parsed["D"] else "",
        '<button type="button" data-sec-tab="E" class="sec-tab tab-btn">E. 覆盖限制</button>',
    ]

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{esc(parsed["doc_title"])}</title>
<script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>
<style>
html{{scroll-behavior:smooth}}
.pcard{{border-radius:0.75rem;background:var(--card);border:1px solid var(--border)}}
.subpanel{{border-radius:0.5rem;background:var(--content);border:1px solid var(--border)}}
.muted{{color:var(--muted-foreground)}}
.masthead-rule{{border-top:3px double currentColor;border-bottom:1px solid currentColor;opacity:.25;height:6px}}
.border-l-3{{border-left-width:3px}}
.sec-hd{{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:0.5rem;border-bottom:1px solid var(--border);padding-bottom:0.5rem}}
.sec-title{{font-family:ui-serif,Georgia,Cambria,"Times New Roman",serif;font-size:1.15rem;font-weight:700;display:flex;align-items:center;gap:0.5rem}}
.bar{{display:inline-block;width:0.5rem;height:1.25rem;border-radius:2px}}
.sec-kicker{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:0.75rem;color:var(--muted-foreground)}}
.badge{{display:inline-flex;align-items:center;padding:0.125rem 0.5rem;border-radius:9999px;font-size:0.75rem;font-weight:500;border:1px solid var(--border)}}
.ev-ok{{color:var(--success);border-color:color-mix(in srgb,var(--success) 35%,transparent);background:color-mix(in srgb,var(--success) 12%,transparent)}}
.ev-pri{{color:var(--primary);border-color:color-mix(in srgb,var(--primary) 35%,transparent);background:color-mix(in srgb,var(--primary) 12%,transparent)}}
.ev-neu{{color:var(--muted-foreground);background:var(--content)}}
.ev-warn{{color:var(--warning);border-color:color-mix(in srgb,var(--warning) 40%,transparent);background:color-mix(in srgb,var(--warning) 14%,transparent)}}
.ev-err{{color:var(--error);border-color:color-mix(in srgb,var(--error) 35%,transparent);background:color-mix(in srgb,var(--error) 12%,transparent)}}
.id-pill{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;padding:0.125rem 0.375rem;border-radius:0.25rem;background:var(--content);border:1px solid var(--border);color:var(--muted-foreground)}}
.src-chip{{display:inline-flex;align-items:center;gap:0.25rem;padding:0.25rem 0.625rem;border-radius:0.375rem;font-size:0.75rem;background:var(--content);border:1px solid var(--border);color:var(--link);max-width:100%}}
.src-chip:hover{{border-color:var(--link)}}
.ilink{{color:var(--link);text-decoration:underline;text-underline-offset:2px;word-break:break-word}}
.icode{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:0.75rem;padding:0.0625rem 0.375rem;border-radius:0.25rem;background:var(--content);border:1px solid var(--border);color:var(--code-foreground)}}
.idx-link{{display:flex;align-items:baseline;gap:0.5rem;padding:0.25rem 0;font-size:0.75rem;color:var(--foreground)}}
.idx-link:hover{{color:var(--primary)}}
.tab-btn{{padding:0.375rem 0.75rem;border-radius:0.5rem;font-size:0.75rem;font-weight:500;background:var(--content);color:var(--muted-foreground)}}
.tab-btn:hover{{color:var(--foreground)}}
.pill-btn{{padding:0.25rem 0.625rem;border-radius:9999px;font-size:0.75rem;border:1px solid var(--border);background:var(--card);color:var(--muted-foreground)}}
.pill-btn:hover{{color:var(--foreground)}}
.tab-btn.is-on,.pill-btn.is-on{{background:var(--primary);color:var(--primary-foreground);border-color:var(--primary)}}
@media print{{.no-print{{display:none!important}}details{{break-inside:avoid}}}}
</style>
</head>
<body class="bg-[var(--background)] text-[var(--foreground)] antialiased m-0 p-0">
<div class="max-w-6xl mx-auto px-3 sm:px-6 py-4 sm:py-6 space-y-6">
<header class="pcard rounded-2xl p-4 sm:p-6 space-y-4">
<div class="flex flex-wrap items-center justify-between gap-2 text-xs muted font-mono">
<div class="flex flex-wrap items-center gap-2"><span class="font-semibold text-[var(--foreground)]">GLOBAL INFO RADAR</span><span>·</span><span>每日电子日报</span><span>·</span><span>{esc(parsed["date_display"])}</span></div>
<div class="flex flex-wrap items-center gap-2">{health_pill}<button type="button" onclick="window.print()" class="no-print pill-btn">打印 / PDF</button></div>
</div>
<div class="masthead-rule"></div>
<div class="flex flex-col md:flex-row md:items-end justify-between gap-4">
<div class="space-y-1.5">
<h1 class="font-serif text-2xl sm:text-4xl font-bold tracking-tight">全球信息雷达 · 每日早报</h1>
<p class="text-xs sm:text-sm muted leading-relaxed">{esc(cutoff_val or parsed["edition_date"])}{f' ｜ 覆盖窗口：{esc(window_val)}' if window_val else ''}</p>
</div>
<div class="grid grid-cols-2 sm:grid-cols-4 gap-2 shrink-0">
<div class="subpanel px-3 py-2 text-center"><div class="font-mono text-base sm:text-lg font-bold tabular-nums">{total_shown}</div><div class="text-xs muted">本期事件</div></div>
<div class="subpanel px-3 py-2 text-center"><div class="font-mono text-base sm:text-lg font-bold text-[var(--success)] tabular-nums">{non_ai_pct}%</div><div class="text-xs muted">非 AI 占比</div></div>
<div class="subpanel px-3 py-2 text-center"><div class="font-mono text-base sm:text-lg font-bold text-[var(--primary)] tabular-nums">{len(sorted_regions)}</div><div class="text-xs muted">覆盖区域</div></div>
<div class="subpanel px-3 py-2 text-center"><div class="font-mono text-xs sm:text-sm font-bold leading-7 truncate">{esc(langs_str)}</div><div class="text-xs muted">原始语种</div></div>
</div>
</div>
{index_block}
</header>
{alert_banner}
<nav class="no-print sticky top-0 z-20 pcard backdrop-blur p-2.5 sm:p-3 space-y-2.5">
<div class="flex items-center justify-between gap-2">
<div class="flex items-center gap-1.5 overflow-x-auto whitespace-nowrap pb-0.5 min-w-0">{"".join(tabs)}</div>
<button id="mobileFilterToggle" type="button" class="sm:hidden shrink-0 tab-btn">筛选</button>
</div>
<div id="filterPanel" class="hidden sm:flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[var(--border)]">
<div class="flex flex-wrap items-center gap-1.5">
<button type="button" data-ai-filter="all" class="ai-btn pill-btn is-on">全部题材</button>
<button type="button" data-ai-filter="non-ai" class="ai-btn pill-btn">仅非 AI ({non_ai_count})</button>
<button type="button" data-ai-filter="ai" class="ai-btn pill-btn">仅 AI ({ai_count})</button>
<span class="text-[var(--border)] mx-0.5">|</span>
{"".join(ev_btns)}
</div>
<div class="flex items-center gap-2 w-full sm:w-auto">
<input id="searchInput" type="search" placeholder="检索关键词 / 地区 / ID…" class="w-full sm:w-52 px-3 py-1 rounded-lg text-xs bg-[var(--content)] border border-[var(--border)] text-[var(--foreground)] placeholder:text-[var(--placeholder)] focus:outline-none focus:border-[var(--primary)]" />
<span id="matchCounter" class="text-xs font-mono muted shrink-0 tabular-nums"></span>
</div>
</div>
</nav>
<div id="emptyNotice" class="hidden pcard p-6 text-center text-sm muted">当前筛选条件下暂无匹配条目，请切换题材/证据档位或清空检索词。</div>
<main class="space-y-8">
{tracking_sec}
{sec_a}
{sec_b}
{sec_c}
{sec_d}
{sec_e}
</main>
<footer class="pt-4 border-t border-[var(--border)] flex flex-wrap items-center justify-between gap-2 text-xs muted">
<span>全球信息雷达 · 私人每日电子日报（严格只读出刊，不构成任何投资建议）</span>
<span class="font-mono">Edition {esc(parsed["edition_date"])} · {len(unique_ids)} unique IDs archived</span>
</footer>
</div>
<script>
(function(){{
  const state={{sec:"all",ai:"all",ev:"all",q:""}};
  const secTabs=[...document.querySelectorAll(".sec-tab")];
  const aiBtns=[...document.querySelectorAll(".ai-btn")];
  const evBtns=[...document.querySelectorAll(".ev-btn")];
  const items=[...document.querySelectorAll("[data-filter-item]")];
  const groups=[...document.querySelectorAll("[data-section-group]")];
  const searchInput=document.getElementById("searchInput");
  const matchCounter=document.getElementById("matchCounter");
  const emptyNotice=document.getElementById("emptyNotice");
  const mobileToggle=document.getElementById("mobileFilterToggle");
  const filterPanel=document.getElementById("filterPanel");
  const toggleDeepBtn=document.getElementById("toggleDeepDives");
  const markOn=(btns,attr,val)=>btns.forEach(b=>b.classList.toggle("is-on",b.getAttribute(attr)===val));
  function apply(){{
    const q=state.q.trim().toLowerCase();
    let vis=0;
    items.forEach(el=>{{
      const ok=(state.sec==="all"||el.dataset.section===state.sec)&&(state.ai==="all"||el.dataset.ai===state.ai)&&(state.ev==="all"||el.dataset.evidence===state.ev)&&(!q||(el.textContent||"").toLowerCase().includes(q));
      el.classList.toggle("hidden",!ok);
      if(ok)vis++;
    }});
    groups.forEach(g=>{{
      const s=g.dataset.sectionGroup;
      if(s==="E"){{g.classList.toggle("hidden",state.sec!=="all"&&state.sec!=="E");return;}}
      if(state.sec!=="all"&&s!==state.sec){{g.classList.add("hidden");return;}}
      g.classList.toggle("hidden",!g.querySelector("[data-filter-item]:not(.hidden)"));
    }});
    if(emptyNotice)emptyNotice.classList.toggle("hidden",!(items.length>0&&state.sec!=="E"&&vis===0));
    if(matchCounter)matchCounter.textContent=state.sec==="E"?"披露页":vis+" / "+items.length;
  }}
  secTabs.forEach(b=>b.addEventListener("click",()=>{{state.sec=b.dataset.secTab||"all";markOn(secTabs,"data-sec-tab",state.sec);apply();}}));
  aiBtns.forEach(b=>b.addEventListener("click",()=>{{state.ai=b.dataset.aiFilter||"all";markOn(aiBtns,"data-ai-filter",state.ai);apply();}}));
  evBtns.forEach(b=>b.addEventListener("click",()=>{{state.ev=b.dataset.evFilter||"all";markOn(evBtns,"data-ev-filter",state.ev);apply();}}));
  if(searchInput)searchInput.addEventListener("input",()=>{{state.q=searchInput.value||"";apply();}});
  if(mobileToggle&&filterPanel)mobileToggle.addEventListener("click",()=>{{filterPanel.classList.toggle("hidden");filterPanel.classList.toggle("flex");}});
  if(toggleDeepBtn){{let open=true;toggleDeepBtn.addEventListener("click",()=>{{open=!open;document.querySelectorAll(".deep-dive-card").forEach(d=>d.open=open);toggleDeepBtn.textContent=open?"全部收起":"全部展开";}});}}
  apply();
}})();
</script>
</body>
</html>
"""


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(prog="render_daily.py", description="Render Markdown morning brief into visual HTML daily newspaper.")
    parser.add_argument("--briefing", required=True, help="Path to briefings/YYYY-MM-DD_morning_brief.md")
    parser.add_argument("--out", required=True, help="Output path briefings/YYYY-MM-DD_daily.html")
    parser.add_argument("--events", default=str(DEFAULT_EVENTS_JSON), help="Optional path to data/events.json")
    args = parser.parse_args(argv)

    briefing_path = Path(args.briefing)
    if not briefing_path.exists():
        print(f"[ERR] Briefing markdown not found: {briefing_path}", file=sys.stderr)
        return 1

    parsed = parse_briefing_markdown(briefing_path.read_text(encoding="utf-8"), briefing_path)
    out_html = render_html(parsed, load_events_map(Path(args.events)))

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(out_path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(out_html)
    os.replace(tmp_path, out_path)

    print(
        f"[OK] Rendered daily HTML edition -> {out_path} "
        f"(tracking={len(parsed['tracking'])}, A={len(parsed['A'])}, B={len(parsed['B'])}, "
        f"C={len(parsed['C'])}, D={len(parsed['D'])}, E_blocks={len(parsed['E'])}, alerts={len(parsed['alerts'])})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
