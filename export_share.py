#!/usr/bin/env python3
"""Global Info Radar — Standalone Shareable Edition Exporter.

Generates clean, privacy-safe, 100% offline shareable newspaper files
(single-file responsive HTML or formatted Markdown) from `site/data/site_data.json`
(falling back to `build_site.build_site_data()` with zero network requests).

Pure Python 3.12 standard library only (zero third-party dependencies).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
SITE_DATA_JSON = REPO_ROOT / "site" / "data" / "site_data.json"
DEFAULT_EXPORTS_DIR = REPO_ROOT / "exports"

FOOTER_DISCLAIMER = "全球信息雷达 · 好友分享版离线电子报（仅供参考，不构成任何投资建议）"
ALLOWED_FORMATS = ("html", "md")
ALLOWED_THEMES = ("light", "dark")

EVIDENCE_BADGE_MAP: dict[str, tuple[str, str]] = {
    "有原始依据": ("badge-ok", "有原始依据"),
    "多源支持": ("badge-multi", "多源支持"),
    "单一来源": ("badge-single", "单一来源"),
    "存在争议": ("badge-warn", "存在争议"),
    "尚未证实": ("badge-err", "尚未证实"),
}

_EVT_PATTERN = re.compile(r"EVT-\d{8}-\d{3,}")
_EVT_ANY_PATTERN = re.compile(r"EVT-[A-Za-z0-9_-]*")
_LOCAL_PATH_PATTERN = re.compile(r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]|file:///)[^\s`'\"<>）)】]+")
_LOOPBACK_HOST_PATTERN = re.compile(r"^https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?(?:/|$)", re.IGNORECASE)


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def _is_safe_public_url(url: str) -> bool:
    u = str(url or "").strip()
    if not u:
        return False
    if not re.match(r"^https?://", u, re.IGNORECASE):
        return False
    if _LOOPBACK_HOST_PATTERN.match(u):
        return False
    return True


def _load_site_data(site_data_path: Path = SITE_DATA_JSON) -> dict[str, Any]:
    if site_data_path.is_file():
        try:
            loaded = json.loads(site_data_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("editions"), list):
                return loaded
        except Exception:
            pass

    repo_str = str(REPO_ROOT)
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)
    import build_site  # type: ignore[import-not-found]

    data = build_site.build_site_data()
    if not isinstance(data, dict) or not isinstance(data.get("editions"), list):
        raise RuntimeError("Failed to build valid site data.")
    return data


def _select_edition(site_data: dict[str, Any], edition_id: str | None = None) -> dict[str, Any]:
    editions = site_data.get("editions")
    if not isinstance(editions, list) or not editions:
        raise ValueError("No editions available in site data.")

    if not edition_id or not str(edition_id).strip():
        return editions[0]

    needle = str(edition_id).strip()
    needle_lower = needle.lower()

    for ed in editions:
        if not isinstance(ed, dict):
            continue
        if str(ed.get("id", "")).strip().lower() == needle_lower:
            return ed

    for ed in editions:
        if not isinstance(ed, dict):
            continue
        if str(ed.get("edition_date", "")).strip() == needle:
            return ed

    for ed in editions:
        if not isinstance(ed, dict):
            continue
        if str(ed.get("filename", "")).strip().lower() == needle_lower:
            return ed

    stripped_num = needle.lstrip("#0")
    if stripped_num.isdigit():
        for ed in editions:
            if not isinstance(ed, dict):
                continue
            if str(ed.get("issue_number", "")) == stripped_num:
                return ed

    raise ValueError(f"Edition not found: {needle}")


def _build_eid_friendly_map(ed: dict[str, Any]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    sections: list[tuple[str, str]] = [
        ("tracking", "追踪"),
        ("A", "要闻"),
        ("B", "边角料"),
        ("C", "科技"),
        ("D", "深挖"),
    ]
    for key, label in sections:
        items = ed.get(key)
        if not isinstance(items, list):
            continue
        for pos, item in enumerate(items, 1):
            if not isinstance(item, dict):
                continue
            eid = str(item.get("event_id") or "").strip()
            if eid and eid not in mapping:
                idx = str(item.get("index") or pos)
                mapping[eid] = f"{label} #{idx}"
    return mapping


def _sanitize_text(
    text: str,
    *,
    hide_event_ids: bool,
    eid_map: dict[str, str],
    omit_section_e_refs: bool = False,
) -> str:
    """Clean local path leaks and optionally strip internal event IDs gracefully."""
    s = str(text or "")
    s = _LOCAL_PATH_PATTERN.sub("", s)
    if omit_section_e_refs:
        s = re.sub(
            r"(?:披露|详见|见)于?文末[「『\"“]?E[\.\s、]*覆盖与限制[」』\"”]?",
            "记录于完整版覆盖说明",
            s,
        )
        s = re.sub(r"文末[「『\"“]?E[\.\s、]*覆盖与限制[」』\"”]?", "完整版覆盖说明", s)
        s = re.sub(r"[「『\"“]?E[\.\s、]*覆盖与限制[」』\"”]?", "完整版覆盖说明", s)
    if not hide_event_ids:
        return s

    # 1. Clean trailing or mid-sentence "，关联 `EVT-...`" clauses
    s = re.sub(r"[，,]\s*关联\s*`?EVT-\d{8}-\d{3,}`?", "", s)
    s = re.sub(r"关联\s*`?EVT-\d{8}-\d{3,}`?\s*[，,]?", "", s)

    # 2. Clean parenthesized "(原 ID：EVT-...)" or "（`EVT-...`）"
    s = re.sub(
        r"[（(]\s*(?:原\s*ID\s*[：:]\s*)?`?EVT-\d{8}-\d{3,}`?\s*[）)]",
        "",
        s,
    )

    # 3. Clean leading "`EVT-...`：" bullet prefixes
    s = re.sub(r"^\s*`?EVT-\d{8}-\d{3,}`?\s*[：:]\s*", "", s)

    # 4. Replace remaining inline event IDs with readable edition labels
    def _replace_eid(match: re.Match[str]) -> str:
        eid = match.group(1)
        return eid_map.get(eid, "相关条目")

    s = re.sub(r"`?(EVT-\d{8}-\d{3,})`?", _replace_eid, s)

    # 5. Final hard guarantee: strip any leftover event-id prefix tokens
    s = _EVT_ANY_PATTERN.sub("", s)

    # Tidy minor double punctuation left by clause removal
    s = re.sub(r"([，,；;])\s*([，,。；;])", r"\2", s)
    s = re.sub(r"（\s*）|\(\s*\)", "", s)
    s = re.sub(r" {2,}", " ", s)
    return s.strip()


def _md_inline_to_html(
    text: str,
    *,
    hide_event_ids: bool,
    eid_map: dict[str, str],
    omit_section_e_refs: bool = False,
) -> str:
    """Render safe inline Markdown (links, inline code, bold) to HTML."""
    clean = _sanitize_text(
        text,
        hide_event_ids=hide_event_ids,
        eid_map=eid_map,
        omit_section_e_refs=omit_section_e_refs,
    )
    placeholders: list[str] = []

    def _stash(fragment: str) -> str:
        idx = len(placeholders)
        placeholders.append(fragment)
        return f"\x00PH{idx}\x00"

    def _repl_link(m: re.Match[str]) -> str:
        label = _esc(m.group(1).strip())
        url = m.group(2).strip()
        if not _is_safe_public_url(url):
            return _stash(label)
        return _stash(
            f'<a class="inline-link" href="{_esc(url)}" target="_blank" rel="noopener noreferrer">{label}</a>'
        )

    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", _repl_link, clean)

    def _repl_code(m: re.Match[str]) -> str:
        code_body = m.group(1)
        return _stash(f'<code class="inline-code">{_esc(code_body)}</code>')

    s = re.sub(r"`([^`]+)`", _repl_code, s)

    def _repl_bold(m: re.Match[str]) -> str:
        return _stash(f"<strong>{_esc(m.group(1))}</strong>")

    s = re.sub(r"\*\*([^*]+)\*\*", _repl_bold, s)

    s = _esc(s)
    for idx in range(len(placeholders) - 1, -1, -1):
        s = s.replace(f"\x00PH{idx}\x00", placeholders[idx])
    return s


def _render_evidence_badge(status: str) -> str:
    st = str(status or "").strip()
    if not st:
        return ""
    css_cls, label = EVIDENCE_BADGE_MAP.get(st, ("badge-single", st))
    return f'<span class="badge {css_cls}">{_esc(label)}</span>'


def _render_sources_html(sources: Any) -> str:
    if not isinstance(sources, list):
        return ""
    links: list[str] = []
    for src in sources:
        if not isinstance(src, dict):
            continue
        url = str(src.get("url") or "").strip()
        label = str(src.get("label") or url).strip()
        if not _is_safe_public_url(url):
            continue
        links.append(
            f'<a class="source-chip" href="{_esc(url)}" target="_blank" '
            f'rel="noopener noreferrer">{_esc(label)}<span class="ext-arrow" aria-hidden="true">↗</span></a>'
        )
    if not links:
        return ""
    return '<div class="source-list">' + "".join(links) + "</div>"


def _render_id_badge(event_id: str, *, hide_event_ids: bool) -> str:
    if hide_event_ids:
        return ""
    eid = str(event_id or "").strip()
    if not eid:
        return ""
    return f'<span class="id-tag mono">{_esc(eid)}</span>'


def _format_issue_badge(ed: dict[str, Any]) -> str:
    num = ed.get("issue_number")
    if isinstance(num, int) and num > 0:
        return f"第 {num:02d} 期"
    return "分享特刊"


def _build_html_css() -> str:
    return """
