/* Global Info Radar — Editorial News Portal Client Logic (Pure Vanilla JS)
 * Dual-mode: 100% Offline/Static (file://, Cloudflare Pages, Vercel) + Local Multi-LLM Live Server
 */
(function () {
  "use strict";

  const EVIDENCE_ORDER = ["有原始依据", "多源支持", "单一来源", "存在争议", "尚未证实"];
  const EVIDENCE_COLORS = {
    有原始依据: "var(--ok)",
    多源支持: "var(--link)",
    单一来源: "var(--ink-muted)",
    存在争议: "var(--warn)",
    尚未证实: "var(--err)",
  };
  const EIGHT_REGIONS = [
    "中国及东亚",
    "东南亚与南亚",
    "北美",
    "欧洲",
    "中东",
    "非洲",
    "拉丁美洲",
    "大洋洲",
  ];
  const SIX_CATEGORIES = [
    "世界大事",
    "世界边角料",
    "科技与AI",
    "商业与消费",
    "科学与自然",
    "互联网与文化",
  ];
  const BOOKMARK_STORAGE_KEY = "gir_bookmarks";
  const FONT_SCALE_STORAGE_KEY = "gir_font_scale";
  const VALID_FONT_SCALES = ["md", "lg", "xl"];
  const VALID_VIEWS = ["edition", "issues", "archive", "analytics", "audit"];

  function defaultArchiveState() {
    return {
      q: "",
      region: "all",
      category: "all",
      ai: "all",
      evidence: "all",
      shown: "all",
      bookmarkedOnly: false,
      sort: "newest",
    };
  }

  function loadBookmarks() {
    try {
      const raw = localStorage.getItem(BOOKMARK_STORAGE_KEY);
      if (!raw) return new Set();
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return new Set();
      return new Set(parsed.filter((id) => typeof id === "string" && id.trim()));
    } catch (_) {
      return new Set();
    }
  }

  function saveBookmarks() {
    try {
      localStorage.setItem(
        BOOKMARK_STORAGE_KEY,
        JSON.stringify(Array.from(state.bookmarks))
      );
    } catch (_) {
      // Ignore storage quota / private-mode restrictions
    }
  }

  const state = {
    data: null,
    view: "edition",
    editionId: "",
    liveMode: false,
    liveInfo: null,
    refreshing: false,
    openDrawerEventId: "",
    drawerOrderIds: [],
    fontScale: "md",
    editionFilter: "all",
    wireShowAllB: false,
    freshShowAll: false,
    freshPanelOpen: null,
    bookmarks: loadBookmarks(),
    archive: defaultArchiveState(),
    auditSourceFilter: "all",
    auditSearch: "",
    search: {
      open: false,
      q: "",
      items: [],
      activeIdx: 0,
      prevFocus: null,
    },
    share: {
      open: false,
      editionId: "",
      saving: false,
      lastSavedPath: "",
      prevFocus: null,
    },
  };

  function isEmbeddedIframe() {
    try {
      return window.self !== window.top;
    } catch (_) {
      return true;
    }
  }

  function getPostMessageTargetOrigin() {
    return window.location.protocol === "file:" ? "*" : window.location.origin;
  }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function highlightMatch(text, query) {
    const raw = String(text ?? "");
    const q = String(query ?? "").trim();
    if (!q) return esc(raw);
    const lowerRaw = raw.toLowerCase();
    const lowerQ = q.toLowerCase();
    const idx = lowerRaw.indexOf(lowerQ);
    if (idx === -1) return esc(raw);
    const before = raw.slice(0, idx);
    const hit = raw.slice(idx, idx + q.length);
    const after = raw.slice(idx + q.length);
    return `${esc(before)}<mark class="search-hl">${esc(hit)}</mark>${esc(after)}`;
  }

  function mdInline(text) {
    const raw = String(text ?? "");
    const stash = [];
    const put = (h) => {
      const idx = stash.length;
      stash.push(h);
      return `\u0000P${idx}\u0000`;
    };
    let s = raw.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, (_, lbl, url) =>
      put(
        `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(lbl)}</a>`
      )
    );
    s = s.replace(/`([^`]+)`/g, (_, code) =>
      put(`<code class="inline-code">${esc(code)}</code>`)
    );
    s = s.replace(/\*\*([^*]+)\*\*/g, (_, bold) =>
      put(`<strong>${esc(bold)}</strong>`)
    );
    s = esc(s);
    for (let i = stash.length - 1; i >= 0; i--) {
      s = s.replace(`\u0000P${i}\u0000`, stash[i]);
    }
    return s;
  }

  function evidenceBadge(status) {
    if (!status) return "";
    const clsMap = {
      有原始依据: "badge-ok",
      多源支持: "badge-multi",
      单一来源: "badge-single",
      存在争议: "badge-warn",
      尚未证实: "badge-err",
    };
    return `<span class="badge ${clsMap[status] || "badge-single"}">${esc(status)}</span>`;
  }

  function statusBadge(status) {
    const map = {
      ok: ["badge-ok", "正常读取"],
      partial_paywall: ["badge-warn", "付费墙截断"],
      partial_truncated: ["badge-warn", "正文截断"],
      failed_blocked: ["badge-err", "访问受阻"],
      failed_http_404: ["badge-err", "HTTP 404"],
      failed_http_403: ["badge-err", "HTTP 403"],
      failed_timeout: ["badge-err", "请求超时"],
    };
    const [cls, label] = map[status] || ["badge-single", status || "未知"];
    return `<span class="badge ${cls}">${esc(label)}</span>`;
  }

  function sourceStrip(sources) {
    if (!sources || !sources.length) return "";
    const links = sources
      .map(
        (s) =>
          `<a class="source-link" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">` +
          `<span>${esc(s.label || s.publisher || s.url)}</span><span aria-hidden="true">↗</span></a>`
      )
      .join("");
    return `<div class="source-strip">${links}</div>`;
  }

  function getEventMap() {
    const map = new Map();
    for (const ev of state.data?.events || []) {
      map.set(ev.event_id, ev);
    }
    return map;
  }

  function getEdition(id) {
    const eds = state.data?.editions || [];
    return eds.find((e) => e.id === id) || eds[0] || null;
  }

  function idButton(eventId) {
    if (!eventId) return "";
    const exists = getEventMap().has(eventId);
    if (!exists) return `<span class="id-tag mono">${esc(eventId)}</span>`;
    return `<button type="button" class="id-tag mono" data-open-event="${esc(
      eventId
    )}" title="点击查看全库事件档案" style="cursor:pointer">${esc(eventId)}</button>`;
  }

  function isBookmarked(eventId) {
    return Boolean(eventId && state.bookmarks.has(eventId));
  }

  function bookmarkButton(eventId) {
    if (!eventId) return "";
    const marked = isBookmarked(eventId);
    return `<button type="button" class="bookmark-btn no-print${
      marked ? " bookmarked" : ""
    }" data-bookmark-event="${esc(eventId)}" aria-pressed="${
      marked ? "true" : "false"
    }" aria-label="${marked ? "取消收藏" : "收藏事件"}" title="${
      marked ? "已收藏（点击取消）" : "收藏 / 稍后阅读"
    }">${marked ? "★" : "☆"}</button>`;
  }

  function countValidBookmarks() {
    const evMap = getEventMap();
    let cnt = 0;
    for (const id of state.bookmarks) {
      if (evMap.has(id)) cnt++;
    }
    return cnt;
  }

  function updateDrawerBookmarkButton(eventId) {
    const btn = document.getElementById("drawerBookmarkBtn");
    if (!btn) return;
    const marked = isBookmarked(eventId);
    btn.setAttribute("data-bookmark-event", eventId || "");
    btn.setAttribute("aria-pressed", marked ? "true" : "false");
    btn.classList.toggle("bookmarked", marked);
    btn.textContent = marked ? "★ 已收藏" : "☆ 收藏";
    btn.title = marked ? "点击取消收藏" : "加入稍后阅读收藏";
  }

  function toggleBookmark(eventId, silent) {
    if (!eventId) return;
    const willAdd = !state.bookmarks.has(eventId);
    if (willAdd) state.bookmarks.add(eventId);
    else state.bookmarks.delete(eventId);
    saveBookmarks();

    // Update all visible card bookmark stars in place
    document.querySelectorAll("[data-bookmark-event]").forEach((btn) => {
      if (btn.getAttribute("data-bookmark-event") !== eventId) return;
      if (btn.id === "drawerBookmarkBtn") {
        updateDrawerBookmarkButton(eventId);
        return;
      }
      btn.classList.toggle("bookmarked", willAdd);
      btn.setAttribute("aria-pressed", willAdd ? "true" : "false");
      btn.setAttribute("aria-label", willAdd ? "取消收藏" : "收藏事件");
      btn.title = willAdd ? "已收藏（点击取消）" : "收藏 / 稍后阅读";
      btn.textContent = willAdd ? "★" : "☆";
    });

    // Update archive & edition bookmark filter counts or re-render if filtered to bookmarks only
    const bmFilter = document.getElementById("archiveBookmarkFilter");
    if (bmFilter) {
      bmFilter.textContent = `★ 仅看收藏 (${countValidBookmarks()})`;
    }
    const edBmPill = document.getElementById("editionBmFilterPill");
    if (edBmPill) {
      const edBmCnt = countCurrentEditionBookmarks();
      edBmPill.textContent = edBmCnt > 0 ? `★ 收藏 (${edBmCnt})` : "★ 收藏";
    }
    if (
      (state.view === "archive" && state.archive.bookmarkedOnly) ||
      (state.view === "edition" && state.editionFilter === "bookmarked")
    ) {
      render();
    }
    if (!silent) {
      showToast(willAdd ? `已收藏 ${eventId}` : `已取消收藏 ${eventId}`, "ok");
    }
  }

  /* ---------------- Toast Notifications ---------------- */
  function showToast(message, tone) {
    const stack = document.getElementById("toastStack");
    if (!stack) return;
    while (stack.children.length >= 4) {
      stack.firstElementChild.remove();
    }
    const el = document.createElement("div");
    el.className = `toast${tone ? ` toast-${tone}` : ""}`;
    el.textContent = String(message ?? "");
    stack.appendChild(el);
    setTimeout(() => {
      if (el.parentNode) el.remove();
    }, 3200);
  }

  /* ---------------- Theme ---------------- */
  function initTheme() {
    let saved = null;
    try {
      saved = localStorage.getItem("gir_theme");
    } catch (_) {
      saved = null;
    }
    const prefersDark =
      window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    const theme = saved || (prefersDark ? "dark" : "light");
    applyTheme(theme, false);

    const btn = document.getElementById("themeToggleBtn");
    if (btn) {
      btn.addEventListener("click", () => {
        const cur = document.documentElement.getAttribute("data-theme") || "light";
        applyTheme(cur === "dark" ? "light" : "dark", true);
      });
    }
    const printBtn = document.getElementById("printBtn");
    if (printBtn) {
      printBtn.addEventListener("click", () => window.print());
    }
  }

  function applyTheme(theme, persist) {
    const normalized = theme === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", normalized);
    if (persist) {
      try {
        localStorage.setItem("gir_theme", normalized);
      } catch (_) {
        // Ignore storage errors
      }
    }
    const btn = document.getElementById("themeToggleBtn");
    if (btn) btn.textContent = normalized === "dark" ? "浅色纸面" : "夜间阅读";
  }

  /* ---------------- Reading Comfort & Scroll Experience ---------------- */
  function prefersReducedMotion() {
    return Boolean(
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  }

  function initFontScale() {
    let saved = "md";
    try {
      const raw = localStorage.getItem(FONT_SCALE_STORAGE_KEY);
      if (raw && VALID_FONT_SCALES.includes(raw)) saved = raw;
    } catch (_) {
      saved = "md";
    }
    applyFontScale(saved, false);

    document.querySelectorAll("[data-font-scale]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = btn.getAttribute("data-font-scale") || "md";
        applyFontScale(next, true);
      });
    });
  }

  function applyFontScale(scale, persist) {
    const normalized = VALID_FONT_SCALES.includes(scale) ? scale : "md";
    state.fontScale = normalized;
    document.documentElement.setAttribute("data-font-scale", normalized);
    if (persist) {
      try {
        localStorage.setItem(FONT_SCALE_STORAGE_KEY, normalized);
      } catch (_) {
        // Ignore storage errors
      }
    }
    document.querySelectorAll("[data-font-scale]").forEach((btn) => {
      const active = btn.getAttribute("data-font-scale") === normalized;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    scheduleScrollSync();
  }

  let scrollRafPending = false;
  function scheduleScrollSync() {
    if (scrollRafPending) return;
    scrollRafPending = true;
    window.requestAnimationFrame(() => {
      scrollRafPending = false;
      syncScrollProgressAndSpy();
    });
  }

  function syncScrollProgressAndSpy() {
    const barWrap = document.getElementById("readingProgressWrap");
    const barEl = document.getElementById("readingProgressBar");
    const topBtn = document.getElementById("backToTopBtn");
    const scrollY = window.scrollY || document.documentElement.scrollTop || 0;

    if (topBtn) {
      topBtn.classList.toggle("hidden", scrollY < 460);
    }

    if (barWrap && barEl) {
      if (state.view !== "edition") {
        barWrap.classList.add("hidden");
      } else {
        const docEl = document.documentElement;
        const maxScroll = Math.max(0, docEl.scrollHeight - window.innerHeight);
        if (maxScroll <= 80) {
          barWrap.classList.add("hidden");
        } else {
          barWrap.classList.remove("hidden");
          const ratio = Math.min(1, Math.max(0, scrollY / maxScroll));
          barEl.style.transform = `scaleX(${ratio.toFixed(4)})`;
        }
      }
    }

    if (state.view === "edition") {
      const sections = Array.from(document.querySelectorAll("[data-edition-sec]"));
      if (sections.length) {
        let activeId = sections[0].getAttribute("data-edition-sec") || "";
        for (const sec of sections) {
          const rect = sec.getBoundingClientRect();
          if (rect.top <= 145) {
            activeId = sec.getAttribute("data-edition-sec") || activeId;
          } else {
            break;
          }
        }
        document.querySelectorAll("[data-sec-spy]").forEach((pill) => {
          pill.classList.toggle(
            "active",
            pill.getAttribute("data-sec-spy") === activeId
          );
        });
      }
    }
  }

  function scrollToAnchorTarget(targetId) {
    if (!targetId) return false;
    const el = document.getElementById(targetId);
    if (!el) return false;

    // Auto-open parent or self <details> if collapsed
    if (el.tagName && el.tagName.toLowerCase() === "details") {
      el.open = true;
    }
    const parentDetails = el.closest("details");
    if (parentDetails && !parentDetails.open) {
      parentDetails.open = true;
    }

    el.scrollIntoView({
      behavior: prefersReducedMotion() ? "auto" : "smooth",
      block: "start",
    });

    if (!prefersReducedMotion() && !targetId.startsWith("sec-")) {
      el.classList.remove("story-flash");
      void el.offsetWidth;
      el.classList.add("story-flash");
      setTimeout(() => {
        el.classList.remove("story-flash");
      }, 1700);
    }
    scheduleScrollSync();
    return true;
  }

  function initScrollExperience() {
    window.addEventListener("scroll", scheduleScrollSync, { passive: true });
    window.addEventListener("resize", scheduleScrollSync, { passive: true });
    const topBtn = document.getElementById("backToTopBtn");
    if (topBtn) {
      topBtn.addEventListener("click", () => {
        window.scrollTo({
          top: 0,
          behavior: prefersReducedMotion() ? "auto" : "smooth",
        });
      });
    }
    window.addEventListener("beforeprint", () => {
      document.querySelectorAll(".deep-card, .colophon-details").forEach((d) => {
        d.open = true;
      });
    });
  }

  /* ---------------- Dual-Mode Live Server Integration ---------------- */
  function renderLiveControls() {
    const badge = document.getElementById("liveStatusBadge");
    const refreshBtn = document.getElementById("refreshDataBtn");
    const appBtn = document.getElementById("openAppBtn");
    const shareLive = document.getElementById("shareLiveBlock");
    const embedded = isEmbeddedIframe();

    if (badge) badge.classList.toggle("hidden", !state.liveMode);
    if (refreshBtn) refreshBtn.classList.toggle("hidden", !state.liveMode);
    if (appBtn) appBtn.classList.toggle("hidden", !state.liveMode || embedded);
    if (shareLive) shareLive.classList.toggle("hidden", !state.liveMode);
  }

  async function probeLiveServer() {
    // Strictly skip network health checks in offline file:// mode (zero console errors!)
    if (window.location.protocol === "file:") return;
    if (window.location.protocol !== "http:" && window.location.protocol !== "https:") return;

    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), 1500) : null;
    try {
      const resp = await fetch("/api/health", {
        method: "GET",
        cache: "no-store",
        signal: controller ? controller.signal : undefined,
        headers: { Accept: "application/json" },
      });
      if (!resp.ok) return;
      const ctype = (resp.headers.get("content-type") || "").toLowerCase();
      if (!ctype.includes("json")) return;
      const info = await resp.json();
      if (info && info.ok === true) {
        state.liveMode = true;
        state.liveInfo = info;
        renderLiveControls();
        if (state.openDrawerEventId) {
          openEventDrawer(state.openDrawerEventId);
        }
        // Quietly check if server has fresher site_data.json than cached site_data.js
        refreshFromServer({ rebuild: false, silent: true });
      }
    } catch (_) {
      // Static hosting (Cloudflare Pages / Vercel) or timeout — stay silently in static mode
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  async function refreshFromServer(opts) {
    if (window.location.protocol === "file:") return false;
    if (state.refreshing) return false;
    const rebuild = Boolean(opts && opts.rebuild);
    const silent = Boolean(opts && opts.silent);

    state.refreshing = true;
    const refreshBtn = document.getElementById("refreshDataBtn");
    if (refreshBtn && !silent) {
      refreshBtn.disabled = true;
      refreshBtn.textContent = rebuild ? "重建刷新中…" : "刷新中…";
    }

    try {
      const resp = rebuild
        ? await fetch("/api/site-data/rebuild", {
            method: "POST",
            cache: "no-store",
            headers: {
              Accept: "application/json",
              "Content-Type": "application/json",
            },
            body: "{}",
          })
        : await fetch("/api/site-data", {
            method: "GET",
            cache: "no-store",
            headers: { Accept: "application/json" },
          });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const fresh = await resp.json();
      if (!fresh || !Array.isArray(fresh.events)) {
        throw new Error("返回数据格式无效");
      }

      const prevStamp = state.data?.generated_at_cst || "";
      const prevCount = (state.data?.events || []).length;
      const prevEditions = (state.data?.editions || []).length;
      const prevLatestId = state.data?.editions?.[0]?.id || "";
      const unchanged =
        silent &&
        fresh.generated_at_cst === prevStamp &&
        fresh.events.length === prevCount &&
        (fresh.editions || []).length === prevEditions;

      let switchedToNewEdition = "";
      if (!unchanged) {
        state.data = fresh;
        window.__RADAR_SITE_DATA__ = fresh;
        if (fresh.editions && fresh.editions.length) {
          const newLatestId = fresh.editions[0].id;
          const stillExists = fresh.editions.some((e) => e.id === state.editionId);
          const hasBrandNewEdition = Boolean(newLatestId && newLatestId !== prevLatestId);
          if (!stillExists || hasBrandNewEdition) {
            state.editionId = newLatestId;
            if (hasBrandNewEdition) {
              switchedToNewEdition = fresh.editions[0].edition_date || newLatestId;
            }
          }
        }
        render();
        if (state.openDrawerEventId) {
          if (getEventMap().has(state.openDrawerEventId)) {
            openEventDrawer(state.openDrawerEventId);
          } else {
            closeEventDrawer();
          }
        }
        if (state.search.open) {
          renderSearchResults();
        }
        if (state.share.open) {
          populateShareEditionSelect(state.share.editionId);
          updateShareEditionSummary();
        }
      }

      if (!silent) {
        showToast(
          switchedToNewEdition
            ? `已更新并切换至最新期号：${switchedToNewEdition}（${fresh.events.length} 条事件 · ${
                (fresh.editions || []).length
              } 期日报）`
            : rebuild
              ? `已重建并刷新最新数据（${fresh.events.length} 条事件 · ${
                  (fresh.editions || []).length
                } 期日报）`
              : `站点数据已同步更新（${fresh.events.length} 条事件）`,
          "ok"
        );
      }
      return true;
    } catch (err) {
      if (!silent) {
        showToast(`刷新数据失败：${err.message || err}`, "err");
      }
      return false;
    } finally {
      state.refreshing = false;
      if (refreshBtn) {
        refreshBtn.disabled = false;
        refreshBtn.textContent = "刷新数据";
      }
    }
  }

  function initParentMessaging() {
    window.addEventListener("message", (event) => {
      if (window.location.protocol !== "file:" && event.origin !== window.location.origin) {
        return;
      }
      if (window.parent && window.parent !== window && event.source !== window.parent) {
        return;
      }
      const msg = event && event.data;
      if (!msg || typeof msg !== "object") return;
      if (msg.type === "gir-theme" && (msg.theme === "light" || msg.theme === "dark")) {
        applyTheme(msg.theme, true);
      } else if (msg.type === "gir-reload") {
        if (window.location.protocol !== "file:") {
          if (!state.liveMode) {
            state.liveMode = true;
            renderLiveControls();
          }
          refreshFromServer({ rebuild: Boolean(msg.rebuild), silent: false });
        }
      }
    });

    window.addEventListener("storage", (e) => {
      if (e.key === "gir_theme" && (e.newValue === "light" || e.newValue === "dark")) {
        applyTheme(e.newValue, false);
      } else if (e.key === FONT_SCALE_STORAGE_KEY && VALID_FONT_SCALES.includes(e.newValue)) {
        applyFontScale(e.newValue, false);
      } else if (e.key === BOOKMARK_STORAGE_KEY) {
        state.bookmarks = loadBookmarks();
        render();
        if (state.openDrawerEventId) {
          updateDrawerBookmarkButton(state.openDrawerEventId);
        }
      }
    });
  }

  /* ---------------- Navigation Jump Helpers ---------------- */
  function jumpToArchive(overrides) {
    state.archive = Object.assign(defaultArchiveState(), overrides || {});
    state.view = "archive";
    syncHash();
    render();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function jumpToAudit(sourceFilter, searchQuery) {
    state.auditSourceFilter = sourceFilter || "all";
    state.auditSearch = searchQuery || "";
    state.view = "audit";
    syncHash();
    render();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function openEditionById(editionId) {
    const targetEd = editionId ? getEdition(editionId) : null;
    if (targetEd && targetEd.id !== state.editionId) {
      state.editionId = targetEd.id;
      state.editionFilter = "all";
      state.wireShowAllB = false;
      state.freshShowAll = false;
      state.freshPanelOpen = null;
    } else if (targetEd) {
      state.editionId = targetEd.id;
    }
    state.view = "edition";
    syncHash();
    render();
    window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? "auto" : "smooth" });
  }

  function stepEdition(delta) {
    const eds = state.data?.editions || [];
    if (!eds.length) return;
    const curIdx = eds.findIndex((e) => e.id === state.editionId);
    const baseIdx = curIdx >= 0 ? curIdx : 0;
    const nextIdx = baseIdx + delta;
    if (nextIdx >= 0 && nextIdx < eds.length) {
      openEditionById(eds[nextIdx].id);
    }
  }

  function cleanTimestampDisplay(raw) {
    if (!raw) return "";
    const m = String(raw).match(/(\d{4}-\d{2}-\d{2})[T\s](\d{2}:\d{2})/);
    if (m) return `${m[1]} ${m[2]} CST`;
    return String(raw).replace(/[（(][^）)]*[）)]/g, "").trim().slice(0, 32);
  }

  function formatCleanSubtitle(ed, d) {
    const cp = d.checkpoint || {};
    const cpTime = cleanTimestampDisplay(cp.last_successful_checkpoint_cst);
    const unshownCnt = Number(d.stats?.unshown_events || 0);
    const parts = [];
    if (ed && ed.subtitle) {
      const cutoffPart = String(ed.subtitle).split(/[｜|]/)[0] || "";
      const cleanCutoff = cleanTimestampDisplay(cutoffPart);
      if (cleanCutoff) parts.push(`本期截稿 ${cleanCutoff}`);
    }
    if (cpTime) {
      parts.push(`最新巡检水位 ${cpTime}`);
    }
    parts.push(
      `全库 ${d.events.length} 条去重事件${
        unshownCnt > 0 ? `（待出刊新线索 ${unshownCnt} 条）` : ""
      }`
    );
    return parts.join(" · ");
  }

  /* ---------------- Masthead & Nav ---------------- */
  function renderChrome() {
    const d = state.data;
    const ed = getEdition(state.editionId);
    const cp = d.checkpoint || {};
    const eds = d.editions || [];
    const curEdIdx = ed ? eds.findIndex((e) => e.id === ed.id) : -1;

    const issueLabel = document.getElementById("mastheadIssueLabel");
    const dateEl = document.getElementById("mastheadDate");
    const subEl = document.getElementById("mastheadSubtitle");
    const healthEl = document.getElementById("mastheadHealth");
    const metricsEl = document.getElementById("mastheadMetrics");
    const selectEl = document.getElementById("editionSelect");
    const prevEdBtn = document.getElementById("prevEditionBtn");
    const nextEdBtn = document.getElementById("nextEditionBtn");
    const footerEl = document.getElementById("footerBuildInfo");

    if (ed) {
      if (issueLabel) issueLabel.textContent = `第 ${String(ed.issue_number).padStart(2, "0")} 期`;
      if (dateEl) dateEl.textContent = ed.date_display || ed.edition_date;
      if (subEl) {
        subEl.textContent = formatCleanSubtitle(ed, d);
        subEl.title = ed.subtitle || "";
      }
    }

    if (healthEl) {
      const stale = Boolean(d.health?.is_stale);
      const cpStamp = cleanTimestampDisplay(cp.last_successful_checkpoint_cst) || "未知";
      healthEl.className = `badge ${stale ? "badge-warn" : "badge-ok"}`;
      healthEl.textContent = stale ? "● 巡检滞后" : "● 巡检正常";
      healthEl.title = stale
        ? `巡检水位已超过 12 小时阈值（上次成功巡检：${cpStamp}）`
        : `巡检水位正常（最新成功巡检：${cpStamp}）`;
    }

    if (metricsEl) {
      const shownCount = ed ? ed.stats.total_items : d.events.length;
      const nonAiPct =
        ed && ed.stats.total_items > 0
          ? ed.stats.non_ai_pct
          : d.stats.all_non_ai_pct;
      const unshownCnt = Number(d.stats?.unshown_events || 0);
      metricsEl.innerHTML = `
        <div class="metric-box" data-metric-nav="edition" title="查看当前期号电子报"><div class="metric-val mono">${shownCount}</div><div class="metric-lbl">本期事件</div></div>
        <div class="metric-box" data-metric-nav="analytics" title="打开态势图谱查看 AI / 非 AI 与地区分布"><div class="metric-val ok mono">${nonAiPct}%</div><div class="metric-lbl">非 AI 占比</div></div>
        <div class="metric-box" data-metric-nav="archive" title="打开全库雷达检索全部去重事件${
          unshownCnt > 0 ? `（含 ${unshownCnt} 条待出刊）` : ""
        }"><div class="metric-val accent mono">${d.events.length}</div><div class="metric-lbl">全库事件</div></div>
        <div class="metric-box" data-metric-nav="audit" title="打开来源与透明审计视图"><div class="metric-val small mono">${esc(
          (ed && ed.stats.languages_display) || d.stats.languages_display || "多语种"
        )}</div><div class="metric-lbl">来源语种</div></div>
      `;
    }

    if (selectEl) {
      selectEl.innerHTML = eds
        .map(
          (item) =>
            `<option value="${esc(item.id)}" ${
              item.id === state.editionId ? "selected" : ""
            }>第 ${String(item.issue_number).padStart(2, "0")} 期 · ${esc(
              item.edition_date
            )} (${item.stats.total_items}条)</option>`
        )
        .join("");
    }

    if (prevEdBtn) {
      const olderEd = curEdIdx >= 0 && curEdIdx + 1 < eds.length ? eds[curEdIdx + 1] : null;
      prevEdBtn.disabled = !olderEd;
      prevEdBtn.title = olderEd
        ? `阅读上一期：第 ${String(olderEd.issue_number).padStart(2, "0")} 期 · ${olderEd.edition_date}（快捷键 [）`
        : "已是创刊首期";
    }

    if (nextEdBtn) {
      const newerEd = curEdIdx > 0 ? eds[curEdIdx - 1] : null;
      nextEdBtn.disabled = !newerEd;
      nextEdBtn.title = newerEd
        ? `阅读下一期：第 ${String(newerEd.issue_number).padStart(2, "0")} 期 · ${newerEd.edition_date}（快捷键 ]）`
        : "已是最新一期";
    }

    if (footerEl) {
      footerEl.textContent = `Build ${d.generated_at_cst || "—"} · ${d.editions.length} Issues · ${
        d.events.length
      } Events · ${d.sources.length} Sources`;
    }

    // Update nav tab active states & counts
    document.querySelectorAll(".nav-tab").forEach((btn) => {
      const v = btn.getAttribute("data-view");
      btn.classList.toggle("active", v === state.view);
      btn.setAttribute("aria-selected", v === state.view ? "true" : "false");
    });
    const tIssues = document.getElementById("tab-issues");
    const tArchive = document.getElementById("tab-archive");
    const tAudit = document.getElementById("tab-audit");
    if (tIssues) tIssues.textContent = `往期期号 (${d.editions.length})`;
    if (tArchive) tArchive.textContent = `全库雷达 (${d.events.length})`;
    if (tAudit) tAudit.textContent = `透明审计 (${d.sources.length})`;

    renderLiveControls();
  }

  /* ---------------- View 1: Daily Broadsheet Edition ---------------- */
  function getFreshUnshownEvents(data) {
    const events = (data && data.events) || [];
    return events
      .filter((ev) => ev && (!ev.shown_to_user || ev.has_unshown_update))
      .sort((a, b) => {
        const ta = String(a.last_verified_at || a.first_discovered_at || "");
        const tb = String(b.last_verified_at || b.first_discovered_at || "");
        return tb.localeCompare(ta);
      });
  }

  function countCurrentEditionBookmarks() {
    const ed = getEdition(state.editionId);
    if (!ed) return 0;
    const ids = new Set();
    for (const grp of [ed.tracking, ed.A, ed.B, ed.C]) {
      for (const it of grp || []) {
        if (it && it.event_id && state.bookmarks.has(it.event_id)) {
          ids.add(it.event_id);
        }
      }
    }
    return ids.size;
  }

  function estimateEditionReadMinutes(ed) {
    if (!ed) return 1;
    const chunks = [];
    for (const t of ed.tracking || []) {
      chunks.push(t.title || "", ...(t.updates || []));
    }
    for (const a of ed.A || []) {
      chunks.push(a.title || "", a.core_facts || "", a.judgement || "");
    }
    for (const b of ed.B || []) {
      chunks.push(b.title || "", b.summary || "");
    }
    for (const c of ed.C || []) {
      chunks.push(c.title || "", c.whats_new || "", c.impact || "", c.limits || "");
    }
    for (const d of ed.D || []) {
      chunks.push(
        d.title || "",
        d.background || "",
        d.known_facts || "",
        d.disputes || "",
        d.watch_next || ""
      );
    }
    const plain = chunks.join(" ").replace(/\s+/g, "");
    return Math.max(1, Math.round(plain.length / 420));
  }

  function matchesEditionFilter(item, evMap, filter) {
    if (!filter || filter === "all") return true;
    const eid = item && item.event_id ? item.event_id : "";
    const ev = eid ? evMap.get(eid) : null;
    const isAi = Boolean(item.is_ai ?? (ev && ev.is_ai));
    const evStatus = String(item.evidence_status || (ev && ev.evidence_status) || "");
    if (filter === "non_ai") return !isAi;
    if (filter === "ai") return isAi;
    if (filter === "high_ev") {
      return evStatus === "有原始依据" || evStatus === "多源支持";
    }
    if (filter === "bookmarked") {
      return Boolean(eid && state.bookmarks.has(eid));
    }
    return true;
  }

  function wireEvDotHtml(status) {
    const color = EVIDENCE_COLORS[status] || "var(--ink-muted)";
    const tip = status ? `证据状态：${status}` : "证据状态未标注";
    return `<span class="wire-ev-dot" style="background:${color}" title="${esc(tip)}" aria-hidden="true"></span>`;
  }

  function renderEditionView() {
    const d = state.data;
    const ed = getEdition(state.editionId);
    if (!ed) {
      return `
        <section class="empty-onboarding" aria-labelledby="emptyOnboardingTitle">
          <div class="empty-onboarding-kicker mono">EVIDENCE ORBIT · FIRST RUN</div>
          <h2 id="emptyOnboardingTitle">欢迎使用证据轨道</h2>
          <p class="empty-onboarding-lead">这里会把公开来源整理成可追溯的中文简报。当前仓库使用空白数据，先采集自己的来源即可开始。</p>
          <div class="empty-onboarding-grid">
            <div class="empty-onboarding-card"><strong>第一步</strong><span>运行 <code>python scripts/doctor.py</code> 检查环境</span></div>
            <div class="empty-onboarding-card"><strong>第二步</strong><span>运行 <code>python radar_ops.py fetch-catalog</code> 采集多频道 RSS</span></div>
            <div class="empty-onboarding-card"><strong>第三步</strong><span>运行 <code>python build_site.py</code> 重建阅读站</span></div>
          </div>
          <div class="empty-onboarding-actions">
            <button type="button" class="btn btn-primary" data-metric-nav="audit">查看透明审计</button>
            <button type="button" class="btn" data-metric-nav="issues">查看运行结构</button>
          </div>
          <p class="empty-onboarding-note">可用频道包括全球新闻、AI、开源、科学、医学、网络安全、气候、硬件和专题期刊。模型配置是可选的。</p>
        </section>`;
    }
    const evMap = getEventMap();
    const eds = d?.editions || [];
    const edIdx = eds.findIndex((e) => e.id === ed.id);
    const isLatestEdition = edIdx === 0;
    const olderEd = edIdx >= 0 && edIdx + 1 < eds.length ? eds[edIdx + 1] : null;
    const newerEd = edIdx > 0 ? eds[edIdx - 1] : null;

    // Map event_id -> Deep Dive anchor id for bidirectional cross-references
    const deepAnchorByEid = new Map();
    for (const dItem of ed.D || []) {
      const anchor = `deep-${dItem.event_id || "d-" + dItem.index}`;
      if (dItem.event_id) {
        deepAnchorByEid.set(dItem.event_id, anchor);
      }
    }

    const headlineInteractiveAttrs = (eid) =>
      eid && evMap.has(eid)
        ? ` data-open-event="${esc(
            eid
          )}" tabindex="0" role="button" title="点击调阅全库核验档案与不确定性边界"`
        : "";

    const renderCardQuickLinks = (eid) => {
      const links = [];
      if (eid && deepAnchorByEid.has(eid)) {
        const targetAnchor = deepAnchorByEid.get(eid);
        links.push(
          `<a class="deep-jump-pill no-print" href="#${esc(
            targetAnchor
          )}" data-scroll-target="${esc(targetAnchor)}">✦ 含深度拆解 ↓</a>`
        );
      }
      if (eid && evMap.has(eid)) {
        links.push(
          `<button type="button" class="drawer-open-chip no-print" data-open-event="${esc(
            eid
          )}">档案详情 ▸</button>`
        );
      }
      return links.join("");
    };

    const freshEvents = isLatestEdition ? getFreshUnshownEvents(d) : [];
    const filter = state.editionFilter || "all";

    const filteredTracking = (ed.tracking || []).filter((it) =>
      matchesEditionFilter(it, evMap, filter)
    );
    const filteredA = (ed.A || []).filter((it) => matchesEditionFilter(it, evMap, filter));
    const filteredB = (ed.B || []).filter((it) => matchesEditionFilter(it, evMap, filter));
    const filteredC = (ed.C || []).filter((it) => matchesEditionFilter(it, evMap, filter));
    const filteredD = (ed.D || []).filter((it) => matchesEditionFilter(it, evMap, filter));

    const matchedItemCount =
      filteredTracking.length + filteredA.length + filteredB.length + filteredC.length;

    const allShownPool = [
      ...(ed.tracking || []),
      ...(ed.A || []),
      ...(ed.B || []),
      ...(ed.C || []),
    ];
    const highEvCount = allShownPool.filter((it) =>
      matchesEditionFilter(it, evMap, "high_ev")
    ).length;
    const edBmCount = countCurrentEditionBookmarks();
    const readMinutes = estimateEditionReadMinutes(ed);

    const parts = [];

    // 1. Edition Reader Toolbar (Section Quick-Jump + Reading Time + In-Page Filters)
    const secPills = [];
    secPills.push(
      `<a class="section-jump-pill active" href="#sec-wire" data-scroll-target="sec-wire" data-sec-spy="sec-wire">导读</a>`
    );
    if (freshEvents.length) {
      secPills.push(
        `<a class="section-jump-pill fresh-pill" href="#sec-fresh" data-scroll-target="sec-fresh" data-sec-spy="sec-fresh">新巡检 +${freshEvents.length}</a>`
      );
    }
    if (ed.tracking && ed.tracking.length) {
      secPills.push(
        `<a class="section-jump-pill" href="#sec-tracking" data-scroll-target="sec-tracking" data-sec-spy="sec-tracking">追踪 (${ed.tracking.length})</a>`
      );
    }
    if (ed.A && ed.A.length) {
      secPills.push(
        `<a class="section-jump-pill" href="#sec-a" data-scroll-target="sec-a" data-sec-spy="sec-a">A 要闻 (${ed.A.length})</a>`
      );
    }
    if (ed.B && ed.B.length) {
      secPills.push(
        `<a class="section-jump-pill" href="#sec-b" data-scroll-target="sec-b" data-sec-spy="sec-b">B 边角料 (${ed.B.length})</a>`
      );
    }
    if (ed.C && ed.C.length) {
      secPills.push(
        `<a class="section-jump-pill" href="#sec-c" data-scroll-target="sec-c" data-sec-spy="sec-c">C 科技 (${ed.C.length})</a>`
      );
    }
    if (ed.D && ed.D.length) {
      secPills.push(
        `<a class="section-jump-pill" href="#sec-d" data-scroll-target="sec-d" data-sec-spy="sec-d">D 深挖 (${ed.D.length})</a>`
      );
    }
    if (ed.E && ed.E.length) {
      secPills.push(
        `<a class="section-jump-pill" href="#sec-e" data-scroll-target="sec-e" data-sec-spy="sec-e">E 披露</a>`
      );
    }

    const filterDefs = [
      ["all", `全部 (${ed.stats.total_items})`, ""],
      ["non_ai", `非 AI (${ed.stats.non_ai_count})`, ""],
      ["ai", `AI·科技 (${ed.stats.ai_count})`, ""],
      ["high_ev", `高确证度 (${highEvCount})`, ""],
      [
        "bookmarked",
        edBmCount > 0 ? `★ 收藏 (${edBmCount})` : "★ 收藏",
        "editionBmFilterPill",
      ],
    ];

    parts.push(`
      <nav class="edition-reader-bar no-print" aria-label="版面速达与阅读筛选">
        <div class="section-jump-nav">
          <span class="reader-bar-label mono">版面速达</span>
          ${secPills.join("")}
        </div>
        <div class="edition-quick-filters">
          <span class="read-time-badge mono" title="按本期正文实字数估算阅读时长">⏱ 约 ${readMinutes} 分钟</span>
          ${filterDefs
            .map(
              ([key, lbl, domId]) =>
                `<button type="button" class="ed-filter-pill${
                  filter === key ? " active" : ""
                }" data-ed-filter="${esc(key)}"${
                  domId ? ` id="${esc(domId)}"` : ""
                }>${esc(lbl)}</button>`
            )
            .join("")}
        </div>
      </nav>
    `);

    // 2. Front-Page 1-Minute Wire Index (full readable 2-line headlines + evidence dot + region)
    const wireItems = [];
    const pushWire = (codeCls, codeText, item, fallbackPrefix) => {
      const targetId = `story-${item.event_id || fallbackPrefix + item.index}`;
      const regionShort = String(item.region_str || "")
        .split(/[｜|]/)[0]
        .trim();
      wireItems.push(
        `<a class="wire-item" href="#${esc(targetId)}" data-scroll-target="${esc(targetId)}">` +
          `${wireEvDotHtml(item.evidence_status)}` +
          `<span class="wire-code ${codeCls} mono">${esc(codeText)}</span>` +
          `<span class="wire-text">${mdInline(item.title)}</span>` +
          `${regionShort ? `<span class="wire-region">${esc(regionShort)}</span>` : ""}` +
          `</a>`
      );
    };

    for (const t of ed.tracking || []) pushWire("warn", "[追踪]", t, "tr-");
    for (const a of ed.A || []) pushWire("", `A${a.index}`, a, "a-");
    for (const c of ed.C || []) pushWire("tech", `C${c.index}`, c, "c-");

    const allB = ed.B || [];
    const defaultBCount = wireItems.length <= 6 ? allB.length : Math.min(2, allB.length);
    const shownBWire = state.wireShowAllB ? allB : allB.slice(0, defaultBCount);
    const hiddenBCount = Math.max(0, allB.length - shownBWire.length);
    for (const b of shownBWire) pushWire("dispatch", `B${b.index}`, b, "b-");

    if (wireItems.length) {
      const wireToggleHtml =
        allB.length > defaultBCount
          ? `<button type="button" class="btn btn-sm no-print" id="wireToggleBBtn">${
              state.wireShowAllB
                ? "收起部分边角料 ▴"
                : `展开全部 B 栏快讯 (+${hiddenBCount}) ▾`
            }</button>`
          : "";
      parts.push(`
        <section class="wire-index" id="sec-wire" data-edition-sec="sec-wire" aria-label="一分钟头版导读">
          <div class="wire-index-head">
            <div class="meta-left">
              <span class="wire-index-label">一分钟头版导读 · FRONT-PAGE WIRE</span>
              <span class="mono" style="color:var(--ink-muted)">共 ${ed.stats.total_items} 条 · 点击直达对应版面</span>
            </div>
            <div class="meta-right">
              ${wireToggleHtml}
              <span class="mono" style="color:var(--ink-muted)">水位 ${esc(
                cleanTimestampDisplay(ed.watermark) || ed.edition_date
              )}</span>
            </div>
          </div>
          <div class="wire-grid">${wireItems.join("")}</div>
        </section>
      `);
    }

    // 3. Latest Patrol Unshown Dispatches (only on latest issue when fresh patrol items exist)
    if (freshEvents.length) {
      const freshNonAi = freshEvents.filter((ev) => !ev.is_ai).length;
      const freshNonAiPct = Math.round((freshNonAi / freshEvents.length) * 1000) / 10;
      const autoOpen = ed.stats.total_items <= 6;
      const isFreshOpen =
        state.freshPanelOpen === null ? autoOpen : Boolean(state.freshPanelOpen);
      const visibleFresh = state.freshShowAll ? freshEvents : freshEvents.slice(0, 6);
      const cpTime = cleanTimestampDisplay(d.checkpoint?.last_successful_checkpoint_cst);

      const freshCards = visibleFresh
        .map((ev) => {
          const regText = (ev.region || []).join(" / ");
          const srcs = (ev.primary_sources || []).map((s) => ({
            url: s.url,
            label: s.publisher || s.url,
          }));
          return `
            <article class="fresh-card">
              <div>
                <div class="card-meta-row" style="margin-bottom:6px">
                  <div class="meta-left">
                    ${
                      ev.has_unshown_update && ev.shown_to_user
                        ? '<span class="badge badge-warn">新进展待播报</span>'
                        : '<span class="badge badge-live">新入库待刊</span>'
                    }
                    <span class="badge badge-single">${esc(ev.category || "未分类")}</span>
                    ${ev.is_ai ? '<span class="badge badge-ai">AI 相关</span>' : ""}
                    ${evidenceBadge(ev.evidence_status)}
                  </div>
                  <div class="meta-right mono" style="font-size:12px">
                    ${idButton(ev.event_id)}
                    ${bookmarkButton(ev.event_id)}
                  </div>
                </div>
                <h3 class="story-headline compact serif" style="margin:0 0 6px"${headlineInteractiveAttrs(
                  ev.event_id
                )}>${mdInline(ev.title)}</h3>
                ${
                  ev.core_facts && ev.core_facts[0]
                    ? `<p class="fresh-card-summary">${mdInline(ev.core_facts[0])}</p>`
                    : ""
                }
              </div>
              <div>
                <div class="card-meta-row" style="margin:0 0 6px;font-size:11.5px">
                  <span>${esc(regText || "—")}${
                    ev.event_time ? " · " + esc(ev.event_time) : ""
                  }</span>
                  <button type="button" class="drawer-open-chip" data-open-event="${esc(
                    ev.event_id
                  )}">档案详情 ▸</button>
                </div>
                ${sourceStrip(srcs)}
              </div>
            </article>
          `;
        })
        .join("");

      parts.push(`
        <section id="sec-fresh" data-edition-sec="sec-fresh" class="no-print" aria-label="最新巡检入库待出刊速递">
          <details class="fresh-patrol-panel" id="freshPatrolDetails"${
            isFreshOpen ? " open" : ""
          }>
            <summary>
              <div class="fresh-patrol-head-left">
                <span class="badge badge-live"><span class="live-dot" aria-hidden="true">●</span> 最新巡检速递</span>
                <span class="fresh-patrol-title serif">距本期早报后新增 ${
                  freshEvents.length
                } 条已核验待出刊线索</span>
              </div>
              <div class="meta-right mono">
                <span class="fresh-patrol-sub">非 AI ${freshNonAiPct}%${
                  cpTime ? " · 巡检 " + esc(cpTime) : ""
                }</span>
                <span class="deep-chevron">▼</span>
              </div>
            </summary>
            <div class="fresh-patrol-body">
              <p class="fresh-patrol-note">
                只读速览说明：以下条目已由最新巡检完成原始信源核验入库（保留真实五档证据状态，待下期 08:30 早报正式编入，不会篡改本期历史早报）。点击任意标题可展开完整核验事实与不确定性边界。
              </p>
              <div class="fresh-patrol-grid">${freshCards}</div>
              <div class="fresh-patrol-foot">
                <div>
                  ${
                    freshEvents.length > 6
                      ? `<button type="button" class="btn btn-sm" id="freshToggleAllBtn">${
                          state.freshShowAll
                            ? "收起至前 6 条 ▴"
                            : `展开全部 ${freshEvents.length} 条新线索 ▾`
                        }</button>`
                      : `<span class="mono" style="font-size:12px;color:var(--ink-muted)">已展示全部 ${freshEvents.length} 条待出刊线索</span>`
                  }
                </div>
                <button type="button" class="btn btn-sm" data-jump-unshown="1">在全库雷达筛选待出刊 (${
                  freshEvents.length
                }) →</button>
              </div>
            </div>
          </details>
        </section>
      `);
    }

    // 4. Active Edition Filter Notice
    if (filter !== "all") {
      const filterNames = {
        non_ai: "仅看非 AI 事件",
        ai: "仅看 AI · 科技相关事件",
        high_ev: "仅看高确证度（有原始依据 / 多源支持）",
        bookmarked: "仅看本期已收藏事件",
      };
      parts.push(`
        <div class="edition-filter-banner no-print">
          <span>当前阅读筛选：<strong>${esc(
            filterNames[filter] || filter
          )}</strong> · 本期匹配 <strong class="mono">${matchedItemCount} / ${
            ed.stats.total_items
          }</strong> 条</span>
          <button type="button" class="btn btn-sm" data-ed-filter="all">显示本期全部条目</button>
        </div>
      `);
      if (matchedItemCount === 0 && filteredD.length === 0) {
        parts.push(`
          <div class="empty-state">
            本期日报下暂无符合该筛选条件的条目。
            <div style="margin-top:12px">
              <button type="button" class="btn btn-primary" data-ed-filter="all">恢复查看全部条目</button>
            </div>
          </div>
        `);
      }
    }

    // 5. Continuing Coverage / Tracking
    if (filteredTracking.length) {
      const cards = filteredTracking
        .map(
          (t) => `
          <article class="tracking-card" id="story-${esc(t.event_id || "tr-" + t.index)}">
            <div class="card-meta-row">
              <div class="meta-left">
                <span class="badge badge-warn">既有事件追踪</span>
                ${idButton(t.event_id)}
                ${t.region_str ? `<span>${esc(t.region_str)}</span>` : ""}
              </div>
              <div class="meta-right">
                ${evidenceBadge(t.evidence_status)}
                ${renderCardQuickLinks(t.event_id)}
                ${bookmarkButton(t.event_id)}
              </div>
            </div>
            <h3 class="story-headline standard serif"${headlineInteractiveAttrs(
              t.event_id
            )}>${mdInline(t.title)}</h3>
            <ul class="tracking-list">
              ${(t.updates || []).map((u) => `<li>${mdInline(u)}</li>`).join("")}
            </ul>
            ${sourceStrip(t.sources)}
          </article>
        `
        )
        .join("");
      parts.push(`
        <section class="section-block" id="sec-tracking" data-edition-sec="sec-tracking">
          <div class="section-head">
            <h2 class="section-title serif">既有事件追踪与更正</h2>
            <span class="section-kicker mono">CONTINUING COVERAGE · ${filteredTracking.length}</span>
          </div>
          ${cards}
        </section>
      `);
    }

    // 6. Section A: Top 5 Broadsheet
    if (filteredA.length) {
      const lead = filteredA[0];
      const rest = filteredA.slice(1);
      const isTrueLead = lead.index === 1;
      const leadHtml = `
        <article class="lead-story" id="story-${esc(lead.event_id || "a-" + lead.index)}">
          <div>
            <div class="card-meta-row">
              <div class="meta-left">
                <span class="story-num mono">${String(lead.index).padStart(2, "0")}</span>
                ${isTrueLead ? '<span class="lead-kicker">头版头条</span>' : ""}
                <span>${esc(lead.region_str)}${
                  lead.date_str ? " · " + esc(lead.date_str) : ""
                }</span>
              </div>
              <div class="meta-right">
                ${evidenceBadge(lead.evidence_status)}
                ${idButton(lead.event_id)}
                ${bookmarkButton(lead.event_id)}
              </div>
            </div>
            <h3 class="story-headline lead serif"${headlineInteractiveAttrs(
              lead.event_id
            )}>${mdInline(lead.title)}</h3>
            <p class="story-body">${mdInline(lead.core_facts)}</p>
          </div>
          <div style="display:flex;flex-direction:column;gap:12px">
            ${
              lead.judgement
                ? `<div class="judgement-quote"><span class="judgement-label">编者价值判断</span>${mdInline(
                    lead.judgement
                  )}</div>`
                : ""
            }
            ${sourceStrip(lead.sources)}
            ${
              renderCardQuickLinks(lead.event_id)
                ? `<div class="story-action-row">${renderCardQuickLinks(lead.event_id)}</div>`
                : ""
            }
            ${lead.source_note ? `<p class="source-note">${esc(lead.source_note)}</p>` : ""}
          </div>
        </article>
      `;

      const restHtml = rest
        .map(
          (it) => `
          <article class="front-cell" id="story-${esc(it.event_id || "a-" + it.index)}">
            <div>
              <div class="card-meta-row">
                <div class="meta-left">
                  <span class="story-num mono">${String(it.index).padStart(2, "0")}</span>
                  <span>${esc(it.region_str)}${
                    it.date_str ? " · " + esc(it.date_str) : ""
                  }</span>
                </div>
                <div class="meta-right">
                  ${evidenceBadge(it.evidence_status)}
                  ${idButton(it.event_id)}
                  ${bookmarkButton(it.event_id)}
                </div>
              </div>
              <h3 class="story-headline standard serif"${headlineInteractiveAttrs(
                it.event_id
              )}>${mdInline(it.title)}</h3>
              <p class="story-body">${mdInline(it.core_facts)}</p>
            </div>
            <div style="display:flex;flex-direction:column;gap:10px">
              ${
                it.judgement
                  ? `<div class="judgement-quote"><span class="judgement-label">价值判断</span>${mdInline(
                      it.judgement
                    )}</div>`
                  : ""
              }
              ${sourceStrip(it.sources)}
              ${
                renderCardQuickLinks(it.event_id)
                  ? `<div class="story-action-row">${renderCardQuickLinks(it.event_id)}</div>`
                  : ""
              }
              ${it.source_note ? `<p class="source-note">${esc(it.source_note)}</p>` : ""}
            </div>
          </article>
        `
        )
        .join("");

      parts.push(`
        <section class="section-block" id="sec-a" data-edition-sec="sec-a">
          <div class="section-head">
            <h2 class="section-title serif">A. 今天最值得知道的 5 件事</h2>
            <span class="section-kicker mono">FRONT PAGE · ${filteredA.length}</span>
          </div>
          <div class="broadsheet-sheet">
            ${leadHtml}
            ${rest.length ? `<div class="front-columns">${restHtml}</div>` : ""}
          </div>
        </section>
      `);
    }

    // 7. Section B: World Dispatches
    if (filteredB.length) {
      const cells = filteredB
        .map(
          (it) => `
        <article class="dispatch-cell" id="story-${esc(it.event_id || "b-" + it.index)}">
          <div>
            <div class="card-meta-row">
              <div class="meta-left">
                <span class="mono" style="font-weight:700;color:var(--teal)">B${esc(
                  it.index
                )}</span>
                <span>${esc(it.region_str)}${
                  it.date_str ? " · " + esc(it.date_str) : ""
                }</span>
              </div>
              <div class="meta-right">
                ${it.is_ai ? '<span class="badge badge-ai">AI相关</span>' : ""}
                ${evidenceBadge(it.evidence_status)}
              </div>
            </div>
            <h3 class="story-headline compact serif"${headlineInteractiveAttrs(
              it.event_id
            )}>${mdInline(it.title)}</h3>
            <p class="dispatch-summary">${mdInline(it.summary)}</p>
          </div>
          <div>
            ${sourceStrip(it.sources)}
            ${
              it.event_id
                ? `<div class="story-action-row" style="margin-top:8px">
                    <div class="meta-left">${renderCardQuickLinks(it.event_id)}</div>
                    <div class="meta-right">${idButton(it.event_id)}${bookmarkButton(
                      it.event_id
                    )}</div>
                  </div>`
                : ""
            }
          </div>
        </article>
      `
        )
        .join("");
      parts.push(`
        <section class="section-block" id="sec-b" data-edition-sec="sec-b">
          <div class="section-head">
            <h2 class="section-title serif">B. 世界边角料</h2>
            <span class="section-kicker mono">WORLD DISPATCHES · ${filteredB.length}</span>
          </div>
          <div class="dispatches-grid">${cells}</div>
        </section>
      `);
    }

    // 8. Section C: AI / Tech Radar
    if (filteredC.length) {
      const items = filteredC
        .map(
          (it) => `
        <article class="tech-entry" id="story-${esc(it.event_id || "c-" + it.index)}">
          <div class="card-meta-row" style="margin-bottom:0">
            <div class="meta-left">
              <span class="mono" style="font-weight:800;color:var(--link)">C${esc(it.index)}</span>
              ${
                it.is_ai
                  ? '<span class="badge badge-ai">AI 前沿</span>'
                  : '<span class="badge badge-single">硬核科技</span>'
              }
              ${evidenceBadge(it.evidence_status)}
              ${idButton(it.event_id)}
            </div>
            <div class="meta-right mono" style="font-size:12px">
              <span>${esc(it.heat || "热度未知")}</span>
              ${renderCardQuickLinks(it.event_id)}
              ${bookmarkButton(it.event_id)}
            </div>
          </div>
          <h3 class="story-headline standard serif" style="margin:0"${headlineInteractiveAttrs(
            it.event_id
          )}>${mdInline(it.title)}</h3>
          <div class="tech-trio">
            <div class="tech-col">
              <div class="tech-col-title new">新在哪里</div>
              <p>${mdInline(it.whats_new)}</p>
            </div>
            <div class="tech-col">
              <div class="tech-col-title impact">潜在影响</div>
              <p>${mdInline(it.impact)}</p>
            </div>
            <div class="tech-col">
              <div class="tech-col-title limit">局限与阅读深度</div>
              <p>${mdInline(it.limits)}</p>
            </div>
          </div>
          ${sourceStrip(it.sources)}
        </article>
      `
        )
        .join("");
      parts.push(`
        <section class="section-block" id="sec-c" data-edition-sec="sec-c">
          <div class="section-head">
            <h2 class="section-title serif">C. AI / 科技雷达</h2>
            <span class="section-kicker mono">AI &amp; TECH DESK · ${filteredC.length}</span>
          </div>
          <div class="tech-list">${items}</div>
        </section>
      `);
    }

    // 9. Section D: 3 Deep Dives
    if (filteredD.length) {
      const cards = filteredD
        .map((it) => {
          const anchorId = `deep-${it.event_id || "d-" + it.index}`;
          const storyTarget = it.event_id ? `story-${it.event_id}` : "";
          return `
        <details class="deep-card" id="${esc(anchorId)}" open>
          <summary>
            <div style="flex:1;min-width:0">
              <div class="card-meta-row" style="margin-bottom:6px;font-size:12px">
                <div class="meta-left">
                  <span class="story-num mono">深挖 0${esc(it.index)}</span>
                  ${evidenceBadge(it.evidence_status)}
                  ${idButton(it.event_id)}
                  ${
                    storyTarget
                      ? `<a class="mono no-print" href="#${esc(
                          storyTarget
                        )}" data-scroll-target="${esc(storyTarget)}">↑ 回到正文条目</a>`
                      : ""
                  }
                </div>
                <div class="meta-right">
                  ${
                    it.event_id && evMap.has(it.event_id)
                      ? `<button type="button" class="drawer-open-chip no-print" data-open-event="${esc(
                          it.event_id
                        )}">档案详情 ▸</button>`
                      : ""
                  }
                  ${bookmarkButton(it.event_id)}
                </div>
              </div>
              <h3 class="story-headline standard serif" style="margin:0">${mdInline(
                it.title
              )}</h3>
            </div>
            <span class="deep-chevron mono">▼</span>
          </summary>
          <div class="deep-grid">
            <div class="deep-part">
              <div class="deep-part-label">01 · 背景</div>
              <p>${mdInline(it.background)}</p>
            </div>
            <div class="deep-part">
              <div class="deep-part-label facts">02 · 已知事实</div>
              <p>${mdInline(it.known_facts)}</p>
            </div>
            <div class="deep-part">
              <div class="deep-part-label dispute">03 · 争议或缺失证据</div>
              <p>${mdInline(it.disputes)}</p>
            </div>
            <div class="deep-part">
              <div class="deep-part-label watch">04 · 后续关注点</div>
              <p>${mdInline(it.watch_next)}</p>
            </div>
          </div>
        </details>
      `;
        })
        .join("");
      parts.push(`
        <section class="section-block" id="sec-d" data-edition-sec="sec-d">
          <div class="section-head">
            <h2 class="section-title serif">D. 3 个值得深挖的事件</h2>
            <div class="meta-right">
              <span class="section-kicker mono">DEEP DIVES · ${filteredD.length}</span>
              <button type="button" class="btn no-print" id="toggleAllDeepBtn">全部收起</button>
            </div>
          </div>
          <div class="deep-list">${cards}</div>
        </section>
      `);
    }

    // 10. Section E: Coverage & Limitations
    if (ed.E && ed.E.length && filter === "all") {
      const regBars = renderBarsHtml(ed.stats.region_counts || [], "alt");
      const panels = ed.E.map(
        (blk) => `
        <div class="audit-panel">
          <h3>${esc(blk.index)}. ${mdInline(blk.title)}</h3>
          <ul class="audit-ul">
            ${(blk.items || [])
              .map(
                (ln) =>
                  `<li class="${ln.sub ? "sub" : ""}">${mdInline(ln.text)}</li>`
              )
              .join("")}
          </ul>
        </div>
      `
      ).join("");
      const defaultColophonOpen = ed.stats.total_items <= 6;
      parts.push(`
        <section class="section-block" id="sec-e" data-edition-sec="sec-e">
          <div class="section-head">
            <h2 class="section-title serif">E. 覆盖与限制（透明披露）</h2>
            <span class="section-kicker mono">COLOPHON &amp; LIMITS</span>
          </div>
          ${
            regBars
              ? `<div class="audit-panel"><h3>本期地区覆盖分布（非 AI ${ed.stats.non_ai_count} / AI ${ed.stats.ai_count}）</h3>${regBars}</div>`
              : ""
          }
          <details class="colophon-details" id="colophonDetails"${
            defaultColophonOpen ? " open" : ""
          }>
            <summary>
              <span>盲区说明、抓取受限日志与阅读深度边界声明（共 ${ed.E.length} 节）</span>
              <span class="deep-chevron mono">▼</span>
            </summary>
            <div class="colophon-details-body">
              <div class="colophon-grid">${panels}</div>
            </div>
          </details>
        </section>
      `);
    }

    // 11. End-of-Edition Colophon Navigation Card
    parts.push(`
      <footer class="edition-end-nav no-print" aria-label="本期刊物阅读导航">
        <div class="edition-end-kicker mono">— ✦ 第 ${String(ed.issue_number).padStart(
          2,
          "0"
        )} 期 · ${esc(ed.edition_date)} 阅读完毕 ✦ —</div>
        <div class="edition-end-actions">
          <div class="edition-end-group">
            ${
              olderEd
                ? `<button type="button" class="btn btn-primary" data-open-edition="${esc(
                    olderEd.id
                  )}">‹ 阅读上一期（第 ${String(olderEd.issue_number).padStart(
                    2,
                    "0"
                  )} 期 · ${esc(olderEd.edition_date)}）</button>`
                : `<span class="mono" style="font-size:12px;color:var(--ink-muted)">已是创刊首期</span>`
            }
            ${
              newerEd
                ? `<button type="button" class="btn" data-open-edition="${esc(
                    newerEd.id
                  )}">阅读下一期（第 ${String(newerEd.issue_number).padStart(
                    2,
                    "0"
                  )} 期 · ${esc(newerEd.edition_date)}） ›</button>`
                : ""
            }
          </div>
          <div class="edition-end-group">
            <button type="button" class="btn btn-share-compact" data-share-edition="${esc(
              ed.id
            )}">生成本期分享文件</button>
            <button type="button" class="btn" data-jump-archive-all="1">全库雷达 (${
              d.events.length
            })</button>
            <button type="button" class="btn" data-scroll-top="1">↑ 回到顶部</button>
          </div>
        </div>
      </footer>
    `);

    return parts.join("");
  }

  /* ---------------- View 2: Issues Shelf ---------------- */
  function renderIssuesView() {
    const eds = state.data?.editions || [];
    const cards = eds
      .map((ed) => {
        const leadTitle = ed.A && ed.A[0] ? ed.A[0].title : ed.doc_title;
        const isCurrent = ed.id === state.editionId;
        return `
        <article class="issue-card">
          <div>
            <div class="card-meta-row">
              <div class="meta-left">
                <span class="lead-kicker mono">第 ${String(ed.issue_number).padStart(
                  2,
                  "0"
                )} 期</span>
                <span class="mono">${esc(ed.edition_date)}</span>
                ${isCurrent ? '<span class="badge badge-ok">当前阅读</span>' : ""}
              </div>
              <div class="meta-right">
                <span class="badge badge-single">非 AI ${ed.stats.non_ai_pct}%</span>
              </div>
            </div>
            <h3 class="story-headline standard serif">${mdInline(ed.doc_title)}</h3>
            <p class="dispatch-summary" style="margin-top:6px"><strong>头版头条：</strong>${mdInline(
              leadTitle
            )}</p>
          </div>
          <div>
            <div class="card-meta-row" style="margin-bottom:10px">
              <span class="mono">共 ${ed.stats.total_items} 条（A:${ed.A.length} · B:${
          ed.B.length
        } · C:${ed.C.length}${ed.tracking.length ? " · 追踪:" + ed.tracking.length : ""}）</span>
              <span class="mono">${esc(ed.stats.languages_display || "—")}</span>
            </div>
            <div class="issue-card-actions">
              <button type="button" class="btn btn-primary" data-open-edition="${esc(
                ed.id
              )}">打开本期电子报 →</button>
              <button type="button" class="btn btn-share-compact" data-share-edition="${esc(
                ed.id
              )}">分享本期</button>
            </div>
          </div>
        </article>
      `;
      })
      .join("");

    return `
      <section class="section-block">
        <div class="section-head">
          <h2 class="section-title serif">往期期号目录</h2>
          <span class="section-kicker mono">EDITION ARCHIVE · ${eds.length} ISSUES</span>
        </div>
        <div class="issues-grid">${cards}</div>
      </section>
    `;
  }

  /* ---------------- View 3: Full Event Archive Explorer ---------------- */
  function renderArchiveView() {
    const events = state.data?.events || [];
    const af = state.archive;

    const regionSet = new Set(events.flatMap((e) => e.region || []));
    if (af.region !== "all") regionSet.add(af.region);
    const allRegions = Array.from(regionSet).sort();

    const catSet = new Set(events.map((e) => e.category).filter(Boolean));
    if (af.category !== "all") catSet.add(af.category);
    const allCats = Array.from(catSet).sort();

    const bookmarkedCount = countValidBookmarks();
    const q = af.q.trim().toLowerCase();
    const filtered = events
      .filter((ev) => {
        if (af.region !== "all" && !(ev.region || []).includes(af.region)) return false;
        if (af.category !== "all" && ev.category !== af.category) return false;
        if (af.ai === "ai" && !ev.is_ai) return false;
        if (af.ai === "non-ai" && ev.is_ai) return false;
        if (af.evidence !== "all" && ev.evidence_status !== af.evidence) return false;
        if (af.shown === "shown" && !ev.shown_to_user) return false;
        if (af.shown === "unshown" && ev.shown_to_user) return false;
        if (af.bookmarkedOnly && !state.bookmarks.has(ev.event_id)) return false;
        if (q) {
          const hay = [
            ev.event_id,
            ev.title,
            ev.category,
            ev.event_time,
            ev.evidence_status,
            ...(ev.region || []),
            ...(ev.core_facts || []),
            ...(ev.primary_sources || []).map((s) => s.publisher || ""),
          ]
            .join(" ")
            .toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      })
      .sort((a, b) => {
        if (af.sort === "event_time") {
          return String(b.event_time || "").localeCompare(String(a.event_time || ""));
        }
        if (af.sort === "region") {
          return String((a.region || [""])[0]).localeCompare(String((b.region || [""])[0]));
        }
        return String(b.first_discovered_at || "").localeCompare(
          String(a.first_discovered_at || "")
        );
      });

    const rowsHtml = filtered.length
      ? filtered
          .map(
            (ev) => `
          <article class="archive-row" data-open-event="${esc(ev.event_id)}" tabindex="0" role="button">
            <div class="card-meta-row" style="margin-bottom:6px">
              <div class="meta-left">
                <span class="id-tag mono">${esc(ev.event_id)}</span>
                <span class="badge badge-single">${esc(ev.category || "未分类")}</span>
                ${ev.is_ai ? '<span class="badge badge-ai">AI</span>' : ""}
                ${evidenceBadge(ev.evidence_status)}
                ${
                  ev.shown_to_user
                    ? '<span class="badge badge-ok">已刊出</span>'
                    : '<span class="badge badge-warn">库存待播报</span>'
                }
              </div>
              <div class="meta-right mono" style="font-size:12px">
                <span>${esc((ev.region || []).join(" / "))}</span>
                <span>· ${esc(ev.event_time || "—")}</span>
                ${bookmarkButton(ev.event_id)}
              </div>
            </div>
            <h3 class="story-headline compact serif" style="margin:0">${mdInline(ev.title)}</h3>
            ${
              ev.core_facts && ev.core_facts[0]
                ? `<p class="archive-row-summary">${mdInline(ev.core_facts[0])}</p>`
                : ""
            }
          </article>
        `
          )
          .join("")
      : `<div class="empty-state">${
          af.bookmarkedOnly && bookmarkedCount === 0
            ? "尚未收藏任何事件，可点击事件卡片右上角 ☆ 加入稍后阅读收藏。"
            : "当前筛选条件下无匹配事件，可清空检索词或重置筛选。"
        }</div>`;

    return `
      <section class="section-block">
        <div class="section-head">
          <h2 class="section-title serif">全库事件雷达（跨期去重档案）</h2>
          <span class="section-kicker mono">MATCHED ${filtered.length} / ${events.length} EVENTS</span>
        </div>

        <div class="filter-bar">
          <div class="filter-row">
            <input id="archiveSearch" type="search" class="input-control" style="flex:1 1 240px"
              placeholder="全文检索：标题、事实、地区、日期、来源或 EVT ID…" value="${esc(af.q)}" />
            <select id="archiveRegion" class="select-control" aria-label="按地区筛选">
              <option value="all">全部地区</option>
              ${allRegions
                .map(
                  (r) =>
                    `<option value="${esc(r)}" ${af.region === r ? "selected" : ""}>${esc(
                      r
                    )}</option>`
                )
                .join("")}
            </select>
            <select id="archiveCategory" class="select-control" aria-label="按分类筛选">
              <option value="all">全部分类</option>
              ${allCats
                .map(
                  (c) =>
                    `<option value="${esc(c)}" ${af.category === c ? "selected" : ""}>${esc(
                      c
                    )}</option>`
                )
                .join("")}
            </select>
            <select id="archiveSort" class="select-control" aria-label="排序方式">
              <option value="newest" ${af.sort === "newest" ? "selected" : ""}>按发现时间最新</option>
              <option value="event_time" ${
                af.sort === "event_time" ? "selected" : ""
              }>按事件日期</option>
              <option value="region" ${af.sort === "region" ? "selected" : ""}>按地区分组</option>
            </select>
          </div>

          <div class="filter-row">
            <button type="button" class="chip-btn ${af.ai === "all" ? "active" : ""}" data-af-ai="all">全部题材</button>
            <button type="button" class="chip-btn ${af.ai === "non-ai" ? "active" : ""}" data-af-ai="non-ai">仅非 AI</button>
            <button type="button" class="chip-btn ${af.ai === "ai" ? "active" : ""}" data-af-ai="ai">仅 AI</button>
            <span class="dot-sep">|</span>
            <button type="button" class="chip-btn ${af.evidence === "all" ? "active" : ""}" data-af-ev="all">全部证据档</button>
            ${EVIDENCE_ORDER.map(
              (st) =>
                `<button type="button" class="chip-btn ${
                  af.evidence === st ? "active" : ""
                }" data-af-ev="${esc(st)}">${esc(st)}</button>`
            ).join("")}
            <span class="dot-sep">|</span>
            <button type="button" class="chip-btn ${af.shown === "all" ? "active" : ""}" data-af-shown="all">全部状态</button>
            <button type="button" class="chip-btn ${af.shown === "shown" ? "active" : ""}" data-af-shown="shown">已刊出</button>
            <button type="button" class="chip-btn ${af.shown === "unshown" ? "active" : ""}" data-af-shown="unshown">待播报</button>
            <span class="dot-sep">|</span>
            <button type="button" class="chip-btn chip-bookmark ${
              af.bookmarkedOnly ? "active" : ""
            }" id="archiveBookmarkFilter">★ 仅看收藏 (${bookmarkedCount})</button>
            <button type="button" class="btn" id="archiveResetBtn" style="margin-left:auto">重置</button>
          </div>
        </div>

        <div class="archive-list">${rowsHtml}</div>
      </section>
    `;
  }

  /* ---------------- View 4 (NEW): Analytics / Situation Map (Pure Inline SVG) ---------------- */
  function buildAiDonutSvg(nonAiCount, aiCount) {
    const total = nonAiCount + aiCount;
    const nonAiPct = total ? (nonAiCount / total) * 100 : 0;
    const aiPct = total ? (aiCount / total) * 100 : 0;
    const r = 74;
    const cx = 110;
    const cy = 104;
    const C = 2 * Math.PI * r;
    const nonAiLen = total ? (nonAiCount / total) * C : 0;
    const aiLen = total ? (aiCount / total) * C : 0;

    return `
      <svg class="donut-svg" viewBox="0 0 220 220" role="img" aria-label="AI 与非 AI 事件比例环：非 AI ${nonAiPct.toFixed(
        1
      )}%，AI ${aiPct.toFixed(1)}%">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--bg-subtle)" stroke-width="22"></circle>
        ${
          nonAiLen > 0
            ? `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--teal)" stroke-width="22"
                stroke-dasharray="${nonAiLen.toFixed(2)} ${C.toFixed(2)}"
                stroke-dashoffset="0"
                transform="rotate(-90 ${cx} ${cy})">
                <title>非 AI 事件：${nonAiCount} 条（${nonAiPct.toFixed(1)}%）</title>
              </circle>`
            : ""
        }
        ${
          aiLen > 0
            ? `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--accent)" stroke-width="22"
                stroke-dasharray="${aiLen.toFixed(2)} ${C.toFixed(2)}"
                stroke-dashoffset="${(-nonAiLen).toFixed(2)}"
                transform="rotate(-90 ${cx} ${cy})">
                <title>AI 相关事件：${aiCount} 条（${aiPct.toFixed(1)}%）</title>
              </circle>`
            : ""
        }
        <!-- 12 o'clock origin hairline -->
        <line x1="${cx}" y1="${cy - r - 13}" x2="${cx}" y2="${cy - r + 13}" stroke="var(--bg-surface)" stroke-width="2"></line>
        <!-- 50% Non-AI Redline Baseline Marker at 6 o'clock (exact 180° mark) -->
        <line x1="${cx}" y1="${cy + r - 14}" x2="${cx}" y2="${cy + r + 16}" stroke="var(--warn)" stroke-width="2.5" stroke-dasharray="3 2"></line>
        <polygon points="${cx},${cy + r + 15} ${cx - 4.5},${cy + r + 21} ${cx + 4.5},${cy + r + 21}" fill="var(--warn)"></polygon>
        <text x="${cx}" y="214" text-anchor="middle" font-size="11" font-weight="700" fill="var(--warn)">50% 非 AI 基线</text>
        <!-- Center Metric -->
        <text x="${cx}" y="${cy - 2}" text-anchor="middle" class="mono" font-size="27" font-weight="800" fill="var(--ink-primary)">${nonAiPct.toFixed(
      1
    )}%</text>
        <text x="${cx}" y="${cy + 19}" text-anchor="middle" font-size="12" fill="var(--ink-secondary)">非 AI 占比</text>
      </svg>
    `;
  }

  function buildRegionsBarSvg(regionRows, totalEvents) {
    const rowH = 34;
    const padY = 6;
    const width = 540;
    const height = padY * 2 + regionRows.length * rowH;
    const labelW = 108;
    const barX = 116;
    const barMaxW = 326;
    const maxVal = Math.max(...regionRows.map((r) => r.count), 1);

    const rowsSvg = regionRows
      .map((row, i) => {
        const y = padY + i * rowH;
        const pct = totalEvents ? ((row.count / totalEvents) * 100).toFixed(1) : "0.0";
        const w = row.count > 0 ? Math.max(8, Math.round((row.count / maxVal) * barMaxW)) : 0;
        const isZero = row.count === 0;
        return `
          <g class="svg-hit-row" data-jump-region="${esc(row.region)}" role="button" tabindex="0" aria-label="筛选地区 ${esc(
          row.region
        )}：${row.count} 条事件">
            <title>点击跳转全库雷达 · ${esc(row.region)}：${row.count} 条（占全库 ${pct}%）</title>
            <rect class="svg-row-bg" x="0" y="${y}" width="${width}" height="${rowH - 2}" rx="6"></rect>
            <text x="${labelW}" y="${y + 21}" text-anchor="end" font-size="12.5" font-weight="600" fill="${
          isZero ? "var(--ink-muted)" : "var(--ink-primary)"
        }">${esc(row.region)}</text>
            <rect x="${barX}" y="${y + 9}" width="${barMaxW}" height="15" rx="4" fill="var(--bg-subtle)"></rect>
            ${
              w > 0
                ? `<rect class="svg-bar-val" x="${barX}" y="${y + 9}" width="${w}" height="15" rx="4" fill="var(--teal)"></rect>`
                : ""
            }
            <text x="${barX + barMaxW + 10}" y="${
          y + 21
        }" class="mono" font-size="12" fill="${
          isZero ? "var(--ink-muted)" : "var(--ink-secondary)"
        }">${row.count} 条 (${pct}%)</text>
          </g>
        `;
      })
      .join("");

    return `
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="八大地区覆盖分布条形图">
        ${rowsSvg}
      </svg>
    `;
  }

  function buildEvidenceChartSvg(evidenceRows, totalEvents) {
    const width = 540;
    // Stacked proportion ribbon on top
    let cursor = 0;
    const ribbonSegs = evidenceRows
      .map((row) => {
        if (!row.count || !totalEvents) return "";
        const segW = (row.count / totalEvents) * width;
        const x = cursor;
        cursor += segW;
        return `<rect x="${x.toFixed(2)}" y="0" width="${segW.toFixed(
          2
        )}" height="14" fill="${row.color}"><title>${esc(row.tier)}：${row.count} 条</title></rect>`;
      })
      .join("");

    const ribbonSvg = `
      <svg viewBox="0 0 ${width} 14" role="img" aria-label="五档证据构成比例条" style="border-radius:999px;overflow:hidden;background:var(--bg-subtle)">
        ${ribbonSegs}
      </svg>
    `;

    const rowH = 36;
    const padY = 6;
    const height = padY * 2 + evidenceRows.length * rowH;
    const barX = 116;
    const barMaxW = 326;
    const maxVal = Math.max(...evidenceRows.map((r) => r.count), 1);

    const barsSvg = evidenceRows
      .map((row, i) => {
        const y = padY + i * rowH;
        const pct = totalEvents ? ((row.count / totalEvents) * 100).toFixed(1) : "0.0";
        const w = row.count > 0 ? Math.max(8, Math.round((row.count / maxVal) * barMaxW)) : 0;
        const isZero = row.count === 0;
        return `
          <g class="svg-hit-row" data-jump-evidence="${esc(
            row.tier
          )}" role="button" tabindex="0" aria-label="筛选证据状态 ${esc(row.tier)}：${
          row.count
        } 条事件">
            <title>点击跳转全库雷达 · ${esc(row.tier)}：${row.count} 条（${pct}%）</title>
            <rect class="svg-row-bg" x="0" y="${y}" width="${width}" height="${rowH - 2}" rx="6"></rect>
            <circle cx="14" cy="${y + 17}" r="4.5" fill="${row.color}"></circle>
            <text x="26" y="${y + 21}" font-size="12.5" font-weight="600" fill="${
          isZero ? "var(--ink-muted)" : "var(--ink-primary)"
        }">${esc(row.tier)}</text>
            <rect x="${barX}" y="${y + 10}" width="${barMaxW}" height="14" rx="4" fill="var(--bg-subtle)"></rect>
            ${
              w > 0
                ? `<rect class="svg-bar-val" x="${barX}" y="${y + 10}" width="${w}" height="14" rx="4" fill="${row.color}"></rect>`
                : ""
            }
            <text x="${barX + barMaxW + 10}" y="${
          y + 21
        }" class="mono" font-size="12" fill="${
          isZero ? "var(--ink-muted)" : "var(--ink-secondary)"
        }">${row.count} 条 (${pct}%)</text>
          </g>
        `;
      })
      .join("");

    return `
      <div class="stacked-ribbon-wrap">${ribbonSvg}</div>
      <div class="svg-chart-wrap">
        <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="五档证据状态分布条形图">
          ${barsSvg}
        </svg>
      </div>
    `;
  }

  function buildTimelineColumnSvg(dateSeries) {
    if (!dateSeries.length) {
      return `<div class="empty-state" style="padding:20px">暂无可绘制的事件日期记录。</div>`;
    }
    const width = 760;
    const height = 228;
    const padL = 42;
    const padR = 16;
    const padT = 26;
    const padB = 34;
    const plotW = width - padL - padR;
    const plotH = height - padT - padB;

    const maxTotal = Math.max(...dateSeries.map((d) => d.total), 1);
    const yTicks =
      maxTotal <= 3
        ? Array.from({ length: maxTotal + 1 }, (_, i) => i)
        : [0, Math.round(maxTotal / 2), maxTotal];

    const gridSvg = yTicks
      .map((tick) => {
        const y = padT + plotH - (tick / maxTotal) * plotH;
        return `
          <line x1="${padL}" y1="${y.toFixed(1)}" x2="${width - padR}" y2="${y.toFixed(
          1
        )}" stroke="var(--rule-hairline)" stroke-width="1" ${
          tick === 0 ? "" : 'stroke-dasharray="3 3"'
        }></line>
          <text x="${padL - 8}" y="${(y + 4).toFixed(
          1
        )}" text-anchor="end" class="mono" font-size="11" fill="var(--ink-muted)">${tick}</text>
        `;
      })
      .join("");

    const n = dateSeries.length;
    const slotW = plotW / n;
    const colW = Math.max(12, Math.min(44, slotW * 0.58));
    const labelStep = n > 14 ? Math.ceil(n / 12) : 1;

    const colsSvg = dateSeries
      .map((item, idx) => {
        const cx = padL + slotW * idx + slotW / 2;
        const x = cx - colW / 2;
        const totalH = (item.total / maxTotal) * plotH;
        const nonAiH = (item.nonAi / maxTotal) * plotH;
        const aiH = (item.ai / maxTotal) * plotH;
        const yBottom = padT + plotH;
        const yNonAi = yBottom - nonAiH;
        const yAi = yNonAi - aiH;
        const yTop = yBottom - totalH;
        const shortDate = item.date.length >= 10 ? item.date.slice(5, 10) : item.date;
        const showLabel = idx % labelStep === 0 || idx === n - 1;

        return `
          <g class="svg-col-hit" data-jump-date="${esc(
            item.date
          )}" role="button" tabindex="0" aria-label="按日期 ${esc(item.date)} 检索：共 ${
          item.total
        } 条事件">
            <title>${esc(item.date)}：共 ${item.total} 条（非 AI ${item.nonAi} / AI ${
          item.ai
        }）· 点击检索</title>
            <rect class="svg-col-bg" x="${(cx - slotW / 2 + 2).toFixed(1)}" y="${padT - 16}" width="${Math.max(
          slotW - 4,
          10
        ).toFixed(1)}" height="${plotH + 38}" rx="6"></rect>
            ${
              nonAiH > 0
                ? `<rect x="${x.toFixed(1)}" y="${yNonAi.toFixed(1)}" width="${colW.toFixed(
                    1
                  )}" height="${nonAiH.toFixed(1)}" rx="2" fill="var(--teal)"></rect>`
                : ""
            }
            ${
              aiH > 0
                ? `<rect x="${x.toFixed(1)}" y="${yAi.toFixed(1)}" width="${colW.toFixed(
                    1
                  )}" height="${aiH.toFixed(1)}" rx="2" fill="var(--accent)"></rect>`
                : ""
            }
            <text x="${cx.toFixed(1)}" y="${(yTop - 6).toFixed(
          1
        )}" text-anchor="middle" class="mono" font-size="11.5" font-weight="700" fill="var(--ink-primary)">${
          item.total
        }</text>
            ${
              showLabel
                ? `<text x="${cx.toFixed(1)}" y="${
                    height - 10
                  }" text-anchor="middle" class="mono" font-size="11" fill="var(--ink-secondary)">${esc(
                    shortDate
                  )}</text>`
                : ""
            }
          </g>
        `;
      })
      .join("");

    return `
      <div class="svg-chart-wrap">
        <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="事件日期分布柱状图">
          ${gridSvg}
          ${colsSvg}
        </svg>
      </div>
    `;
  }

  function buildSourceHealthDonutSvg(okCnt, partialCnt, failedCnt, otherCnt) {
    const total = okCnt + partialCnt + failedCnt + otherCnt;
    const okPct = total ? ((okCnt / total) * 100).toFixed(1) : "0.0";
    const r = 62;
    const cx = 90;
    const cy = 90;
    const C = 2 * Math.PI * r;
    const segs = [
      { label: "正常读取", count: okCnt, color: "var(--ok)" },
      { label: "付费墙/截断", count: partialCnt, color: "var(--warn)" },
      { label: "受阻/失败", count: failedCnt, color: "var(--err)" },
      { label: "其他状态", count: otherCnt, color: "var(--ink-muted)" },
    ];
    let offset = 0;
    const circles = segs
      .map((s) => {
        if (!s.count || !total) return "";
        const len = (s.count / total) * C;
        const html = `<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${
          s.color
        }" stroke-width="18" stroke-dasharray="${len.toFixed(2)} ${C.toFixed(
          2
        )}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 ${cx} ${cy})"><title>${
          s.label
        }：${s.count} 条</title></circle>`;
        offset += len;
        return html;
      })
      .join("");

    return `
      <svg width="176" height="176" viewBox="0 0 180 180" role="img" aria-label="来源健康度环图：正常率 ${okPct}%">
        <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--bg-subtle)" stroke-width="18"></circle>
        ${circles}
        <text x="${cx}" y="${cy - 2}" text-anchor="middle" class="mono" font-size="24" font-weight="800" fill="var(--ink-primary)">${okPct}%</text>
        <text x="${cx}" y="${cy + 17}" text-anchor="middle" font-size="11.5" fill="var(--ink-secondary)">正常读取率</text>
      </svg>
    `;
  }

  function renderAnalyticsView() {
    const d = state.data;
    const events = d.events || [];
    const sources = d.sources || [];
    const totalEvents = events.length;

    // 1. AI vs Non-AI
    let aiCount = 0;
    let nonAiCount = 0;
    let shownCount = 0;
    for (const ev of events) {
      if (ev.is_ai) aiCount++;
      else nonAiCount++;
      if (ev.shown_to_user) shownCount++;
    }
    const nonAiPct = totalEvents ? (nonAiCount / totalEvents) * 100 : 0;
    const aiPct = totalEvents ? (aiCount / totalEvents) * 100 : 0;
    const meetsBaseline = nonAiPct >= 50;

    // 2. Eight Canonical Regions + Extra Tags
    const regMap = new Map();
    for (const ev of events) {
      for (const r of ev.region || []) {
        const key = String(r).trim();
        if (!key) continue;
        regMap.set(key, (regMap.get(key) || 0) + 1);
      }
    }
    const eightRegionRows = EIGHT_REGIONS.map((reg, idx) => ({
      region: reg,
      count: regMap.get(reg) || 0,
      order: idx,
    })).sort((a, b) => b.count - a.count || a.order - b.order);

    const canonicalSet = new Set(EIGHT_REGIONS);
    const extraRegions = Array.from(regMap.entries())
      .filter(([reg]) => !canonicalSet.has(reg))
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
    const coveredEightCount = eightRegionRows.filter((r) => r.count > 0).length;

    // 3. Five Evidence Tiers
    const evTierMap = new Map();
    for (const ev of events) {
      const st = String(ev.evidence_status || "").trim();
      if (st) evTierMap.set(st, (evTierMap.get(st) || 0) + 1);
    }
    const evidenceRows = EVIDENCE_ORDER.map((tier) => ({
      tier,
      count: evTierMap.get(tier) || 0,
      color: EVIDENCE_COLORS[tier] || "var(--ink-muted)",
    }));

    // 4. Event Timeline by Date
    const dateMap = new Map();
    for (const ev of events) {
      const rawTime = String(ev.event_time || ev.first_discovered_at || "");
      const m = rawTime.match(/\d{4}-\d{2}-\d{2}/);
      const dateKey = m ? m[0] : "未知日期";
      if (!dateMap.has(dateKey)) {
        dateMap.set(dateKey, { date: dateKey, total: 0, nonAi: 0, ai: 0 });
      }
      const bucket = dateMap.get(dateKey);
      bucket.total++;
      if (ev.is_ai) bucket.ai++;
      else bucket.nonAi++;
    }
    const dateSeries = Array.from(dateMap.values()).sort((a, b) =>
      a.date.localeCompare(b.date)
    );

    // 5. Six Categories
    const catStats = new Map();
    for (const c of SIX_CATEGORIES) {
      catStats.set(c, { name: c, total: 0, ai: 0, nonAi: 0, shown: 0 });
    }
    for (const ev of events) {
      const c = String(ev.category || "未分类");
      if (!catStats.has(c)) {
        catStats.set(c, { name: c, total: 0, ai: 0, nonAi: 0, shown: 0 });
      }
      const item = catStats.get(c);
      item.total++;
      if (ev.is_ai) item.ai++;
      else item.nonAi++;
      if (ev.shown_to_user) item.shown++;
    }
    const categoryCardsHtml = Array.from(catStats.values())
      .map((cat) => {
        const share = totalEvents ? ((cat.total / totalEvents) * 100).toFixed(1) : "0.0";
        const nonAiW = cat.total ? Math.round((cat.nonAi / cat.total) * 100) : 0;
        const aiW = cat.total ? 100 - nonAiW : 0;
        return `
          <button type="button" class="category-card" data-jump-category="${esc(cat.name)}">
            <div class="category-card-top">
              <span class="category-card-name serif">${esc(cat.name)}</span>
              <span class="category-card-count mono">${cat.total} <span style="font-size:12px;font-weight:500;color:var(--ink-muted)">(${share}%)</span></span>
            </div>
            <div class="category-card-bar" aria-hidden="true">
              <div style="width:${nonAiW}%;background:var(--teal)"></div>
              <div style="width:${aiW}%;background:var(--accent)"></div>
            </div>
            <div class="category-card-foot mono">
              <span>已刊 ${cat.shown} · 待播 ${cat.total - cat.shown}</span>
              <span>${cat.ai > 0 ? `非AI ${cat.nonAi} / AI ${cat.ai}` : "全非 AI"}</span>
            </div>
          </button>
        `;
      })
      .join("");

    // 6. Source Health Distribution
    let okSrc = 0;
    let partialSrc = 0;
    let failedSrc = 0;
    let otherSrc = 0;
    const subStatusCounts = new Map();
    for (const s of sources) {
      const st = String(s.status || "unknown");
      subStatusCounts.set(st, (subStatusCounts.get(st) || 0) + 1);
      if (st === "ok") okSrc++;
      else if (st.startsWith("partial_")) partialSrc++;
      else if (st.startsWith("failed_")) failedSrc++;
      else otherSrc++;
    }
    const totalSources = sources.length;
    const pctStr = (n) => (totalSources ? ((n / totalSources) * 100).toFixed(1) : "0.0");
    const subStatusHtml = Array.from(subStatusCounts.entries())
      .sort((a, b) => b[1] - a[1])
      .map(
        ([st, cnt]) =>
          `<span class="id-tag mono">${esc(st)}: <strong>${cnt}</strong></span>`
      )
      .join("");

    return `
      <section class="section-block">
        <div class="section-head">
          <h2 class="section-title serif">全球信息态势图谱</h2>
          <span class="section-kicker mono">DATA DESK · ${totalEvents} EVENTS · ${totalSources} SOURCES</span>
        </div>

        <div class="analytics-kpi-strip">
          <div class="analytics-kpi">
            <div class="analytics-kpi-label">全库去重事件</div>
            <div class="analytics-kpi-val mono">${totalEvents}</div>
            <div class="analytics-kpi-sub mono">已刊出 ${shownCount} · 待播报 ${totalEvents - shownCount}</div>
          </div>
          <div class="analytics-kpi">
            <div class="analytics-kpi-label">非 AI 均衡度（基线 ≥50%）</div>
            <div class="analytics-kpi-val ${meetsBaseline ? "teal" : "accent"} mono">${nonAiPct.toFixed(1)}%</div>
            <div class="analytics-kpi-sub">${meetsBaseline ? "✓ 符合 ≥50% 非 AI 红线" : "⚠ 低于 50% 非 AI 红线"}</div>
          </div>
          <div class="analytics-kpi">
            <div class="analytics-kpi-label">八大地理区覆盖</div>
            <div class="analytics-kpi-val mono">${coveredEightCount} / 8</div>
            <div class="analytics-kpi-sub">跨区与专题标签 ${extraRegions.length} 类</div>
          </div>
          <div class="analytics-kpi">
            <div class="analytics-kpi-label">原始来源正常读取率</div>
            <div class="analytics-kpi-val ok mono">${pctStr(okSrc)}%</div>
            <div class="analytics-kpi-sub mono">${okSrc} / ${totalSources} 条来源正常</div>
          </div>
        </div>

        <div class="analytics-grid">
          <!-- 1. AI vs Non-AI Balance Donut -->
          <div class="analytics-card">
            <div class="analytics-card-head">
              <h3 class="analytics-card-title serif">AI vs 非 AI 题材均衡环</h3>
              <span class="analytics-card-hint">点击图例直达筛选</span>
            </div>
            <div class="donut-layout">
              ${buildAiDonutSvg(nonAiCount, aiCount)}
              <div class="donut-legend">
                <button type="button" class="donut-legend-item" data-jump-ai="non-ai">
                  <span style="display:inline-flex;align-items:center;gap:8px;font-weight:600">
                    <span class="legend-dot" style="background:var(--teal)"></span>
                    <span>非 AI 全球议题</span>
                  </span>
                  <span class="mono" style="font-weight:700">${nonAiCount} 条 (${nonAiPct.toFixed(1)}%)</span>
                </button>
                <button type="button" class="donut-legend-item" data-jump-ai="ai">
                  <span style="display:inline-flex;align-items:center;gap:8px;font-weight:600">
                    <span class="legend-dot" style="background:var(--accent)"></span>
                    <span>AI 前沿与影响</span>
                  </span>
                  <span class="mono" style="font-weight:700">${aiCount} 条 (${aiPct.toFixed(1)}%)</span>
                </button>
                <div class="donut-baseline-note">
                  编辑部均衡约束：每期与全库均须保持 <strong>非 AI 议题 ≥ 50%</strong>，当前高于红线
                  <strong class="mono">${(nonAiPct - 50).toFixed(1)}</strong> 个百分点。
                </div>
              </div>
            </div>
          </div>

          <!-- 2. Five-Tier Evidence Distribution -->
          <div class="analytics-card">
            <div class="analytics-card-head">
              <h3 class="analytics-card-title serif">五档证据状态分布</h3>
              <span class="analytics-card-hint">点击任一档位跳至全库雷达</span>
            </div>
            ${buildEvidenceChartSvg(evidenceRows, totalEvents)}
          </div>

          <!-- 3. Eight Regions Coverage Bar Chart -->
          <div class="analytics-card span-2">
            <div class="analytics-card-head">
              <h3 class="analytics-card-title serif">八大地区覆盖分布条形图</h3>
              <span class="analytics-card-hint">点击任意地区条形直达全库雷达对应筛选（跨区事件计入多个关联区）</span>
            </div>
            <div class="svg-chart-wrap">
              ${buildRegionsBarSvg(eightRegionRows, totalEvents)}
            </div>
            ${
              extraRegions.length
                ? `<div class="region-extra-tags">
                    <span>跨区 / 专题标签：</span>
                    ${extraRegions
                      .map(
                        ([reg, cnt]) =>
                          `<button type="button" class="chip-btn" data-jump-region="${esc(
                            reg
                          )}">${esc(reg)} <span class="mono">(${cnt})</span></button>`
                      )
                      .join("")}
                  </div>`
                : ""
            }
          </div>

          <!-- 4. Event Timeline Column Chart -->
          <div class="analytics-card span-2">
            <div class="analytics-card-head">
              <h3 class="analytics-card-title serif">事件时间轴分布（按事件日期）</h3>
              <div class="timeline-legend">
                <span class="timeline-legend-pair"><span class="legend-dot" style="background:var(--teal)"></span>非 AI 事件</span>
                <span class="timeline-legend-pair"><span class="legend-dot" style="background:var(--accent)"></span>AI 事件</span>
                <span class="analytics-card-hint">· 点击日期柱条检索当日事件</span>
              </div>
            </div>
            ${buildTimelineColumnSvg(dateSeries)}
          </div>

          <!-- 5. Six Categories Structure Cards -->
          <div class="analytics-card span-2">
            <div class="analytics-card-head">
              <h3 class="analytics-card-title serif">六大栏目结构卡片</h3>
              <span class="analytics-card-hint">点击栏目卡片进入全库雷达对应分类</span>
            </div>
            <div class="category-cards-grid">${categoryCardsHtml}</div>
          </div>

          <!-- 6. Source Health Distribution -->
          <div class="analytics-card span-2">
            <div class="analytics-card-head">
              <h3 class="analytics-card-title serif">来源健康度分布</h3>
              <span class="analytics-card-hint">点击状态卡片跳转透明审计对应日志</span>
            </div>
            <div class="source-health-layout">
              ${buildSourceHealthDonutSvg(okSrc, partialSrc, failedSrc, otherSrc)}
              <div>
                <div class="health-buckets">
                  <button type="button" class="health-bucket-card ok" data-jump-audit="ok">
                    <span class="health-bucket-val mono" style="color:var(--ok)">${okSrc}</span>
                    <span class="health-bucket-lbl">正常读取</span>
                    <span class="health-bucket-sub mono">占比 ${pctStr(okSrc)}%</span>
                  </button>
                  <button type="button" class="health-bucket-card warn" data-jump-audit="partial">
                    <span class="health-bucket-val mono" style="color:var(--warn)">${partialSrc}</span>
                    <span class="health-bucket-lbl">付费墙 / 截断</span>
                    <span class="health-bucket-sub mono">占比 ${pctStr(partialSrc)}%</span>
                  </button>
                  <button type="button" class="health-bucket-card err" data-jump-audit="failed">
                    <span class="health-bucket-val mono" style="color:var(--err)">${failedSrc}</span>
                    <span class="health-bucket-lbl">受阻 / 失败</span>
                    <span class="health-bucket-sub mono">占比 ${pctStr(failedSrc)}%</span>
                  </button>
                </div>
                ${
                  subStatusHtml
                    ? `<div class="substatus-strip" aria-label="细分状态计数">${subStatusHtml}</div>`
                    : ""
                }
              </div>
            </div>
          </div>
        </div>
      </section>
    `;
  }

  /* ---------------- View 5: Radar Audit & Sources ---------------- */
  function renderBarsHtml(pairs, variant) {
    if (!pairs || !pairs.length) return "";
    const maxVal = Math.max(...pairs.map((p) => p[1]), 1);
    return `<div class="bar-grid">${pairs
      .map(([lbl, cnt]) => {
        const w = Math.max(8, Math.round((cnt / maxVal) * 100));
        return `
          <div>
            <div class="bar-row-head"><span>${esc(lbl)}</span><span class="mono">${cnt}</span></div>
            <div class="bar-track"><div class="bar-fill ${variant || ""}" style="width:${w}%"></div></div>
          </div>
        `;
      })
      .join("")}</div>`;
  }

  function renderAuditView() {
    const d = state.data;
    const cp = d.checkpoint || {};
    const auto = cp.automation_status || {};
    const sources = d.sources || [];

    const q = state.auditSearch.trim().toLowerCase();
    const filteredSources = sources.filter((s) => {
      if (state.auditSourceFilter === "ok" && s.status !== "ok") return false;
      if (
        state.auditSourceFilter === "partial" &&
        !String(s.status || "").startsWith("partial_")
      )
        return false;
      if (
        state.auditSourceFilter === "failed" &&
        !String(s.status || "").startsWith("failed_")
      )
        return false;
      if (q) {
        const hay = `${s.publisher || ""} ${s.domain || ""} ${s.access_note || ""} ${(
          s.event_ids || []
        ).join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const queueCards = (cp.deferred_verified_queue || [])
      .map(
        (item) => `
        <div class="audit-panel">
          <div class="card-meta-row" style="margin-bottom:6px">
            <div class="meta-left">
              <span class="badge ${
                item.priority === "high" ? "badge-warn" : "badge-single"
              }">${item.priority === "high" ? "高优先级" : "常规待核"}</span>
              <span>${esc(item.region || "—")}</span>
              <span class="mono">${esc(String(item.language || "").toUpperCase())}</span>
            </div>
            <span class="mono" style="font-size:12px">${esc(item.added_at_cst || "")}</span>
          </div>
          <h3 style="margin-bottom:6px">${esc(item.topic || "")}</h3>
          <p class="dispatch-summary">${esc(item.reason || "")}</p>
          ${
            item.url
              ? `<div style="margin-top:10px"><a class="source-link" href="${esc(
                  item.url
                )}" target="_blank" rel="noopener noreferrer"><span>线索入口</span><span>↗</span></a></div>`
              : ""
          }
        </div>
      `
      )
      .join("");

    return `
      <section class="section-block">
        <div class="section-head">
          <h2 class="section-title serif">巡检状态与透明审计</h2>
          <span class="section-kicker mono">SYSTEM TELEMETRY &amp; SOURCE LOG</span>
        </div>

        <div class="colophon-grid">
          <div class="audit-panel">
            <h3>水位线与自动化状态</h3>
            <ul class="audit-ul">
              <li><strong>最近成功巡检（CST）</strong>：<code class="inline-code">${esc(
                cp.last_successful_checkpoint_cst || "—"
              )}</code></li>
              <li><strong>最近早报出刊（CST）</strong>：<code class="inline-code">${esc(
                cp.last_briefing_sent_at_cst || "—"
              )}</code></li>
              <li><strong>巡检排期</strong>：<code class="inline-code">${esc(
                auto.patrol_schedule_cst || "0 2,8,14,20 * * *"
              )}</code>（${auto.scheduled_patrol_enabled ? "已标记启用" : "未标记启用"}）</li>
              <li><strong>早报排期</strong>：<code class="inline-code">${esc(
                auto.morning_brief_schedule_cst || "30 8 * * *"
              )}</code>（${auto.scheduled_morning_brief_enabled ? "已标记启用" : "未标记启用"}）</li>
              <li><strong>全库事件统计</strong>：共 ${d.events.length} 条（已刊出 ${
      d.stats.shown_events
    } / 待播报 ${d.stats.unshown_events} / 非 AI 占 ${d.stats.all_non_ai_pct}%）</li>
            </ul>
          </div>

          <div class="audit-panel">
            <h3>重点待补齐覆盖盲区</h3>
            <ul class="audit-ul">
              ${(cp.coverage_gaps_to_prioritize || [])
                .map((g) => `<li>${esc(g)}</li>`)
                .join("") || "<li>暂无记录</li>"}
            </ul>
          </div>
        </div>

        <div class="colophon-grid">
          <div class="audit-panel">
            <h3>全库地区分布（${d.events.length} 条事件关联）</h3>
            ${renderBarsHtml(d.stats.all_region_counts || [])}
          </div>
          <div class="audit-panel">
            <h3>全库证据五档分布</h3>
            ${renderBarsHtml(d.stats.all_evidence_counts || [], "alt")}
          </div>
        </div>

        <div class="section-head" style="margin-top:8px">
          <h2 class="section-title serif">下轮巡检待核实队列</h2>
          <span class="section-kicker mono">DEFERRED QUEUE · ${
            (cp.deferred_verified_queue || []).length
          }</span>
        </div>
        <div class="colophon-grid">${queueCards || '<div class="empty-state">当前待核实队列为空。</div>'}</div>

        <div class="section-head" style="margin-top:8px">
          <h2 class="section-title serif">来源访问审计日志</h2>
          <span class="section-kicker mono">SOURCES · ${filteredSources.length} / ${
      sources.length
    }</span>
        </div>

        <div class="filter-bar">
          <div class="filter-row">
            <button type="button" class="chip-btn ${
              state.auditSourceFilter === "all" ? "active" : ""
            }" data-sf="all">全部来源 (${sources.length})</button>
            <button type="button" class="chip-btn ${
              state.auditSourceFilter === "ok" ? "active" : ""
            }" data-sf="ok">正常读取 (${
      sources.filter((s) => s.status === "ok").length
    })</button>
            <button type="button" class="chip-btn ${
              state.auditSourceFilter === "partial" ? "active" : ""
            }" data-sf="partial">付费墙/截断 (${
      sources.filter((s) => String(s.status || "").startsWith("partial_")).length
    })</button>
            <button type="button" class="chip-btn ${
              state.auditSourceFilter === "failed" ? "active" : ""
            }" data-sf="failed">受阻/404 (${
      sources.filter((s) => String(s.status || "").startsWith("failed_")).length
    })</button>
            <input id="auditSearchInput" type="search" class="input-control" style="margin-left:auto;min-width:210px"
              placeholder="筛选域名 / 媒体 / 备注…" value="${esc(state.auditSearch)}" />
          </div>
        </div>

        <div class="table-wrap">
          <table class="audit-table">
            <thead>
              <tr>
                <th>状态</th>
                <th>媒体 / 域名</th>
                <th>语种</th>
                <th>访问备注与边界说明</th>
                <th>关联事件</th>
              </tr>
            </thead>
            <tbody>
              ${
                filteredSources.length
                  ? filteredSources
                      .map(
                        (s) => `
                <tr>
                  <td>${statusBadge(s.status)}</td>
                  <td>
                    <a href="${esc(
                      s.url
                    )}" target="_blank" rel="noopener noreferrer" style="font-weight:600">${esc(
                          s.publisher || s.domain || "—"
                        )}</a>
                    <div class="mono" style="font-size:12px;color:var(--ink-muted)">${esc(
                      s.domain || ""
                    )}</div>
                  </td>
                  <td class="mono">${esc(String(s.language || "—").toUpperCase())}</td>
                  <td>${esc(s.access_note || "—")}</td>
                  <td>${
                    (s.event_ids || []).length
                      ? s.event_ids.map((id) => idButton(id)).join(" ")
                      : '<span style="color:var(--ink-muted)">未入库</span>'
                  }</td>
                </tr>
              `
                      )
                      .join("")
                  : '<tr><td colspan="5" style="text-align:center;color:var(--ink-muted)">无匹配来源记录</td></tr>'
              }
            </tbody>
          </table>
        </div>
      </section>
    `;
  }

  /* ---------------- Event Detail Drawer ---------------- */
  function computeDrawerSequence(currentEventId) {
    const evMap = getEventMap();
    const seen = new Set();
    const list = [];
    const pushId = (id) => {
      if (id && evMap.has(id) && !seen.has(id)) {
        seen.add(id);
        list.push(id);
      }
    };

    if (state.view === "edition") {
      const ed = getEdition(state.editionId);
      if (ed) {
        for (const grp of [ed.tracking, ed.A, ed.B, ed.C, ed.D]) {
          for (const it of grp || []) {
            if (it && it.event_id) pushId(it.event_id);
          }
        }
        const eds = state.data?.editions || [];
        if (eds.length && eds[0].id === ed.id) {
          for (const fv of getFreshUnshownEvents(state.data)) {
            pushId(fv.event_id);
          }
        }
      }
    } else if (state.view === "archive") {
      document.querySelectorAll("#appMain [data-open-event]").forEach((el) => {
        pushId(el.getAttribute("data-open-event"));
      });
    }

    if (!list.length || (currentEventId && !seen.has(currentEventId))) {
      for (const ev of state.data?.events || []) {
        pushId(ev.event_id);
      }
    }
    return list;
  }

  function updateDrawerStepper(currentEventId) {
    const stepperEl = document.getElementById("drawerStepper");
    const posEl = document.getElementById("drawerStepPos");
    const prevBtn = document.getElementById("drawerPrevBtn");
    const nextBtn = document.getElementById("drawerNextBtn");
    const seq = computeDrawerSequence(currentEventId);
    state.drawerOrderIds = seq;
    const idx = seq.indexOf(currentEventId);

    if (!stepperEl) return;
    if (seq.length <= 1 || idx === -1) {
      stepperEl.classList.add("hidden");
      return;
    }
    stepperEl.classList.remove("hidden");
    if (posEl) posEl.textContent = `${idx + 1}/${seq.length}`;
    if (prevBtn) prevBtn.disabled = idx <= 0;
    if (nextBtn) nextBtn.disabled = idx >= seq.length - 1;
  }

  function stepDrawerEvent(delta) {
    if (!state.openDrawerEventId) return;
    const seq =
      state.drawerOrderIds && state.drawerOrderIds.length
        ? state.drawerOrderIds
        : computeDrawerSequence(state.openDrawerEventId);
    const idx = seq.indexOf(state.openDrawerEventId);
    if (idx === -1) return;
    const nextIdx = idx + delta;
    if (nextIdx >= 0 && nextIdx < seq.length) {
      openEventDrawer(seq[nextIdx]);
    }
  }

  function openEventDrawer(eventId) {
    const ev = getEventMap().get(eventId);
    if (!ev) return;
    const drawer = document.getElementById("eventDrawer");
    const idEl = document.getElementById("drawerEventId");
    const badgeEl = document.getElementById("drawerEvidenceBadge");
    const bodyEl = document.getElementById("drawerBody");
    if (!drawer || !bodyEl) return;

    state.openDrawerEventId = ev.event_id;
    if (idEl) idEl.textContent = ev.event_id;
    if (badgeEl) badgeEl.innerHTML = evidenceBadge(ev.evidence_status);
    updateDrawerBookmarkButton(ev.event_id);
    updateDrawerStepper(ev.event_id);

    const facts = (ev.core_facts || []).map((f) => `<li>${mdInline(f)}</li>`).join("");
    const uncerts = (ev.uncertainties || []).map((u) => `<li>${mdInline(u)}</li>`).join("");
    const corr = (ev.corrections_history || [])
      .map((c) => `<li>${mdInline(typeof c === "string" ? c : c.note || JSON.stringify(c))}</li>`)
      .join("");

    const deepDiveHref = `/app?deepdive=${encodeURIComponent(
      ev.event_id
    )}&title=${encodeURIComponent(ev.title || "")}`;

    const liveDeepDiveHtml = state.liveMode
      ? `
        <div class="drawer-deepdive-bar">
          <div class="drawer-deepdive-desc">
            <strong>本地 AI 服务已在线</strong> · 调用已配置的大模型对此事件执行深度核查与分析
          </div>
          <a id="drawerDeepDiveBtn" class="btn btn-live-link" href="${esc(
            deepDiveHref
          )}" target="_blank" rel="noopener">大模型深挖此事件 ↗</a>
        </div>
      `
      : "";

    bodyEl.innerHTML = `
      <div>
        <div class="meta-left" style="margin-bottom:8px;font-size:12px;color:var(--ink-secondary)">
          <span class="badge badge-single">${esc(ev.category || "—")}</span>
          ${ev.is_ai ? '<span class="badge badge-ai">AI 相关</span>' : ""}
          <span>${esc((ev.region || []).join(" / "))}</span>
          <span>· ${esc(ev.event_time || "—")}</span>
        </div>
        <h3 id="drawerTitle" class="story-headline standard serif" style="margin:0">${mdInline(
          ev.title
        )}</h3>
      </div>

      ${liveDeepDiveHtml}

      <div class="drawer-section">
        <h4>核心核实事实</h4>
        <ul class="audit-ul">${facts || "<li>暂无</li>"}</ul>
      </div>

      ${
        uncerts
          ? `<div class="drawer-section"><h4>不确定性与证据边界</h4><ul class="audit-ul">${uncerts}</ul></div>`
          : ""
      }

      ${
        corr
          ? `<div class="drawer-section"><h4>进展更新与更正记录</h4><ul class="audit-ul">${corr}</ul></div>`
          : ""
      }

      <div class="drawer-section">
        <h4>元信息与阅读深度</h4>
        <ul class="audit-ul">
          <li><strong>阅读深度</strong>：${esc(ev.reading_depth || "—")}</li>
          <li><strong>热度采样</strong>：${esc(ev.engagement_note || "热度未知")}</li>
          <li><strong>首次发现</strong>：<code class="inline-code">${esc(
            ev.first_discovered_at || "—"
          )}</code></li>
          <li><strong>最近核验</strong>：<code class="inline-code">${esc(
            ev.last_verified_at || "—"
          )}</code></li>
        </ul>
      </div>

      <div class="drawer-section">
        <h4>原始参考来源</h4>
        ${sourceStrip(
          (ev.primary_sources || []).map((s) => ({
            url: s.url,
            label: `${s.publisher || s.url}${
              s.language ? " (" + String(s.language).toUpperCase() + ")" : ""
            }`,
          }))
        )}
      </div>
    `;

    const deepBtn = document.getElementById("drawerDeepDiveBtn");
    if (deepBtn) {
      deepBtn.addEventListener("click", (e) => {
        if (isEmbeddedIframe() && window.parent && window.parent !== window) {
          e.preventDefault();
          window.parent.postMessage(
            {
              type: "gir-deepdive",
              eventId: ev.event_id,
              title: ev.title || "",
            },
            getPostMessageTargetOrigin()
          );
          showToast(`已向 AI 指挥舱发送深挖请求：${ev.event_id}`, "ok");
        }
      });
    }

    drawer.classList.add("open");
    bodyEl.scrollTop = 0;
    document.body.style.overflow = "hidden";
  }

  function closeEventDrawer() {
    const drawer = document.getElementById("eventDrawer");
    if (drawer) drawer.classList.remove("open");
    state.openDrawerEventId = "";
    if (!state.search.open && !state.share.open) {
      document.body.style.overflow = "";
    }
  }

  /* ---------------- Global Quick Search Palette (Ctrl+K / /) ---------------- */
  function buildSearchMatches(rawQuery) {
    const d = state.data;
    if (!d) return { groups: [], flat: [] };
    const q = String(rawQuery || "").trim().toLowerCase();
    const groups = [];
    const flat = [];

    const editions = d.editions || [];
    const events = d.events || [];
    const sources = d.sources || [];

    // 1. Editions
    const matchedEditions = q
      ? editions.filter((ed) => {
          const hay = [
            `第${ed.issue_number}期`,
            `第 ${ed.issue_number} 期`,
            ed.doc_title,
            ed.edition_date,
            ed.date_display,
            ed.subtitle,
            ed.A && ed.A[0] ? ed.A[0].title : "",
          ]
            .join(" ")
            .toLowerCase();
          return hay.includes(q);
        })
      : editions.slice(0, 3);

    if (matchedEditions.length) {
      const items = matchedEditions.slice(0, 5).map((ed) => {
        const entry = {
          kind: "edition",
          id: ed.id,
          title: ed.doc_title || `第 ${ed.issue_number} 期`,
          meta: `第 ${String(ed.issue_number).padStart(2, "0")} 期 · ${ed.edition_date} · 共 ${
            ed.stats?.total_items || 0
          } 条`,
          badge: `<span class="badge badge-single">期号</span>`,
          editionId: ed.id,
        };
        flat.push(entry);
        return entry;
      });
      groups.push({ label: q ? `日报期号 (${matchedEditions.length})` : "最新期号", items });
    }

    // 2. Events
    let matchedEvents;
    if (q) {
      matchedEvents = events.filter((ev) => {
        const hay = [
          ev.event_id,
          ev.title,
          ev.category,
          ev.event_time,
          ev.evidence_status,
          ...(ev.region || []),
          ...(ev.core_facts || []),
          ...(ev.primary_sources || []).map((s) => `${s.publisher || ""} ${s.url || ""}`),
        ]
          .join(" ")
          .toLowerCase();
        return hay.includes(q);
      });
    } else {
      // Show bookmarked events first, then most recent events
      const bms = events.filter((ev) => state.bookmarks.has(ev.event_id));
      const rest = events.filter((ev) => !state.bookmarks.has(ev.event_id));
      matchedEvents = bms.concat(rest).slice(0, 8);
    }

    if (matchedEvents.length) {
      const items = matchedEvents.slice(0, 12).map((ev) => {
        const marked = isBookmarked(ev.event_id);
        const entry = {
          kind: "event",
          id: ev.event_id,
          title: ev.title,
          meta: `${ev.event_id} · ${(ev.region || []).join("/") || "全球"} · ${
            ev.event_time || "—"
          }${marked ? " · ★已收藏" : ""}`,
          badge: evidenceBadge(ev.evidence_status),
          eventId: ev.event_id,
        };
        flat.push(entry);
        return entry;
      });
      groups.push({
        label: q ? `全库事件 (${matchedEvents.length})` : "快速直达事件",
        items,
      });
    }

    // 3. Sources
    if (q) {
      const matchedSources = sources.filter((s) => {
        const hay = [
          s.publisher,
          s.domain,
          s.url,
          s.language,
          s.access_note,
          ...(s.event_ids || []),
        ]
          .join(" ")
          .toLowerCase();
        return hay.includes(q);
      });
      if (matchedSources.length) {
        const items = matchedSources.slice(0, 8).map((s) => {
          const entry = {
            kind: "source",
            id: s.source_id || s.url,
            title: s.publisher || s.domain || s.url,
            meta: `${s.domain || ""} · ${String(s.language || "—").toUpperCase()}${
              (s.event_ids || []).length ? ` · 关联 ${s.event_ids.join(", ")}` : ""
            }`,
            badge: statusBadge(s.status),
            sourceQuery: s.domain || s.publisher || "",
          };
          flat.push(entry);
          return entry;
        });
        groups.push({ label: `审计来源 (${matchedSources.length})`, items });
      }
    }

    return { groups, flat };
  }

  function renderSearchResults() {
    const container = document.getElementById("searchModalResults");
    const countEl = document.getElementById("searchResultCount");
    if (!container) return;

    const { groups, flat } = buildSearchMatches(state.search.q);
    state.search.items = flat;
    if (state.search.activeIdx >= flat.length) state.search.activeIdx = 0;

    if (countEl) {
      countEl.textContent = state.search.q.trim()
        ? `命中 ${flat.length} 项`
        : `显示 ${flat.length} 项快捷入口`;
    }

    if (!flat.length) {
      container.innerHTML = `<div class="search-empty">未找到与「${esc(
        state.search.q.trim()
      )}」匹配的期号、事件或来源。</div>`;
      return;
    }

    let flatIdx = 0;
    const html = groups
      .map((g) => {
        const rows = g.items
          .map((item) => {
            const idx = flatIdx++;
            const isActive = idx === state.search.activeIdx;
            return `
              <button type="button" class="search-item${
                isActive ? " active" : ""
              }" role="option" aria-selected="${
              isActive ? "true" : "false"
            }" data-search-idx="${idx}">
                <div class="search-item-main">
                  <div class="search-item-title">${highlightMatch(
                    item.title,
                    state.search.q
                  )}</div>
                  <div class="search-item-meta mono">${highlightMatch(
                    item.meta,
                    state.search.q
                  )}</div>
                </div>
                <div class="search-item-right">${item.badge || ""}</div>
              </button>
            `;
          })
          .join("");
        return `<div class="search-group-label">${esc(g.label)}</div>${rows}`;
      })
      .join("");

    container.innerHTML = html;

    container.querySelectorAll("[data-search-idx]").forEach((btn) => {
      const idx = Number(btn.getAttribute("data-search-idx"));
      btn.addEventListener("mouseenter", () => {
        if (state.search.activeIdx !== idx) {
          state.search.activeIdx = idx;
          syncSearchActiveClass();
        }
      });
      btn.addEventListener("click", () => activateSearchItem(idx));
    });
  }

  function syncSearchActiveClass() {
    const container = document.getElementById("searchModalResults");
    if (!container) return;
    container.querySelectorAll("[data-search-idx]").forEach((btn) => {
      const idx = Number(btn.getAttribute("data-search-idx"));
      const active = idx === state.search.activeIdx;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
      if (active) {
        btn.scrollIntoView({ block: "nearest" });
      }
    });
  }

  function activateSearchItem(idx) {
    const item = state.search.items[idx];
    if (!item) return;
    closeSearchModal();
    if (item.kind === "edition") {
      openEditionById(item.editionId);
    } else if (item.kind === "event") {
      openEventDrawer(item.eventId);
    } else if (item.kind === "source") {
      jumpToAudit("all", item.sourceQuery);
    }
  }

  function openSearchModal() {
    const modal = document.getElementById("searchModal");
    const input = document.getElementById("searchModalInput");
    if (!modal || !input) return;
    state.search.prevFocus = document.activeElement;
    state.search.open = true;
    state.search.q = "";
    state.search.activeIdx = 0;
    input.value = "";
    renderSearchResults();
    modal.classList.add("open");
    document.body.style.overflow = "hidden";
    setTimeout(() => input.focus(), 10);
  }

  function closeSearchModal() {
    const modal = document.getElementById("searchModal");
    if (!modal) return;
    modal.classList.remove("open");
    state.search.open = false;
    if (!state.openDrawerEventId && !state.share.open) {
      document.body.style.overflow = "";
    }
    if (state.search.prevFocus && typeof state.search.prevFocus.focus === "function") {
      try {
        state.search.prevFocus.focus();
      } catch (_) {
        // Ignore
      }
    }
    state.search.prevFocus = null;
  }

  function initSearchModal() {
    const trigger = document.getElementById("searchTriggerBtn");
    const modal = document.getElementById("searchModal");
    const input = document.getElementById("searchModalInput");
    const closeBtn = document.getElementById("searchModalCloseBtn");

    if (trigger) trigger.addEventListener("click", openSearchModal);
    if (closeBtn) closeBtn.addEventListener("click", closeSearchModal);
    if (modal) {
      modal.addEventListener("click", (e) => {
        if (e.target === modal) closeSearchModal();
      });
    }
    if (input) {
      input.addEventListener("input", (e) => {
        state.search.q = e.target.value || "";
        state.search.activeIdx = 0;
        renderSearchResults();
      });
      input.addEventListener("keydown", (e) => {
        const len = state.search.items.length;
        if (e.key === "ArrowDown") {
          e.preventDefault();
          if (len) {
            state.search.activeIdx = (state.search.activeIdx + 1) % len;
            syncSearchActiveClass();
          }
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          if (len) {
            state.search.activeIdx = (state.search.activeIdx - 1 + len) % len;
            syncSearchActiveClass();
          }
        } else if (e.key === "Enter") {
          e.preventDefault();
          if (len) activateSearchItem(state.search.activeIdx);
        }
      });
    }
  }

  /* ---------------- Shareable Edition Export (Client-Side + Live Server) ---------------- */
  function safeExternalUrl(url) {
    const raw = String(url || "").trim();
    if (!/^https?:\/\//i.test(raw)) return "";
    if (/^https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?(?:\/|$)/i.test(raw)) {
      return "";
    }
    return raw;
  }

  function buildEditionEventCodeMap(ed) {
    const map = new Map();
    if (!ed) return map;
    for (const t of ed.tracking || []) {
      if (t.event_id) {
        map.set(t.event_id, {
          code: `追踪${t.index}`,
          anchor: `story-tr-${t.index}`,
        });
      }
    }
    for (const a of ed.A || []) {
      if (a.event_id) {
        map.set(a.event_id, {
          code: `A${a.index}`,
          anchor: `story-a-${a.index}`,
        });
      }
    }
    for (const b of ed.B || []) {
      if (b.event_id) {
        map.set(b.event_id, {
          code: `B${b.index}`,
          anchor: `story-b-${b.index}`,
        });
      }
    }
    for (const c of ed.C || []) {
      if (c.event_id) {
        map.set(c.event_id, {
          code: `C${c.index}`,
          anchor: `story-c-${c.index}`,
        });
      }
    }
    return map;
  }

  function sanitizeShareText(raw, hideIds, codeMap) {
    let s = String(raw ?? "");
    // Scrub accidental local paths, loopback hosts, or internal server endpoints
    s = s.replace(/https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?(?:\/[^\s)"'<>]*)?/gi, "");
    s = s.replace(/file:\/\/\/[^\s)"'<>]*/gi, "");
    s = s.replace(/\b[A-Za-z]:\\[^\s"'`<>()（）,，;；]*/g, "");
    s = s.replace(/(^|[\s([（"'`])\/(?:api|app)(?:\/[^\s"'`<>()（）,，;；]*)?/gi, "$1");

    if (hideIds) {
      // Remove "，关联 `EVT-...`" and parenthetical IDs cleanly
      s = s.replace(/[，,]\s*关联\s*`?EVT-[A-Za-z0-9_-]+`?/gi, "");
      s = s.replace(/关联\s*`?EVT-[A-Za-z0-9_-]+`?\s*[，,]/gi, "");
      s = s.replace(/[（(]\s*`?EVT-[A-Za-z0-9_-]+`?\s*[）)]/gi, "");
      s = s.replace(/^\s*`?EVT-[A-Za-z0-9_-]+`?\s*[：:]\s*/i, "");
      s = s.replace(/`?(EVT-[A-Za-z0-9_-]+)`?/gi, (_, eid) => {
        const hit = codeMap && codeMap.get(eid);
        return hit ? hit.code : "";
      });
      // Final safeguard: ensure zero "EVT-" substring remains
      s = s.replace(/EVT-/gi, "");
      // Tidy punctuation artifacts after stripping
      s = s.replace(/[（(]\s*[）)]/g, "");
      s = s.replace(/[，,]\s*([。；;，,）)])/g, "$1");
      s = s.replace(/\s{2,}/g, " ").trim();
    }
    return s;
  }

  function shareMdInline(text, hideIds, codeMap) {
    const raw = sanitizeShareText(text, hideIds, codeMap);
    const stash = [];
    const put = (h) => {
      const idx = stash.length;
      stash.push(h);
      return `\u0000S${idx}\u0000`;
    };
    let s = raw.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, (_, lbl, url) => {
      const cleanUrl = safeExternalUrl(url);
      if (!cleanUrl) return put(esc(lbl));
      return put(
        `<a href="${esc(cleanUrl)}" target="_blank" rel="noopener noreferrer">${esc(lbl)}</a>`
      );
    });
    s = s.replace(/`([^`]+)`/g, (_, code) =>
      put(`<code class="inline-code">${esc(code)}</code>`)
    );
    s = s.replace(/\*\*([^*]+)\*\*/g, (_, bold) =>
      put(`<strong>${esc(bold)}</strong>`)
    );
    s = esc(s);
    for (let i = stash.length - 1; i >= 0; i--) {
      s = s.replace(`\u0000S${i}\u0000`, stash[i]);
    }
    return s;
  }

  function stripMarkdownToPlain(text) {
    return String(text ?? "")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, "$1")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/__([^_]+)__/g, "$1")
      .replace(/\s+/g, " ")
      .trim();
  }

  function truncateOneLine(text, maxLen) {
    const clean = stripMarkdownToPlain(text);
    const limit = maxLen || 96;
    if (clean.length <= limit) return clean;
    const slice = clean.slice(0, limit);
    const periodIdx = slice.lastIndexOf("。");
    if (periodIdx >= Math.floor(limit * 0.45)) {
      return slice.slice(0, periodIdx + 1);
    }
    return slice.replace(/[，,、；;\s]+$/, "") + "…";
  }

  function formatShareAlertText(raw, includeE) {
    let s = String(raw ?? "");
    if (!includeE) {
      s = s.replace(/[，,]?\s*均已如实披露于文末「E\.\s*覆盖与限制[^」]*」/g, "（详见完整版来源审计）");
      s = s.replace(/「E\.\s*覆盖与限制[^」]*」/g, "「完整版来源审计」");
    }
    return s;
  }

  function shareSourceStripHtml(sources, hideIds, codeMap) {
    const valid = (sources || [])
      .map((s) => ({
        url: safeExternalUrl(s && s.url),
        label: sanitizeShareText((s && (s.label || s.publisher || s.url)) || "", hideIds, codeMap),
      }))
      .filter((s) => Boolean(s.url));
    if (!valid.length) return "";
    const links = valid
      .map(
        (s) =>
          `<a class="source-link" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">` +
          `<span>${esc(s.label || s.url)}</span><span aria-hidden="true">↗</span></a>`
      )
      .join("");
    return `<div class="source-strip">${links}</div>`;
  }

  function buildStandaloneShareCss() {
    return `:root,html[data-theme="light"]{--bg-page:#f5f2eb;--bg-surface:#fcfbf8;--bg-subtle:#efece3;--bg-hover:#eae6db;--ink-primary:#181715;--ink-secondary:#57534e;--ink-muted:#78716c;--rule-hairline:#dfd9cd;--rule-strong:#292524;--accent:#9e2a1c;--accent-hover:#7f1d1d;--accent-soft:rgba(158,42,28,.09);--accent-ink:#fff;--link:#1d4e89;--link-soft:rgba(29,78,137,.09);--ok:#166534;--ok-soft:rgba(22,101,52,.1);--teal:#0f766e;--teal-soft:rgba(15,118,110,.1);--warn:#b45309;--warn-soft:rgba(180,83,9,.12);--err:#b91c1c;--err-soft:rgba(185,28,28,.1);--shadow-sm:0 1px 2px rgba(24,23,21,.05)}
html[data-theme="dark"]{--bg-page:#131210;--bg-surface:#1b1a17;--bg-subtle:#23211d;--bg-hover:#2c2924;--ink-primary:#f2efe9;--ink-secondary:#b5afa6;--ink-muted:#8a837a;--rule-hairline:#2f2c27;--rule-strong:#d6d0c4;--accent:#df6b50;--accent-hover:#ea836b;--accent-soft:rgba(223,107,80,.14);--accent-ink:#131210;--link:#7cb3ec;--link-soft:rgba(124,179,236,.14);--ok:#4ade80;--ok-soft:rgba(74,222,128,.12);--teal:#2dd4bf;--teal-soft:rgba(45,212,191,.13);--warn:#f59e0b;--warn-soft:rgba(245,158,11,.15);--err:#f87171;--err-soft:rgba(248,113,113,.14);--shadow-sm:0 1px 2px rgba(0,0,0,.35)}
*,*::before,*::after{box-sizing:border-box}
html{scroll-behavior:smooth;font-size:16px}
body{margin:0;padding:0;background:var(--bg-page);color:var(--ink-primary);font-family:"PingFang SC","Hiragino Sans GB","Noto Sans SC","Microsoft YaHei",-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;font-size:15px;line-height:1.7;-webkit-font-smoothing:antialiased;min-height:100vh}
a{color:var(--link);text-decoration:none}
a:hover{text-decoration:underline;text-underline-offset:3px}
button{font-family:inherit;color:inherit}
.serif{font-family:"Noto Serif SC","Source Han Serif SC","Songti SC","STSong",Georgia,Cambria,"Times New Roman",serif}
.mono{font-family:ui-monospace,"SFMono-Regular",Menlo,Monaco,Consolas,monospace;font-variant-numeric:tabular-nums}
.shell{max-width:1080px;margin:0 auto;padding:20px 18px 56px}
.masthead{background:var(--bg-surface);border:1px solid var(--rule-hairline);border-radius:10px;padding:18px 24px 16px;box-shadow:var(--shadow-sm)}
.masthead-top{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px 16px;font-size:12px;color:var(--ink-secondary)}
.masthead-dateline{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.brand-kicker{font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:var(--accent)}
.dot-sep{opacity:.4}
.masthead-controls{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.masthead-double-rule{margin:14px 0 16px;border-top:3px double var(--rule-strong);border-bottom:1px solid var(--rule-hairline);height:6px;opacity:.72}
.masthead-hero{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:16px 24px}
.masthead-title-wrap{min-width:0;flex:1 1 300px}
.masthead-title{margin:0;font-size:clamp(1.7rem,3.2vw,2.45rem);font-weight:800;letter-spacing:.02em;line-height:1.15;color:var(--ink-primary);display:flex;flex-wrap:wrap;align-items:center;gap:10px}
.share-pill{font-family:"PingFang SC","Microsoft YaHei",sans-serif;font-size:12px;font-weight:700;letter-spacing:.04em;padding:3px 9px;border-radius:999px;background:var(--accent-soft);color:var(--accent);border:1px solid var(--accent)}
.masthead-sub{margin:7px 0 0;font-size:13px;color:var(--ink-secondary);line-height:1.55}
.masthead-metrics{display:grid;grid-template-columns:repeat(3,minmax(84px,1fr));gap:8px;flex-shrink:0}
.metric-box{background:var(--bg-subtle);border:1px solid var(--rule-hairline);border-radius:6px;padding:8px 10px;text-align:center}
.metric-val{font-size:17px;font-weight:700;line-height:1.25;color:var(--ink-primary)}
.metric-val.ok{color:var(--ok)}
.metric-val.small{font-size:12px;line-height:1.8}
.metric-lbl{font-size:12px;color:var(--ink-secondary);margin-top:2px}
.btn{appearance:none;display:inline-flex;align-items:center;justify-content:center;gap:5px;padding:5px 11px;font-size:12px;font-weight:500;border-radius:6px;border:1px solid var(--rule-hairline);background:var(--bg-subtle);color:var(--ink-primary);cursor:pointer;transition:border-color .15s ease,background-color .15s ease}
.btn:hover{background:var(--bg-hover);border-color:var(--ink-muted)}
.friend-note-card{margin-top:16px;background:var(--bg-surface);border:1px solid var(--rule-hairline);border-left:4px solid var(--accent);border-radius:8px;padding:14px 18px;box-shadow:var(--shadow-sm)}
.friend-note-label{font-size:12px;font-weight:700;letter-spacing:.06em;color:var(--accent);margin-bottom:5px}
.friend-note-body{margin:0;font-size:14.5px;line-height:1.7;color:var(--ink-primary);word-break:break-word}
.sec-filter-bar{position:sticky;top:0;z-index:20;margin-top:16px;background:var(--bg-surface);border:1px solid var(--rule-hairline);border-radius:10px;padding:8px 12px;display:flex;align-items:center;gap:6px;overflow-x:auto;white-space:nowrap;scrollbar-width:none;box-shadow:var(--shadow-sm)}
.sec-filter-bar::-webkit-scrollbar{display:none}
.sec-tab{appearance:none;border:1px solid transparent;background:transparent;color:var(--ink-secondary);padding:6px 13px;border-radius:7px;font-size:13px;font-weight:600;cursor:pointer;transition:background-color .15s ease,color .15s ease}
.sec-tab:hover{background:var(--bg-subtle);color:var(--ink-primary)}
.sec-tab.active{background:var(--ink-primary);color:var(--bg-surface)}
.main-content{margin-top:20px;display:flex;flex-direction:column;gap:28px}
.hidden{display:none!important}
.badge{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;line-height:1.5;white-space:nowrap}
.badge-ok{color:var(--ok);background:var(--ok-soft)}
.badge-multi{color:var(--link);background:var(--link-soft)}
.badge-single{color:var(--ink-secondary);background:var(--bg-subtle)}
.badge-warn{color:var(--warn);background:var(--warn-soft)}
.badge-err{color:var(--err);background:var(--err-soft)}
.badge-ai{color:var(--accent);background:var(--accent-soft)}
.id-tag{font-size:12px;color:var(--ink-muted);background:var(--bg-subtle);border:1px solid var(--rule-hairline);padding:1px 6px;border-radius:4px}
.alert-banner{background:var(--warn-soft);border:1px solid var(--warn);border-left:4px solid var(--warn);border-radius:8px;padding:14px 18px}
.alert-banner-title{margin:0 0 6px;font-size:14px;font-weight:700;color:var(--warn)}
.alert-banner ul{margin:0;padding-left:18px;font-size:13px;color:var(--ink-primary)}
.wire-index{background:var(--bg-surface);border:1px solid var(--rule-hairline);border-radius:8px;padding:14px 18px}
.wire-index-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;padding-bottom:10px;margin-bottom:10px;border-bottom:1px solid var(--rule-hairline);font-size:12px}
.wire-index-label{font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--ink-primary)}
.wire-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px 24px}
.wire-item{display:flex;align-items:baseline;gap:8px;font-size:13px;color:var(--ink-primary);padding:3px 0}
.wire-item:hover{color:var(--accent);text-decoration:none}
.wire-code{flex-shrink:0;font-size:12px;font-weight:700;color:var(--accent)}
.wire-code.warn{color:var(--warn)}
.wire-code.tech{color:var(--link)}
.wire-text{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.section-block{display:flex;flex-direction:column;gap:14px}
.section-head{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:8px 16px;padding-bottom:8px;border-bottom:2px solid var(--rule-strong)}
.section-title{margin:0;font-size:1.25rem;font-weight:800;color:var(--ink-primary)}
.section-kicker{font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:var(--ink-muted)}
.card-meta-row{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 12px;font-size:12px;color:var(--ink-secondary);margin-bottom:10px}
.meta-left,.meta-right{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.story-headline{margin:0 0 10px;font-weight:800;line-height:1.34;color:var(--ink-primary)}
.story-headline.lead{font-size:clamp(1.3rem,2.3vw,1.68rem)}
.story-headline.standard{font-size:1.1rem}
.story-headline.compact{font-size:.98rem}
.story-body{margin:0;font-size:14.5px;line-height:1.75;color:var(--ink-primary)}
.tracking-card{background:var(--bg-surface);border:1px solid var(--rule-hairline);border-left:4px solid var(--warn);border-radius:8px;padding:18px 20px;box-shadow:var(--shadow-sm)}
.tracking-list{margin:10px 0 12px;padding-left:18px;display:flex;flex-direction:column;gap:8px;font-size:14px;line-height:1.7}
.broadsheet-sheet{background:var(--bg-surface);border:1px solid var(--rule-hairline);border-radius:10px;box-shadow:var(--shadow-sm);overflow:hidden}
.lead-story{padding:22px 24px;border-bottom:1px solid var(--rule-hairline);display:grid;grid-template-columns:minmax(0,1.65fr) minmax(240px,1fr);gap:18px 26px;align-items:start}
.lead-kicker{display:inline-block;padding:2px 8px;border-radius:4px;background:var(--accent);color:var(--accent-ink);font-size:12px;font-weight:700}
.story-num{font-size:13px;font-weight:800;color:var(--accent)}
.judgement-quote{background:var(--bg-subtle);border-left:3px solid var(--accent);border-radius:0 6px 6px 0;padding:12px 14px;font-size:13.5px;line-height:1.65;color:var(--ink-primary)}
.judgement-label{display:block;font-size:12px;font-weight:700;letter-spacing:.05em;color:var(--accent);margin-bottom:4px}
.front-columns{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.front-cell{padding:20px 22px;border-bottom:1px solid var(--rule-hairline);display:flex;flex-direction:column;justify-content:space-between;gap:14px}
.front-cell:nth-child(odd){border-right:1px solid var(--rule-hairline)}
.front-cell:nth-last-child(-n+2){border-bottom:none}
.source-strip{display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding-top:10px;border-top:1px dashed var(--rule-hairline)}
.source-link{display:inline-flex;align-items:center;gap:4px;padding:3px 9px;font-size:12px;color:var(--link);background:var(--bg-subtle);border:1px solid var(--rule-hairline);border-radius:5px;max-width:100%}
.source-link:hover{border-color:var(--link);background:var(--link-soft);text-decoration:none}
.source-link span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.source-note{margin:6px 0 0;font-size:12px;color:var(--ink-muted)}
.dispatches-grid{background:var(--bg-surface);border:1px solid var(--rule-hairline);border-radius:10px;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));box-shadow:var(--shadow-sm);overflow:hidden}
.dispatch-cell{padding:18px 20px;border-right:1px solid var(--rule-hairline);border-bottom:1px solid var(--rule-hairline);display:flex;flex-direction:column;justify-content:space-between;gap:12px}
.dispatch-cell:nth-child(3n){border-right:none}
.dispatch-summary{margin:0;font-size:13.5px;line-height:1.68;color:var(--ink-secondary)}
.tech-list{display:flex;flex-direction:column;gap:14px}
.tech-entry{background:var(--bg-surface);border:1px solid var(--rule-hairline);border-radius:10px;padding:18px 20px;box-shadow:var(--shadow-sm);display:flex;flex-direction:column;gap:12px}
.tech-trio{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;padding-top:8px;border-top:1px solid var(--rule-hairline)}
.tech-col{min-width:0}
.tech-col+.tech-col{border-left:1px solid var(--rule-hairline);padding-left:14px}
.tech-col-title{font-size:12px;font-weight:700;letter-spacing:.04em;margin-bottom:5px}
.tech-col-title.new{color:var(--accent)}
.tech-col-title.impact{color:var(--link)}
.tech-col-title.limit{color:var(--warn)}
.tech-col p{margin:0;font-size:13px;line-height:1.65;color:var(--ink-secondary)}
.deep-list{display:flex;flex-direction:column;gap:14px}
.deep-card{background:var(--bg-surface);border:1px solid var(--rule-hairline);border-radius:10px;box-shadow:var(--shadow-sm);overflow:hidden}
.deep-card summary{cursor:pointer;list-style:none;padding:16px 20px;display:flex;align-items:flex-start;justify-content:space-between;gap:14px}
.deep-card summary::-webkit-details-marker{display:none}
.deep-card summary:hover{background:var(--bg-subtle)}
.deep-chevron{font-size:12px;color:var(--ink-muted);transition:transform .2s ease;padding-top:4px}
.deep-card[open] .deep-chevron{transform:rotate(180deg)}
.deep-grid{padding:16px 20px 20px;border-top:1px solid var(--rule-hairline);display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px 22px}
.deep-part-label{font-size:12px;font-weight:700;letter-spacing:.04em;margin-bottom:5px;color:var(--ink-secondary)}
.deep-part-label.facts{color:var(--link)}
.deep-part-label.dispute{color:var(--warn)}
.deep-part-label.watch{color:var(--ok)}
.deep-part p{margin:0;font-size:13.5px;line-height:1.7;color:var(--ink-primary)}
.colophon-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.audit-panel{background:var(--bg-surface);border:1px solid var(--rule-hairline);border-radius:10px;padding:18px 20px;box-shadow:var(--shadow-sm)}
.audit-panel h3{margin:0 0 12px;font-size:15px;font-weight:700;color:var(--ink-primary)}
.audit-ul{margin:0;padding-left:18px;display:flex;flex-direction:column;gap:7px;font-size:13px;line-height:1.65;color:var(--ink-secondary)}
.audit-ul li.sub{margin-left:16px;list-style-type:circle}
.inline-code{font-family:ui-monospace,"SFMono-Regular",Menlo,Consolas,monospace;font-size:12px;padding:1px 5px;border-radius:4px;background:var(--bg-subtle);border:1px solid var(--rule-hairline);color:var(--ink-primary)}
.bar-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px 20px}
.bar-row-head{display:flex;justify-content:space-between;font-size:12px;margin-bottom:4px}
.bar-track{height:7px;border-radius:999px;background:var(--bg-subtle);overflow:hidden}
.bar-fill{height:100%;border-radius:999px;background:var(--link)}
.empty-state{background:var(--bg-surface);border:1px dashed var(--rule-hairline);border-radius:10px;padding:28px 18px;text-align:center;color:var(--ink-secondary);font-size:14px}
.site-footer{margin-top:40px;padding-top:16px;border-top:2px solid var(--rule-hairline);display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 16px;font-size:12px;color:var(--ink-muted)}
@media(max-width:900px){.lead-story{grid-template-columns:1fr}.dispatches-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.dispatch-cell:nth-child(3n){border-right:1px solid var(--rule-hairline)}.dispatch-cell:nth-child(2n){border-right:none}.tech-trio{grid-template-columns:1fr}.tech-col+.tech-col{border-left:none;border-top:1px solid var(--rule-hairline);padding-left:0;padding-top:10px}.bar-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:640px){.shell{padding:12px 12px 44px}.masthead{padding:14px 16px}.masthead-metrics{grid-template-columns:repeat(3,minmax(0,1fr));width:100%}.wire-grid,.front-columns,.dispatches-grid,.deep-grid,.colophon-grid,.bar-grid{grid-template-columns:1fr}.front-cell:nth-child(odd),.dispatch-cell,.dispatch-cell:nth-child(3n){border-right:none}.front-cell:nth-last-child(-n+2){border-bottom:1px solid var(--rule-hairline)}.front-cell:last-child{border-bottom:none}.lead-story,.front-cell,.tech-entry{padding:16px}}
@media print{.no-print{display:none!important}body{background:#fff}.broadsheet-sheet,.tech-entry,.deep-card,.audit-panel,.friend-note-card{box-shadow:none;break-inside:avoid}}`;
  }

  function buildStandaloneShareHtml(ed, opts) {
    const includeE = Boolean(opts.includeE);
    const hideIds = Boolean(opts.hideIds);
    const theme = opts.theme === "dark" ? "dark" : "light";
    const codeMap = buildEditionEventCodeMap(ed);
    const customNote = sanitizeShareText(opts.customNote || "", hideIds, codeMap).trim();

    const issueNumStr = String(ed.issue_number || 1).padStart(2, "0");
    const dateLabel = ed.date_display || ed.edition_date || "";
    const editionDate = ed.edition_date || ed.id || "";
    const totalItems = ed.stats?.total_items ?? ((ed.A?.length || 0) + (ed.B?.length || 0) + (ed.C?.length || 0));
    const nonAiPct = ed.stats?.non_ai_pct ?? 0;
    const langsDisplay = ed.stats?.languages_display || "多语种";
    const subtitleText = sanitizeShareText(
      ed.subtitle || `全球信息雷达第 ${issueNumStr} 期离线分享版电子报`,
      hideIds,
      codeMap
    );

    const idPill = (eid) =>
      !hideIds && eid ? `<span class="id-tag mono">${esc(eid)}</span>` : "";

    const renderShareBars = (pairs) => {
      if (!pairs || !pairs.length) return "";
      const maxVal = Math.max(...pairs.map((p) => p[1]), 1);
      return `<div class="bar-grid">${pairs
        .map(([lbl, cnt]) => {
          const w = Math.max(8, Math.round((cnt / maxVal) * 100));
          return `<div><div class="bar-row-head"><span>${esc(lbl)}</span><span class="mono">${cnt}</span></div><div class="bar-track"><div class="bar-fill" style="width:${w}%"></div></div></div>`;
        })
        .join("")}</div>`;
    };

    // Custom friend note callout
    const friendNoteHtml = customNote
      ? `<section class="friend-note-card" aria-label="编者按与好友寄语"><div class="friend-note-label">编者按 · 好友分享寄语</div><p class="friend-note-body">${esc(
          customNote
        ).replace(/\r?\n/g, "<br />")}</p></section>`
      : "";

    // Operational health alerts are intentionally omitted from shareable friend editions
    const alertsHtml = "";

    // Quick section filter tabs
    const trackLen = (ed.tracking || []).length;
    const aLen = (ed.A || []).length;
    const bLen = (ed.B || []).length;
    const cLen = (ed.C || []).length;
    const dLen = (ed.D || []).length;
    const hasE = includeE && Boolean(ed.E && ed.E.length);

    const tabsHtml = [
      `<button type="button" role="tab" class="sec-tab active" aria-selected="true" data-sec-tab="all">全部</button>`,
      trackLen
        ? `<button type="button" role="tab" class="sec-tab" aria-selected="false" data-sec-tab="tracking">追踪 (${trackLen})</button>`
        : "",
      `<button type="button" role="tab" class="sec-tab" aria-selected="false" data-sec-tab="A">要闻 (${aLen})</button>`,
      `<button type="button" role="tab" class="sec-tab" aria-selected="false" data-sec-tab="B">边角料 (${bLen})</button>`,
      `<button type="button" role="tab" class="sec-tab" aria-selected="false" data-sec-tab="C">AI科技 (${cLen})</button>`,
      `<button type="button" role="tab" class="sec-tab" aria-selected="false" data-sec-tab="D">深挖 (${dLen})</button>`,
      hasE
        ? `<button type="button" role="tab" class="sec-tab" aria-selected="false" data-sec-tab="E">覆盖说明</button>`
        : "",
    ]
      .filter(Boolean)
      .join("");

    // Front-page wire index (always uses section-based anchors, never EVT- IDs!)
    const wireItems = [];
    for (const t of ed.tracking || []) {
      wireItems.push(
        `<a class="wire-item" href="#story-tr-${esc(t.index)}"><span class="wire-code warn mono">[追踪]</span><span class="wire-text">${shareMdInline(
          t.title,
          hideIds,
          codeMap
        )}</span></a>`
      );
    }
    for (const a of ed.A || []) {
      wireItems.push(
        `<a class="wire-item" href="#story-a-${esc(a.index)}"><span class="wire-code mono">A${esc(
          a.index
        )}</span><span class="wire-text">${shareMdInline(a.title, hideIds, codeMap)}</span></a>`
      );
    }
    for (const c of (ed.C || []).slice(0, 3)) {
      wireItems.push(
        `<a class="wire-item" href="#story-c-${esc(c.index)}"><span class="wire-code tech mono">C${esc(
          c.index
        )}</span><span class="wire-text">${shareMdInline(c.title, hideIds, codeMap)}</span></a>`
      );
    }
    const wireHtml = wireItems.length
      ? `<section class="wire-index" id="shareWireIndex" aria-label="一分钟头版导读"><div class="wire-index-head"><span class="wire-index-label">一分钟头版导读 · FRONT-PAGE WIRE</span><span class="mono" style="color:var(--ink-muted)">${esc(
          editionDate
        )}</span></div><div class="wire-grid">${wireItems.join("")}</div></section>`
      : "";

    const sections = [];

    // Tracking section
    if (trackLen) {
      const cards = ed.tracking
        .map(
          (t) => `<article class="tracking-card" id="story-tr-${esc(t.index)}">
            <div class="card-meta-row">
              <div class="meta-left">
                <span class="badge badge-warn">既有事件追踪</span>
                ${idPill(t.event_id)}
                ${t.region_str ? `<span>${esc(t.region_str)}</span>` : ""}
              </div>
              <div class="meta-right">${evidenceBadge(t.evidence_status)}</div>
            </div>
            <h3 class="story-headline standard serif">${shareMdInline(t.title, hideIds, codeMap)}</h3>
            <ul class="tracking-list">${(t.updates || [])
              .map((u) => `<li>${shareMdInline(u, hideIds, codeMap)}</li>`)
              .join("")}</ul>
            ${shareSourceStripHtml(t.sources, hideIds, codeMap)}
          </article>`
        )
        .join("");
      sections.push(
        `<section class="section-block" data-section="tracking"><div class="section-head"><h2 class="section-title serif">既有事件追踪与更正</h2><span class="section-kicker mono">CONTINUING COVERAGE · ${trackLen}</span></div>${cards}</section>`
      );
    }

    // Section A
    if (aLen) {
      const lead = ed.A[0];
      const rest = ed.A.slice(1);
      const leadHtml = `<article class="lead-story" id="story-a-${esc(lead.index)}">
        <div>
          <div class="card-meta-row">
            <div class="meta-left">
              <span class="story-num mono">01</span>
              <span class="lead-kicker">头版头条</span>
              <span>${esc(lead.region_str || "")}${lead.date_str ? " · " + esc(lead.date_str) : ""}</span>
            </div>
            <div class="meta-right">${evidenceBadge(lead.evidence_status)}${idPill(lead.event_id)}</div>
          </div>
          <h3 class="story-headline lead serif">${shareMdInline(lead.title, hideIds, codeMap)}</h3>
          <p class="story-body">${shareMdInline(lead.core_facts, hideIds, codeMap)}</p>
        </div>
        <div style="display:flex;flex-direction:column;gap:12px">
          ${
            lead.judgement
              ? `<div class="judgement-quote"><span class="judgement-label">编者价值判断</span>${shareMdInline(
                  lead.judgement,
                  hideIds,
                  codeMap
                )}</div>`
              : ""
          }
          ${shareSourceStripHtml(lead.sources, hideIds, codeMap)}
          ${
            lead.source_note
              ? `<p class="source-note">${esc(sanitizeShareText(lead.source_note, hideIds, codeMap))}</p>`
              : ""
          }
        </div>
      </article>`;
      const restHtml = rest
        .map(
          (it) => `<article class="front-cell" id="story-a-${esc(it.index)}">
            <div>
              <div class="card-meta-row">
                <div class="meta-left">
                  <span class="story-num mono">${String(it.index).padStart(2, "0")}</span>
                  <span>${esc(it.region_str || "")}${it.date_str ? " · " + esc(it.date_str) : ""}</span>
                </div>
                <div class="meta-right">${evidenceBadge(it.evidence_status)}${idPill(it.event_id)}</div>
              </div>
              <h3 class="story-headline standard serif">${shareMdInline(it.title, hideIds, codeMap)}</h3>
              <p class="story-body">${shareMdInline(it.core_facts, hideIds, codeMap)}</p>
            </div>
            <div style="display:flex;flex-direction:column;gap:10px">
              ${
                it.judgement
                  ? `<div class="judgement-quote"><span class="judgement-label">价值判断</span>${shareMdInline(
                      it.judgement,
                      hideIds,
                      codeMap
                    )}</div>`
                  : ""
              }
              ${shareSourceStripHtml(it.sources, hideIds, codeMap)}
              ${
                it.source_note
                  ? `<p class="source-note">${esc(sanitizeShareText(it.source_note, hideIds, codeMap))}</p>`
                  : ""
              }
            </div>
          </article>`
        )
        .join("");
      sections.push(
        `<section class="section-block" data-section="A"><div class="section-head"><h2 class="section-title serif">A. 今天最值得知道的 5 件事</h2><span class="section-kicker mono">FRONT PAGE · ${aLen}</span></div><div class="broadsheet-sheet">${leadHtml}${
          rest.length ? `<div class="front-columns">${restHtml}</div>` : ""
        }</div></section>`
      );
    } else {
      sections.push(
        `<section class="section-block hidden" data-section="A" data-empty="1"><div class="section-head"><h2 class="section-title serif">A. 今天最值得知道的 5 件事</h2></div><div class="empty-state">本期该栏目暂无入选事件。</div></section>`
      );
    }

    // Section B
    if (bLen) {
      const cells = ed.B.map(
        (it) => `<article class="dispatch-cell" id="story-b-${esc(it.index)}">
          <div>
            <div class="card-meta-row">
              <div class="meta-left"><span>${esc(it.region_str || "")}${
                it.date_str ? " · " + esc(it.date_str) : ""
              }</span></div>
              <div class="meta-right">${it.is_ai ? '<span class="badge badge-ai">AI相关</span>' : ""}${evidenceBadge(
                it.evidence_status
              )}</div>
            </div>
            <h3 class="story-headline compact serif">${shareMdInline(it.title, hideIds, codeMap)}</h3>
            <p class="dispatch-summary">${shareMdInline(it.summary, hideIds, codeMap)}</p>
          </div>
          <div>
            ${shareSourceStripHtml(it.sources, hideIds, codeMap)}
            ${!hideIds && it.event_id ? `<div style="margin-top:8px;text-align:right">${idPill(it.event_id)}</div>` : ""}
          </div>
        </article>`
      ).join("");
      sections.push(
        `<section class="section-block" data-section="B"><div class="section-head"><h2 class="section-title serif">B. 世界边角料</h2><span class="section-kicker mono">WORLD DISPATCHES · ${bLen}</span></div><div class="dispatches-grid">${cells}</div></section>`
      );
    } else {
      sections.push(
        `<section class="section-block hidden" data-section="B" data-empty="1"><div class="section-head"><h2 class="section-title serif">B. 世界边角料</h2></div><div class="empty-state">本期「世界边角料」暂空。</div></section>`
      );
    }

    // Section C
    if (cLen) {
      const items = ed.C.map(
        (it) => `<article class="tech-entry" id="story-c-${esc(it.index)}">
          <div class="card-meta-row" style="margin-bottom:0">
            <div class="meta-left">
              <span class="mono" style="font-weight:800;color:var(--link)">C${esc(it.index)}</span>
              ${
                it.is_ai
                  ? '<span class="badge badge-ai">AI 前沿</span>'
                  : '<span class="badge badge-single">硬核科技</span>'
              }
              ${evidenceBadge(it.evidence_status)}
              ${idPill(it.event_id)}
            </div>
            <div class="meta-right mono" style="font-size:12px"><span>${esc(it.heat || "热度未知")}</span></div>
          </div>
          <h3 class="story-headline standard serif" style="margin:0">${shareMdInline(it.title, hideIds, codeMap)}</h3>
          <div class="tech-trio">
            <div class="tech-col"><div class="tech-col-title new">新在哪里</div><p>${shareMdInline(
              it.whats_new,
              hideIds,
              codeMap
            )}</p></div>
            <div class="tech-col"><div class="tech-col-title impact">潜在影响</div><p>${shareMdInline(
              it.impact,
              hideIds,
              codeMap
            )}</p></div>
            <div class="tech-col"><div class="tech-col-title limit">局限与阅读深度</div><p>${shareMdInline(
              it.limits,
              hideIds,
              codeMap
            )}</p></div>
          </div>
          ${shareSourceStripHtml(it.sources, hideIds, codeMap)}
        </article>`
      ).join("");
      sections.push(
        `<section class="section-block" data-section="C"><div class="section-head"><h2 class="section-title serif">C. AI / 科技雷达</h2><span class="section-kicker mono">AI &amp; TECH DESK · ${cLen}</span></div><div class="tech-list">${items}</div></section>`
      );
    } else {
      sections.push(
        `<section class="section-block hidden" data-section="C" data-empty="1"><div class="section-head"><h2 class="section-title serif">C. AI / 科技雷达</h2></div><div class="empty-state">本期「AI / 科技雷达」暂空。</div></section>`
      );
    }

    // Section D
    if (dLen) {
      const cards = ed.D.map((it) => {
        const ref = it.event_id && codeMap.get(it.event_id);
        const jumpLink = ref
          ? `<a class="mono" href="#${esc(ref.anchor)}">${esc(hideIds ? ref.code + " 正文 ↑" : it.event_id + " ↑")}</a>`
          : !hideIds && it.event_id
            ? `<span class="id-tag mono">${esc(it.event_id)}</span>`
            : "";
        return `<details class="deep-card" open>
          <summary>
            <div>
              <div class="meta-left" style="margin-bottom:6px;font-size:12px">
                <span class="story-num mono">深挖 0${esc(it.index)}</span>
                ${evidenceBadge(it.evidence_status)}
                ${jumpLink}
              </div>
              <h3 class="story-headline standard serif" style="margin:0">${shareMdInline(
                it.title,
                hideIds,
                codeMap
              )}</h3>
            </div>
            <span class="deep-chevron mono">▼</span>
          </summary>
          <div class="deep-grid">
            <div class="deep-part"><div class="deep-part-label">01 · 背景</div><p>${shareMdInline(
              it.background,
              hideIds,
              codeMap
            )}</p></div>
            <div class="deep-part"><div class="deep-part-label facts">02 · 已知事实</div><p>${shareMdInline(
              it.known_facts,
              hideIds,
              codeMap
            )}</p></div>
            <div class="deep-part"><div class="deep-part-label dispute">03 · 争议或缺失证据</div><p>${shareMdInline(
              it.disputes,
              hideIds,
              codeMap
            )}</p></div>
            <div class="deep-part"><div class="deep-part-label watch">04 · 后续关注点</div><p>${shareMdInline(
              it.watch_next,
              hideIds,
              codeMap
            )}</p></div>
          </div>
        </details>`;
      }).join("");
      sections.push(
        `<section class="section-block" data-section="D"><div class="section-head"><h2 class="section-title serif">D. 3 个值得深挖的事件</h2><div class="meta-right"><span class="section-kicker mono">DEEP DIVES · ${dLen}</span><button type="button" class="btn no-print" id="shareToggleDeepBtn">全部收起</button></div></div><div class="deep-list">${cards}</div></section>`
      );
    } else {
      sections.push(
        `<section class="section-block hidden" data-section="D" data-empty="1"><div class="section-head"><h2 class="section-title serif">D. 值得深挖的事件</h2></div><div class="empty-state">本期暂无深挖条目。</div></section>`
      );
    }

    // Section E (optional)
    if (hasE) {
      const regBars = renderShareBars(ed.stats?.region_counts || []);
      const panels = ed.E.map(
        (blk) => `<div class="audit-panel">
          <h3>${esc(blk.index)}. ${shareMdInline(blk.title, hideIds, codeMap)}</h3>
          <ul class="audit-ul">${(blk.items || [])
            .map(
              (ln) =>
                `<li class="${ln.sub ? "sub" : ""}">${shareMdInline(ln.text, hideIds, codeMap)}</li>`
            )
            .join("")}</ul>
        </div>`
      ).join("");
      sections.push(
        `<section class="section-block" data-section="E"><div class="section-head"><h2 class="section-title serif">E. 覆盖与限制（透明披露）</h2><span class="section-kicker mono">COLOPHON &amp; LIMITS</span></div>${
          regBars
            ? `<div class="audit-panel"><h3>本期地区覆盖分布（非 AI ${ed.stats?.non_ai_count ?? 0} / AI ${
                ed.stats?.ai_count ?? 0
              }）</h3>${regBars}</div>`
            : ""
        }<div class="colophon-grid">${panels}</div></section>`
      );
    }

    const inlineJs = `(function(){
  var root=document.documentElement;
  var themeBtn=document.getElementById("shareThemeBtn");
  function syncThemeLabel(){if(themeBtn)themeBtn.textContent=root.getAttribute("data-theme")==="dark"?"浅色纸面":"夜间阅读";}
  syncThemeLabel();
  if(themeBtn){themeBtn.addEventListener("click",function(){var next=root.getAttribute("data-theme")==="dark"?"light":"dark";root.setAttribute("data-theme",next);syncThemeLabel();});}
  var printBtn=document.getElementById("sharePrintBtn");
  if(printBtn){printBtn.addEventListener("click",function(){window.print();});}
  var tabs=document.querySelectorAll("[data-sec-tab]");
  var secs=document.querySelectorAll("[data-section]");
  var wire=document.getElementById("shareWireIndex");
  function applyTab(target){
    tabs.forEach(function(b){var active=b.getAttribute("data-sec-tab")===target;b.classList.toggle("active",active);b.setAttribute("aria-selected",active?"true":"false");});
    if(wire){wire.classList.toggle("hidden",target!=="all");}
    secs.forEach(function(sec){
      var key=sec.getAttribute("data-section");
      var isEmpty=sec.getAttribute("data-empty")==="1";
      var show=target==="all"?!isEmpty:(key===target);
      sec.classList.toggle("hidden",!show);
    });
  }
  tabs.forEach(function(b){b.addEventListener("click",function(){applyTab(b.getAttribute("data-sec-tab")||"all");});});
  var deepBtn=document.getElementById("shareToggleDeepBtn");
  if(deepBtn){
    var isOpen=true;
    deepBtn.addEventListener("click",function(){
      isOpen=!isOpen;
      document.querySelectorAll(".deep-card").forEach(function(d){d.open=isOpen;});
      deepBtn.textContent=isOpen?"全部收起":"全部展开";
    });
  }
})();`;

    return `<!DOCTYPE html>
<html lang="zh-CN" data-theme="${theme}">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>全球信息雷达 · 第 ${issueNumStr} 期（${esc(editionDate)}）分享版</title>
  <meta name="robots" content="noindex, nofollow, noarchive" />
  <style>${buildStandaloneShareCss()}</style>
</head>
<body>
  <div class="shell">
    <header class="masthead">
      <div class="masthead-top">
        <div class="masthead-dateline mono">
          <span class="brand-kicker">GLOBAL INFO RADAR · 分享版</span>
          <span class="dot-sep">·</span>
          <span>第 ${issueNumStr} 期</span>
          <span class="dot-sep">·</span>
          <span>${esc(dateLabel)}</span>
        </div>
        <div class="masthead-controls no-print">
          <button type="button" class="btn" id="shareThemeBtn" aria-label="切换浅色或夜间阅读主题">${
            theme === "dark" ? "浅色纸面" : "夜间阅读"
          }</button>
          <button type="button" class="btn" id="sharePrintBtn" aria-label="打印或另存为 PDF">打印 / 存 PDF</button>
        </div>
      </div>
      <div class="masthead-double-rule" aria-hidden="true"></div>
      <div class="masthead-hero">
        <div class="masthead-title-wrap">
          <h1 class="masthead-title serif"><span>全球信息雷达</span><span class="share-pill">分享版</span></h1>
          <p class="masthead-sub">${esc(subtitleText)}</p>
        </div>
        <div class="masthead-metrics" aria-label="本期概览指标">
          <div class="metric-box"><div class="metric-val mono">${totalItems}</div><div class="metric-lbl">本期事件</div></div>
          <div class="metric-box"><div class="metric-val ok mono">${nonAiPct}%</div><div class="metric-lbl">非 AI 占比</div></div>
          <div class="metric-box"><div class="metric-val small mono">${esc(langsDisplay)}</div><div class="metric-lbl">来源语种</div></div>
        </div>
      </div>
    </header>
    ${friendNoteHtml}
    <nav class="sec-filter-bar no-print" role="tablist" aria-label="栏目快速筛选">${tabsHtml}</nav>
    <main class="main-content">
      ${alertsHtml}
      ${wireHtml}
      ${sections.join("\n")}
    </main>
    <footer class="site-footer">
      <span>全球信息雷达 · 好友分享版离线电子报（仅供参考，不构成任何投资建议）</span>
      <span class="mono">第 ${issueNumStr} 期 · ${esc(editionDate)}</span>
    </footer>
  </div>
  <script>${inlineJs}</script>
</body>
</html>`;
  }

  function buildShareMarkdown(ed, opts) {
    const includeE = Boolean(opts.includeE);
    const hideIds = Boolean(opts.hideIds);
    const codeMap = buildEditionEventCodeMap(ed);
    const clean = (t) => sanitizeShareText(t, hideIds, codeMap);
    const fmtSources = (sources) => {
      const valid = (sources || [])
        .map((s) => ({
          url: safeExternalUrl(s && s.url),
          label: clean((s && (s.label || s.publisher || s.url)) || ""),
        }))
        .filter((s) => Boolean(s.url));
      if (!valid.length) return "";
      return valid.map((s) => `[${s.label || s.url}](${s.url})`).join(" · ");
    };
    const idSuffix = (eid) => (!hideIds && eid ? ` \`${eid}\`` : "");

    const issueNumStr = String(ed.issue_number || 1).padStart(2, "0");
    const editionDate = ed.edition_date || ed.id || "";
    const totalItems = ed.stats?.total_items ?? 0;
    const nonAiPct = ed.stats?.non_ai_pct ?? 0;
    const langsDisplay = ed.stats?.languages_display || "多语种";
    const lines = [];

    lines.push(`# 全球信息雷达 · 第 ${issueNumStr} 期（${editionDate}）分享版`);
    lines.push("");
    lines.push(
      `> ${ed.date_display || editionDate} ｜ 本期事件：${totalItems} 条 ｜ 非 AI 占比：${nonAiPct}% ｜ 来源语种：${langsDisplay}`
    );
    if (ed.subtitle) {
      lines.push(`> ${clean(ed.subtitle)}`);
    }
    lines.push("");

    const customNote = clean(opts.customNote || "").trim();
    if (customNote) {
      lines.push("> **编者按 · 好友分享寄语**");
      for (const ln of customNote.split(/\r?\n/)) {
        lines.push(`> ${ln}`);
      }
      lines.push("");
    }

    if (ed.tracking && ed.tracking.length) {
      lines.push("## 既有事件追踪与更正");
      lines.push("");
      for (const t of ed.tracking) {
        lines.push(`### [追踪 ${t.index}] ${clean(t.title)}${idSuffix(t.event_id)}`);
        const meta = [t.region_str, t.evidence_status].filter(Boolean).join(" · ");
        if (meta) lines.push(`*${meta}*`);
        lines.push("");
        for (const u of t.updates || []) {
          lines.push(`- ${clean(u)}`);
        }
        const src = fmtSources(t.sources);
        if (src) lines.push(`- 来源：${src}`);
        lines.push("");
      }
    }

    if (ed.A && ed.A.length) {
      lines.push("## A. 今天最值得知道的 5 件事");
      lines.push("");
      for (const it of ed.A) {
        lines.push(`### ${it.index}. ${clean(it.title)}${idSuffix(it.event_id)}`);
        const meta = [it.region_str, it.date_str, it.evidence_status].filter(Boolean).join(" · ");
        if (meta) lines.push(`*${meta}*`);
        lines.push("");
        if (it.core_facts) lines.push(clean(it.core_facts));
        if (it.judgement) {
          lines.push("");
          lines.push(`> **价值判断**：${clean(it.judgement)}`);
        }
        const src = fmtSources(it.sources);
        if (src) {
          lines.push("");
          lines.push(`- 来源：${src}`);
        }
        if (it.source_note) {
          lines.push(`- 说明：${clean(it.source_note)}`);
        }
        lines.push("");
      }
    }

    if (ed.B && ed.B.length) {
      lines.push("## B. 世界边角料");
      lines.push("");
      for (const it of ed.B) {
        const meta = [it.region_str, it.date_str, it.evidence_status].filter(Boolean).join(" · ");
        lines.push(`- **${clean(it.title)}**${idSuffix(it.event_id)}${meta ? `（${meta}）` : ""}`);
        if (it.summary) lines.push(`  ${clean(it.summary)}`);
        const src = fmtSources(it.sources);
        if (src) lines.push(`  来源：${src}`);
      }
      lines.push("");
    }

    if (ed.C && ed.C.length) {
      lines.push("## C. AI / 科技雷达");
      lines.push("");
      for (const it of ed.C) {
        lines.push(`### C${it.index}. ${clean(it.title)}${idSuffix(it.event_id)}`);
        const meta = [it.is_ai ? "AI 前沿" : "硬核科技", it.evidence_status, it.heat]
          .filter(Boolean)
          .join(" · ");
        if (meta) lines.push(`*${meta}*`);
        lines.push("");
        if (it.whats_new) lines.push(`- **新在哪里**：${clean(it.whats_new)}`);
        if (it.impact) lines.push(`- **潜在影响**：${clean(it.impact)}`);
        if (it.limits) lines.push(`- **局限与阅读深度**：${clean(it.limits)}`);
        const src = fmtSources(it.sources);
        if (src) lines.push(`- **来源**：${src}`);
        lines.push("");
      }
    }

    if (ed.D && ed.D.length) {
      lines.push("## D. 3 个值得深挖的事件");
      lines.push("");
      for (const it of ed.D) {
        lines.push(`### 深挖 ${it.index}：${clean(it.title)}${idSuffix(it.event_id)}`);
        if (it.evidence_status) lines.push(`*证据状态：${it.evidence_status}*`);
        lines.push("");
        if (it.background) lines.push(`- **01 · 背景**：${clean(it.background)}`);
        if (it.known_facts) lines.push(`- **02 · 已知事实**：${clean(it.known_facts)}`);
        if (it.disputes) lines.push(`- **03 · 争议或缺失证据**：${clean(it.disputes)}`);
        if (it.watch_next) lines.push(`- **04 · 后续关注点**：${clean(it.watch_next)}`);
        lines.push("");
      }
    }

    if (includeE && ed.E && ed.E.length) {
      lines.push("## E. 覆盖与限制（透明披露）");
      lines.push("");
      for (const blk of ed.E) {
        lines.push(`### ${blk.index}. ${clean(blk.title)}`);
        lines.push("");
        for (const ln of blk.items || []) {
          lines.push(`${ln.sub ? "  - " : "- "}${clean(ln.text)}`);
        }
        lines.push("");
      }
    }

    lines.push("---");
    lines.push("*全球信息雷达 · 好友分享版离线电子报（仅供参考，不构成任何投资建议）*");
    lines.push("");

    return lines.join("\n");
  }

  function buildWechatDigest(ed, opts) {
    const hideIds = Boolean(opts.hideIds);
    const codeMap = buildEditionEventCodeMap(ed);
    const plain = (t) => stripMarkdownToPlain(sanitizeShareText(t, hideIds, codeMap));
    const firstUrl = (sources) => {
      for (const s of sources || []) {
        const u = safeExternalUrl(s && s.url);
        if (u) return u;
      }
      return "";
    };

    const issueNumStr = String(ed.issue_number || 1).padStart(2, "0");
    const editionDate = ed.edition_date || ed.id || "";
    const totalItems = ed.stats?.total_items ?? 0;
    const nonAiPct = ed.stats?.non_ai_pct ?? 0;
    const langsDisplay = ed.stats?.languages_display || "多语种";
    const out = [];

    out.push(`【全球信息雷达 · 第 ${issueNumStr} 期】${editionDate}`);
    out.push(`本期 ${totalItems} 条事件 · 非 AI 占比 ${nonAiPct}% · 来源语种 ${langsDisplay}`);

    const customNote = plain(opts.customNote || "");
    if (customNote) {
      out.push("");
      out.push(`💬 附言：${customNote}`);
    }

    if (ed.tracking && ed.tracking.length) {
      out.push("");
      out.push("【持续追踪】");
      for (const t of ed.tracking) {
        const u = firstUrl(t.sources);
        out.push(`• ${plain(t.title)}${u ? ` (${u})` : ""}`);
      }
    }

    if (ed.A && ed.A.length) {
      out.push("");
      out.push("【今日要闻】");
      for (const it of ed.A) {
        const tag = [it.region_str, it.evidence_status].filter(Boolean).join(" · ");
        out.push(`${it.index}. ${plain(it.title)}${tag ? `（${tag}）` : ""}`);
        const summary = truncateOneLine(sanitizeShareText(it.core_facts || it.judgement || "", hideIds, codeMap), 98);
        if (summary) out.push(`   ${summary}`);
        const u = firstUrl(it.sources);
        if (u) out.push(`   来源：${u}`);
      }
    }

    if (ed.B && ed.B.length) {
      out.push("");
      out.push("【世界边角料精选】");
      for (const it of ed.B.slice(0, 4)) {
        const u = firstUrl(it.sources);
        const brief = truncateOneLine(sanitizeShareText(it.summary || "", hideIds, codeMap), 64);
        out.push(`• ${plain(it.title)}${brief ? `：${brief}` : ""}${u ? ` ${u}` : ""}`);
      }
    }

    if (ed.C && ed.C.length) {
      out.push("");
      out.push("【AI / 科技亮点】");
      for (const it of ed.C.slice(0, 4)) {
        const u = firstUrl(it.sources);
        const brief = truncateOneLine(sanitizeShareText(it.whats_new || "", hideIds, codeMap), 64);
        out.push(`• ${plain(it.title)}${brief ? `：${brief}` : ""}${u ? ` ${u}` : ""}`);
      }
    }

    out.push("");
    out.push("—— 全球信息雷达 · 好友分享版速览（仅供参考，不构成任何投资建议）");
    return out.join("\n");
  }

  function downloadBlobFile(filename, content, mimeType) {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      if (a.parentNode) a.parentNode.removeChild(a);
      URL.revokeObjectURL(url);
    }, 1000);
  }

  async function copyTextToClipboard(text) {
    if (
      navigator.clipboard &&
      typeof navigator.clipboard.writeText === "function" &&
      window.isSecureContext
    ) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_) {
        // Fallback to textarea execCommand below (also covers file://)
      }
    }
    const ta = document.createElement("textarea");
    ta.value = String(text ?? "");
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (_) {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  function formatByteSize(bytes) {
    const n = Number(bytes || 0);
    if (n < 1024) return `${n} B`;
    return `${(n / 1024).toFixed(1)} KB`;
  }

  function getShareOptions() {
    const sel = document.getElementById("shareEditionSelect");
    const incE = document.getElementById("shareIncludeE");
    const hideIds = document.getElementById("shareHideIds");
    const themeSel = document.getElementById("shareTheme");
    const noteEl = document.getElementById("shareCustomNote");
    return {
      editionId: (sel && sel.value) || state.share.editionId || state.editionId,
      includeE: incE ? Boolean(incE.checked) : true,
      hideIds: hideIds ? Boolean(hideIds.checked) : true,
      theme: themeSel && themeSel.value === "dark" ? "dark" : "light",
      customNote: (noteEl && noteEl.value ? noteEl.value : "").trim().slice(0, 600),
    };
  }

  function populateShareEditionSelect(selectedId) {
    const sel = document.getElementById("shareEditionSelect");
    if (!sel) return;
    const eds = state.data?.editions || [];
    const targetId = (selectedId && getEdition(selectedId)?.id) || eds[0]?.id || "";
    state.share.editionId = targetId;
    sel.innerHTML = eds
      .map(
        (ed) =>
          `<option value="${esc(ed.id)}" ${ed.id === targetId ? "selected" : ""}>第 ${String(
            ed.issue_number
          ).padStart(2, "0")} 期 · ${esc(ed.edition_date)} · ${ed.stats?.total_items ?? 0} 条事件</option>`
      )
      .join("");
  }

  function updateShareEditionSummary() {
    const summaryEl = document.getElementById("shareEditionSummary");
    if (!summaryEl) return;
    const ed = getEdition(state.share.editionId);
    if (!ed) {
      summaryEl.textContent = "暂无可导出的期号数据。";
      return;
    }
    const issueNumStr = String(ed.issue_number || 1).padStart(2, "0");
    summaryEl.textContent = `第 ${issueNumStr} 期 · ${ed.edition_date} · ${
      ed.stats?.total_items ?? 0
    } 条事件（非 AI ${ed.stats?.non_ai_pct ?? 0}% · ${ed.stats?.languages_display || "多语种"}）`;
  }

  function hideShareServerResult() {
    const resEl = document.getElementById("shareServerResult");
    if (resEl) resEl.classList.add("hidden");
    state.share.lastSavedPath = "";
  }

  function openShareModal(editionId) {
    const modal = document.getElementById("shareModal");
    if (!modal) return;
    if (!state.data || !(state.data.editions || []).length) {
      showToast("暂无可分享的日报期号", "warn");
      return;
    }
    if (state.search.open) closeSearchModal();
    state.share.prevFocus = document.activeElement;
    state.share.open = true;

    populateShareEditionSelect(editionId || state.editionId);
    updateShareEditionSummary();
    hideShareServerResult();
    renderLiveControls();

    modal.classList.add("open");
    document.body.style.overflow = "hidden";
    const closeBtn = document.getElementById("shareModalCloseBtn");
    if (closeBtn) setTimeout(() => closeBtn.focus(), 10);
  }

  function closeShareModal() {
    const modal = document.getElementById("shareModal");
    if (!modal) return;
    modal.classList.remove("open");
    state.share.open = false;
    if (!state.search.open && !state.openDrawerEventId) {
      document.body.style.overflow = "";
    }
    if (state.share.prevFocus && typeof state.share.prevFocus.focus === "function") {
      try {
        state.share.prevFocus.focus();
      } catch (_) {
        // Ignore focus restoration errors
      }
    }
    state.share.prevFocus = null;
  }

  async function saveShareToServer(fmt) {
    if (!state.liveMode || window.location.protocol === "file:") {
      showToast("当前为离线模式，请使用上方本地下载按钮", "warn");
      return;
    }
    if (state.share.saving) return;
    const opts = getShareOptions();
    const ed = getEdition(opts.editionId);
    if (!ed) {
      showToast("未找到对应期号数据", "err");
      return;
    }

    const htmlBtn = document.getElementById("shareSaveServerBtn");
    const mdBtn = document.getElementById("shareSaveServerMdBtn");
    state.share.saving = true;
    if (htmlBtn) htmlBtn.disabled = true;
    if (mdBtn) mdBtn.disabled = true;
    const activeBtn = fmt === "md" ? mdBtn : htmlBtn;
    const prevText = activeBtn ? activeBtn.textContent : "";
    if (activeBtn) activeBtn.textContent = "正在生成并保存…";

    try {
      const resp = await fetch("/api/share/export", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          edition_id: ed.id,
          format: fmt === "md" ? "md" : "html",
          include_section_e: opts.includeE,
          hide_event_ids: opts.hideIds,
          default_theme: opts.theme,
          custom_note: opts.customNote,
        }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok || !data || !data.ok) {
        throw new Error(data.error || `HTTP ${resp.status}`);
      }

      state.share.lastSavedPath = data.path || "";
      const resBox = document.getElementById("shareServerResult");
      const resTitle = document.getElementById("shareResultTitle");
      const resSize = document.getElementById("shareResultSize");
      const resPath = document.getElementById("shareResultPath");
      const dlLink = document.getElementById("shareServerDownloadLink");

      if (resTitle) resTitle.textContent = `✓ 已保存 ${data.filename || "分享文件"}`;
      if (resSize) resSize.textContent = formatByteSize(data.size);
      if (resPath) resPath.textContent = data.path || "";
      if (dlLink && data.download_url) {
        dlLink.href = data.download_url;
        dlLink.setAttribute("download", data.filename || "");
      }
      if (resBox) resBox.classList.remove("hidden");
      showToast(`已保存到 Y 盘 exports/：${data.filename || ""}`, "ok");
    } catch (err) {
      showToast(`保存失败：${err.message || err}`, "err");
    } finally {
      state.share.saving = false;
      if (htmlBtn) htmlBtn.disabled = false;
      if (mdBtn) mdBtn.disabled = false;
      if (activeBtn) activeBtn.textContent = prevText;
    }
  }

  function initShareModal() {
    const triggerBtn = document.getElementById("shareEditionBtn");
    const modal = document.getElementById("shareModal");
    const closeBtn = document.getElementById("shareModalCloseBtn");
    const edSelect = document.getElementById("shareEditionSelect");
    const noteEl = document.getElementById("shareCustomNote");
    const noteCounter = document.getElementById("shareNoteCounter");
    const dlHtmlBtn = document.getElementById("shareDownloadHtmlBtn");
    const dlMdBtn = document.getElementById("shareDownloadMdBtn");
    const copyWechatBtn = document.getElementById("shareCopyWechatBtn");
    const saveServerBtn = document.getElementById("shareSaveServerBtn");
    const saveServerMdBtn = document.getElementById("shareSaveServerMdBtn");
    const copyPathBtn = document.getElementById("shareCopyPathBtn");

    if (triggerBtn) {
      triggerBtn.addEventListener("click", () => openShareModal(state.editionId));
    }
    if (closeBtn) closeBtn.addEventListener("click", closeShareModal);
    if (modal) {
      modal.addEventListener("click", (e) => {
        if (e.target === modal) closeShareModal();
      });
    }
    if (edSelect) {
      edSelect.addEventListener("change", (e) => {
        state.share.editionId = e.target.value;
        updateShareEditionSummary();
        hideShareServerResult();
      });
    }
    if (noteEl && noteCounter) {
      noteEl.addEventListener("input", () => {
        noteCounter.textContent = `${noteEl.value.length} / 600`;
      });
    }
    if (dlHtmlBtn) {
      dlHtmlBtn.addEventListener("click", () => {
        const opts = getShareOptions();
        const ed = getEdition(opts.editionId);
        if (!ed) return showToast("未找到对应期号数据", "err");
        const html = buildStandaloneShareHtml(ed, opts);
        const filename = `全球信息雷达_${ed.edition_date || ed.id}_分享版.html`;
        downloadBlobFile(filename, html, "text/html;charset=utf-8");
        showToast(`已生成并下载 ${filename}`, "ok");
      });
    }
    if (dlMdBtn) {
      dlMdBtn.addEventListener("click", () => {
        const opts = getShareOptions();
        const ed = getEdition(opts.editionId);
        if (!ed) return showToast("未找到对应期号数据", "err");
        const md = buildShareMarkdown(ed, opts);
        const filename = `全球信息雷达_${ed.edition_date || ed.id}_分享版.md`;
        downloadBlobFile(filename, md, "text/markdown;charset=utf-8");
        showToast(`已生成并下载 ${filename}`, "ok");
      });
    }
    if (copyWechatBtn) {
      copyWechatBtn.addEventListener("click", async () => {
        const opts = getShareOptions();
        const ed = getEdition(opts.editionId);
        if (!ed) return showToast("未找到对应期号数据", "err");
        const digest = buildWechatDigest(ed, opts);
        const ok = await copyTextToClipboard(digest);
        if (ok) {
          showToast("已复制微信速览文本，可直接粘贴发给朋友", "ok");
        } else {
          showToast("自动复制受限，请手动允许剪贴板权限或下载文件", "warn");
        }
      });
    }
    if (saveServerBtn) {
      saveServerBtn.addEventListener("click", () => saveShareToServer("html"));
    }
    if (saveServerMdBtn) {
      saveServerMdBtn.addEventListener("click", () => saveShareToServer("md"));
    }
    if (copyPathBtn) {
      copyPathBtn.addEventListener("click", async () => {
        if (!state.share.lastSavedPath) return;
        const ok = await copyTextToClipboard(state.share.lastSavedPath);
        showToast(ok ? "已复制本地文件路径" : "复制路径失败", ok ? "ok" : "warn");
      });
    }
  }

  /* ---------------- Render & Bind ---------------- */
  function render() {
    renderChrome();
    const main = document.getElementById("appMain");
    if (!main) return;

    if (state.view === "edition") main.innerHTML = renderEditionView();
    else if (state.view === "issues") main.innerHTML = renderIssuesView();
    else if (state.view === "archive") main.innerHTML = renderArchiveView();
    else if (state.view === "analytics") main.innerHTML = renderAnalyticsView();
    else if (state.view === "audit") main.innerHTML = renderAuditView();

    bindDynamicEvents();
    scheduleScrollSync();
  }

  function bindDynamicEvents() {
    const main = document.getElementById("appMain");
    if (!main) return;

    // Masthead metric quick-navigation
    document.querySelectorAll("[data-metric-nav]").forEach((box) => {
      box.onclick = () => {
        const targetView = box.getAttribute("data-metric-nav") || "edition";
        if (VALID_VIEWS.includes(targetView)) {
          state.view = targetView;
          syncHash();
          render();
          window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? "auto" : "smooth" });
        }
      };
    });

    // Smooth in-page anchor jumps (prevents destructive hashchange re-renders!)
    main.querySelectorAll("[data-scroll-target]").forEach((el) => {
      el.addEventListener("click", (e) => {
        const targetId = el.getAttribute("data-scroll-target");
        if (targetId && document.getElementById(targetId)) {
          e.preventDefault();
          scrollToAnchorTarget(targetId);
        }
      });
    });

    // Edition in-page quick filters
    main.querySelectorAll("[data-ed-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.editionFilter = btn.getAttribute("data-ed-filter") || "all";
        render();
      });
    });

    // Wire B-section expand/collapse
    const wireToggleB = document.getElementById("wireToggleBBtn");
    if (wireToggleB) {
      wireToggleB.addEventListener("click", () => {
        state.wireShowAllB = !state.wireShowAllB;
        render();
      });
    }

    // Fresh patrol panel open-state & show-all toggle
    const freshDetails = document.getElementById("freshPatrolDetails");
    if (freshDetails) {
      freshDetails.addEventListener("toggle", () => {
        state.freshPanelOpen = freshDetails.open;
      });
    }
    const freshToggleBtn = document.getElementById("freshToggleAllBtn");
    if (freshToggleBtn) {
      freshToggleBtn.addEventListener("click", () => {
        state.freshShowAll = !state.freshShowAll;
        state.freshPanelOpen = true;
        render();
      });
    }
    main.querySelectorAll("[data-jump-unshown]").forEach((btn) => {
      btn.addEventListener("click", () => {
        jumpToArchive({ shown: "unshown" });
      });
    });
    main.querySelectorAll("[data-jump-archive-all]").forEach((btn) => {
      btn.addEventListener("click", () => {
        jumpToArchive({});
      });
    });
    main.querySelectorAll("[data-scroll-top]").forEach((btn) => {
      btn.addEventListener("click", () => {
        window.scrollTo({
          top: 0,
          behavior: prefersReducedMotion() ? "auto" : "smooth",
        });
      });
    });

    // Deep dive toggle all
    const toggleBtn = document.getElementById("toggleAllDeepBtn");
    if (toggleBtn) {
      let open = true;
      toggleBtn.addEventListener("click", () => {
        open = !open;
        main.querySelectorAll(".deep-card").forEach((d) => {
          d.open = open;
        });
        toggleBtn.textContent = open ? "全部收起" : "全部展开";
      });
    }

    // Open edition buttons
    main.querySelectorAll("[data-open-edition]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openEditionById(btn.getAttribute("data-open-edition") || state.editionId);
      });
    });

    // Share edition buttons on issue cards
    main.querySelectorAll("[data-share-edition]").forEach((btn) => {
      btn.addEventListener("click", () => {
        openShareModal(btn.getAttribute("data-share-edition") || state.editionId);
      });
    });

    // Bookmark toggle buttons inside main content
    main.querySelectorAll("[data-bookmark-event]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const eid = btn.getAttribute("data-bookmark-event");
        if (eid) toggleBookmark(eid, false);
      });
    });

    // Open event detail drawer
    main.querySelectorAll("[data-open-event]").forEach((el) => {
      const openFn = (e) => {
        if (e.target && e.target.closest("a, [data-bookmark-event]")) return;
        const eid = el.getAttribute("data-open-event");
        if (eid) openEventDrawer(eid);
      };
      el.addEventListener("click", openFn);
      if (el.getAttribute("role") === "button") {
        el.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") {
            if (e.target && e.target.closest("[data-bookmark-event]")) return;
            e.preventDefault();
            openFn(e);
          }
        });
      }
    });

    // Analytics click-to-drill-down interactions (mouse + keyboard)
    const bindJump = (selector, handler) => {
      main.querySelectorAll(selector).forEach((el) => {
        el.addEventListener("click", () => handler(el));
        if (el.getAttribute("role") === "button") {
          el.addEventListener("keydown", (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              handler(el);
            }
          });
        }
      });
    };

    bindJump("[data-jump-region]", (el) => {
      const reg = el.getAttribute("data-jump-region");
      if (reg) jumpToArchive({ region: reg });
    });
    bindJump("[data-jump-evidence]", (el) => {
      const evTier = el.getAttribute("data-jump-evidence");
      if (evTier) jumpToArchive({ evidence: evTier });
    });
    bindJump("[data-jump-category]", (el) => {
      const cat = el.getAttribute("data-jump-category");
      if (cat) jumpToArchive({ category: cat });
    });
    bindJump("[data-jump-ai]", (el) => {
      const aiVal = el.getAttribute("data-jump-ai");
      if (aiVal) jumpToArchive({ ai: aiVal });
    });
    bindJump("[data-jump-date]", (el) => {
      const dateStr = el.getAttribute("data-jump-date");
      if (dateStr) jumpToArchive({ q: dateStr, sort: "event_time" });
    });
    bindJump("[data-jump-audit]", (el) => {
      const filter = el.getAttribute("data-jump-audit") || "all";
      jumpToAudit(filter, "");
    });

    // Archive filters
    const bindInput = (id, fn) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("input", fn);
    };
    const bindChange = (id, fn) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("change", fn);
    };

    bindInput("archiveSearch", (e) => {
      state.archive.q = e.target.value || "";
      render();
      const inp = document.getElementById("archiveSearch");
      if (inp) {
        inp.focus();
        inp.setSelectionRange(inp.value.length, inp.value.length);
      }
    });
    bindChange("archiveRegion", (e) => {
      state.archive.region = e.target.value;
      render();
    });
    bindChange("archiveCategory", (e) => {
      state.archive.category = e.target.value;
      render();
    });
    bindChange("archiveSort", (e) => {
      state.archive.sort = e.target.value;
      render();
    });

    main.querySelectorAll("[data-af-ai]").forEach((b) =>
      b.addEventListener("click", () => {
        state.archive.ai = b.getAttribute("data-af-ai");
        render();
      })
    );
    main.querySelectorAll("[data-af-ev]").forEach((b) =>
      b.addEventListener("click", () => {
        state.archive.evidence = b.getAttribute("data-af-ev");
        render();
      })
    );
    main.querySelectorAll("[data-af-shown]").forEach((b) =>
      b.addEventListener("click", () => {
        state.archive.shown = b.getAttribute("data-af-shown");
        render();
      })
    );
    const bmFilterBtn = document.getElementById("archiveBookmarkFilter");
    if (bmFilterBtn) {
      bmFilterBtn.addEventListener("click", () => {
        state.archive.bookmarkedOnly = !state.archive.bookmarkedOnly;
        render();
      });
    }
    const resetBtn = document.getElementById("archiveResetBtn");
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        state.archive = defaultArchiveState();
        render();
      });
    }

    // Audit source filters
    main.querySelectorAll("[data-sf]").forEach((b) =>
      b.addEventListener("click", () => {
        state.auditSourceFilter = b.getAttribute("data-sf") || "all";
        render();
      })
    );
    bindInput("auditSearchInput", (e) => {
      state.auditSearch = e.target.value || "";
      render();
      const inp = document.getElementById("auditSearchInput");
      if (inp) {
        inp.focus();
        inp.setSelectionRange(inp.value.length, inp.value.length);
      }
    });
  }

  /* ---------------- Routing ---------------- */
  function syncHash() {
    const target =
      state.view === "edition"
        ? `#edition/${encodeURIComponent(state.editionId)}`
        : `#${state.view}`;
    if (window.location.hash !== target) {
      try {
        history.replaceState(null, "", target);
      } catch (_) {
        window.location.hash = target;
      }
    }
  }

  function applyHash() {
    const h = (window.location.hash || "").replace(/^#/, "");
    if (!h) return false;
    if (h.startsWith("edition/")) {
      const id = decodeURIComponent(h.slice("edition/".length));
      if (getEdition(id)) {
        const changed = state.editionId !== id || state.view !== "edition";
        if (state.editionId !== id) {
          state.editionFilter = "all";
          state.wireShowAllB = false;
          state.freshShowAll = false;
          state.freshPanelOpen = null;
        }
        state.editionId = id;
        state.view = "edition";
        return changed;
      }
      return false;
    }
    if (VALID_VIEWS.includes(h)) {
      const changed = state.view !== h;
      state.view = h;
      return changed;
    }
    return false;
  }

  async function loadData() {
    if (window.__RADAR_SITE_DATA__) {
      return window.__RADAR_SITE_DATA__;
    }
    const resp = await fetch("./data/site_data.json");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    return resp.json();
  }

  async function boot() {
    initTheme();
    initFontScale();
    initScrollExperience();
    initParentMessaging();
    initSearchModal();
    initShareModal();

    try {
      state.data = await loadData();
      if (state.data.editions && state.data.editions.length) {
        state.editionId = state.data.editions[0].id;
      }
      applyHash();

      document.querySelectorAll(".nav-tab").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.view = btn.getAttribute("data-view") || "edition";
          syncHash();
          render();
          window.scrollTo({ top: 0, behavior: prefersReducedMotion() ? "auto" : "smooth" });
        });
      });

      const selectEl = document.getElementById("editionSelect");
      if (selectEl) {
        selectEl.addEventListener("change", (e) => {
          openEditionById(e.target.value);
        });
      }
      const prevEdBtn = document.getElementById("prevEditionBtn");
      const nextEdBtn = document.getElementById("nextEditionBtn");
      if (prevEdBtn) {
        prevEdBtn.addEventListener("click", () => stepEdition(1));
      }
      if (nextEdBtn) {
        nextEdBtn.addEventListener("click", () => stepEdition(-1));
      }

      const refreshBtn = document.getElementById("refreshDataBtn");
      if (refreshBtn) {
        refreshBtn.addEventListener("click", () => {
          refreshFromServer({ rebuild: true, silent: false });
        });
      }

      const drawer = document.getElementById("eventDrawer");
      const closeBtn = document.getElementById("drawerCloseBtn");
      const drawerBmBtn = document.getElementById("drawerBookmarkBtn");
      const drawerPrevBtn = document.getElementById("drawerPrevBtn");
      const drawerNextBtn = document.getElementById("drawerNextBtn");
      if (closeBtn) closeBtn.addEventListener("click", closeEventDrawer);
      if (drawerPrevBtn) {
        drawerPrevBtn.addEventListener("click", () => stepDrawerEvent(-1));
      }
      if (drawerNextBtn) {
        drawerNextBtn.addEventListener("click", () => stepDrawerEvent(1));
      }
      if (drawerBmBtn) {
        drawerBmBtn.addEventListener("click", () => {
          if (state.openDrawerEventId) {
            toggleBookmark(state.openDrawerEventId, false);
          }
        });
      }
      if (drawer) {
        drawer.addEventListener("click", (e) => {
          if (e.target === drawer) closeEventDrawer();
        });
      }

      document.addEventListener("keydown", (e) => {
        // Ctrl+K / Cmd+K opens global quick search palette
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
          e.preventDefault();
          if (state.share.open) closeShareModal();
          if (state.search.open) closeSearchModal();
          else openSearchModal();
          return;
        }

        const tag = (e.target && e.target.tagName ? e.target.tagName : "").toLowerCase();
        const isEditable =
          tag === "input" ||
          tag === "textarea" ||
          tag === "select" ||
          Boolean(e.target && e.target.isContentEditable);

        // "/" opens global quick search when not typing in a form field
        if (
          e.key === "/" &&
          !e.ctrlKey &&
          !e.metaKey &&
          !e.altKey &&
          !state.search.open &&
          !state.share.open &&
          !isEditable
        ) {
          e.preventDefault();
          openSearchModal();
          return;
        }

        // Left / Right steps through events when detail drawer is open
        if (
          state.openDrawerEventId &&
          !state.search.open &&
          !state.share.open &&
          !isEditable &&
          !e.ctrlKey &&
          !e.metaKey &&
          !e.altKey
        ) {
          if (e.key === "ArrowLeft") {
            e.preventDefault();
            stepDrawerEvent(-1);
            return;
          }
          if (e.key === "ArrowRight") {
            e.preventDefault();
            stepDrawerEvent(1);
            return;
          }
        }

        // [ and ] switch to older / newer edition on homepage
        if (
          state.view === "edition" &&
          !state.openDrawerEventId &&
          !state.search.open &&
          !state.share.open &&
          !isEditable &&
          !e.ctrlKey &&
          !e.metaKey &&
          !e.altKey
        ) {
          if (e.key === "[") {
            e.preventDefault();
            stepEdition(1);
            return;
          }
          if (e.key === "]") {
            e.preventDefault();
            stepEdition(-1);
            return;
          }
        }

        if (e.key === "Escape") {
          if (state.share.open) {
            closeShareModal();
          } else if (state.search.open) {
            closeSearchModal();
          } else if (state.openDrawerEventId) {
            closeEventDrawer();
          }
        }
      });

      window.addEventListener("hashchange", () => {
        const rawHash = (window.location.hash || "").replace(/^#/, "");
        if (
          rawHash.startsWith("story-") ||
          rawHash.startsWith("deep-") ||
          rawHash.startsWith("sec-")
        ) {
          scrollToAnchorTarget(rawHash);
          return;
        }
        if (applyHash()) {
          render();
        }
      });

      render();

      // Non-blocking dual-mode probe (auto-skipped on file://)
      probeLiveServer();
    } catch (err) {
      const main = document.getElementById("appMain");
      if (main) {
        main.innerHTML = `<div class="empty-state">无法加载站点数据：${esc(
          err.message || err
        )}。请先运行 <code class="inline-code">python build_site.py</code>。</div>`;
      }
    }
  }

  boot();
})();

