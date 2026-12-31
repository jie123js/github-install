/* GitStore Frontend SPA */
const state = {
  lang: localStorage.getItem("gitstore-lang") || "zh-CN",
  view: "discover",
  period: "curated",
  category: "all",
  language: "",
  sort: "stars",
  page: 1,
  hasMore: false,
  onlyReady: false,
  quickMode: "none", // "none" | "bookmarks" | "recent"
  searchQuery: "",
  discoverSeq: 0,
  repos: [],
  compareList: [],
  installed: [],
  updateMap: {},
  activeBatchId: null,
  installedQuery: "",
  installedStatus: "all",
  bookmarks: [],
  bookmarkQuery: "",
  bookmarkIds: new Set(),
  recentViewed: JSON.parse(localStorage.getItem("gitstore-recent") || "[]"),
  batchRunning: false,
  batchCancelled: false,
  env: null,
  settings: null,
  collections: [],
  activeDetail: null,
  activeTaskId: null,
  activeEventSource: null,
  shareItem: null,
  shareRatio: "portrait",
  shareTheme: "aurora",
};

function applyI18n() {
  const tr = window.t || ((k) => k);
  document.documentElement.lang = state.lang;
  $$("[data-i18n]").forEach((el) => {
    const key = el.dataset.i18n;
    if (key) el.textContent = tr(key, state.lang);
  });
  const sInp = $("#globalSearchInput");
  if (sInp) sInp.placeholder = tr("search_placeholder", state.lang);
  const langSel = $("#uiLangSelect");
  if (langSel) langSel.value = state.lang;
  syncMirrorPill();
}

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtStars(n) {
  const num = Number(n || 0);
  if (num >= 1000) return (num / 1000).toFixed(1) + "k";
  return String(num);
}

function toast(msg, type = "info") {
  const box = $("#toastContainer");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    setTimeout(() => el.remove(), 220);
  }, 3400);
}

function getSessionToken() {
  const meta = document.querySelector('meta[name="gitstore-token"]');
  return meta ? meta.getAttribute("content") || "" : "";
}

async function refreshSessionToken() {
  try {
    const res = await fetch("/", { cache: "no-store" });
    if (!res.ok) return "";
    const html = await res.text();
    const m = html.match(/<meta\s+name="gitstore-token"\s+content="([^"]+)"/i);
    if (!m || !m[1]) return "";
    let meta = document.querySelector('meta[name="gitstore-token"]');
    if (!meta) {
      meta = document.createElement("meta");
      meta.setAttribute("name", "gitstore-token");
      document.head.appendChild(meta);
    }
    meta.setAttribute("content", m[1]);
    return m[1];
  } catch {
    return "";
  }
}

async function api(url, opts = {}) {
  const token = getSessionToken();
  const headers = {
    "Content-Type": "application/json",
    ...(token ? { "X-GitStore-Token": token } : {}),
    ...(opts.headers || {}),
  };
  const res = await fetch(url, { ...opts, headers });
  if (res.status === 403 && !opts._retried) {
    const fresh = await refreshSessionToken();
    if (fresh) {
      return api(url, { ...opts, _retried: true });
    }
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `请求失败 (${res.status})`);
  return data;
}

/* ---- Navigation ---- */
function switchView(viewName) {
  state.view = viewName;
  $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === viewName));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${viewName}`));
  window.scrollTo({ top: 0, behavior: "smooth" });

  if (viewName === "installed") loadInstalled();
  if (viewName === "env") loadEnv(false);
  if (viewName === "collections") loadCollections();
  if (viewName === "votes") {
    loadVotes();
    loadBookmarks();
  }
  if (viewName === "settings") loadSettings();
}

const AVATAR_GRADS = [
  "linear-gradient(135deg,#6366f1,#06b6d4)",
  "linear-gradient(135deg,#8b5cf6,#ec4899)",
  "linear-gradient(135deg,#059669,#0ea5e9)",
  "linear-gradient(135deg,#d97706,#ef4444)",
  "linear-gradient(135deg,#2563eb,#14b8a6)",
  "linear-gradient(135deg,#7c3aed,#3b82f6)",
];

function avatarStyleFor(seed) {
  let h = 0;
  const s = String(seed || "G");
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
  return AVATAR_GRADS[h % AVATAR_GRADS.length];
}

function avatarInitialFor(name, fallbackRepo) {
  const raw = String(name || fallbackRepo || "G").trim();
  const m = raw.match(/[A-Za-z\u4e00-\u9fff0-9]/);
  return (m ? m[0] : raw[0] || "G").toUpperCase();
}

function recordRecentViewed(item) {
  if (!item || !item.id) return;
  const entry = {
    id: item.id,
    owner: item.owner || item.id.split("/")[0],
    repo: item.repo || item.id.split("/")[1],
    name: item.name || item.repo || item.id,
    tagline: item.tagline || item.description || "",
    avatar_url: item.avatar_url || "",
    stars: item.stars || 0,
    language: item.language || "Multi",
    license: item.license || "",
    category: item.category || "devtools",
    category_label: item.category_label || "开源软件",
    verified: Boolean(item.verified),
    success_rate: item.success_rate || null,
    install_type: item.install_type || "auto_detect",
    compatibility: item.compatibility || { level: "compatible", badge: "可安装" },
    html_url: item.html_url || `https://github.com/${item.id}`,
  };
  state.recentViewed = [entry, ...state.recentViewed.filter((x) => String(x.id).toLowerCase() !== String(entry.id).toLowerCase())].slice(0, 16);
  localStorage.setItem("gitstore-recent", JSON.stringify(state.recentViewed));
  syncQuickCounts();
}

function syncQuickCounts() {
  const bCnt = state.bookmarks.length;
  const rCnt = state.recentViewed.length;
  if ($("#navBookmarkCount")) $("#navBookmarkCount").textContent = bCnt;
  if ($("#quickBookmarkNum")) $("#quickBookmarkNum").textContent = bCnt;
  if ($("#quickRecentNum")) $("#quickRecentNum").textContent = rCnt;
  if ($("#quickBookmarksBtn")) $("#quickBookmarksBtn").classList.toggle("active", state.quickMode === "bookmarks");
  if ($("#quickRecentBtn")) $("#quickRecentBtn").classList.toggle("active", state.quickMode === "recent");
}

function humanInstallType(t) {
  const map = {
    release_binary: "绿色免装软件",
    winget_or_release: "官方安装包软件",
    python_pip_pkg: "独立环境软件",
    git_python_venv: "独立环境软件",
    git_node: "本地网页应用",
    docker_run: "容器托管服务",
    docker_compose: "容器托管服务",
    browser_extension: "浏览器扩展插件",
    vscode_extension: "VS Code 插件",
    userscript: "油猴网页脚本",
    git_clone_only: "源码资源包",
    docs_only: "文档资料库",
  };
  return map[t] || "开源软件";
}

function getFilteredRepos() {
  const installedSet = new Set(state.installed.map((a) => String(a.app_id).toLowerCase()));
  let base = state.repos;

  if (state.quickMode === "bookmarks") {
    base = state.bookmarks.map((b) => ({
      id: b.id,
      owner: b.id.split("/")[0] || "",
      repo: b.id.split("/")[1] || b.id,
      name: b.name || b.id.split("/")[1] || b.id,
      tagline: b.tagline || "已收藏的开源项目，点开可查看安装方案",
      avatar_url: b.avatar_url || `https://github.com/${b.id.split("/")[0]}.png?size=96`,
      stars: b.stars || 0,
      language: b.language || "Multi",
      license: b.license || "",
      category_label: b.category_label || "我的收藏",
      verified: Boolean(b.verified),
      success_rate: b.success_rate || null,
      install_type: b.install_type || "auto_detect",
      compatibility: b.compatibility || { level: "compatible", badge: "可安装" },
      installed: installedSet.has(String(b.id).toLowerCase()),
      html_url: `https://github.com/${b.id}`,
    }));
  } else if (state.quickMode === "recent") {
    base = state.recentViewed.map((r) => ({
      ...r,
      installed: installedSet.has(String(r.id).toLowerCase()),
    }));
  }

  if (!state.onlyReady) return base;
  return base.filter(
    (x) => !x.is_docs_only && (!x.compatibility || x.compatibility.level === "compatible")
  );
}

function setBannerWithAction(text, actionLabel, onAction) {
  const banner = $("#listStatusBanner");
  banner.innerHTML = `<span>${esc(text)}</span>${actionLabel ? `<button type="button" class="btn btn-secondary btn-sm" id="bannerActionBtn">${esc(actionLabel)}</button>` : ""}`;
  banner.classList.remove("hidden");
  if (actionLabel && onAction) {
    $("#bannerActionBtn").addEventListener("click", onAction);
  }
}

function renderDiscoverFromState() {
  const grid = $("#repoGrid");
  const loadMoreWrap = $("#loadMoreWrap");
  const filtered = getFilteredRepos();

  if (state.quickMode === "bookmarks") {
    loadMoreWrap.classList.add("hidden");
    setBannerWithAction(`⭐ 正在显示「我的收藏」（共 ${filtered.length} 款软件）`, "✕ 返回全部榜单", () => {
      state.quickMode = "none";
      syncQuickCounts();
      $("#listStatusBanner").classList.add("hidden");
      loadMoreWrap.classList.toggle("hidden", !state.hasMore);
      renderDiscoverFromState();
    });
    renderRepoGrid(grid, filtered, false);
    return;
  }

  if (state.quickMode === "recent") {
    loadMoreWrap.classList.add("hidden");
    setBannerWithAction(`🕒 正在显示「最近看过的软件」（共 ${filtered.length} 款）`, "✕ 返回全部榜单", () => {
      state.quickMode = "none";
      syncQuickCounts();
      $("#listStatusBanner").classList.add("hidden");
      loadMoreWrap.classList.toggle("hidden", !state.hasMore);
      renderDiscoverFromState();
    });
    renderRepoGrid(grid, filtered, false);
    return;
  }

  if (state.onlyReady && filtered.length < state.repos.length) {
    setBannerWithAction(
      `✨ 已开启「只看本机直装」：自动隐藏了 ${state.repos.length - filtered.length} 个需额外组件或仅文档的项目，下面 ${filtered.length} 个闭眼点就能直接装！`,
      state.searchQuery ? "✕ 退出搜索" : "",
      state.searchQuery ? clearSearchAndReload : null
    );
  }
  renderRepoGrid(grid, filtered, !state.searchQuery);
}

function clearSearchAndReload() {
  $("#globalSearchInput").value = "";
  state.searchQuery = "";
  state.quickMode = "none";
  state.category = "all";
  $$(".cat-chip").forEach((c) => c.classList.toggle("active", c.dataset.cat === "all"));
  syncQuickCounts();
  $("#searchClearBtn").classList.add("hidden");
  loadDiscover(false);
}

function setTopLoading(active) {
  const bar = $("#topProgressBar");
  if (!bar) return;
  bar.classList.toggle("active", Boolean(active));
}

function renderSkeletonGrid(grid, hintText = "正在加载开源软件列表...", subText = "首次进入同时在后台体检本机环境", count = 8) {
  if (!grid) return;
  const skCard = `<div class="skeleton-card"><div class="sk-head"><div class="sk-avatar"></div><div class="sk-meta"><div class="sk-line sk-w60"></div><div class="sk-line sk-w40"></div></div></div><div class="sk-line sk-w90"></div><div class="sk-line sk-w75"></div><div class="sk-pills"><div class="sk-pill"></div><div class="sk-pill"></div></div><div class="sk-foot"><div class="sk-btn"></div><div class="sk-btn sk-btn-sm"></div></div></div>`;
  grid.innerHTML =
    `<div class="loading-status-banner">` +
    `<span class="loading-spinner" aria-hidden="true"></span>` +
    `<span class="loading-status-text">${esc(hintText)}</span>` +
    (subText ? `<span class="loading-status-sub">${esc(subText)}</span>` : "") +
    `</div>` +
    skCard.repeat(count);
}

/* ---- Discover / Rankings / Search ---- */
async function loadDiscover(append = false) {
  const seq = ++state.discoverSeq;
  const grid = $("#repoGrid");
  const banner = $("#listStatusBanner");
  const loadMoreWrap = $("#loadMoreWrap");
  const loadMoreBtn = $("#loadMoreBtn");

  if (!append) {
    state.page = 1;
    banner.classList.add("hidden");
    loadMoreWrap.classList.add("hidden");
    setTopLoading(true);
    const hint = state.searchQuery
      ? `正在全站搜索「${state.searchQuery}」并智能匹配安装方案...`
      : state.period === "curated"
        ? "正在加载官方精选开源软件库..."
        : "正在拉取 GitHub 实时趋势榜单，请稍候...";
    const sub = state.searchQuery || state.period !== "curated" ? "实时接口受网络影响，通常需 1~3 秒" : "首次打开更快，后台同步体检本机环境";
    renderSkeletonGrid(grid, hint, sub, 8);
  } else {
    state.page += 1;
    loadMoreBtn.disabled = true;
    loadMoreBtn.textContent = "正在加载下一页...";
    setTopLoading(true);
  }

  try {
    let data;
    if (state.searchQuery) {
      const qs = new URLSearchParams({
        q: state.searchQuery,
        category: state.category,
        language: state.language,
        sort: state.sort,
        page: String(state.page),
        lang: state.lang,
      });
      data = await api(`/api/search?${qs}`);
      if (seq !== state.discoverSeq) return;
      const countStr = Number(data.total || 0).toLocaleString();
      const activeCatEl = $(`.cat-chip[data-cat="${state.category}"]`);
      const catSuffix = state.category !== "all" && activeCatEl ? ` · 分类筛选: ${activeCatEl.textContent.trim()}` : "";
      const msg = state.lang.startsWith("zh")
        ? `🔍 搜索 “${state.searchQuery}”${catSuffix} — 共找到 ${countStr} 个项目`
        : `🔍 Search “${state.searchQuery}”${catSuffix} — ${countStr} found`;
      setBannerWithAction(msg, "✕ 退出搜索返回榜单", clearSearchAndReload);
    } else {
      const qs = new URLSearchParams({
        period: state.period,
        category: state.category,
        language: state.language,
        sort: state.sort,
        page: String(state.page),
        lang: state.lang,
      });
      data = await api(`/api/rankings?${qs}`);
      if (seq !== state.discoverSeq) return;
      if (data.warning) {
        setBannerWithAction(`ℹ️ ${data.warning}`);
      }
    }

    const incoming = data.items || [];
    if (append) {
      const seen = new Set(state.repos.map((r) => r.id.toLowerCase()));
      incoming.forEach((it) => {
        if (!seen.has(it.id.toLowerCase())) state.repos.push(it);
      });
    } else {
      state.repos = incoming;
    }

    state.hasMore = Boolean(data.has_more);
    if (data.curated_total) {
      $("#heroCuratedNum").textContent = `${data.curated_total}+`;
    } else if (state.period === "curated" && !state.searchQuery && state.category === "all" && !state.language && data.total) {
      $("#heroCuratedNum").textContent = `${data.total}+`;
    }

    loadMoreWrap.classList.toggle("hidden", !state.hasMore);
    loadMoreBtn.disabled = false;
    loadMoreBtn.textContent = `加载更多开源项目（已显示 ${state.repos.length} 项）↓`;

    renderDiscoverFromState();
  } catch (err) {
    loadMoreBtn.disabled = false;
    loadMoreBtn.textContent = "加载更多开源项目 ↓";
    if (!append) grid.innerHTML = `<div class="empty-box">加载失败：${esc(err.message)}</div>`;
    else toast(err.message, "error");
  } finally {
    if (seq === state.discoverSeq) setTopLoading(false);
  }
}