:root,
html[data-theme="light"] {
  --bg-page: #f5f2eb;
  --bg-surface: #fcfbf8;
  --bg-subtle: #efece3;
  --bg-hover: #e8e3d6;
  --ink-primary: #181715;
  --ink-secondary: #57534e;
  --ink-muted: #78716c;
  --rule-hairline: #dfd9cd;
  --rule-strong: #292524;
  --accent: #9e2a1c;
  --accent-hover: #7f1d1d;
  --accent-soft: rgba(158, 42, 28, 0.08);
  --accent-ink: #ffffff;
  --link: #1d4e89;
  --link-soft: rgba(29, 78, 137, 0.09);
  --ok: #166534;
  --ok-soft: rgba(22, 101, 52, 0.11);
  --warn: #b45309;
  --warn-soft: rgba(180, 83, 9, 0.11);
  --warn-border: rgba(180, 83, 9, 0.36);
  --err: #b91c1c;
  --err-soft: rgba(185, 28, 28, 0.10);
  --shadow-sm: 0 1px 3px rgba(24, 23, 21, 0.06);
  --shadow-md: 0 6px 20px rgba(24, 23, 21, 0.07);
}

html[data-theme="dark"] {
  --bg-page: #131210;
  --bg-surface: #1b1a17;
  --bg-subtle: #24211d;
  --bg-hover: #2d2a24;
  --ink-primary: #f2efe9;
  --ink-secondary: #b8b1a7;
  --ink-muted: #8c857b;
  --rule-hairline: #312d27;
  --rule-strong: #d6d0c4;
  --accent: #df6b50;
  --accent-hover: #ea836b;
  --accent-soft: rgba(223, 107, 80, 0.15);
  --accent-ink: #131210;
  --link: #7cb3ec;
  --link-soft: rgba(124, 179, 236, 0.14);
  --ok: #4ade80;
  --ok-soft: rgba(74, 222, 128, 0.13);
  --warn: #f59e0b;
  --warn-soft: rgba(245, 158, 11, 0.14);
  --warn-border: rgba(245, 158, 11, 0.42);
  --err: #f87171;
  --err-soft: rgba(248, 113, 113, 0.14);
  --shadow-sm: 0 1px 3px rgba(0, 0, 0, 0.36);
  --shadow-md: 0 10px 26px rgba(0, 0, 0, 0.44);
}

*, *::before, *::after { box-sizing: border-box; }

html {
  font-size: 16px;
  scroll-behavior: smooth;
  -webkit-text-size-adjust: 100%;
}

body {
  margin: 0;
  padding: 0;
  background-color: var(--bg-page);
  color: var(--ink-primary);
  font-family: "PingFang SC", "Hiragino Sans GB", "Noto Sans SC", "Microsoft YaHei",
    -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 15px;
  line-height: 1.72;
  -webkit-font-smoothing: antialiased;
  min-height: 100vh;
}

.serif {
  font-family: "Noto Serif SC", "Source Han Serif SC", "Songti SC", "STSong",
    Georgia, Cambria, "Times New Roman", serif;
}

.mono {
  font-family: ui-monospace, "SFMono-Regular", Menlo, Monaco, Consolas, monospace;
  font-variant-numeric: tabular-nums;
}

a {
  color: var(--link);
  text-decoration: none;
}

a:hover {
  text-decoration: underline;
  text-underline-offset: 3px;
}

.shell {
  max-width: 1080px;
  margin: 0 auto;
  padding: 18px 18px 56px;
}

/* Masthead */
.masthead {
  background: var(--bg-surface);
  border: 1px solid var(--rule-hairline);
  border-radius: 12px;
  padding: 18px 24px 20px;
  box-shadow: var(--shadow-sm);
}

.masthead-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 14px;
  font-size: 12px;
  color: var(--ink-secondary);
}

.dateline {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
}

.brand-kicker {
  font-weight: 800;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--accent);
}

.issue-pill {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 700;
  font-size: 11px;
}

.sep { opacity: 0.4; }

.controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.btn {
  appearance: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  padding: 6px 12px;
  border-radius: 7px;
  border: 1px solid var(--rule-hairline);
  background: var(--bg-subtle);
  color: var(--ink-primary);
  font-family: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}

.btn:hover {
  background: var(--bg-hover);
  border-color: var(--ink-muted);
}

.double-rule {
  margin: 14px 0 16px;
  border-top: 3px double var(--rule-strong);
  border-bottom: 1px solid var(--rule-hairline);
  height: 6px;
  opacity: 0.72;
}

.masthead-hero {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px 24px;
}

.hero-text {
  flex: 1 1 320px;
  min-width: 0;
}

.masthead-title {
  margin: 0;
  font-size: clamp(1.65rem, 3.2vw, 2.35rem);
  font-weight: 800;
  letter-spacing: 0.02em;
  line-height: 1.2;
  color: var(--ink-primary);
}

.masthead-sub {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--ink-secondary);
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(76px, 1fr));
  gap: 8px;
  flex-shrink: 0;
}

.kpi-box {
  background: var(--bg-subtle);
  border: 1px solid var(--rule-hairline);
  border-radius: 8px;
  padding: 8px 10px;
  text-align: center;
}

.kpi-val {
  font-size: 16px;
  font-weight: 800;
  line-height: 1.3;
  color: var(--ink-primary);
}

.kpi-val.ok { color: var(--ok); }
.kpi-val.accent { color: var(--accent); }
.kpi-val.small { font-size: 12px; line-height: 1.75; }

.kpi-lbl {
  margin-top: 2px;
  font-size: 11px;
  color: var(--ink-secondary);
}

/* Friend / Editor Note Callout */
.friend-note {
  margin-top: 16px;
  background: var(--bg-surface);
  border: 1px solid var(--rule-hairline);
  border-left: 4px solid var(--accent);
  border-radius: 10px;
  padding: 14px 18px;
  box-shadow: var(--shadow-sm);
}

.friend-note-label {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--accent);
  margin-bottom: 5px;
}

.friend-note-body {
  margin: 0;
  font-size: 15px;
  line-height: 1.75;
  color: var(--ink-primary);
  overflow-wrap: anywhere;
}

/* Health Alerts Banner */
.alert-banner {
  margin-top: 16px;
  background: var(--warn-soft);
  border: 1px solid var(--warn-border);
  border-left: 4px solid var(--warn);
  border-radius: 10px;
  padding: 14px 18px;
}

.alert-title {
  margin: 0 0 6px;
  font-size: 13px;
  font-weight: 700;
  color: var(--warn);
}

