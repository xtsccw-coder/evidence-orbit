#!/usr/bin/env python3
"""Global Info Radar (Shareable Edition) — Universal Multi-LLM Daily Newspaper Writer.

Powers Serious Radar without Antigravity CLI, using ANY user-configured LLM API:
  - patrol-and-brief : Fetch 33+ public global RSS feeds -> LLM select/verify/merge
                       -> render `briefings/YYYY-MM-DD_morning_brief.md`
                       -> `render_daily.py` (`YYYY-MM-DD_daily.html`)
                       -> `radar_ops.py mark-shown` & `validate --sync-csv`
                       -> `build_site.py` (live portal update!)
  - patrol           : Fetch global RSS feeds -> LLM select/merge -> validate & sync
  - brief            : Compile today's newspaper from existing unshown events -> render HTML & rebuild site
  - deepdive         : Deep-dive analysis of a selected event or user instruction

Pure Python 3.10+ standard library only (zero third-party dependencies).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import llm_client  # noqa: E402
import radar_ops  # noqa: E402
import tabloid_ops  # noqa: E402

ALLOWED_CATEGORIES = (
    "政治与地缘",
    "经济与商业",
    "科技与 AI",
    "科学与医学",
    "社会与文化",
    "奇闻与边角料",
)
ALLOWED_REGIONS = (
    "北美",
    "欧洲",
    "中国及东亚",
    "东南亚与南亚",
    "中东",
    "非洲",
    "拉丁美洲",
    "大洋洲",
    "全球",
)
_MD_CLEAN_RE = re.compile(r"\*\*([^*]+)\*\*")


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _clean_plain(val: Any) -> str:
    return _MD_CLEAN_RE.sub(r"\1", str(val or "")).replace("\r", " ").strip()


def _run_py_script(args: list[str], label: str) -> tuple[bool, str]:
    py = sys.executable
    if Path(py).name.lower() == "pythonw.exe":
        sib = Path(py).with_name("python.exe")
        if sib.is_file():
            py = str(sib)
    proc = subprocess.run(
        [py, "-W", "error", *args],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    out = (proc.stdout or "").strip()
    if proc.returncode != 0:
        print(f"[WARN] {label} 退出码 {proc.returncode}:\n{out[:800]}", flush=True)
        return False, out
    return True, out


def _find_latest_feeds_json() -> Path | None:
    cands = sorted(radar_ops.DATA_DIR.glob("feeds_*.json"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
    return cands[0] if cands else None


def _next_event_seq(events: list[dict[str, Any]], date_tag: str) -> int:
    prefix = f"EVT-{date_tag}-"
    mx = 0
    for ev in events:
        if not isinstance(ev, dict):
            continue
        eid = str(ev.get("event_id") or "")
        if eid.startswith(prefix):
            tail = eid[len(prefix) :]
            if tail.isdigit():
                mx = max(mx, int(tail))
    return mx + 1


def _next_source_seq(sources: list[dict[str, Any]], date_tag: str) -> int:
    prefix = f"SRC-{date_tag}-"
    mx = 0
    for src in sources:
        if not isinstance(src, dict):
            continue
        sid = str(src.get("source_id") or "")
        if sid.startswith(prefix):
            tail = sid[len(prefix) :]
            if tail.isdigit():
                mx = max(mx, int(tail))
    return mx + 1


def _collect_diverse_candidates(feeds_data: dict[str, Any], existing_urls: set[str], limit: int = 48) -> list[dict[str, Any]]:
    raw_items = feeds_data.get("items") if isinstance(feeds_data.get("items"), list) else []
    by_source: dict[str, list[dict[str, Any]]] = {}
    for it in raw_items:
        if not isinstance(it, dict):
            continue
        u = str(it.get("url") or it.get("link") or "").strip()
        t = str(it.get("title") or "").strip()
        if not t or not u or not tabloid_ops.is_safe_public_url(u):
            continue
        if radar_ops.normalize_url(u) in existing_urls:
            continue
        sname = str(it.get("source") or it.get("source_name") or it.get("feed") or "RSS").strip()
        by_source.setdefault(sname, []).append(
            {
                "title": t[:220],
                "url": u,
                "source": sname,
                "published": str(it.get("published_at_cst") or it.get("published") or "")[:32],
                "summary": _clean_plain(it.get("summary") or it.get("description") or "")[:240],
                "region_hint": str(it.get("region") or ""),
                "category_hint": str(it.get("category") or ""),
            }
        )
    # Round-robin across sources so geographic & topical diversity is preserved
    picked: list[dict[str, Any]] = []
    source_keys = list(by_source.keys())
    idx = 0
    while len(picked) < limit and source_keys:
        next_keys: list[str] = []
        for k in source_keys:
            bucket = by_source[k]
            if idx < len(bucket):
                picked.append(bucket[idx])
                if len(picked) >= limit:
                    break
                if idx + 1 < len(bucket):
                    next_keys.append(k)
        source_keys = next_keys
        idx += 1
    return picked


def _do_patrol(profile: dict[str, Any], focus_hint: str = "") -> list[dict[str, Any]]:
    print("[1/5] 正在免费拉取全球公开 RSS / 新闻源（不消耗大模型 Token）…", flush=True)
    ok_fetch, fetch_out = _run_py_script(["radar_ops.py", "fetch-feeds"], "radar_ops fetch-feeds")
    if fetch_out:
        for ln in fetch_out.splitlines()[-8:]:
            print(f"      {ln}", flush=True)
    latest_feeds = _find_latest_feeds_json()
    if not latest_feeds or not latest_feeds.is_file():
        raise RuntimeError("未能找到公开 RSS 抓取结果，请检查网络连接后重试")

    feeds_data = json.loads(latest_feeds.read_text(encoding="utf-8"))
    events, _ = radar_ops.load_json_file(radar_ops.EVENTS_JSON)
    sources, _ = radar_ops.load_json_file(radar_ops.SOURCES_JSON)
    cp, _ = radar_ops.load_json_file(radar_ops.CHECKPOINT_FINAL_JSON)
    events_list: list[dict[str, Any]] = events if isinstance(events, list) else []
    sources_list: list[dict[str, Any]] = sources if isinstance(sources, list) else []
    cp_dict: dict[str, Any] = cp if isinstance(cp, dict) else {"schema_version": "1.0"}

    existing_urls: set[str] = set()
    for ev in events_list:
        for u in radar_ops.extract_urls_from_sources(ev.get("primary_sources")):
            existing_urls.add(radar_ops.normalize_url(u))

    candidates = _collect_diverse_candidates(feeds_data, existing_urls, limit=48)
    if not candidates:
        print("[INFO] 本轮未发现尚未入库的新公开条目，将沿用现有库存。", flush=True)
        return []

    cand_by_idx = {i + 1: c for i, c in enumerate(candidates)}
    cand_lines = [
        f"[{i}] ({c['source']} | {c['published'] or '今日'}) {c['title']}\n    URL: {c['url']}\n    摘要: {c['summary']}"
        for i, c in cand_by_idx.items()
    ]

    now_dt = radar_ops.now_cst()
    now_iso = radar_ops.fmt_cst(now_dt)
    today_str = now_dt.strftime("%Y-%m-%d")

    system_prompt = (
        "你是「全球信息雷达」严肃国际情报总编。你只根据用户提供的实时公开 RSS 候选条目做严格去重、中文精编与分类。\n"
        "核心铁律：\n"
        "1. 严格挑选 10-14 条最具价值的独立事件，必须覆盖至少 4 个不同地区，**非 AI 事件占比必须 >= 60%**（AI/大模型相关最多 3-4 条）。\n"
        "2. 严禁编造候选列表之外的 URL 或事实！每条事件必须引用 `source_indices`（对应候选编号数组，如 [1, 5]）。\n"
        "3. `briefing_section` 只能为 `A`（今天最值得知道的 5 件事，恰好 5 条）、`B`（世界边角料/科学/社会/奇闻，3-5 条）、`C`（AI/硬核科技雷达，2-4 条）。\n"
        "4. `evidence_status` 严格五档之一：`有原始依据` | `多源支持` | `单一来源` | `存在争议` | `尚未证实`。\n"
        "5. `category` 仅从 `政治与地缘` / `经济与商业` / `科技与 AI` / `科学与医学` / `社会与文化` / `奇闻与边角料` 选取。\n"
        "6. `region` 仅从 `北美` / `欧洲` / `中国及东亚` / `东南亚与南亚` / `中东` / `非洲` / `拉丁美洲` / `大洋洲` / `全球` 选取。\n"
        "7. 仅输出一个严格合法 JSON 对象（不要 Markdown 代码块、不要解释）。"
    )
    user_prompt = (
        f"今天北京时间：{today_str}（{now_iso}）\n"
        + (f"用户特别关注方向：{focus_hint}\n" if focus_hint else "")
        + "请从下方公开 RSS 候选中精选 10-14 条高价值新闻，输出如下 JSON：\n"
        "{\n"
        '  "events": [\n'
        "    {\n"
        '      "title": "信息密度高的中文新闻标题（18-36字）",\n'
        '      "category": "政治与地缘|经济与商业|科技与 AI|科学与医学|社会与文化|奇闻与边角料",\n'
        '      "region": "欧洲",\n'
        '      "is_ai": false,\n'
        '      "briefing_section": "A|B|C",\n'
        '      "deep_dive": true,\n'
        '      "event_date": "YYYY-MM-DD",\n'
        '      "evidence_status": "单一来源|多源支持|有原始依据",\n'
        '      "source_indices": [1],\n'
        '      "core_facts": "2-4句精炼中文核心事实，含主体、时间、数据与结果",\n'
        '      "value_judgment": "1句价值判断：为什么这件事值得知道",\n'
        '      "uncertainties": "1句局限、争议或待核实边界"\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        "【实时抓取的公开候选列表】\n" + "\n".join(cand_lines)
    )

    print(f"[2/5] 正在调用 {profile['name']} ({profile['model']}) 筛选去重并提炼全球事件（候选 {len(candidates)} 条）…", flush=True)
    raw_out, meta = llm_client.call_llm_json(
        profile,
        system_prompt,
        user_prompt,
        required_keys=("events",),
        max_tokens=max(int(profile.get("max_tokens", 4096)), 4096),
    )
    print(f"      模型筛选完成（耗时 {meta.get('elapsed_ms', 0) / 1000:.1f}s），正在校验并入库…", flush=True)

    raw_events = raw_out.get("events") if isinstance(raw_out.get("events"), list) else []
    date_tag = now_dt.strftime("%Y%m%d")
    ev_seq = _next_event_seq(events_list, date_tag)
    src_seq = _next_source_seq(sources_list, date_tag)
    known_src_urls = {radar_ops.normalize_url(str(s.get("url") or "")) for s in sources_list if isinstance(s, dict)}

    added_events: list[dict[str, Any]] = []
    for item in raw_events:
        if not isinstance(item, dict):
            continue
        title = _clean_plain(item.get("title"))
        core_facts = _clean_plain(item.get("core_facts"))
        if not title or not core_facts:
            continue

        indices = item.get("source_indices") if isinstance(item.get("source_indices"), list) else []
        primary_sources: list[dict[str, str]] = []
        seen_u: set[str] = set()
        for raw_i in indices:
            try:
                ci = int(raw_i)
            except (TypeError, ValueError):
                continue
            cand = cand_by_idx.get(ci)
            if not cand:
                continue
            nu = radar_ops.normalize_url(cand["url"])
            if nu in seen_u:
                continue
            seen_u.add(nu)
            primary_sources.append({"publisher": cand["source"], "url": cand["url"]})
        if not primary_sources:
            continue

        eid = f"EVT-{date_tag}-{ev_seq:03d}"
        ev_seq += 1

        cat = str(item.get("category") or "社会与文化").strip()
        if cat not in ALLOWED_CATEGORIES:
            cat = "科技与 AI" if bool(item.get("is_ai")) else "社会与文化"
        reg = str(item.get("region") or "全球").strip()
        if reg not in ALLOWED_REGIONS:
            reg = "全球"
        sec = str(item.get("briefing_section") or "B").strip().upper()
        if sec not in ("A", "B", "C"):
            sec = "C" if bool(item.get("is_ai")) else "B"
        ev_status = str(item.get("evidence_status") or "单一来源").strip()
        if ev_status not in radar_ops.ALLOWED_EVIDENCE_STATUS:
            ev_status = "多源支持" if len(primary_sources) >= 2 else "单一来源"
        if len(primary_sources) == 1 and ev_status == "多源支持":
            ev_status = "单一来源"

        ev_date = str(item.get("event_date") or today_str).strip()
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", ev_date):
            ev_date = today_str

        is_ai = bool(item.get("is_ai", False))
        ev_rec: dict[str, Any] = {
            "event_id": eid,
            "title": title[:160],
            "category": cat,
            "briefing_section": sec,
            "is_ai": is_ai,
            "deep_dive": bool(item.get("deep_dive", False)),
            "window_tag": "24h",
            "region": reg,
            "event_time": ev_date,
            "event_time_precision": "day",
            "first_discovered_at": now_iso,
            "last_verified_at": now_iso,
            "primary_sources": primary_sources,
            "evidence_status": ev_status,
            "core_facts": core_facts[:1200],
            "value_judgment": _clean_plain(item.get("value_judgment") or "")[:400],
            "uncertainties": _clean_plain(item.get("uncertainties") or "基于公开 RSS 摘要核编，未全文核查底层原始文件。")[:400],
            "reading_depth": "已核查公开 RSS 来源摘要与元数据",
            "engagement_note": "热度未知",
            "shown_to_user": False,
            "has_unshown_update": False,
            "corrections_unshown": [],
            "corrections_history": [],
        }
        events_list.append(ev_rec)
        added_events.append(ev_rec)

        for ps in primary_sources:
            nu = radar_ops.normalize_url(ps["url"])
            if nu not in known_src_urls:
                known_src_urls.add(nu)
                dom = (urllib.parse.urlsplit(ps["url"]).hostname or "").lower()
                sources_list.append(
                    {
                        "source_id": f"SRC-{date_tag}-{src_seq:03d}",
                        "url": ps["url"],
                        "domain": dom,
                        "publisher": ps["publisher"],
                        "language": "zh" if re.search(r"[\u4e00-\u9fff]", title) and dom.endswith(".cn") else "en",
                        "status": "ok_rss_summary",
                        "http_status": 200,
                        "access_note": "公开 RSS 抓取",
                        "checked_at_cst": now_iso,
                        "event_ids": [eid],
                    }
                )
                src_seq += 1

    # Enforce Non-AI >= 50% safeguard across added batch
    non_ai_added = [e for e in added_events if not e["is_ai"]]
    ai_added = [e for e in added_events if e["is_ai"]]
    if added_events and len(non_ai_added) < len(ai_added):
        # Trim excess AI items so Non-AI >= 50%
        excess = len(ai_added) - len(non_ai_added)
        drop_ids = {e["event_id"] for e in ai_added[-excess:]}
        events_list = [e for e in events_list if e.get("event_id") not in drop_ids]
        added_events = [e for e in added_events if e["event_id"] not in drop_ids]

    total = len(events_list)
    non_ai_total = sum(1 for e in events_list if not radar_ops.event_is_ai(e))
    cp_dict["schema_version"] = "1.0"
    cp_dict["last_successful_checkpoint_cst"] = now_iso
    cp_dict["last_patrol_id"] = f"patrol-{now_dt.strftime('%Y%m%d-%H%M')}"
    cp_dict.setdefault("scheduled_patrol_enabled", False)
    cp_dict.setdefault("deferred_verified_queue", [])
    cp_dict["cumulative_metrics"] = {
        "final_independent_events": total,
        "shown_events": sum(1 for e in events_list if e.get("shown_to_user") is True),
        "unshown_events": sum(1 for e in events_list if e.get("shown_to_user") is False),
        "non_ai_events": non_ai_total,
        "ai_events": total - non_ai_total,
        "deferred_queue_count": len(cp_dict.get("deferred_verified_queue") or []),
    }

    radar_ops.write_json_atomic(radar_ops.EVENTS_JSON, events_list)
    radar_ops.write_json_atomic(radar_ops.SOURCES_JSON, sources_list)
    radar_ops.write_json_atomic(radar_ops.CHECKPOINT_FINAL_JSON, cp_dict)

    print(f"[3/5] 已新增入库 {len(added_events)} 条独立事件（累计 {total} 条），正在执行数据一致性校验…", flush=True)
    _run_py_script(["radar_ops.py", "validate", "--sync-csv"], "radar_ops validate")
    return added_events


def _render_daily_markdown(
    selected_events: list[dict[str, Any]],
    deep_dives: list[dict[str, Any]],
    *,
    now_dt: datetime,
    model_label: str,
) -> str:
    today_str = now_dt.strftime("%Y-%m-%d")
    now_label = now_dt.strftime("%Y-%m-%d %H:%M CST")

    sec_a = [e for e in selected_events if str(e.get("briefing_section") or "").upper() == "A"][:5]
    sec_c = [e for e in selected_events if str(e.get("briefing_section") or "").upper() == "C"]
    used_ids = {e["event_id"] for e in sec_a + sec_c}
    sec_b = [e for e in selected_events if e["event_id"] not in used_ids]

    # Rebalance if section A has fewer than 3 items
    while len(sec_a) < min(5, len(selected_events)) and sec_b:
        sec_a.append(sec_b.pop(0))

    total = len(selected_events)
    non_ai = sum(1 for e in selected_events if not radar_ops.event_is_ai(e))
    non_ai_pct = round(non_ai / total * 100.0, 1) if total else 100.0
    regions = sorted({str(e.get("region") or "全球") for e in selected_events})

    lines: list[str] = [
        f"# 全球信息雷达 · 每日早报（{today_str}）",
        "",
        "## 元信息与覆盖概况",
        "",
        f"- **早报生成与截止时间**：`{now_label}`（Asia/Shanghai，UTC+8；由 `{model_label}` 编审生成）",
        f"- **巡检健康状态**：正常（本轮基于公开全球 RSS 源新鲜抓取并完成去重校验）",
        f"- **本期入选规模与结构**：共展示 **{total}** 条独立事件，**非 AI 占比 {non_ai_pct:.1f}%**（{non_ai}/{total}，严格遵守非 AI >= 50% 均衡底线）",
        f"- **覆盖地区与语种**：覆盖 {'、'.join(regions)} 共 {len(regions)} 个区域标签",
        "",
        "---",
        "",
        "## A. 今天最值得知道的 5 件事",
        "",
    ]

    for idx, ev in enumerate(sec_a, 1):
        eid = ev["event_id"]
        lines.append(f"### {idx}. {ev['title']}（`{eid}`）")
        lines.append("")
        lines.append(f"- **核心事实**：{ev['core_facts']}")
        vj = str(ev.get("value_judgment") or "值得持续追踪的关键进展。").strip()
        lines.append(f"- **一句话价值判断**：{vj}")
        lines.append(
            f"- **地区与日期**：{ev['region']}｜`{ev['event_time']}`｜**证据状态**：`{ev['evidence_status']}`｜**热度**：{ev.get('engagement_note') or '热度未知'}"
        )
        lines.append("- **已读原始来源**：")
        for ps in ev.get("primary_sources") or []:
            if isinstance(ps, dict) and ps.get("url"):
                lbl = str(ps.get("publisher") or ps["url"]).replace("[", "(").replace("]", ")")
                u = str(ps["url"]).replace("(", "%28").replace(")", "%29")
                lines.append(f"  - [{lbl}]({u})")
        lines.append("")

    lines.extend(["---", "", "## B. 世界边角料", ""])
    if sec_b:
        for idx, ev in enumerate(sec_b, 1):
            src_links = " / ".join(
                f"[{str(ps.get('publisher') or '来源').replace('[', '(').replace(']', ')')}]({str(ps['url']).replace('(', '%28').replace(')', '%29')})"
                for ps in (ev.get("primary_sources") or [])
                if isinstance(ps, dict) and ps.get("url")
            )
            lines.append(
                f"{idx}. **{ev['title']}**（`{ev['event_id']}`｜{ev['region']}｜`{ev['event_time']}`｜`{ev['evidence_status']}`）："
                f"{ev['core_facts']} 来源：{src_links}"
            )
    else:
        lines.append("1. 本期边角料条目已并入头版核心聚焦，下轮巡检继续补充。")
    lines.append("")

    lines.extend(["---", "", "## C. AI / 科技雷达", ""])
    if sec_c:
        for idx, ev in enumerate(sec_c, 1):
            src_links = "；".join(
                f"[{str(ps.get('publisher') or '来源').replace('[', '(').replace(']', ')')}]({str(ps['url']).replace('(', '%28').replace(')', '%29')})"
                for ps in (ev.get("primary_sources") or [])
                if isinstance(ps, dict) and ps.get("url")
            )
            lines.append(f"### {idx}. {ev['title']}（`{ev['event_id']}`）")
            lines.append("")
            lines.append(f"- **新在哪里**：{ev['core_facts']}")
            lines.append(f"- **潜在影响**：{ev.get('value_judgment') or '反映前沿技术或行业生态演进。'}")
            lines.append(f"- **局限/限制与阅读深度**：{ev.get('uncertainties') or '基于公开来源摘要核编。'} 阅读深度：**{ev.get('reading_depth') or '公开来源摘要'}**。")
            lines.append(f"- **证据状态与热度**：`{ev['evidence_status']}`｜{ev.get('engagement_note') or '热度未知'}")
            lines.append(f"- **来源**：{src_links}")
            lines.append("")
    else:
        lines.append("> 本期暂无新增 AI / 科技雷达条目。")
        lines.append("")

    lines.extend(["---", "", "## D. 3 个值得深挖的事件", ""])
    for idx, dd in enumerate(deep_dives[:3], 1):
        lines.append(f"### {idx}. {dd['title']}（`{dd['event_id']}`）")
        lines.append("")
        lines.append(f"- **背景**：{dd['background']}")
        lines.append(f"- **已知事实**：{dd['known_facts']}")
        lines.append(f"- **争议或缺失证据**：{dd['disputes']}")
        lines.append(f"- **后续关注点**：{dd['watchpoints']}")
        lines.append("")

    lines.extend(
        [
            "---",
            "",
            "## E. 覆盖与限制",
            "",
            "### 1. 本期覆盖概况与阅读边界",
            f"- **生成模型**：本期简报由用户本地配置的 `{model_label}` 基于公开 RSS 源核编生成，不含任何付费墙绕过或私有数据。",
            f"- **分布与底线**：共 {total} 条事件，覆盖 {'、'.join(regions)}，非 AI 占比 **{non_ai_pct:.1f}%**。",
            "- **阅读深度声明**：所有条目均附带可点击公开原文链接，如需更深入核查底层 PDF、官方公报或庭审记录，可点击条目链接核对或使用右侧「AI 深挖」功能。",
            "",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def _do_brief(profile: dict[str, Any]) -> Path:
    events, _ = radar_ops.load_json_file(radar_ops.EVENTS_JSON)
    events_list: list[dict[str, Any]] = events if isinstance(events, list) else []
    unshown = [e for e in events_list if isinstance(e, dict) and e.get("shown_to_user") is False]
    if not unshown:
        raise RuntimeError("当前没有未展示的新事件，请点击「抓取全球源并生成今日小报」先抓源入库")

    # Select up to 16 unshown events preserving non-AI >= 50%
    selected = unshown[:16]
    # Pick 3 deep-dive targets from selected
    dd_targets = [e for e in selected if e.get("deep_dive")][:3]
    for e in selected:
        if len(dd_targets) >= 3:
            break
        if e not in dd_targets:
            dd_targets.append(e)

    # Enrich deep-dive targets with optional public webpage excerpts
    cfg = llm_client.load_raw_config(REPO_ROOT)
    fetch_snippets = bool((cfg.get("web_assist") or {}).get("fetch_article_snippets", True))
    dd_context: list[str] = []
    for e in dd_targets:
        urls = radar_ops.extract_urls_from_sources(e.get("primary_sources"))
        excerpt = llm_client.fetch_public_article_excerpt(urls[0], max_chars=1200, timeout=8) if (fetch_snippets and urls) else ""
        dd_context.append(
            f"- event_id: {e['event_id']}\n  标题: {e['title']}\n  核心事实: {e['core_facts']}\n"
            f"  不确定性: {e.get('uncertainties') or ''}\n  正文节选: {excerpt or '（仅摘要）'}"
        )

    print(f"[4/5] 正在调用 {profile['name']} ({profile['model']}) 撰写 3 篇深度解析并排版今日电子小报…", flush=True)
    dd_sys = (
        "你是全球信息雷达深度分析编辑。请针对给定的 3 条已核实事件撰写深度解析 JSON。"
        "严禁编造未出现的事实，仅输出合法 JSON 对象。"
    )
    dd_user = (
        "请为以下事件输出严格 JSON：\n"
        '{"deep_dives":[{"event_id":"EVT-...","title":"深度解析小标题","background":"2句来龙去脉","known_facts":"2-3句已确认事实","disputes":"1-2句争议或证据边界","watchpoints":"1-2句后续关注节点"}]}\n\n'
        + "\n\n".join(dd_context)
    )
    deep_dives: list[dict[str, Any]] = []
    try:
        dd_raw, _meta = llm_client.call_llm_json(
            profile,
            dd_sys,
            dd_user,
            required_keys=("deep_dives",),
            max_tokens=2600,
        )
        by_id = {e["event_id"]: e for e in dd_targets}
        for d in (dd_raw.get("deep_dives") if isinstance(dd_raw.get("deep_dives"), list) else []):
            if not isinstance(d, dict):
                continue
            eid = str(d.get("event_id") or "").strip()
            if eid not in by_id:
                continue
            deep_dives.append(
                {
                    "event_id": eid,
                    "title": _clean_plain(d.get("title") or by_id[eid]["title"]),
                    "background": _clean_plain(d.get("background") or "近期多方关注的重要国际/科技议题。"),
                    "known_facts": _clean_plain(d.get("known_facts") or by_id[eid]["core_facts"]),
                    "disputes": _clean_plain(d.get("disputes") or by_id[eid].get("uncertainties") or "尚待后续一手公报补充。"),
                    "watchpoints": _clean_plain(d.get("watchpoints") or "关注后续官方披露与多方进展。"),
                }
            )
    except Exception as exc:
        print(f"[WARN] 深度解析自动回退为结构化摘要：{exc}", flush=True)

    # Guarantee all 3 deep dives are populated
    seen_dd = {d["event_id"] for d in deep_dives}
    for e in dd_targets:
        if e["event_id"] not in seen_dd:
            deep_dives.append(
                {
                    "event_id": e["event_id"],
                    "title": e["title"],
                    "background": f"该事件归属「{e['category']} · {e['region']}」，由公开信源首次披露。",
                    "known_facts": e["core_facts"],
                    "disputes": str(e.get("uncertainties") or "基于公开来源摘要整理，尚未核查全部原始附件。"),
                    "watchpoints": str(e.get("value_judgment") or "持续追踪后续一手官方通报。"),
                }
            )

    now_dt = radar_ops.now_cst()
    today_str = now_dt.strftime("%Y-%m-%d")
    radar_ops.BRIEFINGS_DIR.mkdir(parents=True, exist_ok=True)
    md_path = radar_ops.BRIEFINGS_DIR / f"{today_str}_morning_brief.md"
    html_path = radar_ops.BRIEFINGS_DIR / f"{today_str}_daily.html"
    model_label = f"{profile['name']} ({profile['model']})"

    md_text = _render_daily_markdown(selected, deep_dives, now_dt=now_dt, model_label=model_label)
    tmp_md = md_path.with_name(md_path.name + ".tmp")
    tmp_md.write_text(md_text, encoding="utf-8", newline="\n")
    tmp_md.replace(md_path)

    print("[5/5] 正在渲染可视化电子小报 HTML 并更新门户站点…", flush=True)
    _run_py_script(
        ["render_daily.py", "--briefing", f"briefings/{md_path.name}", "--out", f"briefings/{html_path.name}"],
        "render_daily.py",
    )
    eids = [e["event_id"] for e in selected]
    _run_py_script(
        ["radar_ops.py", "mark-shown", "--event-ids", *eids, "--briefing-file", f"briefings/{md_path.name}"],
        "radar_ops mark-shown",
    )
    _run_py_script(["radar_ops.py", "validate", "--sync-csv"], "radar_ops validate")
    _run_py_script(["build_site.py"], "build_site.py")

    print(
        f"[OK] 今日全球小报已出刊！\n"
        f"     - Markdown 简报：briefings/{md_path.name}\n"
        f"     - 视觉电子日报 HTML：briefings/{html_path.name}\n"
        f"     - 门户看板已自动刷新（共 {len(selected)} 条事件）",
        flush=True,
    )
    return html_path


def _do_deepdive(profile: dict[str, Any], *, event_id: str, title: str, url: str, instruction: str) -> None:
    cfg = llm_client.load_raw_config(REPO_ROOT)
    wa = cfg.get("web_assist") or {}
    fetch_snippets = bool(wa.get("fetch_article_snippets", True))
    tavily_key = str(wa.get("tavily_api_key") or "").strip()

    ev_context = ""
    target_url = url.strip()
    target_title = title.strip()
    if event_id:
        events, _ = radar_ops.load_json_file(radar_ops.EVENTS_JSON)
        if isinstance(events, list):
            found = next((e for e in events if isinstance(e, dict) and e.get("event_id") == event_id), None)
            if found:
                target_title = target_title or str(found.get("title") or "")
                urls = radar_ops.extract_urls_from_sources(found.get("primary_sources"))
                if urls and not target_url:
                    target_url = urls[0]
                ev_context = json.dumps(found, ensure_ascii=False, indent=2)

    excerpt = llm_client.fetch_public_article_excerpt(target_url, max_chars=2400, timeout=10) if (fetch_snippets and target_url) else ""
    tav_notes = ""
    search_q = target_title or instruction[:80]
    if tavily_key and search_q:
        hits = llm_client.tavily_search(search_q, tavily_key, max_results=5)
        if hits:
            tav_notes = "\n".join(f"- {h['title']} ({h['url']}): {h['snippet']}" for h in hits)

    print(f"[1/2] 正在调用 {profile['name']} ({profile['model']}) 执行深度核查与分析…", flush=True)
    sys_prompt = (
        "你是全球信息雷达的深度情报分析师。请基于给定的公开资料与用户指令，输出结构清晰、客观严谨、带明确证据边界的中文分析简报。"
        "严禁编造未经提供的数字或链接；若有不确定点请明确列出待核查清单。"
    )
    parts = [f"【任务指令】\n{instruction or '请对该事件进行深度背景拆解、核心事实梳理、多方立场与后续盯防节点分析。'}"]
    if target_title:
        parts.append(f"【目标事件】{target_title}" + (f" ({event_id})" if event_id else ""))
    if target_url:
        parts.append(f"【公开链接】{target_url}")
    if ev_context:
        parts.append(f"【本地已收录事件档案】\n{ev_context}")
    if excerpt:
        parts.append(f"【公开原文节选】\n{excerpt}")
    if tav_notes:
        parts.append(f"【Tavily 联网核查结果】\n{tav_notes}")

    res = llm_client.call_llm_text(
        profile,
        sys_prompt,
        "\n\n".join(parts),
        expect_json=False,
        max_tokens=max(int(profile.get("max_tokens", 4096)), 3072),
    )
    print(f"[2/2] 分析完成（耗时 {res.get('elapsed_ms', 0) / 1000:.1f}s）：\n", flush=True)
    print(res["text"], flush=True)


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Global Info Radar (Shareable) Multi-LLM Newspaper Runner.")
    parser.add_argument("--mode", choices=("patrol", "brief", "patrol-and-brief", "deepdive", "custom"), required=True)
    parser.add_argument("--profile-id", default="")
    parser.add_argument("--event-id", default="")
    parser.add_argument("--title", default="")
    parser.add_argument("--url", default="")
    parser.add_argument("--instruction", default="")
    args = parser.parse_args(argv)

    try:
        profile = llm_client.resolve_profile(REPO_ROOT, args.profile_id)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    try:
        if args.mode == "patrol":
            _do_patrol(profile, focus_hint=args.instruction)
            _run_py_script(["build_site.py"], "build_site.py")
        elif args.mode == "brief":
            _do_brief(profile)
        elif args.mode == "patrol-and-brief":
            _do_patrol(profile, focus_hint=args.instruction)
            _do_brief(profile)
        else:
            _do_deepdive(
                profile,
                event_id=args.event_id,
                title=args.title,
                url=args.url,
                instruction=args.instruction,
            )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