function renderRepoCardHtml(item, rankIdx) {
  const compat = item.compatibility || { level: "compatible", badge: "可安装" };
  const compatClass =
    compat.level === "compatible" ? "badge-ok" : compat.level === "warning" ? "badge-warn" : "badge-bad";
  const compatFriendlyLabel =
    compat.level === "compatible"
      ? (state.lang.startsWith("zh") ? "✅ 本机可直接装" : "Ready on this PC")
      : compat.level === "warning"
        ? (state.lang.startsWith("zh") ? "⚠️ 需补前置组件" : "Needs setup")
        : compat.badge;
  const isBookmarked = state.bookmarkIds.has(item.id.toLowerCase());
  const isCompared = state.compareList.some((x) => x.id.toLowerCase() === item.id.toLowerCase());
  const activity = item.activity || { level: "active", label: "" };
  const licenseBadge = item.license && item.license !== "NOASSERTION" && item.license !== "Open Source" ? item.license : "";
  const medalHtml =
    rankIdx !== null && rankIdx < 10
      ? `<div class="rank-medal ${rankIdx < 3 ? "r" + (rankIdx + 1) : ""}">#${rankIdx + 1}</div>`
      : "";

  const tr = window.t || ((k) => k);
  const actionBtn = item.installed
    ? `<button class="btn btn-success btn-sm" data-action="manage" data-repo="${esc(item.id)}">${esc(tr("btn_installed_manage", state.lang))}</button>`
    : item.is_docs_only
      ? `<button class="btn btn-secondary btn-sm" data-action="detail" data-repo="${esc(item.id)}">${esc(tr("btn_view_docs", state.lang))}</button>`
      : `<button class="btn btn-primary btn-sm" data-action="detail" data-repo="${esc(item.id)}">${esc(tr("btn_install", state.lang))}</button>`;

  return `
    <article class="repo-card" data-card-repo="${esc(item.id)}">
      ${medalHtml}
      <div class="repo-card-top">
        <div class="repo-avatar-wrap" style="background:${avatarStyleFor(item.id)}">
          <span>${esc(avatarInitialFor(item.name, item.repo))}</span>
          ${item.avatar_url ? `<img class="repo-avatar" src="${esc(item.avatar_url)}" alt="" loading="lazy" onerror="this.remove()" />` : ""}
        </div>
        <div class="repo-head-meta">
          <div class="repo-title" title="${esc(item.name)}">${esc(item.name)}</div>
          <div class="repo-slug">${esc(item.id)}</div>
        </div>
      </div>

      <p class="repo-tagline" title="${esc(item.original_tagline || item.tagline)}">${esc(item.tagline)}</p>

      <div class="badge-row">
        ${item.verified ? `<span class="badge badge-verified">${esc(tr("badge_verified", state.lang))}</span>` : `<span class="badge">${esc(tr("badge_auto", state.lang))}</span>`}
        ${item.translated ? `<span class="badge badge-trans">${esc(tr("badge_translated", state.lang))}</span>` : ""}
        <span class="badge ${compatClass}">${esc(compatFriendlyLabel)}</span>
        <span class="badge">${esc(item.category_label)}</span>
        ${item.success_rate ? `<span class="badge">👍 ${item.success_rate}% 跑通</span>` : ""}
      </div>

      <div class="repo-stats-row">
        <span>★ ${fmtStars(item.stars)}</span>
        <span>● ${esc(item.language || "Multi")}</span>
        ${licenseBadge ? `<span>⚖️ ${esc(licenseBadge)}</span>` : ""}
        ${activity.label ? `<span>${esc(activity.label)}</span>` : ""}
      </div>

      <div class="repo-card-actions">
        ${actionBtn}
        <button class="icon-btn ${isCompared ? "active-compare" : ""}" data-action="compare" data-repo="${esc(item.id)}" title="加入横向 PK 对比篮">⚖️</button>
        <button class="icon-btn" data-action="share" data-repo="${esc(item.id)}" title="生成安利海报卡片">🎨</button>
        <button class="icon-btn" data-action="bookmark" data-repo="${esc(item.id)}" title="收藏">${isBookmarked ? "★" : "☆"}</button>
      </div>
    </article>
  `;
}

function renderRepoGrid(container, items, showRank = true) {
  if (!items || !items.length) {
    container.innerHTML = `<div class="empty-box">暂无符合条件的开源项目，试试切换分类或使用顶部全站搜索吧。</div>`;
    return;
  }
  container.innerHTML = items.map((it, i) => renderRepoCardHtml(it, showRank ? i : null)).join("");

  container.querySelectorAll(".repo-card").forEach((card) => {
    card.addEventListener("click", (e) => {
      const btn = e.target.closest("button");
      const repoId = card.dataset.cardRepo;
      const item = items.find((x) => x.id === repoId);
      if (!btn) {
        openDetailModal(repoId);
        return;
      }
      e.stopPropagation();
      const act = btn.dataset.action;
      if (act === "detail") openDetailModal(repoId);
      else if (act === "manage") switchView("installed");
      else if (act === "compare" && item) toggleCompareItem(item, btn);
      else if (act === "share" && item) openShareModal(item);
      else if (act === "bookmark" && item) handleToggleBookmark(item, btn);
    });
  });
}