.alert-list {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  color: var(--ink-primary);
}

.alert-list li {
  margin: 4px 0;
  overflow-wrap: anywhere;
}

/* Filter Tabs Bar */
.filter-bar {
  position: sticky;
  top: 8px;
  z-index: 20;
  margin-top: 18px;
  background: var(--bg-surface);
  border: 1px solid var(--rule-hairline);
  border-radius: 10px;
  padding: 7px 10px;
  box-shadow: var(--shadow-sm);
  display: flex;
  align-items: center;
  gap: 6px;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  scrollbar-width: none;
}

.filter-bar::-webkit-scrollbar { display: none; }

.filter-tab {
  appearance: none;
  flex: 0 0 auto;
  border: 1px solid transparent;
  background: transparent;
  color: var(--ink-secondary);
  padding: 6px 13px;
  border-radius: 7px;
  font-family: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 0.15s ease, color 0.15s ease;
}

.filter-tab:hover {
  background: var(--bg-subtle);
  color: var(--ink-primary);
}

.filter-tab.active {
  background: var(--ink-primary);
  color: var(--bg-surface);
}

.tab-count {
  display: inline-block;
  margin-left: 4px;
  font-size: 11px;
  opacity: 0.78;
}

/* Sections */
.content {
  margin-top: 22px;
  display: flex;
  flex-direction: column;
  gap: 28px;
}

.news-section.is-hidden {
  display: none;
}

.section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px 14px;
  padding-bottom: 8px;
  margin-bottom: 14px;
  border-bottom: 2px solid var(--rule-strong);
}

.section-title {
  margin: 0;
  font-size: 1.22rem;
  font-weight: 800;
  letter-spacing: 0.02em;
  color: var(--ink-primary);
}

.section-kicker {
  font-size: 12px;
  color: var(--ink-secondary);
}

/* Badges */
.meta-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  margin-bottom: 8px;
  font-size: 12px;
  color: var(--ink-secondary);
}

.idx-kicker {
  font-weight: 800;
  color: var(--accent);
  font-size: 12px;
  letter-spacing: 0.04em;
}

.badge {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 700;
  line-height: 1.55;
  white-space: nowrap;
}

.badge-ok { color: var(--ok); background: var(--ok-soft); }
.badge-multi { color: var(--link); background: var(--link-soft); }
.badge-single { color: var(--ink-secondary); background: var(--bg-subtle); border: 1px solid var(--rule-hairline); }
.badge-warn { color: var(--warn); background: var(--warn-soft); }
.badge-err { color: var(--err); background: var(--err-soft); }
.badge-ai { color: var(--accent); background: var(--accent-soft); }
.badge-track { color: var(--warn); background: var(--warn-soft); }

.id-tag {
  font-size: 11px;
  color: var(--ink-muted);
  background: var(--bg-subtle);
  border: 1px solid var(--rule-hairline);
  padding: 1px 6px;
  border-radius: 4px;
}

.meta-pill {
  color: var(--ink-secondary);
  font-size: 12px;
}

