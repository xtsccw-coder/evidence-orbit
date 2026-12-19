#!/usr/bin/env python3
"""Global Info Radar (Shareable Edition) — Specials Vertical Radar LLM Writer.

Reads `specials/briefs/<module>/<report_id>/request.json`, optionally enriches
picked items with safe public webpage/PubMed excerpts or Tavily search, calls
ANY user-configured LLM API via `llm_client.py`, normalizes & validates output,
and writes `specials/briefs/<module>/<report_id>/report.json` atomically.

Pure Python 3.10+ standard library only (zero third-party dependencies).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import llm_client  # noqa: E402
import specials_ops  # noqa: E402
import tabloid_ops  # noqa: E402

_MD_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_MD_HEAD_RE = re.compile(r"(?m)^\s{0,3}#{1,6}\s+")


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _clean_text(value: Any) -> str:
    s = str(value or "")
    s = _MD_BOLD_RE.sub(r"\1", s)
    s = _MD_HEAD_RE.sub("", s)
    return s.strip()


def _normalize_report(
    raw: dict[str, Any],
    req_obj: dict[str, Any],
    mod_meta: dict[str, Any],
    allowed_urls: dict[str, str],
) -> dict[str, Any]:
    module_id = str(req_obj.get("module_id") or "").strip()
    report_id = str(req_obj.get("report_id") or "").strip()
    mod_name = str(req_obj.get("module_name") or mod_meta.get("name") or module_id).strip()
    created_at = str(req_obj.get("created_at_cst") or tabloid_ops.fmt_cst())

    raw_hl = raw.get("highlights") if isinstance(raw.get("highlights"), list) else []
    highlights: list[dict[str, Any]] = []
    for item in raw_hl:
        if not isinstance(item, dict):
            continue
        title = _clean_text(item.get("title"))
        summary = _clean_text(item.get("summary"))
        if not title or not summary:
            continue
        raw_srcs = item.get("sources") if isinstance(item.get("sources"), list) else []
        valid_srcs: list[dict[str, str]] = []
        seen: set[str] = set()
        for s in raw_srcs:
            if isinstance(s, dict):
                u = str(s.get("url") or "").strip()
                lbl = _clean_text(s.get("label") or s.get("name") or u)
            elif isinstance(s, str):
                u = s.strip()
                lbl = u
            else:
                continue
            if u and tabloid_ops.is_safe_public_url(u):
                norm = tabloid_ops.normalize_url(u)
                if norm not in seen:
                    seen.add(norm)
                    valid_srcs.append({"label": lbl[:100] or u, "url": u})
        if not valid_srcs and allowed_urls:
            # Anchor at least 1 real URL from the input candidate pool if omitted
            first_u, first_lbl = next(iter(allowed_urls.items()))
            valid_srcs.append({"label": first_lbl[:100], "url": first_u})
        highlights.append(
            {
                "tag": _clean_text(item.get("tag") or "重点追踪")[:40],
                "title": title[:220],
                "entity": _clean_text(item.get("entity") or "")[:80],
                "stage": _clean_text(item.get("stage") or "公开资讯")[:40],
                "published_date": _clean_text(item.get("published_date") or created_at[:10])[:20],
                "summary": summary[:1200],
                "significance": _clean_text(item.get("significance") or "")[:600],
                "reading_depth": _clean_text(item.get("reading_depth") or "基于公开源标题与正文摘要整理")[:120],
                "sources": valid_srcs,
            }
        )

    if not highlights:
        raise ValueError("模型未输出有效的 highlights 条目，请重试或切换模型")

    watchlist = [
        _clean_text(w)[:240]
        for w in (raw.get("watchlist") if isinstance(raw.get("watchlist"), list) else [])
        if isinstance(w, str) and _clean_text(w)
    ][:6]

    notes = _clean_text(raw.get("notes") or "")
    if module_id == "bio_oncology" and "临床" not in notes and "医疗" not in notes:
        disc = str(mod_meta.get("disclaimer") or "仅供科研文献追踪与学术参考，不构成任何医疗诊断或临床治疗建议。")
        notes = f"{notes} {disc}".strip() if notes else disc

    return {
        "schema_version": "1.0",
        "report_id": report_id,
        "module_id": module_id,
        "module_name": mod_name,
        "created_at_cst": created_at,
        "title": _clean_text(raw.get("title") or f"{mod_name} · 中文专题速报")[:120],
        "focus_summary": _clean_text(raw.get("focus_summary") or req_obj.get("focus_query") or "全专题最新核心进展")[:200],
        "executive_summary": _clean_text(raw.get("executive_summary") or "")[:900],
        "highlights": highlights,
        "watchlist": watchlist,
        "notes": notes[:600],
    }


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Generate a Specials Radar Chinese report using any configured LLM API.")
    parser.add_argument("--module", required=True)
    parser.add_argument("--report-id", required=True)
    parser.add_argument("--profile-id", default="")
    args = parser.parse_args(argv)

    module_id = args.module.strip().lower()
    report_id = args.report_id.strip()
    if not specials_ops.is_valid_module_id(module_id):
        print(f"[ERROR] Invalid module: {module_id}", file=sys.stderr)
        return 1
    if not specials_ops.is_valid_report_id(report_id):
        print(f"[ERROR] Invalid report_id: {report_id}", file=sys.stderr)
        return 1

    mod_meta = specials_ops.get_module_meta(module_id)
    report_dir = tabloid_ops.ensure_path_contained(
        specials_ops.BRIEFS_DIR,
        specials_ops.BRIEFS_DIR / module_id / report_id,
    )
    req_path = tabloid_ops.ensure_path_contained(report_dir, report_dir / "request.json")
    out_path = tabloid_ops.ensure_path_contained(report_dir, report_dir / "report.json")
    req_obj = tabloid_ops.read_json_file_strict(req_path)
    if not isinstance(req_obj, dict):
        print("[ERROR] request.json 不是合法对象", file=sys.stderr)
        return 1

    try:
        profile = llm_client.resolve_profile(REPO_ROOT, args.profile_id)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    print(f"[1/4] 已选择模型：{profile['name']} ({profile['model']} · {profile['api_type']})", flush=True)

    cfg = llm_client.load_raw_config(REPO_ROOT)
    wa = cfg.get("web_assist") or {}
    fetch_snippets = bool(wa.get("fetch_article_snippets", True))
    tavily_key = str(wa.get("tavily_api_key") or "").strip()

    picked = req_obj.get("selected_items") if isinstance(req_obj.get("selected_items"), list) else []
    recent = req_obj.get("recent_feed_items") if isinstance(req_obj.get("recent_feed_items"), list) else []
    pool = picked if picked else recent[:22]
    allowed_urls: dict[str, str] = {}
    for it in pool:
        if isinstance(it, dict) and tabloid_ops.is_safe_public_url(it.get("url")):
            allowed_urls[str(it["url"]).strip()] = str(it.get("source_name") or it.get("title") or it["url"]).strip()

    print(f"[2/4] 正在准备 {len(pool)} 条公开候选资讯" + ("并抓取重点页面正文摘要…" if (fetch_snippets and picked) else "…"), flush=True)
    material_lines: list[str] = []
    for idx, it in enumerate(pool, 1):
        if not isinstance(it, dict):
            continue
        title = str(it.get("title") or "").strip()
        url = str(it.get("url") or "").strip()
        summary = str(it.get("summary") or "").strip()
        src_name = str(it.get("source_name") or "").strip()
        pub = str(it.get("published_at_cst") or "").strip()
        meta = it.get("meta") if isinstance(it.get("meta"), dict) else {}
        excerpt = ""
        if fetch_snippets and (picked or idx <= 4) and url:
            excerpt = llm_client.fetch_public_article_excerpt(url, max_chars=1200, timeout=8)
        entry = [f"[{idx}] 标题：{title}", f"来源：{src_name} | 时间：{pub or '未知'} | 链接：{url}"]
        if meta:
            entry.append(f"元数据：{json.dumps(meta, ensure_ascii=False)}")
        if summary:
            entry.append(f"公开摘要：{summary}")
        if excerpt:
            entry.append(f"网页正文节选：{excerpt}")
        material_lines.append("\n".join(entry))

    tavily_lines: list[str] = []
    focus_q = str(req_obj.get("focus_query") or "").strip()
    if tavily_key and focus_q:
        print(f"[2.5/4] 使用 Tavily 联网检索补充：{focus_q[:40]}…", flush=True)
        for hit in llm_client.tavily_search(focus_q, tavily_key, max_results=5):
            if tabloid_ops.is_safe_public_url(hit["url"]):
                allowed_urls[hit["url"]] = hit["title"]
                tavily_lines.append(f"- {hit['title']} ({hit['url']}): {hit['snippet']}")

    guide_file = specials_ops.PROMPTS_DIR / "specials_writer.md"
    guide_text = guide_file.read_text(encoding="utf-8") if guide_file.is_file() else ""

    system_prompt = (
        guide_text.strip()
        + "\n\n【强制输出要求】请直接输出一个严格合法的 UTF-8 JSON 对象（禁止 Markdown 代码块包裹、禁止解释文字），"
        "严禁编造输入素材中未出现的链接或实验数字；如仅看到标题/摘要必须在 reading_depth 如实标注。"
    )
    user_prompt = (
        f"请为特化模块「{mod_meta.get('name')} ({module_id})」撰写本期中文专题速报 JSON：\n\n"
        f"- report_id: {report_id}\n"
        f"- module_id: {module_id}\n"
        f"- module_name: {mod_meta.get('name')}\n"
        f"- created_at_cst: {req_obj.get('created_at_cst')}\n"
        f"- focus_query: {focus_q or '聚焦本专题最新核心进展与关键发布'}\n"
        f"- subtopic_filter: {req_obj.get('subtopic') or 'all'}\n"
        f"- mode: {'用户已勾选指定条目精读（逐条深度拆解/精译）' if picked else '全专题速报（精选 5-8 条最高价值动态）'}\n\n"
        f"【实时抓取的公开素材】\n" + "\n\n---\n\n".join(material_lines)
    )
    if tavily_lines:
        user_prompt += "\n\n【Tavily 联网补充来源】\n" + "\n".join(tavily_lines)

    print(f"[3/4] 正在调用 {profile['name']} ({profile['model']}) 生成中文专题速报…", flush=True)
    try:
        raw_rep, meta = llm_client.call_llm_json(
            profile,
            system_prompt,
            user_prompt,
            required_keys=("title", "highlights"),
            max_tokens=max(int(profile.get("max_tokens", 4096)), 3500),
        )
    except Exception as exc:
        print(f"[ERROR] 模型生成失败：{exc}", file=sys.stderr)
        return 1

    print(f"[4/4] 模型完成（耗时 {meta.get('elapsed_ms', 0) / 1000:.1f}s），正在校验并落盘…", flush=True)
    normalized = _normalize_report(raw_rep, req_obj, mod_meta, allowed_urls)
    tabloid_ops.write_json_atomic(out_path, normalized)
    print(
        f"[OK] 中文专题速报已写入 specials/briefs/{module_id}/{report_id}/report.json "
        f"| 条目数={len(normalized['highlights'])}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