/* ---- Detail & Smart Install Planner Modal ---- */
async function openDetailModal(repoId) {
  const modal = $("#detailModal");
  const body = $("#detailBody");
  modal.classList.remove("hidden");
  $("#detailName").textContent = repoId;
  $("#detailRepoId").textContent = "正在深度分析仓库...";
  $("#detailVerifiedBadge").classList.add("hidden");
  $("#detailAvatarWrap").style.background = avatarStyleFor(repoId);
  $("#detailAvatarInitial").textContent = avatarInitialFor(repoId.split("/").pop() || repoId);
  const avImg = $("#detailAvatar");
  avImg.classList.add("hidden");
  avImg.removeAttribute("src");
  body.innerHTML = `<div class="loading-box">正在实时拉取仓库结构、Release 安装包与 README，自动匹配最佳安装方案...</div>`;

  try {
    const info = await api(`/api/repo/analyze?repo=${encodeURIComponent(repoId)}&lang=${encodeURIComponent(state.lang)}`);
    state.activeDetail = info;
    recordRecentViewed(info);
    const tr = window.t || ((k) => k);
    $("#detailName").textContent = info.name;
    $("#detailRepoId").innerHTML = `${esc(info.id)} · ★ ${fmtStars(info.stars)} · ${esc(info.language)} · <a href="${esc(info.html_url)}" target="_blank" style="color:#38bdf8">${state.lang.startsWith("zh") ? "打开 GitHub 原仓库 ↗" : "GitHub ↗"}</a>`;
    $("#detailAvatarWrap").style.background = avatarStyleFor(info.id);
    $("#detailAvatarInitial").textContent = avatarInitialFor(info.name, info.repo);
    if (info.avatar_url) {
      avImg.onload = () => avImg.classList.remove("hidden");
      avImg.onerror = () => avImg.classList.add("hidden");
      avImg.src = info.avatar_url;
    }
    $("#detailVerifiedBadge").classList.toggle("hidden", !info.verified);

    const compat = info.compatibility || { level: "compatible", badge: "本机适配", reasons: [] };
    const compatClass =
      compat.level === "compatible" ? "badge-ok" : compat.level === "warning" ? "badge-warn" : "badge-bad";

    const envFieldsHtml = (info.env_fields || []).length
      ? `
        <div class="detail-section">
          <h4>${esc(tr("detail_env_title", state.lang))}</h4>
          <div class="form-grid" id="detailEnvForm">
            ${info.env_fields
              .map(
                (f) => `
              <div class="form-group">
                <label>${esc(f.label)} (${esc(f.key)})</label>
                <input type="text" data-env-key="${esc(f.key)}" value="${esc(f.default || "")}" placeholder="${esc(f.placeholder || "")}" />
              </div>`
              )
              .join("")}
          </div>
        </div>`
      : "";

    const fb = info.feedback || { total: 0, rate: null };
    const fbRateText = fb.rate !== null ? `本机实测：${fb.rate}% (${fb.total}次)` : info.success_rate ? `预设参考：${info.success_rate}%` : "暂无实测";
    const hasOriginalDiff = info.translated && info.original_description && info.original_description !== (info.description || info.tagline);

    const missingDeps = (compat.missing_deps || []);
    const missingDepsHtml = missingDeps.length
      ? `
        <div class="dep-alert-box">
          <h4 style="margin-bottom:4px;">🧰 检测到缺少前置依赖（点一下帮你自动装好）</h4>
          <div class="muted">安装此项目前需要以下环境，点击右侧按钮自动补齐：</div>
          ${missingDeps
            .map(
              (d) => `
            <div class="dep-item-row">
              <div><strong>${esc(d.name)}</strong> <span class="muted">(${esc(d.winget_id || d.id)})</span></div>
              <div style="display:flex;gap:6px;">
                <button class="btn btn-primary btn-sm" data-install-dep="${esc(d.id)}" data-dep-name="${esc(d.name)}">⚡ 一键补装</button>
                <a class="btn btn-ghost btn-sm" href="${esc(d.url)}" target="_blank">官网 ↗</a>
              </div>
            </div>`
            )
            .join("")}
        </div>`
      : "";

    const storeLinks = info.store_links || {};
    const storeBtns = [];
    if (storeLinks.chrome_store) storeBtns.push(`<a class="btn btn-success btn-sm" href="${esc(storeLinks.chrome_store)}" target="_blank">🌐 Chrome 商店直接装（最简单）</a>`);
    if (storeLinks.edge_store) storeBtns.push(`<a class="btn btn-success btn-sm" href="${esc(storeLinks.edge_store)}" target="_blank">🌐 Edge 商店直接装</a>`);
    if (storeLinks.firefox_store) storeBtns.push(`<a class="btn btn-success btn-sm" href="${esc(storeLinks.firefox_store)}" target="_blank">🦊 Firefox 商店</a>`);
    if (storeLinks.userscript_url) storeBtns.push(`<a class="btn btn-success btn-sm" href="${esc(storeLinks.userscript_url)}" target="_blank">🐒 直接唤起油猴安装脚本</a>`);

    const storeBannerHtml = storeBtns.length
      ? `<div class="wizard-box"><h4>✨ 检测到官方商店 / 一键直达入口（零折腾推荐）</h4><div style="display:flex;gap:8px;flex-wrap:wrap;">${storeBtns.join("")}</div></div>`
      : "";

    const guidedSteps = info.guided_steps || [];
    const guidedStepsHtml = guidedSteps.length
      ? `
        <div class="wizard-box">
          <h4>🧭 下载后的傻瓜式操作向导（装完系统会一步步带你点）</h4>
          <div class="wizard-steps">
            ${guidedSteps
              .map(
                (gs) => `
              <div class="wizard-step">
                <span class="wizard-num">${esc(gs.step)}</span>
                <div>
                  <div class="wizard-step-title">${esc(gs.title)}</div>
                  <div class="wizard-step-desc">${esc(gs.desc)}</div>
                </div>
              </div>`
              )
              .join("")}
          </div>
        </div>`
      : "";

    const releaseSelectorHtml =
      (info.install_type === "release_binary" || info.install_type === "winget_or_release" || info.install_type === "browser_extension") &&
      (info.release_assets || []).length > 1
        ? `
          <div class="detail-section">
            <h4>📦 选择 Release 安装包（已自动优选完整包，也可按需切换）</h4>
            <select id="detailAssetSelect" class="select-input" style="width:100%;">
              ${info.release_assets
                .map((a, idx) => {
                  const isMatched = info.matched_asset && a.name === info.matched_asset.name;
                  return `<option value="${idx}" ${isMatched ? "selected" : ""}>${isMatched ? "⭐ [推荐] " : ""}${esc(a.name)} (${a.size_mb} MB)</option>`;
                })
                .join("")}
            </select>
          </div>`
        : "";

    body.innerHTML = `
      <div class="bilingual-bar">
        <p id="detailDescText" style="font-size:14.5px;flex:1;">${esc(info.description || info.tagline)}</p>
        ${hasOriginalDiff ? `<button class="btn btn-ghost btn-sm" id="btnToggleOrigDesc">${esc(tr("btn_show_orig", state.lang))}</button>` : ""}
      </div>

      <div class="badge-row">
        ${info.install_mode_label ? `<span class="badge badge-ok">${esc(info.install_mode_label)}</span>` : ""}
        <span class="badge badge-verified">${esc(info.strategy_label || info.install_type)}</span>
        ${info.license && info.license !== "NOASSERTION" ? `<span class="badge">⚖️ 协议: ${esc(info.license)}</span>` : ""}
        ${info.activity && info.activity.label ? `<span class="badge">${esc(info.activity.label)}</span>` : ""}
        ${info.release_tag ? `<span class="badge">🏷️ ${esc(info.release_tag)}</span>` : ""}
        ${info.translated ? `<span class="badge badge-trans">${esc(tr("badge_translated", state.lang))}</span>` : ""}
        <span class="badge ${compatClass}">${esc(compat.badge)}</span>
        <span class="badge">🛡️ ${state.lang.startsWith("zh") ? "独立沙箱隔离" : "Sandbox Isolated"}</span>
        <span class="badge">📊 ${esc(fbRateText)}</span>
      </div>

      ${storeBannerHtml}
      ${missingDepsHtml}

      <div class="detail-section">
        <h4>${esc(tr("detail_compat_title", state.lang))}</h4>
        <ul class="steps-list">
          ${(compat.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}
          <li>便携 ZIP 与 Python 虚拟环境软件会隔离存放在专属目录中；Winget / .msi / Setup.exe 类系统安装包会装入系统目录，卸载时将自动调用对应系统卸载器。</li>
        </ul>
      </div>

      <div class="detail-section">
        <h4>${esc(tr("detail_steps_title", state.lang))}</h4>
        <ol class="steps-list">
          ${(info.install_steps_desc || ["一键克隆并准备沙箱目录"]).map((s) => `<li>${esc(s)}</li>`).join("")}
        </ol>
      </div>

      ${guidedStepsHtml}
      ${releaseSelectorHtml}

      ${envFieldsHtml}

      <div class="detail-cta-bar">
        ${
          info.installed
            ? `<button class="btn btn-primary" id="btnDetailLaunchInstalled">${info.install_type === "browser_extension" ? "⚡ 独立窗口秒试用" : "▶ 立即启动已装应用"}</button>
               <button class="btn btn-secondary btn-sm" id="btnTriggerInstall">🔄 重新安装 / 更新</button>
               <button class="btn btn-secondary btn-sm" id="btnDetailManageInstalled">📂 去已安装管理</button>`
            : `<button class="btn btn-primary" id="btnTriggerInstall">${esc(tr("btn_install_now", state.lang))}</button>`
        }
        <button class="btn btn-secondary btn-sm" id="btnDetailBookmark">${state.bookmarkIds.has(info.id.toLowerCase()) ? "★ 已收藏" : "☆ 收藏软件"}</button>
        <a class="btn btn-secondary btn-sm" href="/api/repo/script?repo=${encodeURIComponent(info.id)}&os=windows&download=1">${esc(tr("btn_dl_bat", state.lang))}</a>
        <a class="btn btn-secondary btn-sm" href="/api/repo/script?repo=${encodeURIComponent(info.id)}&os=unix&download=1">${esc(tr("btn_dl_sh", state.lang))}</a>
        <button class="btn btn-secondary btn-sm" id="btnCopyGitClone" title="复制带国内镜像加速的 git clone 命令">📋 复制 git clone</button>
        <button class="btn btn-secondary btn-sm" id="btnDetailShare">${esc(tr("btn_share_card", state.lang))}</button>
        ${!info.verified ? `<button class="btn btn-ghost btn-sm" id="btnDetailVote">${esc(tr("btn_vote_recipe", state.lang))}</button>` : ""}
      </div>

      <div class="detail-section">
        <h4>${esc(tr("detail_fb_title", state.lang))}</h4>
        <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
          <button class="btn btn-success btn-sm" id="btnFbOk">${state.lang.startsWith("zh") ? "👍 我跑通了" : "👍 Works!"}</button>
          <button class="btn btn-danger btn-sm" id="btnFbFail">${state.lang.startsWith("zh") ? "👎 安装遇坑" : "👎 Failed"}</button>
          <span class="muted">${state.lang.startsWith("zh") ? "你的反馈会实时更新当前系统的安装成功率" : "Feedback updates compatibility success rate"}</span>
        </div>
      </div>

      ${
        info.readme_excerpt
          ? `<div class="detail-section">
              <div class="bilingual-bar" style="margin-bottom:8px;">
                <h4 style="margin:0;">${esc(tr("detail_readme_title", state.lang))}</h4>
                <button class="btn btn-secondary btn-sm" id="btnTranslateReadme">${esc(tr("btn_translate_readme", state.lang))}</button>
              </div>
              <pre class="readme-pre" id="detailReadmePre">${esc(info.readme_excerpt)}</pre>
            </div>`
          : ""
      }
    `;

    // Toggle bilingual description
    const origBtn = $("#btnToggleOrigDesc");
    if (origBtn) {
      let showingOrig = false;
      origBtn.addEventListener("click", () => {
        showingOrig = !showingOrig;
        $("#detailDescText").textContent = showingOrig ? info.original_description : (info.description || info.tagline);
        origBtn.textContent = showingOrig ? tr("btn_show_trans", state.lang) : tr("btn_show_orig", state.lang);
      });
    }

    // One-click README translator
    const transReadmeBtn = $("#btnTranslateReadme");
    if (transReadmeBtn) {
      let translatedReadme = null;
      let showingTranslated = false;
      transReadmeBtn.addEventListener("click", async () => {
        if (translatedReadme) {
          showingTranslated = !showingTranslated;
          $("#detailReadmePre").textContent = showingTranslated ? translatedReadme : info.readme_excerpt;
          transReadmeBtn.textContent = showingTranslated ? tr("btn_show_orig", state.lang) : tr("btn_show_trans", state.lang);
          return;
        }
        transReadmeBtn.disabled = true;
        transReadmeBtn.textContent = tr("btn_translating", state.lang);
        try {
          const res = await api("/api/translate", {
            method: "POST",
            body: JSON.stringify({ text: info.readme_excerpt, lang: state.lang, long: true }),
          });
          translatedReadme = res.translated || info.readme_excerpt;
          showingTranslated = true;
          $("#detailReadmePre").textContent = translatedReadme;
          transReadmeBtn.textContent = tr("btn_show_orig", state.lang);
          toast("README 翻译完成！已永久缓存到本地", "success");
        } catch (err) {
          toast(err.message, "error");
          transReadmeBtn.textContent = tr("btn_translate_readme", state.lang);
        } finally {
          transReadmeBtn.disabled = false;
        }
      });
    }

    // Auto-install missing dependency buttons
    body.querySelectorAll("[data-install-dep]").forEach((btn) => {
      btn.addEventListener("click", () => {
        modal.classList.add("hidden");
        startDepInstallFlow(btn.dataset.installDep, btn.dataset.depName || btn.dataset.installDep);
      });
    });

    const detailLaunchBtn = $("#btnDetailLaunchInstalled");
    if (detailLaunchBtn) {
      detailLaunchBtn.addEventListener("click", async () => {
        modal.classList.add("hidden");
        if (info.install_type === "browser_extension") await handleTrialExtension(info.id);
        else await handleStartApp(info.id);
        switchView("installed");
      });
    }
    const detailManageBtn = $("#btnDetailManageInstalled");
    if (detailManageBtn) {
      detailManageBtn.addEventListener("click", () => {
        modal.classList.add("hidden");
        switchView("installed");
      });
    }

    $("#btnTriggerInstall").addEventListener("click", () => {
      const envObj = {};
      body.querySelectorAll("[data-env-key]").forEach((inp) => {
        envObj[inp.dataset.envKey] = inp.value;
      });
      let selectedAsset = info.matched_asset || null;
      const assetSel = $("#detailAssetSelect");
      if (assetSel && info.release_assets && info.release_assets[Number(assetSel.value)]) {
        selectedAsset = info.release_assets[Number(assetSel.value)];
      }
      modal.classList.add("hidden");
      startInstallFlow(info, envObj, selectedAsset);
    });

    $("#btnDetailShare").addEventListener("click", () => openShareModal(info));
    const bmDetailBtn = $("#btnDetailBookmark");
    if (bmDetailBtn) {
      bmDetailBtn.addEventListener("click", async () => {
        const res = await api("/api/bookmarks/toggle", {
          method: "POST",
          body: JSON.stringify({
            repo: info.id,
            meta: { id: info.id, name: info.name, tagline: info.tagline, stars: info.stars, category_label: info.category_label, verified: info.verified },
          }),
        });
        if (res.bookmarked) {
          state.bookmarkIds.add(info.id.toLowerCase());
          bmDetailBtn.textContent = "★ 已收藏";
          toast("已加入我的软件收藏夹", "success");
        } else {
          state.bookmarkIds.delete(info.id.toLowerCase());
          bmDetailBtn.textContent = "☆ 收藏软件";
          toast("已取消收藏");
        }
        await loadBookmarks();
        renderDiscoverFromState();
      });
    }
    const cloneBtn = $("#btnCopyGitClone");
    if (cloneBtn) {
      cloneBtn.addEventListener("click", () => {
        const useM = state.settings && state.settings.china_mirror && state.settings.github_mirror_prefix;
        const prefix = useM ? state.settings.github_mirror_prefix.replace(/\/$/, "") + "/" : "";
        const cmd = `git clone --depth 1 ${prefix}https://github.com/${info.id}.git`;
        copyText(cmd, useM ? "已复制【国内加速版】git clone 命令！" : "已复制 git clone 命令！");
      });
    }

    const voteBtn = $("#btnDetailVote");
    if (voteBtn) {
      voteBtn.addEventListener("click", async () => {
        try {
          const r = await api("/api/votes", {
            method: "POST",
            body: JSON.stringify({ repo: info.id, name: info.name, description: info.tagline, stars: info.stars }),
          });
          toast(`已为 ${info.repo} 投票催更！当前 ${r.votes} 票`, "success");
        } catch (e) {
          toast(e.message, "error");
        }
      });
    }

    $("#btnFbOk").addEventListener("click", () => submitFeedback(info.id, true));
    $("#btnFbFail").addEventListener("click", () => submitFeedback(info.id, false));
  } catch (err) {
    body.innerHTML = `<div class="empty-box">分析仓库失败：${esc(err.message)}</div>`;
  }
}

async function submitFeedback(repoId, success) {
  try {
    const res = await api("/api/feedback", {
      method: "POST",
      body: JSON.stringify({ repo: repoId, success }),
    });
    toast(`感谢反馈！当前实测成功率 ${res.rate}% (${res.total}人)`, "success");
  } catch (e) {
    toast(e.message, "error");
  }
}

async function startDepInstallFlow(depId, depName) {
  const modal = $("#installModal");
  const term = $("#installTerminal");
  const fill = $("#installProgressFill");
  const pct = $("#installProgressPct");
  const cancelBtn = $("#cancelInstallBtn");
  const goBtn = $("#goInstalledAfterBtn");
  const launchBtn = $("#launchAfterInstallBtn");
  removeInstallExtraArea();

  modal.classList.remove("hidden");
  $("#installModalTitle").textContent = `🧰 正在一键补齐前置依赖：${depName}`;
  $("#installModalStep").textContent = "调用系统包管理器...";
  $("#installFriendlyTitle").textContent = "正在调用微软官方 Winget 补齐系统依赖，请稍候...";
  $("#installFriendlySub").textContent = "系统级运行环境由微软官方 Winget 安装/升级；如系统弹出管理员授权（UAC）窗口，请点击【是】允许。";
  term.innerHTML = "";
  term.classList.add("hidden");
  fill.style.width = "10%";
  pct.textContent = "10%";
  cancelBtn.classList.remove("hidden");
  goBtn.classList.add("hidden");
  launchBtn.classList.add("hidden");

  try {
    const started = await api("/api/deps/install", {
      method: "POST",
      body: JSON.stringify({ dep_id: depId }),
    });
    attachTaskStream(started.task_id, { id: `dep/${depId}`, name: depName, install_type: "dependency" });
  } catch (err) {
    $("#installModalStep").textContent = "启动失败";
    $("#installFriendlyTitle").textContent = "❌ 无法启动依赖安装";
    $("#installFriendlySub").textContent = err.message;
    term.textContent = `[错误] ${err.message}`;
    term.classList.remove("hidden");
    cancelBtn.classList.add("hidden");
    toast(err.message, "error");
  }
}

function removeInstallExtraArea() {
  const old = $("#installExtraArea");
  if (old) old.remove();
}

function renderPostInstallWizard(info, resultRecord) {
  removeInstallExtraArea();
  const body = $("#installModal .modal-body");
  const div = document.createElement("div");
  div.id = "installExtraArea";

  const itype = (resultRecord && resultRecord.install_type) || info.install_type;
  const meta = (resultRecord && resultRecord.meta) || {};
  const extDir = meta.extension_dir || (resultRecord && resultRecord.install_dir) || "";
  const storeLinks = meta.store_links || info.store_links || {};

  if (itype === "browser_extension") {
    div.className = "wizard-box";
    div.innerHTML = `
      <h4>🧩 浏览器插件已就绪！按下面傻瓜向导 3 秒用上：</h4>
      <div class="wizard-steps">
        <div class="wizard-step">
          <span class="wizard-num">1</span>
          <div>
            <div class="wizard-step-title">最简单：直接一键试用，或去官方商店安装</div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px;">
              <button class="btn btn-primary btn-sm" id="wizTrialExtBtn">⚡ 一键启动独立浏览器秒试用</button>
              ${storeLinks.chrome_store ? `<a class="btn btn-success btn-sm" href="${esc(storeLinks.chrome_store)}" target="_blank">🌐 Chrome 商店装</a>` : ""}
              ${storeLinks.edge_store ? `<a class="btn btn-success btn-sm" href="${esc(storeLinks.edge_store)}" target="_blank">🌐 Edge 商店装</a>` : ""}
            </div>
          </div>
        </div>
        <div class="wizard-step">
          <span class="wizard-num">2</span>
          <div>
            <div class="wizard-step-title">想装进主力浏览器？先复制已解压好的插件目录</div>
            <div class="wizard-step-desc">${esc(extDir)}</div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:6px;">
              <button class="btn btn-secondary btn-sm" id="wizCopyExtPath">📋 一键复制插件路径</button>
              <button class="btn btn-secondary btn-sm" id="wizOpenExtDir">📂 打开插件文件夹</button>
            </div>
          </div>
        </div>
        <div class="wizard-step">
          <span class="wizard-num">3</span>
          <div>
            <div class="wizard-step-title">在浏览器地址栏输入 <code>chrome://extensions</code>（Edge 为 <code>edge://extensions</code>）</div>
            <div class="wizard-step-desc">打开右上角【开发者模式】 → 点击【加载已解压的扩展程序】 → 按 <code>Ctrl+V</code> 粘贴路径回车即可！</div>
          </div>
        </div>
      </div>
    `;
    body.insertBefore(div, body.querySelector(".install-footer-actions"));
    $("#wizTrialExtBtn").addEventListener("click", () => handleTrialExtension(info.id));
    $("#wizCopyExtPath").addEventListener("click", () => copyText(extDir, "已复制插件目录路径！去浏览器加载扩展时直接 Ctrl+V 粘贴即可"));
    $("#wizOpenExtDir").addEventListener("click", () => api("/api/installed/open", { method: "POST", body: JSON.stringify({ app_id: info.id }) }));
  } else if (itype === "userscript") {
    div.className = "wizard-box";
    div.innerHTML = `
      <h4>🐒 油猴脚本已就绪！2 步傻瓜完成安装：</h4>
      <div class="wizard-steps">
        <div class="wizard-step">
          <span class="wizard-num">1</span>
          <div><div class="wizard-step-title">确保浏览器已装油猴管理器</div><div class="wizard-step-desc">如未安装，可先去浏览器商店搜索安装 Tampermonkey 或 ScriptCat。</div></div>
        </div>
        <div class="wizard-step">
          <span class="wizard-num">2</span>
          <div>
            <div class="wizard-step-title">点一下直接唤起油猴安装弹窗</div>
            <div style="margin-top:6px;"><a class="btn btn-primary btn-sm" href="${esc(storeLinks.userscript_url || (resultRecord && resultRecord.launch_url) || "#")}" target="_blank">🐒 一键唤起油猴安装</a></div>
          </div>
        </div>
      </div>
    `;
    body.insertBefore(div, body.querySelector(".install-footer-actions"));
  } else if (meta.has_env_file || (meta.guided_steps && meta.guided_steps.length)) {
    div.className = "wizard-box";
    div.innerHTML = `
      <h4>🧭 安装完成！接下来按向导即可使用：</h4>
      <div class="wizard-steps">
        ${(meta.guided_steps || [])
          .map(
            (gs) => `
          <div class="wizard-step">
            <span class="wizard-num">${esc(gs.step)}</span>
            <div>
              <div class="wizard-step-title">${esc(gs.title)}</div>
              <div class="wizard-step-desc">${esc(gs.desc)}</div>
            </div>
          </div>`
          )
          .join("")}
      </div>
      ${meta.has_env_file ? `<div style="margin-top:10px;"><button class="btn btn-secondary btn-sm" id="wizOpenEnvBtn">📝 打开 .env 配置文件填写密钥</button></div>` : ""}
    `;
    body.insertBefore(div, body.querySelector(".install-footer-actions"));
    const envBtn = $("#wizOpenEnvBtn");
    if (envBtn) {
      envBtn.addEventListener("click", () => api("/api/installed/open-env", { method: "POST", body: JSON.stringify({ app_id: info.id }) }));
    }
  }
}