/* Section A Grid */
.grid-a {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.card {
  background: var(--bg-surface);
  border: 1px solid var(--rule-hairline);
  border-radius: 10px;
  padding: 18px 20px;
  box-shadow: var(--shadow-sm);
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}

.card-lead {
  grid-column: 1 / -1;
  border-top: 3px solid var(--accent);
  padding: 20px 24px;
}

.card-title {
  margin: 0;
  font-size: 1.12rem;
  font-weight: 800;
  line-height: 1.42;
  color: var(--ink-primary);
  overflow-wrap: anywhere;
}

.card-lead .card-title {
  font-size: 1.32rem;
}

.card-body {
  margin: 0;
  font-size: 14.5px;
  color: var(--ink-primary);
  line-height: 1.75;
  overflow-wrap: anywhere;
}

.judgement-box {
  background: var(--bg-subtle);
  border-left: 3px solid var(--accent);
  border-radius: 0 6px 6px 0;
  padding: 9px 13px;
  font-size: 13.5px;
  color: var(--ink-secondary);
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.judgement-label {
  font-weight: 700;
  color: var(--ink-primary);
  margin-right: 4px;
}

.source-list {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 2px;
}

.source-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 6px;
  background: var(--link-soft);
  color: var(--link);
  font-size: 12px;
  font-weight: 600;
  max-width: 100%;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.source-chip:hover {
  text-decoration: underline;
}

.ext-arrow {
  font-size: 11px;
  opacity: 0.75;
}

.source-note {
  margin: 0;
  font-size: 12px;
  color: var(--ink-muted);
}

/* Section B Compact Grid */
.grid-b {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.card-compact {
  background: var(--bg-surface);
  border: 1px solid var(--rule-hairline);
  border-radius: 9px;
  padding: 14px 16px;
  box-shadow: var(--shadow-sm);
  display: flex;
  flex-direction: column;
  gap: 7px;
  min-width: 0;
}

.card-compact .card-title {
  font-size: 1.02rem;
}

/* Section C Tech Radar */
.stack-list {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.tech-fields {
  display: grid;
  grid-template-columns: 1fr;
  gap: 8px;
}

.tech-field {
  background: var(--bg-subtle);
  border-radius: 7px;
  padding: 9px 12px;
  font-size: 14px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.field-lbl {
  font-weight: 700;
  color: var(--ink-primary);
  margin-right: 4px;
}

.heat-pill {
  display: inline-block;
  padding: 1px 8px;
  border-radius: 999px;
  background: var(--bg-subtle);
  border: 1px solid var(--rule-hairline);
  color: var(--ink-secondary);
  font-size: 11.5px;
}

/* Section D Deep Dives */
.deep-card {
  background: var(--bg-surface);
  border: 1px solid var(--rule-hairline);
  border-radius: 10px;
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}

.deep-summary {
  list-style: none;
  cursor: pointer;
  padding: 15px 20px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  background: var(--bg-subtle);
  border-bottom: 1px solid transparent;
}

.deep-summary::-webkit-details-marker { display: none; }

.deep-card[open] .deep-summary {
  border-bottom-color: var(--rule-hairline);
}

.deep-head-main {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 10px;
  min-width: 0;
  flex: 1 1 260px;
}

.deep-title {
  font-size: 1.06rem;
  font-weight: 800;
  color: var(--ink-primary);
  line-height: 1.4;
}

.deep-chevron {
  font-size: 12px;
  color: var(--ink-muted);
  transition: transform 0.16s ease;
}

.deep-card[open] .deep-chevron {
  transform: rotate(180deg);
}

.deep-grid {
  padding: 16px 20px 18px;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.deep-block {
  background: var(--bg-subtle);
  border: 1px solid var(--rule-hairline);
  border-radius: 8px;
  padding: 12px 14px;
  min-width: 0;
}

.deep-block-lbl {
  font-size: 12px;
  font-weight: 800;
  color: var(--accent);
  margin-bottom: 5px;
  letter-spacing: 0.04em;
}

.deep-block-text {
  margin: 0;
  font-size: 14px;
  line-height: 1.72;
  color: var(--ink-primary);
  overflow-wrap: anywhere;
}

/* Section E Coverage & Limits */
.ledger-box {
  background: var(--bg-surface);
  border: 1px solid var(--rule-hairline);
  border-radius: 10px;
  padding: 18px 22px;
  box-shadow: var(--shadow-sm);
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.ledger-group h3 {
  margin: 0 0 8px;
  font-size: 15px;
  font-weight: 800;
  color: var(--ink-primary);
}

.ledger-list {
  margin: 0;
  padding-left: 20px;
  font-size: 13.5px;
  color: var(--ink-secondary);
}

.ledger-list li {
  margin: 5px 0;
  overflow-wrap: anywhere;
}

.ledger-list li.sub-item {
  margin-left: 18px;
  list-style-type: circle;
}

/* Tracking Updates */
.update-list {
  margin: 0;
  padding-left: 18px;
  font-size: 14px;
  color: var(--ink-primary);
}

.update-list li {
  margin: 5px 0;
  overflow-wrap: anywhere;
}

/* Empty Section Notice */
.empty-note {
  background: var(--bg-surface);
  border: 1px dashed var(--rule-hairline);
  border-radius: 9px;
  padding: 18px 20px;
  text-align: center;
  font-size: 13.5px;
  color: var(--ink-muted);
}

.inline-code {
  font-family: ui-monospace, "SFMono-Regular", Menlo, Monaco, Consolas, monospace;
  font-size: 0.88em;
  background: var(--bg-subtle);
  border: 1px solid var(--rule-hairline);
  padding: 1px 5px;
  border-radius: 4px;
  overflow-wrap: anywhere;
}

.inline-link {
  color: var(--link);
  text-decoration: underline;
  text-underline-offset: 2px;
}

/* Footer */
.site-footer {
  margin-top: 40px;
  padding-top: 18px;
  border-top: 2px double var(--rule-hairline);
  text-align: center;
  color: var(--ink-secondary);
  font-size: 12.5px;
  line-height: 1.7;
}

.footer-main {
  font-weight: 700;
  color: var(--ink-primary);
}

.footer-sub {
  margin-top: 4px;
  font-size: 11.5px;
  color: var(--ink-muted);
}

/* Responsive (Tablet & Mobile / WeChat WebView) */
@media (max-width: 820px) {
  .kpi-strip {
    width: 100%;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .grid-a,
  .grid-b,
  .deep-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 560px) {
  .shell {
    padding: 12px 12px 44px;
  }
  .masthead {
    padding: 14px 15px 16px;
  }
  .card,
  .card-lead {
    padding: 15px 15px;
  }
  .deep-summary,
  .deep-grid {
    padding: 13px 14px;
  }
  .ledger-box {
    padding: 14px 15px;
  }
}

/* Print / PDF */
@media print {
  :root,
  html[data-theme="dark"],
  html[data-theme="light"] {
    --bg-page: #ffffff;
    --bg-surface: #ffffff;
    --bg-subtle: #f7f6f2;
    --ink-primary: #111111;
    --ink-secondary: #333333;
    --ink-muted: #555555;
    --rule-hairline: #d6d3cd;
    --rule-strong: #111111;
    --accent: #8b1e14;
    --link: #123c70;
  }
  body { background: #ffffff; font-size: 12.5px; }
  .shell { max-width: 100%; padding: 0; }
  .controls, .filter-bar, .deep-toggle-btn { display: none !important; }
  .news-section.is-hidden { display: block !important; }
  .news-section.is-empty { display: none !important; }
  .card, .card-compact, .deep-card, .ledger-box {
    box-shadow: none;
    break-inside: avoid;
    page-break-inside: avoid;
  }
}
""".strip()


def _build_html_js() -> str:
    return """
(function () {
  var root = document.documentElement;
  var themeBtn = document.getElementById("themeToggleBtn");
  var printBtn = document.getElementById("printBtn");
  var filterTabs = Array.prototype.slice.call(document.querySelectorAll(".filter-tab"));
  var sections = Array.prototype.slice.call(document.querySelectorAll(".news-section"));
  var deepToggleBtn = document.getElementById("deepToggleBtn");

  function syncThemeLabel() {
    if (!themeBtn) return;
    var isDark = root.getAttribute("data-theme") === "dark";
    themeBtn.textContent = isDark ? "☀ 浅色纸面" : "☾ 夜间阅读";
    themeBtn.setAttribute("aria-pressed", isDark ? "true" : "false");
  }

  if (themeBtn) {
    syncThemeLabel();
    themeBtn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      syncThemeLabel();
    });
  }

  if (printBtn) {
    printBtn.addEventListener("click", function () {
      var details = document.querySelectorAll("details.deep-card");
      for (var i = 0; i < details.length; i++) {
        details[i].setAttribute("open", "");
      }
      window.print();
    });
  }

  function applyFilter(target) {
    for (var i = 0; i < filterTabs.length; i++) {
      var tab = filterTabs[i];
      var active = tab.getAttribute("data-filter") === target;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    }
    for (var j = 0; j < sections.length; j++) {
      var sec = sections[j];
      var key = sec.getAttribute("data-section");
      var isEmpty = sec.getAttribute("data-empty") === "true";
      if (target === "all") {
        sec.classList.toggle("is-hidden", isEmpty);
      } else {
        sec.classList.toggle("is-hidden", key !== target);
      }
    }
  }

  for (var k = 0; k < filterTabs.length; k++) {
    filterTabs[k].addEventListener("click", function (ev) {
      var target = ev.currentTarget.getAttribute("data-filter") || "all";
      applyFilter(target);
    });
  }

  if (deepToggleBtn) {
    deepToggleBtn.addEventListener("click", function () {
      var cards = Array.prototype.slice.call(document.querySelectorAll("details.deep-card"));
      var anyClosed = cards.some(function (el) { return !el.open; });
      for (var i = 0; i < cards.length; i++) {
        cards[i].open = anyClosed;
      }
      deepToggleBtn.textContent = anyClosed ? "全部折叠" : "全部展开";
    });
  }

  applyFilter("all");
})();
""".strip()


def render_share_html(
    ed: dict[str, Any],
    *,
    include_section_e: bool = True,
    hide_event_ids: bool = True,
    default_theme: str = "light",
    custom_note: str = "",
) -> str:
    eid_map = _build_eid_friendly_map(ed)
    edition_date = str(ed.get("edition_date") or "").strip()
    date_display = str(ed.get("date_display") or edition_date).strip()
    doc_title = _sanitize_text(
        str(ed.get("doc_title") or f"全球信息雷达 · 每日早报（{edition_date}）"),
        hide_event_ids=hide_event_ids,
        eid_map=eid_map,
    )
    subtitle = _sanitize_text(
        str(ed.get("subtitle") or ""),
        hide_event_ids=hide_event_ids,
        eid_map=eid_map,
    )
    issue_badge = _format_issue_badge(ed)

    stats = ed.get("stats") if isinstance(ed.get("stats"), dict) else {}
    total_items = int(stats.get("total_items", 0) or 0)
    non_ai_pct = stats.get("non_ai_pct", 0.0)
    languages_display = str(stats.get("languages_display") or "多语种")
    region_counts = stats.get("region_counts") if isinstance(stats.get("region_counts"), list) else []

    alerts = [a for a in (ed.get("alerts") or []) if isinstance(a, str) and a.strip()]
    tracking_items = [x for x in (ed.get("tracking") or []) if isinstance(x, dict)]
    sec_a = [x for x in (ed.get("A") or []) if isinstance(x, dict)]
    sec_b = [x for x in (ed.get("B") or []) if isinstance(x, dict)]
    sec_c = [x for x in (ed.get("C") or []) if isinstance(x, dict)]
    sec_d = [x for x in (ed.get("D") or []) if isinstance(x, dict)]
    sec_e = [x for x in (ed.get("E") or []) if isinstance(x, dict)] if include_section_e else []

    # Friend note callout
    note_clean = _sanitize_text(custom_note.strip(), hide_event_ids=hide_event_ids, eid_map=eid_map)
    note_html = ""
    if note_clean:
        note_body = "<br />".join(_esc(line) for line in note_clean.splitlines())
        note_html = (
            '<section class="friend-note" aria-label="编者按与好友寄语">'
            '<div class="friend-note-label">编者按 · 好友寄语</div>'
            f'<p class="friend-note-body serif">{note_body}</p>'
            "</section>"
        )

    # Operational health alerts are intentionally excluded from friend-share editions
    alerts_html = ""

    # Filter tabs
    tab_specs: list[tuple[str, str, int | None]] = [("all", "全部", total_items)]
    if tracking_items:
        tab_specs.append(("tracking", "追踪更正", len(tracking_items)))
    tab_specs.extend(
        [
            ("A", "要闻", len(sec_a)),
            ("B", "边角料", len(sec_b)),
            ("C", "AI与科技", len(sec_c)),
            ("D", "深挖", len(sec_d)),
        ]
    )
    if include_section_e:
        tab_specs.append(("E", "覆盖说明", len(sec_e)))

    tabs_html_parts: list[str] = []
    for idx, (fkey, flabel, fcount) in enumerate(tab_specs):
        active_cls = " active" if idx == 0 else ""
        selected = "true" if idx == 0 else "false"
        count_html = f'<span class="tab-count mono">{fcount}</span>' if fcount is not None else ""
        tabs_html_parts.append(
            f'<button type="button" class="filter-tab{active_cls}" role="tab" '
            f'aria-selected="{selected}" data-filter="{fkey}">{_esc(flabel)}{count_html}</button>'
        )
    filter_bar_html = (
        '<nav class="filter-bar" role="tablist" aria-label="栏目筛选">'
        + "".join(tabs_html_parts)
        + "</nav>"
    )

    sections_html: list[str] = []

    # Tracking section
    if tracking_items:
        track_cards: list[str] = []
        for pos, item in enumerate(tracking_items, 1):
            idx_str = str(item.get("index") or pos)
            title = _sanitize_text(str(item.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            region = _sanitize_text(str(item.get("region_str") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            ev_badge = _render_evidence_badge(str(item.get("evidence_status") or ""))
            id_badge = _render_id_badge(str(item.get("event_id") or ""), hide_event_ids=hide_event_ids)
            updates = item.get("updates") if isinstance(item.get("updates"), list) else []
            updates_li = "".join(
                f"<li>{_md_inline_to_html(str(u), hide_event_ids=hide_event_ids, eid_map=eid_map)}</li>"
                for u in updates
                if str(u).strip()
            )
            sources_html = _render_sources_html(item.get("sources"))
            meta_pieces = [
                f'<span class="idx-kicker mono">TRK-{_esc(idx_str.zfill(2))}</span>',
                '<span class="badge badge-track">追踪更正</span>',
            ]
            if ev_badge:
                meta_pieces.append(ev_badge)
            if region:
                meta_pieces.append(f'<span class="meta-pill">{_esc(region)}</span>')
            if id_badge:
                meta_pieces.append(id_badge)
            track_cards.append(
                '<article class="card">'
                f'<div class="meta-row">{"".join(meta_pieces)}</div>'
                f'<h3 class="card-title serif">{_esc(title)}</h3>'
                f'<ul class="update-list">{updates_li}</ul>'
                f"{sources_html}"
                "</article>"
            )
        sections_html.append(
            '<section class="news-section" data-section="tracking" data-empty="false">'
            '<div class="section-head">'
            '<h2 class="section-title serif">重点事件追踪与更正</h2>'
            f'<span class="section-kicker">共 {len(tracking_items)} 条后续进展</span>'
            "</div>"
            f'<div class="stack-list">{"".join(track_cards)}</div>'
            "</section>"
        )

    # Section A
    if sec_a:
        a_cards: list[str] = []
        for pos, item in enumerate(sec_a, 1):
            idx_str = str(item.get("index") or pos)
            is_lead = pos == 1 and len(sec_a) != 2
            title = _sanitize_text(str(item.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            facts = _md_inline_to_html(str(item.get("core_facts") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            judgement = _md_inline_to_html(str(item.get("judgement") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            region = _sanitize_text(str(item.get("region_str") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            date_str = str(item.get("date_str") or "").strip()
            ev_badge = _render_evidence_badge(str(item.get("evidence_status") or ""))
            id_badge = _render_id_badge(str(item.get("event_id") or ""), hide_event_ids=hide_event_ids)
            sources_html = _render_sources_html(item.get("sources"))
            source_note = _sanitize_text(str(item.get("source_note") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)

            meta_pieces = [f'<span class="idx-kicker mono">A-{_esc(idx_str.zfill(2))}</span>']
            if ev_badge:
                meta_pieces.append(ev_badge)
            if item.get("is_ai"):
                meta_pieces.append('<span class="badge badge-ai">AI / 科技</span>')
            if region:
                meta_pieces.append(f'<span class="meta-pill">{_esc(region)}</span>')
            if date_str:
                meta_pieces.append(f'<span class="meta-pill mono">{_esc(date_str)}</span>')
            if id_badge:
                meta_pieces.append(id_badge)

            judgement_html = (
                f'<div class="judgement-box"><span class="judgement-label">价值判断：</span>{judgement}</div>'
                if judgement
                else ""
            )
            note_p = f'<p class="source-note">{_esc(source_note)}</p>' if source_note else ""
            card_cls = "card card-lead" if is_lead else "card"
            a_cards.append(
                f'<article class="{card_cls}">'
                f'<div class="meta-row">{"".join(meta_pieces)}</div>'
                f'<h3 class="card-title serif">{_esc(title)}</h3>'
                f'<p class="card-body">{facts}</p>'
                f"{judgement_html}"
                f"{sources_html}"
                f"{note_p}"
                "</article>"
            )
        sections_html.append(
            '<section class="news-section" data-section="A" data-empty="false">'
            '<div class="section-head">'
            '<h2 class="section-title serif">A. 今日最值得知道的要闻</h2>'
            f'<span class="section-kicker">共 {len(sec_a)} 条核心要闻</span>'
            "</div>"
            f'<div class="grid-a">{"".join(a_cards)}</div>'
            "</section>"
        )
    else:
        sections_html.append(
            '<section class="news-section is-empty is-hidden" data-section="A" data-empty="true">'
            '<div class="section-head"><h2 class="section-title serif">A. 今日最值得知道的要闻</h2></div>'
            '<div class="empty-note">本期该栏目暂无新增条目。</div>'
            "</section>"
        )

    # Section B
    if sec_b:
        b_cards: list[str] = []
        for pos, item in enumerate(sec_b, 1):
            idx_str = str(item.get("index") or pos)
            title = _sanitize_text(str(item.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            summary = _md_inline_to_html(str(item.get("summary") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            region = _sanitize_text(str(item.get("region_str") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            date_str = str(item.get("date_str") or "").strip()
            ev_badge = _render_evidence_badge(str(item.get("evidence_status") or ""))
            id_badge = _render_id_badge(str(item.get("event_id") or ""), hide_event_ids=hide_event_ids)
            sources_html = _render_sources_html(item.get("sources"))

            meta_pieces = [f'<span class="idx-kicker mono">B-{_esc(idx_str.zfill(2))}</span>']
            if ev_badge:
                meta_pieces.append(ev_badge)
            if item.get("is_ai"):
                meta_pieces.append('<span class="badge badge-ai">AI / 科技</span>')
            if region:
                meta_pieces.append(f'<span class="meta-pill">{_esc(region)}</span>')
            if date_str:
                meta_pieces.append(f'<span class="meta-pill mono">{_esc(date_str)}</span>')
            if id_badge:
                meta_pieces.append(id_badge)

            b_cards.append(
                '<article class="card-compact">'
                f'<div class="meta-row">{"".join(meta_pieces)}</div>'
                f'<h3 class="card-title serif">{_esc(title)}</h3>'
                f'<p class="card-body">{summary}</p>'
                f"{sources_html}"
                "</article>"
            )
        sections_html.append(
            '<section class="news-section" data-section="B" data-empty="false">'
            '<div class="section-head">'
            '<h2 class="section-title serif">B. 值得留意的边角料与小故事</h2>'
            f'<span class="section-kicker">共 {len(sec_b)} 条速览</span>'
            "</div>"
            f'<div class="grid-b">{"".join(b_cards)}</div>'
            "</section>"
        )
    else:
        sections_html.append(
            '<section class="news-section is-empty is-hidden" data-section="B" data-empty="true">'
            '<div class="section-head"><h2 class="section-title serif">B. 值得留意的边角料与小故事</h2></div>'
            '<div class="empty-note">本期该栏目暂无新增条目。</div>'
            "</section>"
        )

    # Section C
    if sec_c:
        c_cards: list[str] = []
        for pos, item in enumerate(sec_c, 1):
            idx_str = str(item.get("index") or pos)
            title = _sanitize_text(str(item.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            whats_new = _md_inline_to_html(str(item.get("whats_new") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            impact = _md_inline_to_html(str(item.get("impact") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            limits = _md_inline_to_html(str(item.get("limits") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            region = _sanitize_text(str(item.get("region_str") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            heat = _sanitize_text(str(item.get("heat") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            ev_badge = _render_evidence_badge(str(item.get("evidence_status") or ""))
            id_badge = _render_id_badge(str(item.get("event_id") or ""), hide_event_ids=hide_event_ids)
            sources_html = _render_sources_html(item.get("sources"))

            meta_pieces = [f'<span class="idx-kicker mono">C-{_esc(idx_str.zfill(2))}</span>']
            if ev_badge:
                meta_pieces.append(ev_badge)
            if region:
                meta_pieces.append(f'<span class="meta-pill">{_esc(region)}</span>')
            if heat and heat != "热度未知":
                meta_pieces.append(f'<span class="heat-pill">{_esc(heat)}</span>')
            if id_badge:
                meta_pieces.append(id_badge)

            fields_parts: list[str] = []
            if whats_new:
                fields_parts.append(f'<div class="tech-field"><span class="field-lbl">新在哪里：</span>{whats_new}</div>')
            if impact:
                fields_parts.append(f'<div class="tech-field"><span class="field-lbl">潜在影响：</span>{impact}</div>')
            if limits:
                fields_parts.append(f'<div class="tech-field"><span class="field-lbl">局限与阅读深度：</span>{limits}</div>')

            c_cards.append(
                '<article class="card">'
                f'<div class="meta-row">{"".join(meta_pieces)}</div>'
                f'<h3 class="card-title serif">{_esc(title)}</h3>'
                f'<div class="tech-fields">{"".join(fields_parts)}</div>'
                f"{sources_html}"
                "</article>"
            )
        sections_html.append(
            '<section class="news-section" data-section="C" data-empty="false">'
            '<div class="section-head">'
            '<h2 class="section-title serif">C. AI 与科技雷达</h2>'
            f'<span class="section-kicker">共 {len(sec_c)} 条前沿追踪</span>'
            "</div>"
            f'<div class="stack-list">{"".join(c_cards)}</div>'
            "</section>"
        )
    else:
        sections_html.append(
            '<section class="news-section is-empty is-hidden" data-section="C" data-empty="true">'
            '<div class="section-head"><h2 class="section-title serif">C. AI 与科技雷达</h2></div>'
            '<div class="empty-note">本期 AI 与科技板块暂无新增条目。</div>'
            "</section>"
        )

    # Section D
    if sec_d:
        d_cards: list[str] = []
        for pos, item in enumerate(sec_d, 1):
            idx_str = str(item.get("index") or pos)
            title = _sanitize_text(str(item.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            ev_badge = _render_evidence_badge(str(item.get("evidence_status") or ""))
            id_badge = _render_id_badge(str(item.get("event_id") or ""), hide_event_ids=hide_event_ids)

            quads = [
                ("背景脉络", str(item.get("background") or "")),
                ("已知事实", str(item.get("known_facts") or "")),
                ("争议与证据缺口", str(item.get("disputes") or "")),
                ("后续关注点", str(item.get("watch_next") or "")),
            ]
            quad_html = "".join(
                '<div class="deep-block">'
                f'<div class="deep-block-lbl">{_esc(qlbl)}</div>'
                f'<p class="deep-block-text">{_md_inline_to_html(qval, hide_event_ids=hide_event_ids, eid_map=eid_map)}</p>'
                "</div>"
                for qlbl, qval in quads
                if qval.strip()
            )
            head_badges = [f'<span class="idx-kicker mono">深挖 {_esc(idx_str.zfill(2))}</span>']
            if ev_badge:
                head_badges.append(ev_badge)
            if id_badge:
                head_badges.append(id_badge)
            d_cards.append(
                '<details class="deep-card" open>'
                '<summary class="deep-summary">'
                '<div class="deep-head-main">'
                f'{"".join(head_badges)}'
                f'<span class="deep-title serif">{_esc(title)}</span>'
                "</div>"
                '<span class="deep-chevron" aria-hidden="true">▼</span>'
                "</summary>"
                f'<div class="deep-grid">{quad_html}</div>'
                "</details>"
            )
        sections_html.append(
            '<section class="news-section" data-section="D" data-empty="false">'
            '<div class="section-head">'
            '<h2 class="section-title serif">D. 今日深挖与背景核查</h2>'
            '<div class="controls">'
            f'<span class="section-kicker">共 {len(sec_d)} 篇深度背景</span>'
            '<button type="button" id="deepToggleBtn" class="btn deep-toggle-btn">全部折叠</button>'
            "</div>"
            "</div>"
            f'<div class="stack-list">{"".join(d_cards)}</div>'
            "</section>"
        )
    else:
        sections_html.append(
            '<section class="news-section is-empty is-hidden" data-section="D" data-empty="true">'
            '<div class="section-head"><h2 class="section-title serif">D. 今日深挖与背景核查</h2></div>'
            '<div class="empty-note">本期暂无深挖专题。</div>'
            "</section>"
        )

    # Section E (optional)
    if include_section_e:
        if sec_e:
            e_groups: list[str] = []
            for pos, grp in enumerate(sec_e, 1):
                g_idx = str(grp.get("index") or pos)
                g_title = _sanitize_text(str(grp.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
                items = grp.get("items") if isinstance(grp.get("items"), list) else []
                lis: list[str] = []
                for entry in items:
                    if not isinstance(entry, dict):
                        continue
                    txt = str(entry.get("text") or "").strip()
                    if not txt:
                        continue
                    sub_cls = ' class="sub-item"' if entry.get("sub") else ""
                    rendered = _md_inline_to_html(txt, hide_event_ids=hide_event_ids, eid_map=eid_map)
                    if rendered:
                        lis.append(f"<li{sub_cls}>{rendered}</li>")
                if lis:
                    e_groups.append(
                        '<div class="ledger-group">'
                        f"<h3>{_esc(g_idx)}. {_esc(g_title)}</h3>"
                        f'<ul class="ledger-list">{"".join(lis)}</ul>'
                        "</div>"
                    )
            sections_html.append(
                '<section class="news-section" data-section="E" data-empty="false">'
                '<div class="section-head">'
                '<h2 class="section-title serif">E. 覆盖与限制</h2>'
                '<span class="section-kicker">信源覆盖边界与阅读深度披露</span>'
                "</div>"
                f'<div class="ledger-box">{"".join(e_groups)}</div>'
                "</section>"
            )
        else:
            sections_html.append(
                '<section class="news-section is-empty is-hidden" data-section="E" data-empty="true">'
                '<div class="section-head"><h2 class="section-title serif">E. 覆盖与限制</h2></div>'
                '<div class="empty-note">本期暂无覆盖说明记录。</div>'
                "</section>"
            )

    css_code = _build_html_css()
    js_code = _build_html_js()
    page_title = f"全球信息雷达 · {edition_date} 分享版"
    subtitle_html = f'<p class="masthead-sub">{_esc(subtitle)}</p>' if subtitle else ""

    return (
        "<!DOCTYPE html>\n"
        f'<html lang="zh-CN" data-theme="{_esc(default_theme)}">\n'
        "<head>\n"
        '  <meta charset="utf-8" />\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n'
        '  <meta name="robots" content="noindex, nofollow, noarchive" />\n'
        '  <meta name="color-scheme" content="light dark" />\n'
        f"  <title>{_esc(page_title)}</title>\n"
        f"  <style>\n{css_code}\n  </style>\n"
        "</head>\n"
        "<body>\n"
        '  <div class="shell">\n'
        '    <header class="masthead">\n'
        '      <div class="masthead-top">\n'
        '        <div class="dateline">\n'
        '          <span class="brand-kicker">GLOBAL INFO RADAR · 分享版</span>\n'
        f'          <span class="issue-pill">{_esc(issue_badge)}</span>\n'
        '          <span class="sep">·</span>\n'
        f"          <span>{_esc(date_display)}</span>\n"
        '          <span class="sep">·</span>\n'
        f'          <span class="mono">{_esc(edition_date)}</span>\n'
        "        </div>\n"
        '        <div class="controls">\n'
        '          <button type="button" id="themeToggleBtn" class="btn">☾ 夜间阅读</button>\n'
        '          <button type="button" id="printBtn" class="btn">🖨 打印 / 存 PDF</button>\n'
        "        </div>\n"
        "      </div>\n"
        '      <div class="double-rule" aria-hidden="true"></div>\n'
        '      <div class="masthead-hero">\n'
        '        <div class="hero-text">\n'
        f'          <h1 class="masthead-title serif">{_esc(doc_title)}</h1>\n'
        f"          {subtitle_html}\n"
        "        </div>\n"
        '        <div class="kpi-strip" aria-label="本期概览指标">\n'
        '          <div class="kpi-box">\n'
        f'            <div class="kpi-val mono">{total_items}</div>\n'
        '            <div class="kpi-lbl">本期事件</div>\n'
        "          </div>\n"
        '          <div class="kpi-box">\n'
        f'            <div class="kpi-val ok mono">{_esc(f"{non_ai_pct}%")}</div>\n'
        '            <div class="kpi-lbl">非 AI 占比</div>\n'
        "          </div>\n"
        '          <div class="kpi-box">\n'
        f'            <div class="kpi-val small mono">{_esc(languages_display)}</div>\n'
        '            <div class="kpi-lbl">来源语种</div>\n'
        "          </div>\n"
        '          <div class="kpi-box">\n'
        f'            <div class="kpi-val accent mono">{len(region_counts)}</div>\n'
        '            <div class="kpi-lbl">覆盖地区</div>\n'
        "          </div>\n"
        "        </div>\n"
        "      </div>\n"
        "    </header>\n"
        f"    {note_html}\n"
        f"    {alerts_html}\n"
        f"    {filter_bar_html}\n"
        '    <main class="content">\n'
        + "\n".join(sections_html)
        + "\n    </main>\n"
        '    <footer class="site-footer">\n'
        f'      <div class="footer-main">{_esc(FOOTER_DISCLAIMER)}</div>\n'
        f'      <div class="footer-sub">期号 {_esc(issue_badge)} · 发行日期 {_esc(edition_date)} · 独立离线单页文档，可直接分享阅读</div>\n'
        "    </footer>\n"
        "  </div>\n"
        f"  <script>\n{js_code}\n  </script>\n"
        "</body>\n"
        "</html>\n"
    )


def _format_md_sources(sources: Any) -> str:
    if not isinstance(sources, list):
        return ""
    parts: list[str] = []
    for src in sources:
        if not isinstance(src, dict):
            continue
        url = str(src.get("url") or "").strip()
        label = str(src.get("label") or url).strip()
        if not _is_safe_public_url(url):
            continue
        safe_label = label.replace("[", "［").replace("]", "］")
        parts.append(f"[{safe_label}]({url})")
    return " ｜ ".join(parts)


def render_share_markdown(
    ed: dict[str, Any],
    *,
    include_section_e: bool = True,
    hide_event_ids: bool = True,
    custom_note: str = "",
) -> str:
    eid_map = _build_eid_friendly_map(ed)
    edition_date = str(ed.get("edition_date") or "").strip()
    date_display = str(ed.get("date_display") or edition_date).strip()
    issue_badge = _format_issue_badge(ed)
    doc_title = _sanitize_text(
        str(ed.get("doc_title") or f"全球信息雷达 · 每日早报（{edition_date}）"),
        hide_event_ids=hide_event_ids,
        eid_map=eid_map,
    )
    subtitle = _sanitize_text(
        str(ed.get("subtitle") or ""),
        hide_event_ids=hide_event_ids,
        eid_map=eid_map,
    )

    stats = ed.get("stats") if isinstance(ed.get("stats"), dict) else {}
    total_items = int(stats.get("total_items", 0) or 0)
    non_ai_pct = stats.get("non_ai_pct", 0.0)
    languages_display = str(stats.get("languages_display") or "多语种")
    region_counts = stats.get("region_counts") if isinstance(stats.get("region_counts"), list) else []

    lines: list[str] = [
        f"# {doc_title}（分享版）",
        "",
        f"- **期次与日期**：{issue_badge} ｜ {date_display}（{edition_date}）",
        f"- **本期概览**：共 {total_items} 条事件 ｜ 非 AI 占比 {non_ai_pct}% ｜ 来源语种 {languages_display} ｜ 覆盖 {len(region_counts)} 个地区",
    ]
    if subtitle:
        lines.append(f"- **覆盖说明**：{subtitle}")
    lines.append("")

    note_clean = _sanitize_text(custom_note.strip(), hide_event_ids=hide_event_ids, eid_map=eid_map)
    if note_clean:
        lines.append("> **编者按 · 好友寄语**")
        lines.append(">")
        for nline in note_clean.splitlines():
            lines.append(f"> {nline}")
        lines.append("")

    # Operational health alerts are intentionally excluded from friend-share Markdown

    def _id_suffix(eid: str) -> str:
        if hide_event_ids or not eid:
            return ""
        return f"（`{eid}`）"

    # Tracking
    tracking_items = [x for x in (ed.get("tracking") or []) if isinstance(x, dict)]
    if tracking_items:
        lines.append("## 重点事件追踪与更正")
        lines.append("")
        for pos, item in enumerate(tracking_items, 1):
            idx = str(item.get("index") or pos)
            title = _sanitize_text(str(item.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            eid = str(item.get("event_id") or "").strip()
            lines.append(f"### {idx}. {title}{_id_suffix(eid)}")
            meta_bits = [
                b
                for b in (
                    str(item.get("region_str") or "").strip(),
                    str(item.get("evidence_status") or "").strip(),
                )
                if b
            ]
            if meta_bits:
                lines.append(f"- **标签**：{' ｜ '.join(meta_bits)}")
            updates = item.get("updates") if isinstance(item.get("updates"), list) else []
            for upd in updates:
                u_clean = _sanitize_text(str(upd), hide_event_ids=hide_event_ids, eid_map=eid_map)
                if u_clean:
                    lines.append(f"- {u_clean}")
            src_str = _format_md_sources(item.get("sources"))
            if src_str:
                lines.append(f"- **参考来源**：{src_str}")
            lines.append("")

    # Section A
    sec_a = [x for x in (ed.get("A") or []) if isinstance(x, dict)]
    if sec_a:
        lines.append("## A. 今日最值得知道的要闻")
        lines.append("")
        for pos, item in enumerate(sec_a, 1):
            idx = str(item.get("index") or pos)
            title = _sanitize_text(str(item.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            eid = str(item.get("event_id") or "").strip()
            lines.append(f"### {idx}. {title}{_id_suffix(eid)}")
            meta_bits = [
                b
                for b in (
                    _sanitize_text(str(item.get("region_str") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map),
                    str(item.get("date_str") or "").strip(),
                    str(item.get("evidence_status") or "").strip(),
                )
                if b
            ]
            if meta_bits:
                lines.append(f"- **地区 / 日期 / 证据状态**：{' ｜ '.join(meta_bits)}")
            facts = _sanitize_text(str(item.get("core_facts") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            if facts:
                lines.append(f"- **核心事实**：{facts}")
            judgement = _sanitize_text(str(item.get("judgement") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            if judgement:
                lines.append(f"- **价值判断**：{judgement}")
            src_str = _format_md_sources(item.get("sources"))
            if src_str:
                lines.append(f"- **原始来源**：{src_str}")
            src_note = _sanitize_text(str(item.get("source_note") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            if src_note:
                lines.append(f"- **说明**：{src_note}")
            lines.append("")

    # Section B
    sec_b = [x for x in (ed.get("B") or []) if isinstance(x, dict)]
    if sec_b:
        lines.append("## B. 值得留意的边角料与小故事")
        lines.append("")
        for pos, item in enumerate(sec_b, 1):
            idx = str(item.get("index") or pos)
            title = _sanitize_text(str(item.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            eid = str(item.get("event_id") or "").strip()
            meta_bits = [
                b
                for b in (
                    _sanitize_text(str(item.get("region_str") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map),
                    str(item.get("date_str") or "").strip(),
                    str(item.get("evidence_status") or "").strip(),
                    (f"`{eid}`" if (not hide_event_ids and eid) else ""),
                )
                if b
            ]
            meta_paren = f"（{' ｜ '.join(meta_bits)}）" if meta_bits else ""
            summary = _sanitize_text(str(item.get("summary") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            src_str = _format_md_sources(item.get("sources"))
            src_part = f" 来源：{src_str}" if src_str else ""
            lines.append(f"{idx}. **{title}**{meta_paren}：{summary}{src_part}")
        lines.append("")

    # Section C
    sec_c = [x for x in (ed.get("C") or []) if isinstance(x, dict)]
    if sec_c:
        lines.append("## C. AI 与科技雷达")
        lines.append("")
        for pos, item in enumerate(sec_c, 1):
            idx = str(item.get("index") or pos)
            title = _sanitize_text(str(item.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            eid = str(item.get("event_id") or "").strip()
            lines.append(f"### {idx}. {title}{_id_suffix(eid)}")
            meta_bits = [
                b
                for b in (
                    _sanitize_text(str(item.get("region_str") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map),
                    str(item.get("evidence_status") or "").strip(),
                    _sanitize_text(str(item.get("heat") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map),
                )
                if b
            ]
            if meta_bits:
                lines.append(f"- **状态与关注度**：{' ｜ '.join(meta_bits)}")
            whats_new = _sanitize_text(str(item.get("whats_new") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            if whats_new:
                lines.append(f"- **新在哪里**：{whats_new}")
            impact = _sanitize_text(str(item.get("impact") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            if impact:
                lines.append(f"- **潜在影响**：{impact}")
            limits = _sanitize_text(str(item.get("limits") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            if limits:
                lines.append(f"- **局限与阅读深度**：{limits}")
            src_str = _format_md_sources(item.get("sources"))
            if src_str:
                lines.append(f"- **来源**：{src_str}")
            lines.append("")

    # Section D
    sec_d = [x for x in (ed.get("D") or []) if isinstance(x, dict)]
    if sec_d:
        lines.append("## D. 今日深挖与背景核查")
        lines.append("")
        for pos, item in enumerate(sec_d, 1):
            idx = str(item.get("index") or pos)
            title = _sanitize_text(str(item.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            eid = str(item.get("event_id") or "").strip()
            lines.append(f"### 深挖 {idx}｜{title}{_id_suffix(eid)}")
            ev_st = str(item.get("evidence_status") or "").strip()
            if ev_st:
                lines.append(f"- **证据状态**：{ev_st}")
            for lbl, key in (
                ("背景脉络", "background"),
                ("已知事实", "known_facts"),
                ("争议与证据缺口", "disputes"),
                ("后续关注点", "watch_next"),
            ):
                val = _sanitize_text(str(item.get(key) or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
                if val:
                    lines.append(f"- **{lbl}**：{val}")
            lines.append("")

    # Section E (only if include_section_e)
    sec_e = [x for x in (ed.get("E") or []) if isinstance(x, dict)] if include_section_e else []
    if include_section_e and sec_e:
        lines.append("## E. 覆盖与限制")
        lines.append("")
        for pos, grp in enumerate(sec_e, 1):
            g_idx = str(grp.get("index") or pos)
            g_title = _sanitize_text(str(grp.get("title") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
            lines.append(f"### {g_idx}. {g_title}")
            items = grp.get("items") if isinstance(grp.get("items"), list) else []
            for entry in items:
                if not isinstance(entry, dict):
                    continue
                txt = _sanitize_text(str(entry.get("text") or ""), hide_event_ids=hide_event_ids, eid_map=eid_map)
                if not txt:
                    continue
                prefix = "  - " if entry.get("sub") else "- "
                lines.append(f"{prefix}{txt}")
            lines.append("")

    lines.extend(["---", "", f"*{FOOTER_DISCLAIMER}*", ""])
    return "\n".join(lines)


def _write_atomic_text(path: Path, content: str) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp"
    encoded = content.encode("utf-8")
    try:
        with tmp.open("wb") as fh:
            fh.write(encoded)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return len(encoded)


def export_share_file(
    *,
    edition_id: str | None = None,
    fmt: str = "html",
    include_section_e: bool = True,
    hide_event_ids: bool = True,
    default_theme: str = "light",
    custom_note: str = "",
    out_dir: Path | None = None,
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Export a single edition into a clean, privacy-safe shareable HTML or Markdown file."""
    norm_fmt = str(fmt or "").strip().lower()
    if norm_fmt not in ALLOWED_FORMATS:
        raise ValueError(f"Unsupported format '{fmt}'. Expected one of: {', '.join(ALLOWED_FORMATS)}")

    norm_theme = str(default_theme or "").strip().lower()
    if norm_theme not in ALLOWED_THEMES:
        raise ValueError(f"Unsupported theme '{default_theme}'. Expected one of: {', '.join(ALLOWED_THEMES)}")

    note_str = str(custom_note or "").replace("\r\n", "\n").replace("\r", "\n")
    if "\x00" in note_str:
        raise ValueError("Custom note contains invalid null characters.")

    site_data = _load_site_data()
    ed = _select_edition(site_data, edition_id)
    ed_date = str(ed.get("edition_date") or "unknown").strip()
    safe_date = re.sub(r"[^0-9A-Za-z_-]+", "-", ed_date) or "edition"

    if out_path is not None:
        target = Path(out_path)
    else:
        base_dir = Path(out_dir) if out_dir is not None else DEFAULT_EXPORTS_DIR
        target = base_dir / f"全球信息雷达_{safe_date}_分享版.{norm_fmt}"

    if norm_fmt == "html":
        output_text = render_share_html(
            ed,
            include_section_e=bool(include_section_e),
            hide_event_ids=bool(hide_event_ids),
            default_theme=norm_theme,
            custom_note=note_str,
        )
    else:
        output_text = render_share_markdown(
            ed,
            include_section_e=bool(include_section_e),
            hide_event_ids=bool(hide_event_ids),
            custom_note=note_str,
        )

    size = _write_atomic_text(target, output_text)
    resolved = target.resolve()

    return {
        "ok": True,
        "filename": resolved.name,
        "path": str(resolved),
        "size": size,
        "edition_id": str(ed.get("id") or ""),
        "edition_date": ed_date,
        "format": norm_fmt,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="export_share.py",
        description="Export a standalone, privacy-safe shareable edition of Global Info Radar.",
    )
    parser.add_argument(
        "--edition",
        default=None,
        help="Target edition ID or date (e.g. 2026-12-02 or 2026-12-02_morning_brief; default: newest)",
    )
    parser.add_argument(
        "--format",
        dest="fmt",
        choices=ALLOWED_FORMATS,
        default="html",
        help="Output format: html or md (default: html)",
    )
    parser.add_argument(
        "--no-section-e",
        action="store_true",
        help="Omit Section E (coverage & limits)",
    )
    id_group = parser.add_mutually_exclusive_group()
    id_group.add_argument(
        "--hide-ids",
        dest="hide_ids",
        action="store_true",
        default=True,
        help="Hide internal event IDs for clean friend reading (default)",
    )
    id_group.add_argument(
        "--show-ids",
        dest="hide_ids",
        action="store_false",
        help="Keep internal event IDs visible",
    )
    parser.add_argument(
        "--theme",
        choices=ALLOWED_THEMES,
        default="light",
        help="Default initial theme for HTML export: light or dark (default: light)",
    )
    parser.add_argument(
        "--note",
        default="",
        help="Optional personal editor's note displayed on the frontpage",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Output file path (default: exports/全球信息雷达_<edition_date>_分享版.<ext>)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Output directory when --out is omitted (default: exports/)",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON result to stdout",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        result = export_share_file(
            edition_id=args.edition,
            fmt=args.fmt,
            include_section_e=not args.no_section_e,
            hide_event_ids=bool(args.hide_ids),
            default_theme=args.theme,
            custom_note=args.note,
            out_dir=args.out_dir,
            out_path=args.out,
        )
    except Exception as exc:
        print(f"[ERR] Export failed: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print(
            f"[OK] Exported shareable {result['format'].upper()} ({result['edition_date']}) -> "
            f"{result['path']} ({result['size']} bytes)"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