async function showDiagnoseBox(container, rawLogs) {
  try {
    const res = await api("/api/diagnose", { method: "POST", body: JSON.stringify({ logs: rawLogs }) });
    const old = container.querySelector(".diag-box");
    if (old) old.remove();
    const box = document.createElement("div");
    box.className = "diag-box";
    box.innerHTML =
      `<div style="font-weight:700;margin-bottom:8px;">🩺 智能报错诊断结果</div>` +
      (res.findings || [])
        .map(
          (f) => `
        <div class="diag-item">
          <div><strong>问题：${esc(f.title)}</strong></div>
          <div class="muted" style="margin:2px 0;">原因：${esc(f.reason)}</div>
          <div style="color:#34d399;">💡 解决建议：${esc(f.fix)}</div>
        </div>`
        )
        .join("");
    container.appendChild(box);
  } catch (e) {
    toast(e.message, "error");
  }
}

async function copyText(txt, okMsg) {
  try {
    await navigator.clipboard.writeText(txt);
    toast(okMsg || "已复制到剪贴板", "success");
  } catch {
    toast("复制失败，请手动复制", "error");
  }
}

async function handleTrialExtension(appId) {
  try {
    const res = await api("/api/installed/trial-extension", { method: "POST", body: JSON.stringify({ app_id: appId }) });
    if (!res.ok) throw new Error(res.error);
    toast(res.message, "success");
  } catch (e) {
    toast(e.message, "error");
  }
}

function updateInstallStepper(progress, status, stepText) {
  const nodes = $$("#installStepper .step-node");
  nodes.forEach((n) => n.classList.remove("active", "done"));
  const s1 = nodes[0], s2 = nodes[1], s3 = nodes[2];
  if (status === "success") {
    [s1, s2, s3].forEach((n) => n && n.classList.add("done"));
    $("#installFriendlyTitle").textContent = "🎉 太棒了，软件已经安装成功！";
    $("#installFriendlySub").textContent = "你可以直接点右下角【立即启动软件】，或者点【放一个图标到桌面】以后双击桌面就能打开。";
  } else if (status === "failed") {
    $("#installFriendlyTitle").textContent = "😥 安装遇到了一点小问题";
    $("#installFriendlySub").textContent = "别慌！下面已经自动帮你查明了原因和最简单的解决办法。";
    $("#installTerminal").classList.remove("hidden");
    $("#toggleTechLogBtn").textContent = "🔧 收起技术详情日志";
  } else if (progress < 35) {
    if (s1) s1.classList.add("active");
    $("#installFriendlyTitle").textContent = `第 1/3 步：${stepText || "正在从高速通道下载软件..."}`;
    $("#installFriendlySub").textContent = "已为你开启高速下载，文件大小不同可能需要几秒到一分钟，请耐心稍候。";
  } else if (progress < 95) {
    if (s1) s1.classList.add("done");
    if (s2) s2.classList.add("active");
    $("#installFriendlyTitle").textContent = `第 2/3 步：${stepText || "正在独立文件夹里自动安装配置..."}`;
    $("#installFriendlySub").textContent = "全程自动完成，不会弹出广告也不会乱改你电脑里的其他软件。";
  } else {
    if (s1) s1.classList.add("done");
    if (s2) s2.classList.add("done");
    if (s3) s3.classList.add("active");
    $("#installFriendlyTitle").textContent = `第 3/3 步：${stepText || "正在做最后收尾..."}`;
  }
}

async function handleCreateShortcut(appId) {
  try {
    const res = await api("/api/installed/shortcut", { method: "POST", body: JSON.stringify({ app_id: appId }) });
    if (!res.ok) throw new Error(res.error);
    toast(`📌 ${res.message}`, "success");
  } catch (e) {
    toast(e.message, "error");
  }
}

function attachTaskStream(taskId, info) {
  const modal = $("#installModal");
  const term = $("#installTerminal");
  const fill = $("#installProgressFill");
  const pct = $("#installProgressPct");
  const cancelBtn = $("#cancelInstallBtn");
  const shortcutBtn = $("#shortcutAfterInstallBtn");
  const goBtn = $("#goInstalledAfterBtn");
  const launchBtn = $("#launchAfterInstallBtn");
  let collectedLogs = [];

  // Default to clean beginner view (hide scary tech terminal unless user clicks expand or error occurs)
  term.classList.add("hidden");
  $("#toggleTechLogBtn").textContent = "🔧 展开技术详情日志（给懂电脑的人看）";
  shortcutBtn.classList.add("hidden");
  updateInstallStepper(5, "running", "初始化安装任务...");

  if (state.activeEventSource) {
    state.activeEventSource.close();
    state.activeEventSource = null;
  }
  state.activeTaskId = taskId;

  function appendLog(line) {
    if (!line) return;
    collectedLogs.push(line);
    const div = document.createElement("div");
    if (line.includes("失败") || line.toLowerCase().includes("error")) div.className = "log-line-err";
    else if (line.includes("成功") || line.includes("完成") || line.includes("✓")) div.className = "log-line-ok";
    else if (line.includes("$ ")) div.className = "log-line-cmd";
    div.textContent = line;
    term.appendChild(div);
    term.scrollTop = term.scrollHeight;
  }

  const es = new EventSource(`/api/tasks/${taskId}/stream`);
  state.activeEventSource = es;

  es.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "snapshot") {
      term.innerHTML = "";
      collectedLogs = [];
      (msg.logs || []).forEach(appendLog);
    } else if (msg.line) {
      appendLog(msg.line);
    }

    if (typeof msg.progress === "number") {
      fill.style.width = `${msg.progress}%`;
      pct.textContent = `${msg.progress}%`;
    }
    if (msg.step) $("#installModalStep").textContent = msg.step;
    updateInstallStepper(msg.progress || 10, msg.status, msg.step);

    if (msg.status === "success") {
      es.close();
      cancelBtn.classList.add("hidden");
      goBtn.classList.remove("hidden");
      if (info.install_type === "dependency") {
        toast(`🎉 ${info.name} 依赖已安装完成！`, "success");
        loadEnv(true);
        return;
      }
      if (info.install_type === "build") {
        toast(`🎉 ${info.name} 编译构建完成！请按卡片内教程接入 AI 客户端或打开专属终端使用`, "success");
        loadInstalled();
        return;
      }
      renderPostInstallWizard(info, msg.result);
      const isDirect = !["browser_extension", "userscript", "vscode_extension"].includes((msg.result && msg.result.install_type) || info.install_type);
      if (isDirect) {
        shortcutBtn.classList.remove("hidden");
        shortcutBtn.onclick = () => handleCreateShortcut(info.id);
        launchBtn.classList.remove("hidden");
        launchBtn.onclick = async () => {
          modal.classList.add("hidden");
          await handleStartApp(info.id);
          switchView("installed");
        };
      }
      toast(`🎉 ${info.name} 安装成功！`, "success");
      loadInstalled();
      loadDiscover();
    } else if (msg.status === "failed" || msg.status === "cancelled") {
      es.close();
      cancelBtn.classList.add("hidden");
      goBtn.classList.remove("hidden");
      if (msg.status === "failed") {
        toast("安装遇到问题，已自动为你诊断原因", "error");
        removeInstallExtraArea();
        const wrap = document.createElement("div");
        wrap.id = "installExtraArea";
        const body = $("#installModal .modal-body");
        body.insertBefore(wrap, body.querySelector(".install-footer-actions"));
        showDiagnoseBox(wrap, collectedLogs.join("\n"));
      }
    }
  };

  es.onerror = () => {
    es.close();
  };
}

/* ---- Live SSE Installer Modal ---- */
async function startInstallFlow(info, envObj, selectedAsset = null) {
  const modal = $("#installModal");
  const term = $("#installTerminal");
  const fill = $("#installProgressFill");
  const pct = $("#installProgressPct");
  const cancelBtn = $("#cancelInstallBtn");
  const goBtn = $("#goInstalledAfterBtn");
  const launchBtn = $("#launchAfterInstallBtn");
  removeInstallExtraArea();

  modal.classList.remove("hidden");
  $("#installModalTitle").textContent = `正在一键安装：${info.name}`;
  $("#installModalStep").textContent = "初始化沙箱任务...";
  $("#installFriendlyTitle").textContent = "正在为你准备安装环境，请稍候...";
  $("#installFriendlySub").textContent = "绿色免装包与 Python 虚拟环境会存放在独立目录中；系统安装器/Winget 将按系统标准方式安装。";
  term.innerHTML = "";
  term.classList.add("hidden");
  fill.style.width = "5%";
  pct.textContent = "5%";
  cancelBtn.classList.remove("hidden");
  goBtn.classList.add("hidden");
  launchBtn.classList.add("hidden");

  try {
    const started = await api("/api/install", {
      method: "POST",
      body: JSON.stringify({ repo: info.id, env: envObj, asset: selectedAsset }),
    });
    attachTaskStream(started.task_id, info);
  } catch (err) {
    $("#installModalStep").textContent = "启动失败";
    $("#installFriendlyTitle").textContent = "❌ 无法启动安装任务";
    $("#installFriendlySub").textContent = err.message;
    term.textContent = `[错误] ${err.message}`;
    term.classList.remove("hidden");
    cancelBtn.classList.add("hidden");
    toast(err.message, "error");
  }
}

/* ---- Installed Apps Manager ---- */
async function loadInstalled() {
  try {
    const data = await api("/api/installed");
    state.installed = data.items || [];
    $("#navInstalledCount").textContent = state.installed.length;
    $("#heroInstalledNum").textContent = state.installed.length;
    renderInstalledList();
  } catch (e) {
    console.error(e);
  }
}

function fmtSize(mb) {
  const val = Number(mb || 0);
  if (val >= 1024) return (val / 1024).toFixed(2) + " GB";
  return val.toFixed(1) + " MB";
}

function renderInstalledList() {
  const container = $("#installedList");
  const summaryBar = $("#installedSummaryBar");

  if (!state.installed.length) {
    if (summaryBar) summaryBar.classList.add("hidden");
    container.innerHTML = `
      <div class="empty-box">
        <p style="font-size:16px;margin-bottom:8px;">还没有安装任何开源软件</p>
        <p style="margin-bottom:16px;">你可以去【发现与榜单】挑一款免费神器点“一键安装”，或者点右上角【📥 导入装机清单】一键恢复之前的软件列表！</p>
        <button class="btn btn-primary btn-sm" onclick="switchView('discover')">去逛软件商店</button>
      </div>`;
    return;
  }

  const runningCount = state.installed.filter((a) => a.running).length;
  const totalMb = state.installed.reduce((acc, a) => acc + Number(a.size_mb || 0), 0);
  if (summaryBar) {
    summaryBar.classList.remove("hidden");
    $("#installedKpis").innerHTML = `
      <span class="kpi-pill">📦 已安装 <strong>${state.installed.length}</strong> 款</span>
      <span class="kpi-pill" style="${runningCount > 0 ? "color:#34d399;border-color:rgba(16,185,129,0.4);" : ""}">● 运行中 <strong>${runningCount}</strong> 款</span>
      <span class="kpi-pill">💾 合计占用 <strong>${fmtSize(totalMb)}</strong></span>
    `;
    const stopAllBtn = $("#stopAllRunningBtn");
    if (stopAllBtn) stopAllBtn.classList.toggle("hidden", runningCount === 0);
  }

  const q = state.installedQuery.trim().toLowerCase();
  const visibleApps = state.installed.filter((app) => {
    if (state.installedStatus === "running" && !app.running) return false;
    if (!q) return true;
    return `${app.name} ${app.app_id} ${(app.meta && app.meta.tagline) || ""}`.toLowerCase().includes(q);
  });

  if (!visibleApps.length) {
    container.innerHTML = `<div class="empty-box">没有找到匹配的已装软件，试试清除搜索词或切换状态筛选。</div>`;
    return;
  }

  container.innerHTML = visibleApps
    .map((app) => {
      const meta = app.meta || {};
      const storeLinks = meta.store_links || {};
      const isBrowserExt = app.install_type === "browser_extension";
      const isUserscript = app.install_type === "userscript";
      const isVscodeExt = app.install_type === "vscode_extension";
      const isMcpCli = meta.app_kind === "mcp_cli" || meta.app_kind === "cli";
      const extDir = meta.extension_dir || app.install_dir;
      const typeLabel = meta.app_kind === "mcp_cli"
        ? "MCP / 命令行工具（需接入 AI 客户端或终端）"
        : meta.app_kind === "cli"
          ? "命令行工具（需在终端运行）"
          : humanInstallType(app.install_type);

      let primaryAction = "";
      if (isBrowserExt) {
        primaryAction = `
          <button class="btn btn-primary btn-sm" data-app-act="trial_ext" data-id="${esc(app.app_id)}">⚡ 独立窗口秒试用</button>
          <button class="btn btn-secondary btn-sm" data-app-act="copy_ext" data-path="${esc(extDir)}">📋 复制插件路径</button>
          ${storeLinks.chrome_store ? `<a class="btn btn-success btn-sm" href="${esc(storeLinks.chrome_store)}" target="_blank">🌐 Chrome 商店</a>` : ""}
        `;
      } else if (isUserscript) {
        primaryAction = `<a class="btn btn-primary btn-sm" href="${esc(storeLinks.userscript_url || app.launch_url || "#")}" target="_blank">🐒 唤起油猴安装</a>`;
      } else if (isVscodeExt) {
        primaryAction = `<span class="badge badge-ok" style="padding:7px 10px;">✓ 已装入 VS Code</span>`;
      } else if (isMcpCli) {
        primaryAction = `
          ${meta.needs_build && meta.build_script ? `<button class="btn btn-primary btn-sm" data-app-act="build" data-id="${esc(app.app_id)}">🔨 一键编译构建</button>` : ""}
          <button class="btn btn-secondary btn-sm" data-app-act="terminal" data-id="${esc(app.app_id)}">💻 打开专属终端</button>
          ${meta.mcp_config_snippet ? `<button class="btn btn-success btn-sm" data-app-act="copy_mcp" data-id="${esc(app.app_id)}">📋 复制 MCP 配置</button>` : ""}
        `;
      } else {
        primaryAction = app.running
          ? `<button class="btn btn-danger btn-sm" data-app-act="stop" data-id="${esc(app.app_id)}">⏹ 停止运行</button>`
          : `<button class="btn btn-primary btn-sm" data-app-act="start" data-id="${esc(app.app_id)}">▶ 一键启动</button>`;
      }

      const extGuideHtml = isBrowserExt
        ? `<div class="wizard-box" style="margin-top:12px;padding:12px 14px;">
            <div style="font-size:13px;font-weight:700;margin-bottom:4px;">🧭 3 步装进你的主力 Chrome / Edge 浏览器：</div>
            <div class="muted">① 点击上方【复制插件路径】 → ② 浏览器地址栏打开 <code>chrome://extensions</code>（或 <code>edge://extensions</code>）并打开右上角【开发者模式】 → ③ 点击【加载已解压的扩展程序】并 <code>Ctrl+V</code> 粘贴路径回车即可！</div>
          </div>`
        : "";

      const mcpGuideHtml = isMcpCli && meta.usage_guide && meta.usage_guide.length
        ? `<div class="wizard-box" style="margin-top:12px;padding:12px 14px;">
            <div style="font-size:13px;font-weight:700;margin-bottom:6px;">📖 新手使用说明（本软件没有独立窗口，按以下步骤使用）：</div>
            <ol style="margin:0 0 8px 18px;padding:0;line-height:1.65;font-size:12.5px;" class="muted">
              ${meta.usage_guide.map((g) => `<li>${esc(g)}</li>`).join("")}
            </ol>
            ${meta.cli_example ? `<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:6px;font-size:12px;"><span class="muted">终端命令：</span><code style="padding:3px 7px;border-radius:6px;background:rgba(15,23,42,0.45);word-break:break-all;">${esc(meta.cli_example)}</code><button class="btn btn-ghost btn-sm" data-app-act="copy_cli" data-id="${esc(app.app_id)}">复制命令</button></div>` : ""}
            ${meta.mcp_config_snippet ? `<details style="margin-top:8px;"><summary style="cursor:pointer;font-size:12.5px;color:#38bdf8;">查看 MCP 接入配置 JSON（适用于 Cursor / Claude Code / Antigravity）</summary><pre style="margin:8px 0 0;padding:10px;border-radius:8px;background:rgba(15,23,42,0.65);font-size:12px;overflow:auto;">${esc(meta.mcp_config_snippet)}</pre></details>` : ""}
          </div>`
        : "";

      return `
      <div class="installed-card" data-installed-card="${esc(app.app_id)}">
        <div class="installed-top">
          <div>
            <div class="installed-title">
              <span>${esc(app.name)}</span>
              <span class="status-pill ${app.running ? "running" : "stopped"}">${app.running ? "● 运行中" : isBrowserExt ? "🧩 浏览器插件" : isVscodeExt ? "🔌 VS Code 插件" : isUserscript ? "🐒 油猴脚本" : isMcpCli ? "🔌 MCP / 命令行工具" : "○ 未启动"}</span>
              ${meta.sha256_verified === true ? `<span class="badge badge-ok" title="已通过 GitHub 官方 SHA256 完整性校验">✓ SHA256 已校验</span>` : ""}
              ${state.updateMap[app.app_id] && state.updateMap[app.app_id].has_update ? `<span class="badge badge-warn">🆕 有新版 ${esc(state.updateMap[app.app_id].latest_tag)}</span>` : ""}
            </div>
            <div class="installed-meta">
              <span>类型: ${esc(typeLabel)}</span>
              <span>占用空间: ${fmtSize(app.size_mb)}</span>
              ${meta.installed_tag ? `<span>版本: ${esc(meta.installed_tag)}</span>` : ""}
              <span title="${esc(app.install_dir)}">位置: ${esc(app.install_dir)}</span>
            </div>
            ${meta.post_install_tip ? `<div class="muted" style="margin-top:6px;">💡 ${esc(meta.post_install_tip)}</div>` : ""}
          </div>
          <div class="installed-actions">
            ${primaryAction}
            ${state.updateMap[app.app_id] && state.updateMap[app.app_id].has_update ? `<button class="btn btn-primary btn-sm" data-app-act="update" data-id="${esc(app.app_id)}">⬆️ 升级到新版</button>` : ""}
            ${app.launch_url && !isUserscript ? `<a class="btn btn-success btn-sm" href="${esc(app.launch_url)}" target="_blank">🌐 打开界面</a>` : ""}
            ${!isBrowserExt && !isUserscript && !isVscodeExt && !isMcpCli ? `<button class="btn btn-secondary btn-sm" data-app-act="shortcut" data-id="${esc(app.app_id)}" title="在桌面生成一个图标，以后双击桌面直接用">📌 放桌面图标</button>` : ""}
            <button class="btn btn-secondary btn-sm" data-app-act="open" data-id="${esc(app.app_id)}">📂 打开目录</button>
            <div class="more-menu-wrap">
              <button class="btn btn-ghost btn-sm" data-toggle-more="${esc(app.app_id)}" title="更新、终端、配置与卸载">⋯ 更多 ▾</button>
              <div class="more-dropdown hidden">
                ${isMcpCli ? `<button class="more-item" data-app-act="start" data-id="${esc(app.app_id)}">▶ 启动/测试服务</button>` : ""}
                ${isMcpCli && meta.build_script ? `<button class="more-item" data-app-act="build" data-id="${esc(app.app_id)}">🔨 重新编译构建</button>` : ""}
                <button class="more-item" data-app-act="update" data-id="${esc(app.app_id)}">⬆️ 检查并更新版本</button>
                <button class="more-item" data-app-act="terminal" data-id="${esc(app.app_id)}">💻 打开专属命令行终端</button>
                ${meta.has_env_file ? `<button class="more-item" data-app-act="open_env" data-id="${esc(app.app_id)}">📝 编辑 .env 配置文件</button>` : ""}
                ${app.start_command ? `<button class="more-item" data-app-act="toggle_cmd" data-id="${esc(app.app_id)}">⌨️ 查看底层启动命令</button>` : ""}
                ${app.runtime_logs && app.runtime_logs.length ? `<button class="more-item" data-app-act="diagnose" data-id="${esc(app.app_id)}">🩺 智能诊断运行日志</button>` : ""}
                <button class="more-item danger" data-app-act="uninstall" data-id="${esc(app.app_id)}">🗑 彻底卸载此软件</button>
              </div>
            </div>
          </div>
        </div>
        ${app.start_command ? `<div class="cmd-preview-box hidden" data-cmd-box="${esc(app.app_id)}">启动命令：${esc(app.start_command)}</div>` : ""}
        ${extGuideHtml}
        ${mcpGuideHtml}
        ${app.runtime_logs && app.runtime_logs.length ? `<div class="runtime-log-box">${esc(app.runtime_logs.join("\n"))}</div>` : ""}
      </div>`;
    })
    .join("");

  container.querySelectorAll("[data-toggle-more]").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const dd = btn.nextElementSibling;
      const wasOpen = !dd.classList.contains("hidden");
      container.querySelectorAll(".more-dropdown").forEach((el) => el.classList.add("hidden"));
      if (!wasOpen) dd.classList.remove("hidden");
    });
  });

  container.querySelectorAll("[data-app-act]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      container.querySelectorAll(".more-dropdown").forEach((el) => el.classList.add("hidden"));
      const act = btn.dataset.appAct;
      const id = btn.dataset.id;
      if (act === "start") await handleStartApp(id);
      else if (act === "stop") {
        await api("/api/installed/stop", { method: "POST", body: JSON.stringify({ app_id: id }) });
        toast("已停止应用", "success");
        loadInstalled();
      } else if (act === "update") {
        await handleUpdateApp(id);
      } else if (act === "shortcut") {
        await handleCreateShortcut(id);
      } else if (act === "open") {
        const res = await api("/api/installed/open", { method: "POST", body: JSON.stringify({ app_id: id }) });
        if (!res.ok) toast(res.error || "无法打开目录", "error");
      } else if (act === "terminal") {
        const res = await api("/api/installed/terminal", { method: "POST", body: JSON.stringify({ app_id: id }) });
        if (!res.ok) toast(res.error || "无法打开终端", "error");
        else toast(res.message || "已打开专属终端", "success");
      } else if (act === "open_env") {
        const res = await api("/api/installed/open-env", { method: "POST", body: JSON.stringify({ app_id: id }) });
        if (!res.ok) toast(res.error || "无法打开配置文件", "error");
        else toast("已打开 .env 配置文件，填写保存后点启动即可生效", "success");
      } else if (act === "toggle_cmd") {
        const cardEl = btn.closest(".installed-card");
        const box = cardEl && cardEl.querySelector("[data-cmd-box]");
        if (box) box.classList.toggle("hidden");
      } else if (act === "trial_ext") {
        await handleTrialExtension(id);
      } else if (act === "copy_ext") {
        await copyText(btn.dataset.path || "", "已复制插件目录路径！打开 chrome://extensions 加载即可");
      } else if (act === "build") {
        const appObj = state.installed.find((x) => x.app_id === id);
        const modal = $("#installModal");
        const term = $("#installTerminal");
        removeInstallExtraArea();
        modal.classList.remove("hidden");
        $("#installModalTitle").textContent = `🔨 正在编译构建：${(appObj && appObj.name) || id}`;
        $("#installModalStep").textContent = "调用最新版 Node.js 执行构建脚本...";
        $("#installFriendlyTitle").textContent = "正在编译项目源码，请稍候...";
        $("#installFriendlySub").textContent = "首次编译通常需要 1~3 分钟，完成后即可按卡片教程接入 AI 客户端或终端使用。";
        term.innerHTML = "";
        term.classList.remove("hidden");
        $("#installProgressFill").style.width = "10%";
        $("#installProgressPct").textContent = "10%";
        $("#cancelInstallBtn").classList.remove("hidden");
        $("#goInstalledAfterBtn").classList.add("hidden");
        $("#launchAfterInstallBtn").classList.add("hidden");
        try {
          const started = await api("/api/installed/build", { method: "POST", body: JSON.stringify({ app_id: id }) });
          attachTaskStream(started.task_id, { id, name: (appObj && appObj.name) || id, install_type: "build" });
          loadInstalled();
        } catch (err) {
          $("#installModalStep").textContent = "构建启动失败";
          $("#installFriendlyTitle").textContent = "❌ 无法启动构建";
          $("#installFriendlySub").textContent = err.message;
          term.textContent = `[错误] ${err.message}`;
          $("#cancelInstallBtn").classList.add("hidden");
          toast(err.message, "error");
        }
      } else if (act === "copy_mcp") {
        const appObj = state.installed.find((x) => x.app_id === id);
        const snippet = appObj && appObj.meta && appObj.meta.mcp_config_snippet;
        if (snippet) await copyText(snippet, "已复制 MCP 配置 JSON！粘贴到 Cursor / Claude Code / Antigravity 即可");
      } else if (act === "copy_cli") {
        const appObj = state.installed.find((x) => x.app_id === id);
        const cmdTxt = appObj && appObj.meta && appObj.meta.cli_example;
        if (cmdTxt) await copyText(cmdTxt, "已复制终端命令！点【💻 打开专属终端】粘贴回车即可");
      } else if (act === "diagnose") {
        const appObj = state.installed.find((x) => x.app_id === id);
        const cardEl = btn.closest(".installed-card");
        if (appObj && cardEl) showDiagnoseBox(cardEl, (appObj.runtime_logs || []).join("\n"));
      } else if (act === "uninstall") {
        if (!confirm(`确定要彻底卸载 ${id} 吗？\n这将停止进程并清空该软件的专属文件夹，不会影响电脑其他文件。`)) return;
        const res = await api("/api/installed/uninstall", { method: "POST", body: JSON.stringify({ app_id: id }) });
        toast(res.message || "已彻底卸载", "success");
        loadInstalled();
        loadDiscover();
      }
    });
  });
}

async function handleUpdateApp(appId) {
  const app = state.installed.find((x) => x.app_id === appId);
  const modal = $("#installModal");
  const term = $("#installTerminal");
  const fill = $("#installProgressFill");
  const pct = $("#installProgressPct");
  removeInstallExtraArea();
  modal.classList.remove("hidden");
  $("#installModalTitle").textContent = `⬆️ 正在一键更新：${app ? app.name : appId}`;
  $("#installModalStep").textContent = "停止旧进程并拉取最新版本...";
  term.innerHTML = "";
  fill.style.width = "10%";
  pct.textContent = "10%";
  $("#cancelInstallBtn").classList.remove("hidden");
  $("#goInstalledAfterBtn").classList.add("hidden");
  $("#launchAfterInstallBtn").classList.add("hidden");
  try {
    const started = await api("/api/installed/update", { method: "POST", body: JSON.stringify({ app_id: appId }) });
    attachTaskStream(started.task_id, { id: appId, name: app ? app.name : appId, install_type: app ? app.install_type : "" });
  } catch (e) {
    toast(e.message, "error");
  }
}

/* ---- Pro Feature: Repo Horizontal PK Comparison ---- */
function toggleCompareItem(item, btn) {
  const idx = state.compareList.findIndex((x) => x.id.toLowerCase() === item.id.toLowerCase());
  if (idx >= 0) {
    state.compareList.splice(idx, 1);
    if (btn) btn.classList.remove("active-compare");
  } else {
    if (state.compareList.length >= 4) {
      toast("一次最多横向对比 4 个开源项目，请先移除一个", "error");
      return;
    }
    state.compareList.push(item);
    if (btn) btn.classList.add("active-compare");
    toast(`已将 ${item.repo} 加入对比篮（当前 ${state.compareList.length}/4）`, "success");
  }
  renderCompareTray();
}

function renderCompareTray() {
  const tray = $("#compareTray");
  const itemsEl = $("#compareTrayItems");
  $("#compareCount").textContent = state.compareList.length;
  if (!state.compareList.length) {
    tray.classList.add("hidden");
    return;
  }
  tray.classList.remove("hidden");
  itemsEl.innerHTML = state.compareList
    .map((it) => `<span class="compare-chip">${esc(it.repo)} <button data-rm-cmp="${esc(it.id)}">✕</button></span>`)
    .join("");
  itemsEl.querySelectorAll("[data-rm-cmp]").forEach((b) => {
    b.addEventListener("click", () => {
      state.compareList = state.compareList.filter((x) => x.id !== b.dataset.rmCmp);
      renderCompareTray();
      renderDiscoverFromState();
    });
  });
}

function openCompareModal() {
  if (state.compareList.length < 2) {
    toast("请至少选择 2 个项目再进行横向 PK 对比！", "error");
    return;
  }
  const items = state.compareList;
  const maxStars = Math.max(...items.map((x) => Number(x.stars || 0)));
  const maxRate = Math.max(...items.map((x) => Number(x.success_rate || 0)));
  const body = $("#compareBody");

  body.innerHTML = `
    <div class="compare-table-wrap">
      <table class="compare-table">
        <tr>
          <th>对比维度</th>
          ${items.map((it) => `<td><strong style="font-size:15px;">${esc(it.name)}</strong><div class="muted">${esc(it.id)}</div></td>`).join("")}
        </tr>
        <tr>
          <th>核心用途</th>
          ${items.map((it) => `<td>${esc(it.tagline)}</td>`).join("")}
        </tr>
        <tr>
          <th>GitHub Star 热度</th>
          ${items.map((it) => `<td class="${it.stars === maxStars ? "winner-cell" : ""}">★ ${fmtStars(it.stars)} ${it.stars === maxStars ? "🏆" : ""}</td>`).join("")}
        </tr>
        <tr>
          <th>开发语言 / 开源协议</th>
          ${items.map((it) => `<td>${esc(it.language || "Multi")} · <code>${esc(it.license || "Open Source")}</code></td>`).join("")}
        </tr>
        <tr>
          <th>维护活跃度</th>
          ${items.map((it) => `<td>${esc((it.activity && it.activity.label) || "🟢 活跃")}</td>`).join("")}
        </tr>
        <tr>
          <th>安装方式</th>
          ${items.map((it) => `<td>${esc(humanInstallType(it.install_type))}</td>`).join("")}
        </tr>
        <tr>
          <th>本机适配体检</th>
          ${items.map((it) => `<td>${it.compatibility && it.compatibility.level === "compatible" ? "✅ 本机直接可装" : "⚠️ " + esc((it.compatibility && it.compatibility.reasons && it.compatibility.reasons[0]) || "需前置组件")}</td>`).join("")}
        </tr>
        <tr>
          <th>实测跑通率</th>
          ${items.map((it) => `<td class="${it.success_rate && it.success_rate === maxRate ? "winner-cell" : ""}">${it.success_rate ? `👍 ${it.success_rate}%` : "智能识别"}</td>`).join("")}
        </tr>
        <tr>
          <th>快捷操作</th>
          ${items.map((it) => `<td><button class="btn btn-primary btn-sm" data-cmp-open="${esc(it.id)}">⚡ 选它并安装</button></td>`).join("")}
        </tr>
      </table>
    </div>
  `;
  body.querySelectorAll("[data-cmp-open]").forEach((b) => {
    b.addEventListener("click", () => {
      $("#compareModal").classList.add("hidden");
      openDetailModal(b.dataset.cmpOpen);
    });
  });
  $("#compareModal").classList.remove("hidden");
}

async function handleStartApp(appId) {
  try {
    const res = await api("/api/installed/start", { method: "POST", body: JSON.stringify({ app_id: appId }) });
    if (!res.ok) throw new Error(res.error);
    toast(res.message || "启动成功", "success");
    setTimeout(loadInstalled, 1200);
  } catch (e) {
    toast(e.message, "error");
  }
}

/* ---- System Environment Dashboard ---- */
async function loadEnv(force = false) {
  try {
    const env = await api(`/api/env${force ? "?refresh=1" : ""}`);
    state.env = env;
    $("#sidebarOsText").textContent = `${env.os.toUpperCase()} · 就绪 ${env.readiness_score}分`;
    const okTools = Object.entries(env.tools)
      .filter(([, v]) => v.installed)
      .map(([k]) => k)
      .join(" / ");
    $("#sidebarToolText").textContent = okTools || "点击查看体检";

    const dash = $("#envDashboard");
    if (!dash) return;
    dash.innerHTML = `
      <div class="env-grid">
        <div class="panel-card">
          <div class="env-kpi-label">操作系统</div>
          <div class="env-kpi-val">${esc(env.os_label)}</div>
        </div>
        <div class="panel-card">
          <div class="env-kpi-label">CPU 与内存</div>
          <div class="env-kpi-val">${env.cpu_cores} 核 · ${env.memory.total_gb} GB</div>
          <div class="muted">当前可用约 ${env.memory.avail_gb} GB</div>
        </div>
        <div class="panel-card">
          <div class="env-kpi-label">显卡 / AI 算力</div>
          <div class="env-kpi-val" style="font-size:15px;">${esc(env.gpu.name)}</div>
          <div class="muted">${env.gpu.vram_gb ? `显存 ${env.gpu.vram_gb} GB` : env.gpu.vendor}</div>
        </div>
        <div class="panel-card">
          <div class="env-kpi-label">沙箱磁盘剩余空间</div>
          <div class="env-kpi-val">${env.disk_free_gb} GB</div>
          <div class="muted">开源环境就绪度 ${env.readiness_score} / 100</div>
        </div>
      </div>

      <div class="panel-card" style="margin-bottom:16px;">
        <h3>🧰 核心运行环境检测（缺啥可点右侧一键自动补齐）</h3>
        <div class="tool-grid">
          ${Object.entries(env.tools)
            .map(([name, t]) => {
              const canInstall = ["docker", "node", "python", "git", "vscode", "ffmpeg"].includes(name);
              const needsUpgrade = name === "node" && t.installed && String(t.version || "").startsWith("v14");
              return `
            <div class="tool-card">
              <div class="tool-card-head">
                <span>${esc(name.toUpperCase())}</span>
                <span class="badge ${t.installed && !needsUpgrade ? "badge-ok" : "badge-warn"}">${t.installed ? (needsUpgrade ? "建议升级" : "✓ 已就绪") : "未安装"}</span>
              </div>
              <div class="tool-ver">${esc(t.installed ? t.version : "按需一键安装")}</div>
              ${needsUpgrade ? `<div class="muted" style="font-size:11px;margin-top:4px;">新版前端/AI 网页项目通常需要 Node 18+，仅装绿色软件可不升级</div>` : ""}
              ${canInstall && (!t.installed || needsUpgrade) ? `<button class="btn btn-primary btn-sm" style="margin-top:8px;width:100%;" data-env-install="${esc(name)}">${needsUpgrade ? "⚡ 一键升级 LTS" : "⚡ 一键安装"}</button>` : ""}
            </div>`;
            })
            .join("")}
        </div>
      </div>

      <div class="panel-card">
        <h3>💡 给当前电脑的专属装机建议</h3>
        <ul class="tips-list">
          ${(env.tips || []).map((t) => `<li>${esc(t)}</li>`).join("")}
        </ul>
      </div>
    `;

    dash.querySelectorAll("[data-env-install]").forEach((btn) => {
      btn.addEventListener("click", () => startDepInstallFlow(btn.dataset.envInstall, btn.dataset.envInstall.toUpperCase()));
    });
  } catch (e) {
    console.error(e);
  }
}

/* ---- Collections ---- */
let activeCollectionMatched = [];

async function loadCollections() {
  const grid = $("#collectionsGrid");
  if (!state.collections.length) {
    const data = await api("/api/collections");
    state.collections = data.items || [];
  }
  const installedSet = new Set(state.installed.map((a) => String(a.app_id).toLowerCase()));
  grid.innerHTML = state.collections
    .map((c) => {
      const instCnt = c.repos.filter((r) => installedSet.has(r.toLowerCase())).length;
      return `
      <div class="collection-card ${esc(c.accent)}" data-col-id="${esc(c.id)}">
        <span class="col-badge">${esc(c.badge)}${instCnt > 0 ? ` · 已装 ${instCnt}/${c.repos.length}` : ""}</span>
        <h3>${esc(c.title)}</h3>
        <p>${esc(c.subtitle)}</p>
        <div class="col-foot">包含 ${c.repos.length} 款精选软件 · 点击展开或批量安装 →</div>
      </div>`;
    })
    .join("");

  grid.querySelectorAll(".collection-card").forEach((card) => {
    card.addEventListener("click", async () => {
      const col = state.collections.find((x) => x.id === card.dataset.colId);
      if (!col) return;
      grid.querySelectorAll(".collection-card").forEach((c) => c.classList.toggle("active", c === card));
      const area = $("#collectionDetailArea");
      area.classList.remove("hidden");
      $("#collectionDetailTitle").textContent = `📦 ${col.title}`;
      $("#collectionDetailMeta").textContent = "正在检测本机适配情况...";
      $("#collectionReposGrid").innerHTML = `<div class="loading-box">正在展开专题合集...</div>`;
      window.scrollTo({ top: 0, behavior: "smooth" });

      const allCurated = await api(`/api/rankings?period=curated&lang=${encodeURIComponent(state.lang)}&page=1`);
      const allCurated2 = allCurated.has_more
        ? await api(`/api/rankings?period=curated&lang=${encodeURIComponent(state.lang)}&page=2`)
        : { items: [] };
      const allCurated3 = allCurated2.has_more
        ? await api(`/api/rankings?period=curated&lang=${encodeURIComponent(state.lang)}&page=3`)
        : { items: [] };
      const mergedCurated = [...(allCurated.items || []), ...(allCurated2.items || []), ...(allCurated3.items || [])];
      const orderMap = new Map(col.repos.map((r, idx) => [r.toLowerCase(), idx]));
      const matched = mergedCurated
        .filter((x) => orderMap.has(x.id.toLowerCase()))
        .sort((a, b) => orderMap.get(a.id.toLowerCase()) - orderMap.get(b.id.toLowerCase()));

      activeCollectionMatched = matched;
      const readyCnt = matched.filter((x) => x.compatibility && x.compatibility.level === "compatible").length;
      const instNow = matched.filter((x) => x.installed).length;
      $("#collectionDetailMeta").textContent = `共 ${matched.length} 款软件 · ✅ 你这台电脑可直接装 ${readyCnt} 款 · 本机已装 ${instNow} 款（按推荐顺序排列）`;
      renderRepoGrid($("#collectionReposGrid"), matched, false);
    });
  });
}

/* ---- Batch Queue Installer & Stack JSON Import ---- */
function openBatchInstallModal(title, rawItems) {
  const installedSet = new Set(state.installed.map((a) => String(a.app_id).toLowerCase()));
  const items = (rawItems || [])
    .map((it) => {
      const rawId =
        it.id && String(it.id).includes("/")
          ? it.id
          : it.repo && String(it.repo).includes("/")
            ? it.repo
            : it.owner && it.repo
              ? `${it.owner}/${it.repo}`
              : "";
      const repoId = String(rawId).trim();
      const name = it.name || repoId.split("/")[1] || repoId;
      const isInst = installedSet.has(repoId.toLowerCase());
      const needsExtra = it.compatibility && it.compatibility.level !== "compatible";
      return { id: repoId, name, tagline: it.tagline || "", installed: isInst, needsExtra };
    })
    .filter((x) => x.id && x.id.includes("/"));

  if (!items.length) {
    toast("清单中没有识别到有效的软件条目", "error");
    return;
  }

  $("#batchModalTitle").textContent = title;
  $("#batchModalSub").textContent = `共识别到 ${items.length} 款软件（已安装的默认跳过，勾选后点开始即可自动按顺序排队安装）`;
  $("#batchStopQueueBtn").classList.add("hidden");
  const startBtn = $("#batchStartQueueBtn");
  startBtn.disabled = false;
  startBtn.classList.remove("hidden");

  const listEl = $("#batchItemsList");
  listEl.innerHTML = items
    .map(
      (it, idx) => `
      <div class="batch-item" data-batch-row="${esc(it.id)}">
        <label>
          <input type="checkbox" data-batch-chk="${esc(it.id)}" ${!it.installed && !it.needsExtra ? "checked" : ""} />
          <div style="min-width:0;">
            <div style="font-weight:700;">${idx + 1}. ${esc(it.name)} <span class="muted">(${esc(it.id)})</span></div>
            ${it.tagline ? `<div class="muted" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(it.tagline)}</div>` : ""}
          </div>
        </label>
        <span class="badge ${it.installed ? "badge-ok" : it.needsExtra ? "badge-warn" : ""}" data-batch-status="${esc(it.id)}">
          ${it.installed ? "✓ 已安装" : it.needsExtra ? "⚠️ 需补组件" : "待安装"}
        </span>
      </div>`
    )
    .join("");

  const syncBtnCount = () => {
    const cnt = listEl.querySelectorAll("input[data-batch-chk]:checked").length;
    startBtn.textContent = `⚡ 开始排队自动安装 (${cnt} 款)`;
  };
  listEl.querySelectorAll("input[data-batch-chk]").forEach((c) => c.addEventListener("change", syncBtnCount));
  syncBtnCount();

  $("#batchBookmarkAllBtn").onclick = async () => {
    const res = await api("/api/bookmarks/batch", { method: "POST", body: JSON.stringify({ items }) });
    toast(`⭐ 已将清单软件同步至收藏夹（新增 ${res.added} 款）！`, "success");
    await loadBookmarks();
    renderDiscoverFromState();
  };

  $("#batchStopQueueBtn").onclick = async () => {
    state.batchCancelled = true;
    if (state.activeBatchId) {
      await api(`/api/batch/${state.activeBatchId}/cancel`, { method: "POST" }).catch(() => {});
    }
    toast("已请求停止后台批量排队");
  };

  startBtn.onclick = async () => {
    const targets = Array.from(listEl.querySelectorAll("input[data-batch-chk]:checked")).map((c) => c.dataset.batchChk);
    if (!targets.length) {
      toast("请至少勾选 1 款要安装的软件", "error");
      return;
    }
    state.batchRunning = true;
    state.batchCancelled = false;
    startBtn.disabled = true;
    $("#batchStopQueueBtn").classList.remove("hidden");

    try {
      const batch = await api("/api/batch-install", { method: "POST", body: JSON.stringify({ repos: targets }) });
      state.activeBatchId = batch.batch_id;
      toast("已提交到后台安装队列（支持自动重试 1 次，关掉弹窗也会继续安装）", "success");

      const finalBatch = await new Promise((resolve) => {
        const poll = async () => {
          try {
            const b = await api(`/api/batch/${batch.batch_id}`);
            (b.items || []).forEach((it) => {
              const badgeEl = listEl.querySelector(`[data-batch-status="${CSS.escape(it.repo)}"]`);
              if (!badgeEl) return;
              if (it.status === "success") {
                badgeEl.className = "badge badge-ok";
                badgeEl.textContent = "✓ 安装成功";
              } else if (it.status === "failed") {
                badgeEl.className = "badge badge-bad";
                badgeEl.textContent = "⚠️ 失败";
                badgeEl.title = it.error || "";
              } else if (it.status === "cancelled") {
                badgeEl.className = "badge";
                badgeEl.textContent = "已取消";
              } else if (it.status === "running") {
                badgeEl.className = "badge badge-verified";
                badgeEl.textContent = `⏳ ${it.progress || 5}% ${it.step || ""}`;
              }
            });
            if (b.status !== "running") return resolve(b);
          } catch {
            return resolve({ status: "failed", items: [] });
          }
          setTimeout(poll, 1000);
        };
        poll();
      });

      const okCount = (finalBatch.items || []).filter((x) => x.status === "success").length;
      toast(`🎉 后台批量装机完成！成功安装 ${okCount} / ${targets.length} 款软件`, "success");
    } catch (err) {
      toast(err.message, "error");
    } finally {
      state.batchRunning = false;
      state.activeBatchId = null;
      $("#batchStopQueueBtn").classList.add("hidden");
      startBtn.disabled = false;
      startBtn.textContent = "✓ 排队执行完毕";
      await loadInstalled();
      await loadDiscover();
    }
  };

  $("#batchInstallModal").classList.remove("hidden");
}

function pollTaskUntilDone(taskId, onProgress) {
  return new Promise((resolve) => {
    const tick = async () => {
      try {
        const t = await api(`/api/tasks/${taskId}`);
        if (onProgress) onProgress(t);
        if (["success", "failed", "cancelled"].includes(t.status)) return resolve(t);
      } catch {
        return resolve({ status: "failed" });
      }
      setTimeout(tick, 1200);
    };
    tick();
  });
}

/* ---- Votes & Bookmarks ---- */
async function loadVotes() {
  const data = await api("/api/votes");
  const list = $("#votesList");
  list.innerHTML = (data.items || [])
    .map(
      (v, idx) => `
      <div class="vote-row">
        <div>
          <div style="font-weight:700;">#${idx + 1} ${esc(v.name)} <span class="muted">(${esc(v.repo_id)})</span></div>
          <div class="muted">${esc(v.description || "社区用户推荐适配官方一键安装配方")}</div>
        </div>
        <button class="btn btn-secondary btn-sm" data-vote-id="${esc(v.repo_id)}">🔥 +1 (${v.votes})</button>
      </div>`
    )
    .join("");

  list.querySelectorAll("[data-vote-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api("/api/votes", { method: "POST", body: JSON.stringify({ repo: btn.dataset.voteId }) });
      toast("投票成功！", "success");
      loadVotes();
    });
  });
}

async function loadBookmarks() {
  const data = await api("/api/bookmarks");
  state.bookmarks = data.items || [];
  state.bookmarkIds = new Set(state.bookmarks.map((x) => String(x.id || "").toLowerCase()));
  syncQuickCounts();
  renderBookmarksList();
}

function renderBookmarksList() {
  const list = $("#bookmarksList");
  if (!list) return;
  if (!state.bookmarks.length) {
    list.innerHTML = `<div class="muted" style="padding:20px 0;">暂无收藏项目，在软件卡片右下角或详情页点击 ☆ 即可收藏。</div>`;
    return;
  }
  const installedSet = new Set(state.installed.map((a) => String(a.app_id).toLowerCase()));
  const q = state.bookmarkQuery.trim().toLowerCase();
  const filtered = state.bookmarks.filter((b) => !q || `${b.name || ""} ${b.id || ""} ${b.tagline || ""}`.toLowerCase().includes(q));

  if (!filtered.length) {
    list.innerHTML = `<div class="muted" style="padding:20px 0;">没有匹配的收藏软件。</div>`;
    return;
  }

  list.innerHTML = filtered
    .map((b) => {
      const isInst = installedSet.has(String(b.id || "").toLowerCase());
      return `
      <div class="vote-row">
        <div style="cursor:pointer;flex:1;min-width:0;" data-open-bm="${esc(b.id)}">
          <div style="font-weight:700;display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span>${esc(b.name || b.id)}</span>
            ${isInst ? `<span class="badge badge-ok">✓ 已安装</span>` : ""}
          </div>
          <div class="muted" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(b.tagline || b.id)}</div>
        </div>
        <div style="display:flex;gap:6px;flex-shrink:0;">
          ${
            isInst
              ? `<button class="btn btn-success btn-sm" data-launch-bm="${esc(b.id)}">▶ 启动</button>`
              : `<button class="btn btn-primary btn-sm" data-open-bm="${esc(b.id)}">⚡ 安装</button>`
          }
          <button class="btn btn-secondary btn-sm" data-share-bm="${esc(b.id)}" title="生成安利分享海报">🎨</button>
          <button class="btn btn-ghost btn-sm" data-rm-bm="${esc(b.id)}">移除</button>
        </div>
      </div>`;
    })
    .join("");

  list.querySelectorAll("[data-open-bm]").forEach((el) =>
    el.addEventListener("click", () => openDetailModal(el.dataset.openBm))
  );
  list.querySelectorAll("[data-launch-bm]").forEach((el) =>
    el.addEventListener("click", async () => {
      await handleStartApp(el.dataset.launchBm);
      switchView("installed");
    })
  );
  list.querySelectorAll("[data-share-bm]").forEach((el) =>
    el.addEventListener("click", () => {
      const item = state.bookmarks.find((x) => x.id === el.dataset.shareBm);
      if (item) {
        openShareModal({
          ...item,
          repo: item.id.split("/")[1] || item.id,
          html_url: `https://github.com/${item.id}`,
        });
      }
    })
  );
  list.querySelectorAll("[data-rm-bm]").forEach((el) =>
    el.addEventListener("click", async () => {
      await api("/api/bookmarks/toggle", { method: "POST", body: JSON.stringify({ repo: el.dataset.rmBm }) });
      await loadBookmarks();
      renderDiscoverFromState();
    })
  );
}

async function handleToggleBookmark(item, btn) {
  try {
    const res = await api("/api/bookmarks/toggle", {
      method: "POST",
      body: JSON.stringify({
        repo: item.id,
        meta: {
          id: item.id,
          name: item.name,
          tagline: item.tagline,
          stars: item.stars,
          category_label: item.category_label,
          verified: item.verified,
        },
      }),
    });
    if (res.bookmarked) {
      state.bookmarkIds.add(item.id.toLowerCase());
      if (btn) btn.textContent = "★";
      toast("已加入我的软件收藏夹", "success");
    } else {
      state.bookmarkIds.delete(item.id.toLowerCase());
      if (btn) btn.textContent = "☆";
      toast("已取消收藏");
    }
    await loadBookmarks();
  } catch (e) {
    toast(e.message, "error");
  }
}

/* ---- Settings & Quick Mirror ---- */
async function loadSettings() {
  const s = await api("/api/settings");
  state.settings = s;
  syncMirrorPill();
  if ($("#setAutoTranslate")) $("#setAutoTranslate").checked = Boolean(s.auto_translate);
  $("#setChinaMirror").checked = Boolean(s.china_mirror);
  $("#setGithubMirror").value = s.github_mirror_prefix || "";
  $("#setPipMirror").value = s.pip_mirror || "";
  $("#setNpmMirror").value = s.npm_mirror || "";
  $("#setInstallRoot").value = s.install_root || "";
  if ($("#defaultRootHint") && s.default_install_root) {
    $("#defaultRootHint").textContent = `当前电脑默认目录：${s.default_install_root}（发给其他 Windows/Mac 电脑会自动使用对方的用户目录）`;
  }
  $("#setGithubToken").value = s.github_token || "";
  if ($("#setLlmBase")) $("#setLlmBase").value = s.llm_api_base || "";
  if ($("#setLlmModel")) $("#setLlmModel").value = s.llm_model || "gpt-4o-mini";
  if ($("#setLlmKey")) $("#setLlmKey").value = s.llm_api_key || "";
}

function syncMirrorPill() {
  const tr = window.t || ((k) => k);
  const on = Boolean(state.settings && state.settings.china_mirror);
  $("#quickMirrorBtn").classList.toggle("active", on);
  $("#quickMirrorLabel").textContent = on ? tr("mirror_on", state.lang) : tr("mirror_off", state.lang);
}

/* ---- Share Card Modal ---- */
function openShareModal(item) {
  state.shareItem = item;
  $("#shareModal").classList.remove("hidden");
  redrawShareCard();
}

function redrawShareCard() {
  if (!state.shareItem) return;
  window.renderShareCard($("#shareCanvas"), state.shareItem, {
    ratio: state.shareRatio,
    theme: state.shareTheme,
  });
}

/* ---- Event Bindings ---- */
function bindEvents() {
  $$(".nav-item").forEach((btn) => btn.addEventListener("click", () => switchView(btn.dataset.view)));
  $("#sidebarEnvCard").addEventListener("click", () => switchView("env"));

  // Theme Toggle
  const savedTheme = localStorage.getItem("gitstore-theme") || "dark";
  document.documentElement.setAttribute("data-theme", savedTheme);
  $("#themeToggleBtn").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme");
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("gitstore-theme", next);
  });

  // UI & Auto-Translation Language Switcher
  $("#uiLangSelect").addEventListener("change", async (e) => {
    state.lang = e.target.value;
    localStorage.setItem("gitstore-lang", state.lang);
    applyI18n();
    try {
      await api("/api/settings", { method: "POST", body: JSON.stringify({ ui_lang: state.lang }) });
    } catch {}
    toast(`🌐 已切换为 ${e.target.options[e.target.selectedIndex].text}，正在自动翻译项目介绍...`, "success");
    loadDiscover();
  });

  // Quick Mirror Toggle
  $("#quickMirrorBtn").addEventListener("click", async () => {
    const next = !(state.settings && state.settings.china_mirror);
    state.settings = await api("/api/settings", { method: "POST", body: JSON.stringify({ china_mirror: next }) });
    syncMirrorPill();
    toast(next ? "🚀 已开启国内高速镜像加速" : "已切换为 GitHub 官方直连", "success");
  });

  // Global Search
  $("#globalSearchForm").addEventListener("submit", (e) => {
    e.preventDefault();
    state.searchQuery = $("#globalSearchInput").value.trim();
    state.quickMode = "none";
    syncQuickCounts();
    $("#searchClearBtn").classList.toggle("hidden", !state.searchQuery);
    switchView("discover");
    loadDiscover();
  });

  $("#searchClearBtn").addEventListener("click", clearSearchAndReload);

  $$(".quick-tag").forEach((tag) => {
    tag.addEventListener("click", () => {
      $("#globalSearchInput").value = tag.dataset.search;
      state.searchQuery = tag.dataset.search;
      state.quickMode = "none";
      syncQuickCounts();
      $("#searchClearBtn").classList.remove("hidden");
      loadDiscover();
    });
  });

  // Ranking Tabs
  $$(".rank-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      $$(".rank-tab").forEach((t) => t.classList.remove("active"));
      tab.classList.add("active");
      state.period = tab.dataset.period;
      state.quickMode = "none";
      syncQuickCounts();
      state.searchQuery = "";
      $("#globalSearchInput").value = "";
      $("#searchClearBtn").classList.add("hidden");
      loadDiscover();
    });
  });

  // Category Chips
  $$(".cat-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      $$(".cat-chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      state.category = chip.dataset.cat;
      state.quickMode = "none";
      syncQuickCounts();
      loadDiscover();
    });
  });

  // Quick Bookmarks & Recent Viewed toggles on Home Grid
  $("#quickBookmarksBtn").addEventListener("click", () => {
    state.quickMode = state.quickMode === "bookmarks" ? "none" : "bookmarks";
    syncQuickCounts();
    if (state.quickMode === "none") {
      $("#listStatusBanner").classList.add("hidden");
      $("#loadMoreWrap").classList.toggle("hidden", !state.hasMore);
    }
    renderDiscoverFromState();
  });

  $("#quickRecentBtn").addEventListener("click", () => {
    state.quickMode = state.quickMode === "recent" ? "none" : "recent";
    syncQuickCounts();
    if (state.quickMode === "none") {
      $("#listStatusBanner").classList.add("hidden");
      $("#loadMoreWrap").classList.toggle("hidden", !state.hasMore);
    }
    renderDiscoverFromState();
  });

  $("#languageFilter").addEventListener("change", (e) => {
    state.language = e.target.value;
    loadDiscover(false);
  });

  $("#sortFilter").addEventListener("change", (e) => {
    state.sort = e.target.value;
    loadDiscover(false);
  });

  $("#loadMoreBtn").addEventListener("click", () => loadDiscover(true));

  // Pro Import Installed Stack JSON
  const importBtn = $("#importStackBtn");
  const importFileInp = $("#importStackFileInput");
  if (importBtn && importFileInp) {
    importBtn.addEventListener("click", () => {
      importFileInp.value = "";
      importFileInp.click();
    });
    importFileInp.addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      try {
        const txt = await file.text();
        const parsed = JSON.parse(txt);
        const list = Array.isArray(parsed) ? parsed : (parsed.apps || parsed.items || []);
        openBatchInstallModal(`📥 导入装机清单 (${file.name})`, list);
      } catch (err) {
        toast("解析装机清单 JSON 失败，请选择 GitStore 导出的 .json 文件", "error");
      }
    });
  }

  $("#closeBatchModal").addEventListener("click", () => {
    $("#batchInstallModal").classList.add("hidden");
    if (state.batchRunning) toast("批量队列仍在后台继续安装，完成后自动出现在「已安装管理」", "info");
  });
  $("#batchInstallModal").addEventListener("click", (e) => {
    if (e.target === $("#batchInstallModal")) {
      $("#batchInstallModal").classList.add("hidden");
      if (state.batchRunning) toast("批量队列仍在后台继续安装，完成后自动出现在「已安装管理」", "info");
    }
  });

  // Check Updates for all installed apps
  const checkUpdBtn = $("#checkUpdatesBtn");
  if (checkUpdBtn) {
    checkUpdBtn.addEventListener("click", async () => {
      checkUpdBtn.disabled = true;
      checkUpdBtn.textContent = "检测中...";
      try {
        const res = await api("/api/installed/check-updates");
        state.updateMap = res.items || {};
        renderInstalledList();
        toast(
          res.updates_count > 0 ? `发现 ${res.updates_count} 款软件有新版本，可直接点击升级！` : "所有已装软件均已是最新版本 ✓",
          res.updates_count > 0 ? "info" : "success"
        );
      } catch (err) {
        toast(err.message, "error");
      } finally {
        checkUpdBtn.disabled = false;
        checkUpdBtn.textContent = "🔍 检查新版";
      }
    });
  }

  // Collection batch install & bookmark actions
  $("#batchInstallCollectionBtn").addEventListener("click", () => {
    if (!activeCollectionMatched.length) return;
    openBatchInstallModal(`⚡ 批量安装：${$("#collectionDetailTitle").textContent}`, activeCollectionMatched);
  });
  $("#bookmarkCollectionBtn").addEventListener("click", async () => {
    if (!activeCollectionMatched.length) return;
    const res = await api("/api/bookmarks/batch", { method: "POST", body: JSON.stringify({ items: activeCollectionMatched }) });
    toast(`⭐ 已将整套合集收入收藏夹（新增 ${res.added} 款）！`, "success");
    await loadBookmarks();
  });

  // Installed Manager local filters, open-root & stop-all
  $("#installedSearchInput").addEventListener("input", (e) => {
    state.installedQuery = e.target.value;
    renderInstalledList();
  });
  $("#installedStatusFilter").addEventListener("change", (e) => {
    state.installedStatus = e.target.value;
    renderInstalledList();
  });
  $("#openInstallRootBtn").addEventListener("click", async () => {
    const res = await api("/api/installed/open-root", { method: "POST" });
    if (!res.ok) toast(res.error || "打开目录失败", "error");
  });
  $("#stopAllRunningBtn").addEventListener("click", async () => {
    const res = await api("/api/installed/stop-all", { method: "POST" });
    toast(res.message || "已停止全部运行中应用", "success");
    loadInstalled();
  });

  // Bookmark local search filter
  const bmSearch = $("#bookmarkSearchInput");
  if (bmSearch) {
    bmSearch.addEventListener("input", (e) => {
      state.bookmarkQuery = e.target.value;
      renderBookmarksList();
    });
  }

  // Close open "⋯ 更多" dropdowns when clicking anywhere outside
  document.addEventListener("click", () => {
    $$(".more-dropdown").forEach((el) => el.classList.add("hidden"));
  });

  // Floating Back-to-Top visibility & click
  const bttBtn = $("#backToTopBtn");
  window.addEventListener("scroll", () => {
    bttBtn.classList.toggle("hidden", window.scrollY < 420);
  });
  bttBtn.addEventListener("click", () => window.scrollTo({ top: 0, behavior: "smooth" }));

  // Pro Export Installed Stack JSON
  const exportBtn = $("#exportStackBtn");
  if (exportBtn) {
    exportBtn.addEventListener("click", () => {
      if (!state.installed.length) {
        toast("目前还没有已安装的软件可导出", "error");
        return;
      }
      const payload = {
        exported_by: "GitStore",
        exported_at: new Date().toISOString(),
        apps: state.installed.map((a) => ({
          repo: a.app_id,
          name: a.name,
          install_type: a.install_type,
          url: a.repo_url,
        })),
      };
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "my-gitstore-stack.json";
      a.click();
      toast(`已导出 ${state.installed.length} 款软件的装机清单 (JSON)！`, "success");
    });
  }

  // Compare Modal & Tray Events
  $("#openCompareBtn").addEventListener("click", openCompareModal);
  $("#clearCompareBtn").addEventListener("click", () => {
    state.compareList = [];
    renderCompareTray();
    renderDiscoverFromState();
  });
  $("#closeCompareModal").addEventListener("click", () => $("#compareModal").classList.add("hidden"));
  $("#compareModal").addEventListener("click", (e) => {
    if (e.target === $("#compareModal")) $("#compareModal").classList.add("hidden");
  });

  // Global Pro Keyboard Shortcuts: '/' focuses search, 'Esc' closes active modal
  document.addEventListener("keydown", (e) => {
    const tag = (e.target && e.target.tagName) || "";
    const inInput = ["INPUT", "TEXTAREA", "SELECT"].includes(tag);
    if (e.key === "/" && !inInput) {
      e.preventDefault();
      const inp = $("#globalSearchInput");
      if (inp) {
        inp.focus();
        inp.select();
      }
    } else if (e.key === "Escape") {
      ["#batchInstallModal", "#compareModal", "#shareModal", "#detailModal", "#installModal"].forEach((id) => {
        const el = $(id);
        if (el && !el.classList.contains("hidden") && !(id === "#batchInstallModal" && state.batchRunning)) el.classList.add("hidden");
      });
    }
  });

  // Beginner "Only Ready on My PC" filter toggle
  const onlyReadyBtn = $("#onlyReadyToggleBtn");
  if (onlyReadyBtn) {
    onlyReadyBtn.addEventListener("click", () => {
      state.onlyReady = !state.onlyReady;
      onlyReadyBtn.classList.toggle("active", state.onlyReady);
      $("#listStatusBanner").classList.add("hidden");
      renderDiscoverFromState();
    });
  }

  // Dismissible 30-second beginner onboarding banner
  const onboardStrip = $("#onboardingStrip");
  if (onboardStrip && localStorage.getItem("gitstore-onboard-done") !== "1") {
    onboardStrip.classList.remove("hidden");
  }
  const dismissOnboard = $("#dismissOnboardingBtn");
  if (dismissOnboard) {
    dismissOnboard.addEventListener("click", () => {
      localStorage.setItem("gitstore-onboard-done", "1");
      $("#onboardingStrip").classList.add("hidden");
    });
  }

  // Collapsible technical log inside Install Modal
  const toggleLogBtn = $("#toggleTechLogBtn");
  if (toggleLogBtn) {
    toggleLogBtn.addEventListener("click", () => {
      const term = $("#installTerminal");
      const nowHidden = term.classList.toggle("hidden");
      toggleLogBtn.textContent = nowHidden ? "🔧 展开技术详情日志（给懂电脑的人看）" : "🔧 收起技术详情日志";
    });
  }

  $("#refreshInstalledBtn").addEventListener("click", loadInstalled);
  $("#refreshEnvBtn").addEventListener("click", () => loadEnv(true));
  $("#closeCollectionDetail").addEventListener("click", () => $("#collectionDetailArea").classList.add("hidden"));

  // Vote Form
  $("#voteSubmitForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const inp = $("#voteRepoInput");
    const repo = inp.value.trim();
    if (!repo) return;
    try {
      await api("/api/votes", { method: "POST", body: JSON.stringify({ repo }) });
      inp.value = "";
      toast("催更提交成功！", "success");
      loadVotes();
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Reset install root to current computer's cross-platform default
  const resetRootBtn = $("#btnResetInstallRoot");
  if (resetRootBtn) {
    resetRootBtn.addEventListener("click", async () => {
      try {
        state.settings = await api("/api/settings", { method: "POST", body: JSON.stringify({ install_root: "" }) });
        $("#setInstallRoot").value = state.settings.install_root;
        toast(`已恢复为当前电脑默认目录：${state.settings.install_root}`, "success");
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  // Settings Save
  $("#settingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      state.settings = await api("/api/settings", {
        method: "POST",
        body: JSON.stringify({
          auto_translate: $("#setAutoTranslate") ? $("#setAutoTranslate").checked : true,
          china_mirror: $("#setChinaMirror").checked,
          github_mirror_prefix: $("#setGithubMirror").value,
          pip_mirror: $("#setPipMirror").value,
          npm_mirror: $("#setNpmMirror").value,
          install_root: $("#setInstallRoot").value,
          github_token: $("#setGithubToken").value,
          llm_api_base: $("#setLlmBase") ? $("#setLlmBase").value : "",
          llm_model: $("#setLlmModel") ? $("#setLlmModel").value : "gpt-4o-mini",
          llm_api_key: $("#setLlmKey") ? $("#setLlmKey").value : "",
        }),
      });
      syncMirrorPill();
      toast("设置已保存生效！", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  // Modal Closers
  $("#closeDetailModal").addEventListener("click", () => $("#detailModal").classList.add("hidden"));
  $("#closeInstallModal").addEventListener("click", () => $("#installModal").classList.add("hidden"));
  $("#closeShareModal").addEventListener("click", () => $("#shareModal").classList.add("hidden"));
  $("#goInstalledAfterBtn").addEventListener("click", () => {
    $("#installModal").classList.add("hidden");
    switchView("installed");
  });
  $("#cancelInstallBtn").addEventListener("click", async () => {
    if (state.activeTaskId) {
      await api(`/api/tasks/${state.activeTaskId}/cancel`, { method: "POST" });
      toast("已发送取消请求");
    }
  });

  // Backdrop click close
  ["#detailModal", "#shareModal"].forEach((id) => {
    $(id).addEventListener("click", (e) => {
      if (e.target === $(id)) $(id).classList.add("hidden");
    });
  });

  // Share Card Controls
  $$("[data-ratio]").forEach((btn) => {
    btn.addEventListener("click", () => {
      $$("[data-ratio]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.shareRatio = btn.dataset.ratio;
      redrawShareCard();
    });
  });

  $$("[data-cardtheme]").forEach((dot) => {
    dot.addEventListener("click", () => {
      $$("[data-cardtheme]").forEach((d) => d.classList.remove("active"));
      dot.classList.add("active");
      state.shareTheme = dot.dataset.cardtheme;
      redrawShareCard();
    });
  });

  $("#downloadSharePngBtn").addEventListener("click", () => {
    const canvas = $("#shareCanvas");
    const a = document.createElement("a");
    const slug = (state.shareItem ? state.shareItem.repo : "gitstore").replace(/[^a-zA-Z0-9_-]/g, "_");
    a.download = `GitStore-${slug}-${state.shareRatio}.png`;
    a.href = canvas.toDataURL("image/png");
    a.click();
    toast("高清 PNG 分享海报已保存！", "success");
  });

  $("#copyShareTextBtn").addEventListener("click", async () => {
    if (!state.shareItem) return;
    const it = state.shareItem;
    const txt = `🔥 发现一个超好用的 GitHub 开源神器：${it.name}（★ ${fmtStars(it.stars)}）\n💡 ${it.tagline}\n🔗 项目地址：${it.html_url}\n⚡ 用 GitStore 开源一键装，不用敲命令就能独立沙箱傻瓜式安装！`;
    try {
      await navigator.clipboard.writeText(txt);
      toast("安利文案已复制到剪贴板！", "success");
    } catch {
      toast("复制失败，请手动复制", "error");
    }
  });
}

/* ---- Boot ---- */
// Inside pywebview desktop GUI, route external links to the system default browser
document.addEventListener("click", (e) => {
  if (!window.pywebview) return;
  const a = e.target && e.target.closest ? e.target.closest("a[href]") : null;
  if (!a) return;
  const href = a.getAttribute("href") || "";
  if (!/^https?:\/\//i.test(href)) return;
  if (a.target === "_blank" || !href.startsWith(window.location.origin)) {
    e.preventDefault();
    api("/api/open-url", { method: "POST", body: JSON.stringify({ url: a.href }) }).catch(() => window.open(a.href, "_blank"));
  }
});

async function init() {
  bindEvents();
  applyI18n();
  syncQuickCounts();
  setTopLoading(true);
  renderSkeletonGrid($("#repoGrid"), "正在连接本地服务并加载精选开源软件...", "首次进入同时在后台体检本机环境", 8);

  // Fast SQLite metadata first; do NOT block first paint on slow hardware/tool detection
  await Promise.all([loadSettings(), loadBookmarks(), loadInstalled()]);
  syncQuickCounts();

  // Warm hardware/tool detection in background and silently refresh compatibility badges once ready
  const envPromise = loadEnv(false)
    .then(() => {
      const anyModalOpen = $$(".modal-backdrop").some((m) => !m.classList.contains("hidden"));
      if (state.view === "discover" && !state.searchQuery && state.period === "curated" && state.quickMode === "none" && !anyModalOpen) {
        const qs = new URLSearchParams({
          period: "curated",
          category: state.category,
          language: state.language,
          sort: state.sort,
          page: "1",
          lang: state.lang,
        });
        api(`/api/rankings?${qs}`)
          .then((data) => {
            if (state.view === "discover" && !state.searchQuery && state.period === "curated" && state.quickMode === "none" && state.page === 1) {
              state.repos = data.items || state.repos;
              renderDiscoverFromState();
            }
          })
          .catch(() => {});
      }
    })
    .catch(() => {});

  await loadDiscover();
  void envPromise;

  // Gentle auto-refresh for running app logs while viewing Installed Manager (skips when a dropdown menu is open)
  setInterval(() => {
    if (state.view === "installed" && state.installed.some((a) => a.running)) {
      const anyMenuOpen = $$(".more-dropdown").some((d) => !d.classList.contains("hidden"));
      if (!anyMenuOpen) loadInstalled();
    }
  }, 4500);
}

init();
