/* ──────────────────────────────────────────────────────────────────────────
   Ac2ality Digest · lógica de la interfaz
   Funciona en tres modos:
     · desktop → dentro de la app de Windows/macOS. Puede descargar noticias
                 al momento (/api/refresh) y muestra el progreso en directo.
     · server  → iPad, iPhone, Android y navegador, con el servidor de
                 servidor_web/. Igual que el escritorio: actualiza al momento
                 y permite cambiar los ajustes, que son comunes al equipo.
     · web     → solo lectura (PWA). Lee el digest.json que GitHub Actions
                 publica.
   ────────────────────────────────────────────────────────────────────────── */
(() => {
  "use strict";

  const RUNTIME = document.querySelector('meta[name="ac2-runtime"]')?.content || "web";
  const TOKEN = document.querySelector('meta[name="ac2-token"]')?.content || "";
  const IS_DESKTOP = RUNTIME === "desktop";
  const IS_SERVER = RUNTIME === "server";
  const CAN_REFRESH = IS_DESKTOP || IS_SERVER;
  const IS_IOS = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const IS_STANDALONE = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;

  const CATEGORY_COLORS = {
    "IA Y TECNOLOGÍA": "#0A68F5",
    "JÓVENES Y SOCIEDAD": "#7734BA",
    "FAMOSOS E INFLUENCERS": "#D63387",
    "MÚSICA, SERIES Y GAMING": "#C2540A",
    "DEPORTES": "#A86F00",
    "SUCESOS": "#3374D6",
    "POLÍTICA": "#AD2638",
    "MUNDO": "#266EAD",
    "SALUD Y CIENCIA": "#098227",
    "LO MÁS COMENTADO": "#224E63",
    "OTRAS": "#224E63",
  };
  /** Color de cada sección. Las secciones nuevas reciben uno fijo calculado a partir del nombre. */
  const colorFor = (category) => {
    if (CATEGORY_COLORS[category]) return CATEGORY_COLORS[category];
    if (!category) return CATEGORY_COLORS.OTRAS;
    let h = 0;
    for (const ch of String(category)) h = (h * 31 + ch.codePointAt(0)) % 360;
    return `hsl(${h} 62% 42%)`;
  };
  const sectionLabel = (s) => (s.charAt(0) + s.slice(1).toLowerCase()).replace(/^Ia /, "IA ");
  const draftSections = () => Object.keys(cfg.draft?.secciones || {});

  const KEYS = {
    saved: "ac2alityDigestCurated",      // mismo nombre que la versión anterior: no se pierde nada
    seen: "ac2alityDigestSeen",
    theme: "ac2alityTheme",
    view: "ac2alityView",
  };

  const AUTO_REFRESH_AFTER_MIN = 120;   // escritorio y servidor: si el digest tiene más de 2 h, se actualiza solo al abrir

  // ── Estado ────────────────────────────────────────────────────────────────
  const state = {
    digest: null,
    all: [],
    filtered: [],
    newIds: new Set(),
    selected: new Set(),
    filters: { category: "", source: "", sensitive: "", sort: "score", query: "" },
    job: null,
    jobStartedAt: 0,
    overlayMinimized: false,
    pollTimer: null,
  };

  const $ = (id) => document.getElementById(id);
  const els = {
    freshness: $("freshness"), freshnessText: $("freshness-text"),
    refreshBtn: $("refresh-btn"), refreshLabel: $("refresh-label"),
    savedBtn: $("saved-btn"), savedBadge: $("saved-badge"), themeBtn: $("theme-btn"),
    miniProgress: $("mini-progress"), miniFill: $("mini-progress-fill"), miniText: $("mini-progress-text"),
    tabs: $("category-tabs"), search: $("search-input"), sort: $("sort-filter"), source: $("source-filter"),
    stats: $("stats"), status: $("status-text"), selectAll: $("select-all-btn"), clearFilters: $("clear-filters-btn"),
    content: $("content"), footer: $("footer"),
    actionBar: $("action-bar"), selectedCount: $("selected-count"), selectedLabel: $("selected-label"),
    overlay: $("refresh-overlay"), ring: $("ring"), ringFill: $("ring-fill"), ringValue: $("ring-value"),
    refreshTitle: $("refresh-title"), refreshSub: $("refresh-sub"),
    rcSources: $("rc-sources"), rcArticles: $("rc-articles"), rcTime: $("rc-time"),
    steps: $("refresh-steps"), sourceGrid: $("source-grid"),
    minimizeBtn: $("minimize-btn"), refreshCloseBtn: $("refresh-close-btn"),
    drawerOverlay: $("drawer-overlay"), drawerTitle: $("drawer-title"), drawerBody: $("drawer-body"), drawerClose: $("drawer-close"),
    toast: $("toast"),
  };

  // ── Utilidades ────────────────────────────────────────────────────────────
  const storage = {
    get(key, fallback) {
      try { const raw = localStorage.getItem(key); return raw ? JSON.parse(raw) : fallback; } catch { return fallback; }
    },
    set(key, value) {
      try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* modo privado */ }
    },
  };

  const esc = (value) => String(value ?? "").replace(/[&<>"'`]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;", "`": "&#96;" }[c]));
  const normalize = (text) => String(text || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/\s+/g, " ").trim();
  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

  function relativeTime(date) {
    const minutes = Math.round((Date.now() - date.getTime()) / 60000);
    if (minutes < 1) return "ahora mismo";
    if (minutes < 60) return `hace ${minutes} min`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `hace ${hours} h${minutes % 60 && hours < 5 ? ` ${minutes % 60} min` : ""}`;
    const days = Math.floor(hours / 24);
    return `hace ${plural(days, "día", "días")}`;
  }

  function articleDate(article) {
    const value = Date.parse(article.published_iso || "");
    return Number.isNaN(value) ? 0 : value;
  }

  function shortDate(article) {
    const value = articleDate(article);
    if (!value) return article.published_local || "sin fecha";
    const date = new Date(value);
    const today = new Date();
    const time = date.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
    if (date.toDateString() === today.toDateString()) return `Hoy ${time}`;
    const yesterday = new Date(today); yesterday.setDate(today.getDate() - 1);
    if (date.toDateString() === yesterday.toDateString()) return `Ayer ${time}`;
    return date.toLocaleDateString("es-ES", { day: "2-digit", month: "short" }) + ` ${time}`;
  }

  function showToast(message, ms = 2600) {
    els.toast.textContent = message;
    els.toast.classList.add("show");
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(() => els.toast.classList.remove("show"), ms);
  }

  /** En la versión web, si la sesión ha caducado se vuelve a la página de acceso. */
  function checkSession(response) {
    if (IS_SERVER && response.status === 401) location.replace("/entrar");
  }

  async function api(path, options = {}) {
    const response = await fetch(path, {
      cache: "no-store",
      ...options,
      headers: { "Content-Type": "application/json", "X-Ac2-Token": TOKEN, ...(options.headers || {}) },
    });
    checkSession(response);
    if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
    return response.json();
  }

  // ── Carga del digest ──────────────────────────────────────────────────────
  async function fetchDigest() {
    const response = await fetch(`digest.json?ts=${Date.now()}`, { cache: "no-store" });
    checkSession(response);
    if (response.status === 404) return null;
    if (!response.ok) throw new Error(`No se pudo leer el digest (${response.status})`);
    return response.json();
  }

  function normalizeArticles(data) {
    let list = Array.isArray(data?.articles) ? data.articles : [];
    if (!list.length && Array.isArray(data?.sources)) {
      list = data.sources.flatMap((s) => (s.articles || []).map((a) => ({ ...a, source: a.source || s.name })));
    }
    const seen = new Set();
    return list
      .filter((a) => a && a.title && a.url)
      .map((a, i) => ({
        id: a.id || `a${i}`,
        title: a.title,
        url: a.url,
        image: a.image || "",
        source: a.source || "Fuente",
        published_local: a.published_local || a.published || "",
        published_iso: a.published_iso || "",
        category: a.category || "OTRAS",
        score: Number(a.score || 0),
        matched_keywords: Array.isArray(a.matched_keywords) ? a.matched_keywords : [],
        is_sensitive: Boolean(a.is_sensitive),
        sensitive_terms: Array.isArray(a.sensitive_terms) ? a.sensitive_terms : [],
        editorial_risk: a.editorial_risk || "",
        needs_human_review: Boolean(a.needs_human_review),
        recommended_format: a.recommended_format || "",
        num_outlets: Number(a.num_outlets || 1),
        other_sources: Array.isArray(a.other_sources) ? a.other_sources : [],
        versions: Array.isArray(a.versions) ? a.versions : [],
        repeated_in: Array.isArray(a.repeated_in) ? a.repeated_in : [],
        more_outlets: Array.isArray(a.more_outlets) ? a.more_outlets : [],
        first_outlet: a.first_outlet || "",
        trend: a.trend && a.trend.term ? a.trend : null,
        summary: a.summary || "",
      }))
      .filter((a) => (seen.has(a.id) ? false : seen.add(a.id)));
  }

  /** Todas las fuentes que publican la noticia, no solo la que da el titular. */
  const allSources = (a) => [a.source, ...a.other_sources.map((o) => o.feed || o.name)];

  /** Marca como "Nuevo" lo que no estaba en el digest anterior que viste. */
  function computeNewIds(data, articles) {
    const seen = storage.get(KEYS.seen, null);
    const ids = articles.map((a) => a.id);
    if (!seen || !seen.current) {
      storage.set(KEYS.seen, { current: { at: data.generated_at, ids }, previous: null });
      return new Set();
    }
    let { current, previous } = seen;
    if (current.at !== data.generated_at) {
      previous = current;
      current = { at: data.generated_at, ids };
      storage.set(KEYS.seen, { current, previous });
    }
    if (!previous) return new Set();
    const before = new Set(previous.ids);
    return new Set(ids.filter((id) => !before.has(id)));
  }

  function applyDigest(data) {
    state.digest = data;
    state.all = normalizeArticles(data);
    state.newIds = computeNewIds(data, state.all);
    const validIds = new Set(state.all.map((a) => a.id));
    state.selected = new Set([...state.selected].filter((id) => validIds.has(id)));
    if (state.filters.category && !state.all.some((a) => a.category === state.filters.category)) state.filters.category = "";
    renderSourceOptions();
    renderAll();
    updateFreshness();
  }

  async function loadDigest({ quiet = false } = {}) {
    try {
      const data = await fetchDigest();
      if (!data) { renderWelcome(); updateFreshness(); return null; }
      applyDigest(data);
      if (!quiet) showToast(`${plural(state.all.length, "noticia cargada", "noticias cargadas")}`);
      return data;
    } catch (error) {
      if (!state.digest) renderError(error);
      else showToast("Sin conexión: se muestran las últimas noticias guardadas");
      return null;
    }
  }

  // ── Filtros y render ──────────────────────────────────────────────────────
  function filterArticles() {
    const { category, source, sensitive, sort, query } = state.filters;
    const q = normalize(query);
    const list = state.all.filter((a) => {
      if (category && category !== TRENDS_TAB && a.category !== category) return false;
      if (source && !allSources(a).includes(source)) return false;
      if (sensitive === "yes" && !a.is_sensitive) return false;
      if (sensitive === "no" && a.is_sensitive) return false;
      if (q) {
        const hay = normalize([a.title, a.summary, a.source, a.category, ...a.matched_keywords].join(" "));
        if (!q.split(" ").every((word) => hay.includes(word))) return false;
      }
      return true;
    });
    list.sort((a, b) => {
      if (sort === "date") return articleDate(b) - articleDate(a) || b.score - a.score;
      if (sort === "source") return a.source.localeCompare(b.source, "es") || b.score - a.score;
      return b.score - a.score || articleDate(b) - articleDate(a);
    });
    state.filtered = list;
  }

  function renderAll() {
    filterArticles();
    renderTabs();
    renderStats();
    renderContent();
    renderStatus();
    renderSelection();
    renderFooter();
  }

  // ── Google Trends: lo más buscado en España ─────────────────────────────────
  const TRENDS_TAB = "__trends";
  const trendsAll = () => (Array.isArray(state.digest?.trends) ? state.digest.trends : []);
  const trendUi = { hours: 24, term: "", geo: "ES", ...storage.get("ac2.trendPrefs", {}) };
  const saveTrendPrefs = () => storage.set("ac2.trendPrefs", { geo: trendUi.geo, hours: trendUi.hours });
  const trendCountries = () => state.digest?.trends_countries || { ES: "España" };
  const countryName = (geo) => trendCountries()[geo] || geo;
  /** Las tendencias de las últimas N horas (filtro que elige el usuario). */
  const trendsOf = () => {
    const limit = Date.now() - trendUi.hours * 3600 * 1000;
    return trendsAll().filter((t) => (t.geo || "ES") === trendUi.geo
      && (!t.published_iso || new Date(t.published_iso).getTime() >= limit));
  };
  const TREND_RANGES = [["now 1-H", "1 hora"], ["now 4-H", "4 horas"], ["now 1-d", "24 horas"], ["now 7-d", "7 días"]];
  const trendPageUrl = (term, time, geo = trendUi.geo) =>
    `https://trends.google.com/trends/explore?geo=${encodeURIComponent(geo)}&hl=es&date=${encodeURIComponent(time)}&q=${encodeURIComponent(term)}`;

  /** Panel con la evolución de una búsqueda en Google y las noticias relacionadas. */
  async function openTrend(term) {
    term = String(term || "").trim();
    if (!term) return;
    trendUi.term = term;
    els.drawerOverlay.hidden = false;
    document.querySelector(".drawer").classList.add("drawer-wide");
    cfg.draft = null;
    renderTrendDrawer();
  }

  function renderTrendDrawer() {
    const term = trendUi.term;
    const t = trendsAll().find((x) => (x.geo || "ES") === trendUi.geo && normalize(x.term) === normalize(term));
    const words = normalize(term).split(" ").filter((w) => w.length > 2);
    const byId = new Map(state.all.map((a) => [a.id, a]));
    const stories = t ? (t.story_ids || []).map((id) => byId.get(id)).filter(Boolean)
      : state.all.filter((a) => words.length && words.every((w) => normalize(a.title + " " + a.other_sources.map((o) => o.title).join(" ")).includes(w)));
    els.drawerTitle.textContent = "Búsqueda en Google";
    els.drawerBody.innerHTML = `
      <div class="trend-drawer-head">
        <h3 class="trend-term">${esc(term)}</h3>
        ${t ? `<span class="trend-vol" style="--c:#E8590C">${esc(t.traffic_label)} búsquedas</span>` : ""}
        <span class="trend-geo">${esc(countryName(trendUi.geo))}</span>
      </div>
      <div class="drawer-section"><h3>Evolución de las búsquedas</h3>
        <p class="cfg-help">Google no deja mostrar su gráfica dentro de la app, así que se abre en tu navegador, en Google Trends, con el periodo que elijas:</p>
        <div class="trend-ranges">
          ${TREND_RANGES.map(([v, l]) => `<a class="btn btn-ghost" href="${esc(trendPageUrl(term, v))}" target="_blank" rel="noopener noreferrer">📈 ${l}</a>`).join("")}
        </div>
      </div>
      <div class="drawer-section"><h3>En el digest (${stories.length})</h3>
        ${stories.length ? stories.map((a) => `<button type="button" class="trend-story" data-action="open-story" data-id="${esc(a.id)}" style="--c:${colorFor(a.category)}"><i></i>${esc(a.title)}</button>`).join("")
          : `<p class="cfg-help">Ninguna noticia del digest habla de esto ahora.</p>`}
      </div>
      ${t && t.news?.length ? `<div class="drawer-section"><h3>Noticias que enlaza Google</h3><div class="trend-news">${t.news.map((n) =>
        `<a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)} <small>· ${esc(n.source)}</small></a>`).join("")}</div></div>` : ""}`;
  }

  function renderTrends(limit) {
    const trends = trendsOf();
    const byId = new Map(state.all.map((a) => [a.id, a]));
    const shown = limit ? trends.slice(0, limit) : trends;
    const ago = (iso) => (iso ? relativeTime(new Date(iso)) : "");
    return `
      <section class="section trends" style="--c:#E8590C">
        <div class="section-head">
          <span class="dot"></span><h2>🔥 Lo más buscado en Google · ${esc(countryName(trendUi.geo))}</h2><span class="count">${trends.length}</span><span class="line"></span>
        </div>
        <p class="trends-note">Búsquedas que más han subido en ${esc(countryName(trendUi.geo))} en las últimas ${trendUi.hours} horas, de más a menos búsquedas, con las noticias del digest en que aparecen. Fuente: Google Trends.</p>
        ${limit ? "" : `<div class="cfg-row trend-tools">
          <form id="trend-search" class="cfg-row" style="flex:1;margin:0">
            <input type="text" id="trend-search-input" placeholder="Buscar cualquier término (ej. Rosalía): noticias del digest y evolución en Google" aria-label="Buscar en Google Trends">
            <button class="btn btn-primary" type="submit">🔎 Buscar</button>
          </form>
          <select id="trend-geo" aria-label="País">
            ${Object.entries(trendCountries()).map(([g, n]) => `<option value="${esc(g)}"${trendUi.geo === g ? " selected" : ""}>${esc(n)}</option>`).join("")}
          </select>
          <select id="trend-hours" aria-label="Periodo de las búsquedas">
            ${[1, 4, 12, 24].map((h) => `<option value="${h}"${trendUi.hours === h ? " selected" : ""}>Últimas ${h === 1 ? "hora" : `${h} horas`}</option>`).join("")}
          </select>
        </div>`}
        ${trendUi.geo !== "ES" && !limit ? `<p class="cfg-help">Las tendencias de otros países no suben puntos en la portada: sirven para ver qué es viral fuera.</p>` : ""}
        ${trends.length ? "" : `<p class="cfg-help">No hay búsquedas en tendencia en este periodo.</p>`}
        <ol class="trend-list">
          ${shown.map((t, i) => {
            const stories = (t.story_ids || []).map((id) => byId.get(id)).filter(Boolean);
            return `<li class="trend-item">
              <span class="trend-rank">${i + 1}</span>
              ${t.image ? `<img class="trend-img" src="${esc(t.image)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">` : ""}
              <div class="trend-body">
                <div class="trend-head"><button type="button" class="trend-term link-term" data-action="open-trend" data-term="${esc(t.term)}" title="Ver la evolución">${esc(t.term)}</button><span class="trend-vol">${esc(t.traffic_label || "")} búsquedas</span><small>${esc(ago(t.published_iso))}</small><button type="button" class="btn btn-ghost btn-sm" data-action="open-trend" data-term="${esc(t.term)}">📈 Detalle</button></div>
                ${stories.length ? `<div class="trend-stories"><span class="trend-label">En el digest (${stories.length}):</span>${stories.map((a) =>
                  `<button type="button" class="trend-story" data-action="open-story" data-id="${esc(a.id)}" style="--c:${colorFor(a.category)}"><i></i>${esc(a.title)}</button>`).join("")}</div>`
                  : `<div class="trend-stories"><span class="trend-label">No está en el digest.</span></div>`}
                ${(t.news || []).length ? `<div class="trend-news"><span class="trend-label">Noticias que enlaza Google:</span>${t.news.slice(0, 3).map((n) =>
                  `<a href="${esc(n.url)}" target="_blank" rel="noopener noreferrer">${esc(n.title)} <small>· ${esc(n.source)}</small></a>`).join("")}</div>` : ""}
              </div>
            </li>`;
          }).join("")}
        </ol>
        ${limit && trends.length > limit ? `<button class="btn btn-ghost trends-more" type="button" data-action="show-trends">Ver las ${trends.length} búsquedas</button>` : ""}
      </section>`;
  }

  function renderTabs() {
    const counts = new Map();
    state.all.forEach((a) => counts.set(a.category, (counts.get(a.category) || 0) + 1));
    const cats = [...counts.entries()];   // en el orden del digest: primero la sección con la noticia más relevante
    const active = state.filters.category;
    els.tabs.innerHTML =
      `<button class="tab${active ? "" : " active"}" role="tab" data-category="">Todas <span class="tab-count">${state.all.length}</span></button>` +
      (trendsAll().length ? `<button class="tab${active === TRENDS_TAB ? " active" : ""}" role="tab" data-category="${TRENDS_TAB}" style="--c:#E8590C">🔥 Lo más buscado <span class="tab-count">${trendsOf().length}</span></button>` : "") +
      cats.map(([cat, n]) => `
        <button class="tab${active === cat ? " active" : ""}" role="tab" data-category="${esc(cat)}" style="--c:${colorFor(cat)}">
          <span class="tab-dot"></span>${esc(sectionLabel(cat))} <span class="tab-count">${n}</span>
        </button>`).join("");
  }

  function renderSourceOptions() {
    const sources = [...new Set(state.all.flatMap(allSources))].sort((a, b) => a.localeCompare(b, "es"));
    if (state.filters.source && !sources.includes(state.filters.source)) state.filters.source = "";
    els.source.innerHTML = `<option value="">Todas las fuentes</option>` +
      sources.map((s) => `<option value="${esc(s)}"${s === state.filters.source ? " selected" : ""}>${esc(s)}</option>`).join("");
  }

  function renderStats() {
    const d = state.digest;
    if (!d) { els.stats.innerHTML = ""; return; }
    const sourcesWithNews = new Set(state.all.flatMap(allSources)).size;
    const warnings = Number(d.sources_with_errors || 0);
    els.stats.innerHTML = `
      <div class="stat">
        <div class="stat-label">Noticias</div>
        <div class="stat-value">${state.filtered.length}</div>
        <div class="stat-note">${state.filtered.length === state.all.length ? "todas visibles" : `de ${state.all.length} en total`}</div>
      </div>
      <div class="stat">
        <div class="stat-label">Nuevas</div>
        <div class="stat-value">${state.newIds.size}</div>
        <div class="stat-note">desde la última actualización</div>
      </div>
      <button class="stat" type="button" data-action="sources">
        <div class="stat-label">Fuentes</div>
        <div class="stat-value">${sourcesWithNews}<span style="font-size:15px;color:var(--faint)">/${d.total_feeds || d.sources?.length || "—"}</span></div>
        <div class="stat-note${warnings ? " warn" : ""}">${warnings ? `${plural(warnings, "con aviso", "con aviso")} · ver detalle` : `últimas ${d.window_hours || 12} h · ver detalle`}</div>
      </button>`;
  }

  function renderStatus() {
    const n = state.filtered.length;
    const hasFilters = Boolean(state.filters.category || state.filters.source || state.filters.sensitive || state.filters.query);
    els.clearFilters.hidden = !hasFilters;
    els.selectAll.hidden = !n;
    const allSelected = n && state.filtered.every((a) => state.selected.has(a.id));
    els.selectAll.textContent = allSelected ? "Quitar selección" : "Seleccionar visibles";
    if (!state.digest) { els.status.textContent = ""; return; }
    els.status.innerHTML = hasFilters
      ? `<strong>${n}</strong> de ${state.all.length} noticias con los filtros actuales`
      : `<strong>${n}</strong> noticias, ordenadas por ${({ score: "relevancia", date: "fecha", source: "fuente" })[state.filters.sort]}`;
  }

  function renderContent() {
    if (!state.digest) return;
    if (state.filters.category === TRENDS_TAB) {
      els.content.innerHTML = trendsAll().length ? renderTrends(0)
        : `<div class="empty"><div class="empty-icon">🔥</div><h3>Todavía no hay tendencias</h3><p>Se cargan al actualizar las noticias.</p></div>`;
      return;
    }
    if (!state.filtered.length) {
      els.content.innerHTML = `
        <div class="empty">
          <div class="empty-icon">🔎</div>
          <h3>No hay noticias con estos filtros</h3>
          <p>Prueba con otra búsqueda o quita los filtros para ver todo el digest.</p>
          <button class="btn btn-primary" type="button" data-action="clear-filters">Quitar filtros</button>
        </div>`;
      return;
    }
    // Agrupado por categoría en "Todas" y orden por relevancia; lista plana en el resto.
    const grouped = !state.filters.category && state.filters.sort === "score";
    if (!grouped) {
      els.content.innerHTML = `<div class="cards">${state.filtered.map(renderCard).join("")}</div>`;
      return;
    }
    const groups = new Map();
    state.filtered.forEach((a) => { if (!groups.has(a.category)) groups.set(a.category, []); groups.get(a.category).push(a); });
    els.content.innerHTML = [...groups.entries()]
      .map(([cat, items]) => `
        <section class="section" style="--c:${colorFor(cat)}">
          <div class="section-head">
            <span class="dot"></span><h2>${esc(cat)}</h2><span class="count">${items.length}</span><span class="line"></span>
          </div>
          <div class="cards">${items.map(renderCard).join("")}</div>
        </section>`).join("");
  }

  function renderCard(a, index) {
    const color = colorFor(a.category);
    const selected = state.selected.has(a.id);
    const initial = esc(a.category.charAt(0));
    const media = a.image
      ? `<img src="${esc(a.image)}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.remove()"><div class="card-media-fallback">${initial}</div>`
      : `<div class="card-media-fallback">${initial}</div>`;
    const flags = [];
    if (a.trend) flags.push(`<span class="flag trend" title="Tendencia en Google: «${esc(a.trend.term)}»">🔥 ${esc(a.trend.traffic_label)} búsquedas</span>`);
    if (a.recommended_format && a.recommended_format !== "Revisión humana") flags.push(`<span class="flag">${esc(a.recommended_format)}</span>`);
    const scorePct = Math.max(6, Math.min(100, a.score));
    return `
      <article class="card${selected ? " selected" : ""}" data-id="${esc(a.id)}" style="--c:${color};animation-delay:${Math.min(index, 12) * 25}ms">
        <a class="card-link" href="${esc(a.url)}" target="_blank" rel="noopener noreferrer">
          <div class="card-media">
            ${media}
            <span class="card-tag">${esc(a.category)}</span>
            ${state.newIds.has(a.id) ? `<span class="card-new">NUEVO</span>` : ""}
          </div>
          <div class="card-body">
            <h3 class="card-title">${esc(a.title)}</h3>
            ${a.summary ? `<p class="card-summary">${esc(a.summary)}</p>` : ""}
            ${flags.length ? `<div class="card-flags">${flags.join("")}</div>` : ""}
            <div class="card-meta">
              <span class="src">${esc(a.source)}</span>${a.num_outlets > 1 ? `<span>·</span><span title="${esc(allSources(a).join(", "))}" style="white-space:nowrap">${a.num_outlets} medios</span>` : ""}<span>·</span><span style="white-space:nowrap">${esc(shortDate(a))}</span>
              <span class="score" title="Relevancia ${a.score}"><span class="score-bar"><i style="width:${scorePct}%"></i></span>${a.score}</span>
            </div>
          </div>
        </a>
        <button class="card-check" type="button" aria-pressed="${selected}" aria-label="Seleccionar noticia">
          <svg viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>
        </button>
      </article>`;
  }

  function renderFooter() {
    const d = state.digest;
    const where = IS_DESKTOP ? "App de escritorio" : (IS_STANDALONE ? "App web" : "Versión web");
    els.footer.innerHTML = `ac2ality · ${where}${d ? ` · ${d.total_feeds || ""} fuentes · ventana de ${d.window_hours || 12} h` : ""} · <button class="link-btn" type="button" data-action="help">Ayuda</button>`;
  }

  function renderWelcome() {
    state.digest = null;
    els.stats.innerHTML = "";
    els.tabs.innerHTML = "";
    els.status.textContent = "";
    els.content.innerHTML = `
      <div class="welcome">
        <div class="brand-logo">ac<span>2</span>ality</div>
        <h3>Bienvenida al digest de noticias</h3>
        <p>${CAN_REFRESH
          ? "Vamos a revisar ahora las fuentes de noticias para preparar tu primer digest. Tarda alrededor de medio minuto y podrás ver el progreso en todo momento."
          : "Todavía no hay noticias publicadas. En cuanto se genere el siguiente digest aparecerá aquí automáticamente."}</p>
        <button class="btn btn-primary" type="button" data-action="refresh">${CAN_REFRESH ? "Cargar noticias" : "Comprobar de nuevo"}</button>
      </div>`;
  }

  function renderError(error) {
    els.content.innerHTML = `
      <div class="empty">
        <div class="empty-icon">📡</div>
        <h3>No hemos podido cargar las noticias</h3>
        <p>${IS_DESKTOP ? "Comprueba la conexión a internet y vuelve a intentarlo." : "Parece que no hay conexión. Cuando vuelva, pulsa reintentar."}</p>
        <p style="margin-top:8px;font-size:12.5px;color:var(--faint)">${esc(error?.message || error)}</p>
        <button class="btn btn-primary" type="button" data-action="refresh">Reintentar</button>
      </div>`;
  }

  // ── Frescura ──────────────────────────────────────────────────────────────
  function digestAgeMinutes() {
    const at = Date.parse(state.digest?.generated_at || "");
    return Number.isNaN(at) ? Infinity : (Date.now() - at) / 60000;
  }

  function updateFreshness() {
    const el = els.freshness;
    el.classList.remove("fresh", "aging", "stale");
    if (state.job?.running) {
      els.freshnessText.textContent = "Actualizando noticias…";
      el.classList.add("aging");
      return;
    }
    if (!state.digest) { els.freshnessText.textContent = "Sin noticias todavía"; el.classList.add("stale"); return; }
    const age = digestAgeMinutes();
    const at = new Date(state.digest.generated_at);
    el.classList.add(age < 180 ? "fresh" : age < 480 ? "aging" : "stale");
    els.freshnessText.textContent = `Actualizado ${relativeTime(at)} · ${at.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" })}`;
  }

  // ── Selección ─────────────────────────────────────────────────────────────
  function toggleSelected(id) {
    state.selected.has(id) ? state.selected.delete(id) : state.selected.add(id);
    const card = els.content.querySelector(`.card[data-id="${CSS.escape(id)}"]`);
    if (card) {
      const on = state.selected.has(id);
      card.classList.toggle("selected", on);
      card.querySelector(".card-check")?.setAttribute("aria-pressed", String(on));
    }
    renderSelection();
    renderStatus();
  }

  function renderSelection() {
    const n = state.selected.size;
    els.actionBar.classList.toggle("visible", n > 0);
    document.body.classList.toggle("has-selection", n > 0);
    els.selectedCount.textContent = n;
    els.selectedLabel.textContent = n === 1 ? "seleccionada" : "seleccionadas";
  }

  function selectVisible() {
    const all = state.filtered.every((a) => state.selected.has(a.id));
    state.filtered.forEach((a) => (all ? state.selected.delete(a.id) : state.selected.add(a.id)));
    renderContent();
    renderSelection();
    renderStatus();
  }

  function clearSelection() {
    state.selected.clear();
    renderContent();
    renderSelection();
    renderStatus();
  }

  const selectedArticles = () => state.all.filter((a) => state.selected.has(a.id));

  // ── Exportar / guardar ───────────────────────────────────────────────────
  function toMarkdown(list, title = "Selección curada de noticias — AC2ALITY") {
    const now = new Date();
    const header = `# ${title}\n\n${plural(list.length, "noticia", "noticias")} · exportado el ${now.toLocaleString("es-ES")}\n`;
    const body = list.map((a, i) => [
      `## ${i + 1}. ${a.title}`, "",
      `- **Fuente:** ${a.source}`,
      `- **Fecha:** ${a.published_local || "sin fecha"}`,
      `- **Categoría:** ${a.category}`,
      `- **Relevancia:** ${a.score}`,
      a.recommended_format ? `- **Formato recomendado:** ${a.recommended_format}` : null,
      `- **URL:** ${a.url}`, "",
      a.summary ? `${a.summary}\n` : null,
    ].filter((line) => line !== null).join("\n")).join("\n---\n\n");
    return `${header}\n${body}`;
  }

  function toPlainText(list) {
    return list.map((a, i) => `${i + 1}. ${a.title}\n${a.source} · ${a.published_local || "sin fecha"} · ${a.category}\n${a.url}`).join("\n\n");
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      const area = document.createElement("textarea");
      area.value = text; area.style.position = "fixed"; area.style.opacity = "0";
      document.body.appendChild(area); area.select();
      const ok = document.execCommand("copy");
      area.remove();
      return ok;
    }
  }

  async function saveFile(filename, content, mime) {
    if (IS_DESKTOP) {
      try {
        const result = await api("/api/export", { method: "POST", body: JSON.stringify({ filename, content }) });
        showToast(`Guardado en Descargas: ${result.path.split(/[\\/]/).pop()}`, 3600);
      } catch (error) {
        showToast(`No se pudo guardar el archivo (${error.message})`);
      }
      return;
    }
    const blob = new Blob([content], { type: `${mime};charset=utf-8` });
    const file = new File([blob], filename, { type: mime });
    if (IS_IOS) {
      // Safari no comparte .md ni .json con su tipo propio: se prueba también como texto.
      const shareable = [file, new File([blob], filename, { type: "text/plain" }),
        new File([blob], `${filename}.txt`, { type: "text/plain" })].find((f) => navigator.canShare?.({ files: [f] }));
      if (shareable) {
        try { await navigator.share({ files: [shareable], title: filename }); return; } catch (e) { if (e.name === "AbortError") return; }
      }
    }
    const url = URL.createObjectURL(blob);
    const link = Object.assign(document.createElement("a"), { href: url, download: filename });
    document.body.appendChild(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1500);
    showToast("Archivo descargado");
  }

  const stamp = () => new Date().toISOString().slice(0, 10);

  async function exportSelection(kind) {
    const list = selectedArticles();
    if (!list.length) return;
    if (kind === "copy") {
      showToast((await copyText(toPlainText(list))) ? `${plural(list.length, "noticia copiada", "noticias copiadas")}` : "No se pudo copiar");
    } else if (kind === "md") {
      await saveFile(`ac2ality-curacion-${stamp()}.md`, toMarkdown(list), "text/markdown");
    } else if (kind === "json") {
      const payload = { project: "ac2ality-curated-selection", exported_at: new Date().toISOString(), total_articles: list.length, articles: list };
      await saveFile(`ac2ality-curacion-${stamp()}.json`, JSON.stringify(payload, null, 2), "application/json");
    } else if (kind === "save") {
      const saved = storage.get(KEYS.saved, []);
      const byId = new Map(saved.map((a) => [a.id, a]));
      list.forEach((a) => byId.set(a.id, { ...a, saved_at: new Date().toISOString() }));
      storage.set(KEYS.saved, [...byId.values()]);
      updateSavedBadge();
      showToast(`${plural(list.length, "noticia guardada", "noticias guardadas")} · ábrelas desde el marcador`);
      clearSelection();
    }
  }

  function updateSavedBadge() {
    const n = storage.get(KEYS.saved, []).length;
    els.savedBadge.hidden = !n;
    els.savedBadge.textContent = n > 99 ? "99+" : n;
  }

  // ── Panel lateral ─────────────────────────────────────────────────────────
  function openDrawer(kind, id) {
    document.querySelector(".drawer").classList.remove("drawer-wide");
    cfg.draft = null;
    els.drawerOverlay.hidden = false;
    els.drawerBody.scrollTop = 0;
    if (kind === "story") renderStoryDrawer(id);
    else if (kind === "saved") renderSavedDrawer();
    else if (kind === "sources") renderSourcesDrawer();
    else renderHelpDrawer();
  }
  function closeDrawer(force = false) {
    if (force !== true && cfgDirty() && !confirm("Tienes cambios sin guardar. ¿Cerrar y descartarlos?")) return;
    cfg.draft = null;
    document.querySelector(".drawer").classList.remove("drawer-wide");
    els.drawerOverlay.hidden = true;
  }

  function renderSavedDrawer() {
    const saved = storage.get(KEYS.saved, []).sort((a, b) => String(b.saved_at).localeCompare(String(a.saved_at)));
    els.drawerTitle.textContent = `Guardadas (${saved.length})`;
    els.drawerBody.innerHTML = saved.length ? `
      <div class="drawer-actions" style="margin:0 0 8px">
        <button class="btn btn-ghost" type="button" data-action="saved-copy">Copiar todo</button>
        <button class="btn btn-ghost" type="button" data-action="saved-md">Markdown</button>
        <button class="btn btn-ghost" type="button" data-action="saved-clear" style="color:var(--danger)">Vaciar</button>
      </div>
      ${saved.map((a) => `
        <div class="saved-item">
          <a href="${esc(a.url)}" target="_blank" rel="noopener noreferrer">
            <strong>${esc(a.title)}</strong>
            <small>${esc(a.source)} · ${esc(a.category)} · guardada ${esc(a.saved_at ? relativeTime(new Date(a.saved_at)) : "")}</small>
          </a>
          <button type="button" data-action="saved-remove" data-id="${esc(a.id)}" aria-label="Quitar">✕</button>
        </div>`).join("")}`
      : `<div class="tip">Aún no has guardado noticias. Marca el círculo de cualquier tarjeta y pulsa <strong>Guardar</strong>: quedarán aquí aunque el digest se actualice.</div>`;
  }

  /** Desglose de una noticia: la portada, las versiones distintas y los medios que la repiten. */
  function renderStoryDrawer(id) {
    const a = state.all.find((x) => x.id === id);
    if (!a) return closeDrawer();
    const hour = (x) => (x.published_iso ? new Date(x.published_iso).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" }) : "");
    const links = (list) => list.map((o) => `<a href="${esc(o.url)}" target="_blank" rel="noopener noreferrer" title="${esc(o.title)}">${esc(o.name)}</a>`).join(", ");
    const img = (src, cls) => (src ? `<img class="${cls}" src="${esc(src)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.remove()">` : "");
    els.drawerTitle.textContent = a.num_outlets > 1 ? `En ${a.num_outlets} medios` : "Noticia";
    els.drawerBody.innerHTML = `
      <div class="story-main" style="--c:${colorFor(a.category)}">
        ${img(a.image, "story-img")}
        <span class="story-tag">${esc(a.category)}</span>
        <h3 class="story-title">${esc(a.title)}</h3>
        ${a.summary ? `<p class="story-summary">${esc(a.summary)}</p>` : ""}
        <div class="story-meta">${esc(a.source)} · ${esc(hour(a))}${a.first_outlet && a.num_outlets > 1 ? ` · primero en publicarla: <strong>${esc(a.first_outlet)}</strong>` : ""}</div>
        ${a.trend ? `<div class="story-trend">🔥 Tendencia en Google: <strong>${esc(a.trend.term)}</strong> · ${esc(a.trend.traffic_label)} búsquedas</div>` : ""}
        <a class="btn btn-primary story-open" href="${esc(a.url)}" target="_blank" rel="noopener noreferrer">Leer la noticia</a>
      </div>
      ${a.versions.length ? `
        <div class="drawer-section"><h3>Otras versiones (${a.versions.length})</h3>
          ${a.versions.map((v) => `
            <a class="version" href="${esc(v.url)}" target="_blank" rel="noopener noreferrer">
              ${img(v.image, "version-img")}
              <div class="version-body">
                <small><strong>${esc(v.name)}</strong> · ${esc(hour(v))} · se parece un ${Number(v.similarity) || 0}%</small>
                <strong class="version-title">${esc(v.title)}</strong>
                ${v.summary ? `<span class="version-summary">${esc(v.summary)}</span>` : ""}
              </div>
            </a>`).join("")}
        </div>` : ""}
      ${a.repeated_in.length ? `<div class="drawer-section"><h3>Publicada casi igual en (${a.repeated_in.length})</h3><p class="story-links">${links(a.repeated_in)}</p></div>` : ""}
      ${a.more_outlets.length ? `<div class="drawer-section"><h3>También en (${a.more_outlets.length})</h3><p class="story-links">${links(a.more_outlets)}</p></div>` : ""}
      ${a.num_outlets <= 1 ? `<div class="tip">Solo la ha publicado este medio.</div>` : ""}`;
  }

  function renderSourcesDrawer() {
    const d = state.digest;
    els.drawerTitle.textContent = "Estado de las fuentes";
    if (!d) { els.drawerBody.innerHTML = `<div class="tip">Todavía no hay digest.</div>`; return; }
    const counts = new Map();
    state.all.flatMap(allSources).forEach((name) => counts.set(name, (counts.get(name) || 0) + 1));
    const rows = (d.sources || d.source_summary || []).map((s) => ({ name: s.name, n: counts.get(s.name) || 0, error: s.error }));
    rows.sort((a, b) => b.n - a.n || a.name.localeCompare(b.name, "es"));
    const withNews = rows.filter((r) => r.n), without = rows.filter((r) => !r.n);
    const row = (r) => `
      <div class="source-row">
        <div class="name">${esc(r.name)}${r.error ? `<span class="warn-text">⚠ ${esc(r.error)}</span>` : ""}</div>
        <span class="n">${r.n}</span>
      </div>`;
    els.drawerBody.innerHTML = `
      <div class="tip">Generado el <strong>${esc(new Date(d.generated_at).toLocaleString("es-ES"))}</strong>. Se revisan ${d.total_feeds || rows.length} fuentes y se guardan las noticias de las últimas ${d.window_hours || 12} horas (${d.total_articles_raw || "—"} encontradas, ${d.total_articles || state.all.length} tras quitar duplicados).</div>
      <div class="drawer-section"><h3>Con noticias (${withNews.length})</h3>${withNews.map(row).join("")}</div>
      ${without.length ? `<div class="drawer-section"><h3>Sin noticias relevantes ahora (${without.length})</h3>${without.map(row).join("")}</div>` : ""}`;
  }

  function renderHelpDrawer() {
    els.drawerTitle.textContent = "Ayuda";
    const install = IS_DESKTOP ? "" : `
      <div class="drawer-section">
        <h3>Instalar en el iPad o el iPhone</h3>
        <div class="tip">${IS_STANDALONE ? "✅ Ya la estás usando como app." :
          "Abre esta página en <strong>Safari</strong>, pulsa <strong>Compartir</strong> (el cuadrado con la flecha) y elige <strong>Añadir a pantalla de inicio</strong>. Tendrás el icono de ac2ality y se abrirá a pantalla completa. Sin conexión podrás leer las últimas noticias cargadas."}</div>
      </div>`;
    els.drawerBody.innerHTML = `
      ${install}
      <div class="drawer-section">
        <h3>Actualizar noticias</h3>
        <div class="tip">${CAN_REFRESH
          ? "Pulsa <strong>Actualizar</strong> arriba a la derecha. Verás cómo se consulta cada fuente en directo; puedes seguir leyendo mientras tanto. Si abres la app y las noticias tienen más de 2 horas, se actualizan solas."
          : "Las noticias se generan automáticamente varias veces al día. Pulsa <strong>Actualizar</strong> para traer la última versión publicada."}</div>
      </div>
      <div class="drawer-section">
        <h3>Seleccionar y exportar</h3>
        <div class="tip">Toca el círculo de una tarjeta para seleccionarla. Abajo aparecerán las opciones: <strong>Copiar</strong>, <strong>Guardar</strong> (para consultarlas luego desde el marcador), <strong>Markdown</strong> o <strong>JSON</strong>.</div>
      </div>
      <div class="drawer-section">
        <h3>Atajos de teclado</h3>
        <div class="tip"><strong>/</strong> buscar · <strong>R</strong> actualizar · <strong>Esc</strong> cerrar o quitar selección</div>
      </div>`;
  }


  // ── Configuración: palabras clave y medios ──────────────────────────────────
  // Se edita un borrador; nada cambia hasta pulsar Guardar. Cada guardado deja una copia
  // de la configuración anterior y siempre se puede volver a la original.
  const cfg = { payload: null, draft: null, saved: "", tab: "palabras", list: "", byUse: false, test: null, testing: false, errors: [], busy: false };
  const cfgDirty = () => cfg.draft && JSON.stringify(cfg.draft) !== cfg.saved;

  async function openConfig() {
    els.drawerOverlay.hidden = false;
    document.querySelector(".drawer").classList.add("drawer-wide");
    els.drawerTitle.textContent = "Palabras clave y medios";
    els.drawerBody.innerHTML = `<div class="tip">Cargando…</div>`;
    try {
      cfg.payload = await api("/api/config");
      if (cfg.payload.ok === false) throw new Error((cfg.payload.errors || []).join(" "));
      cfg.draft = JSON.parse(JSON.stringify(cfg.payload.config));
      cfg.saved = JSON.stringify(cfg.draft);
      if (!cfg.list || (cfg.list.startsWith("sec:") && !cfg.draft.secciones[cfg.list.slice(4)])) cfg.list = `sec:${draftSections()[0]}`;
      cfg.errors = []; cfg.test = null;
      renderConfig();
    } catch (err) {
      els.drawerBody.innerHTML = `<div class="tip">No se ha podido abrir la configuración: ${esc(err.message)}</div>`;
    }
  }

  function hitsOf(term) {
    const h = state.digest?.keyword_hits;
    return h && term in h ? h[term] : null;
  }

  function termChips(terms, path) {
    const list = cfg.byUse ? [...terms].sort((a, b) => (hitsOf(a) ?? -1) - (hitsOf(b) ?? -1)) : terms;
    return `<div class="chips">${list.map((t) => {
      const n = hitsOf(t);
      return `<span class="chip${n === 0 ? " zero" : ""}" title="${n === null ? "Sin datos: se contará en la próxima actualización" : `Aparece en ${n} artículos`}">
        <button type="button" class="chip-text" data-action="cfg-edit" data-path="${path}" data-term="${esc(t)}">${esc(t)}</button>
        <b>${n === null ? "–" : n}</b>
        <button type="button" class="chip-del" data-action="cfg-del" data-path="${path}" data-term="${esc(t)}" aria-label="Quitar ${esc(t)}">✕</button>
      </span>`;
    }).join("") || `<span class="muted">Sin palabras</span>`}</div>
    <form class="chip-add" data-path="${path}">
      <input type="text" placeholder="Añadir palabras (separadas por comas)" aria-label="Añadir palabras">
      <button class="btn btn-ghost" type="submit">Añadir</button>
    </form>`;
  }

  function getList(path) {
    const [kind, name, group] = path.split("|");
    return kind === "sec" ? cfg.draft.secciones[name][group] : cfg.draft.listas[name];
  }

  function renderConfigWords() {
    const p = cfg.payload;
    if (cfg.list.startsWith("sec:") && !cfg.draft.secciones[cfg.list.slice(4)]) cfg.list = `sec:${draftSections()[0]}`;
    const [kind, name] = cfg.list.split(":");
    const options = `
      <optgroup label="Secciones">${draftSections().map((s) => `<option value="sec:${esc(s)}"${cfg.list === `sec:${s}` ? " selected" : ""}>${esc(sectionLabel(s))}</option>`).join("")}</optgroup>
      <optgroup label="Otras listas">${Object.entries(p.listas).map(([k, label]) => `<option value="lst:${k}"${cfg.list === `lst:${k}` ? " selected" : ""}>${esc(label)}</option>`).join("")}</optgroup>`;
    const analysed = state.digest?.keyword_hits ? `El número de cada palabra es en cuántos de los ${state.digest.total_articles_raw} artículos de la última actualización aparece. Las que están a 0 seguramente sobran.` : "Los números aparecerán después de la próxima actualización.";
    let body;
    if (kind === "sec") {
      const g = cfg.draft.secciones[name];
      body = `
        <div class="drawer-section"><h3>Fuertes (${g.fuertes.length})</h3><p class="cfg-help">Bastan por sí solas para meter la noticia en la sección.</p>${termChips(g.fuertes, `sec|${name}|fuertes`)}</div>
        <div class="drawer-section"><h3>De apoyo (${g.apoyo.length})</h3><p class="cfg-help">Más ambiguas: hacen falta varias a la vez.</p>${termChips(g.apoyo, `sec|${name}|apoyo`)}</div>`;
    } else {
      body = `<div class="drawer-section"><h3>${esc(p.listas[name])} (${cfg.draft.listas[name].length})</h3>${termChips(cfg.draft.listas[name], `lst|${name}`)}</div>`;
    }
    return `
      <div class="cfg-row">
        <select id="cfg-list" aria-label="Lista de palabras">${options}</select>
        <label class="cfg-check"><input type="checkbox" id="cfg-byuse"${cfg.byUse ? " checked" : ""}> Ordenar por uso</label>
      </div>
      <div class="tip">${analysed} Pincha una palabra para cambiarla. Da igual escribir tildes o mayúsculas; <strong>asesin*</strong> busca cualquier palabra que empiece así.</div>
      ${body}`;
  }

  function sectionSelect(value, attrs) {
    return `<select ${attrs}><option value="">Sin sección fija</option>${draftSections().map((s) => `<option value="${esc(s)}"${s === value ? " selected" : ""}>${esc(sectionLabel(s))}</option>`).join("")}</select>`;
  }
  function weightSelect(value, attrs) {
    return `<select ${attrs} title="Peso del medio">${[0, 1, 2, 3, 4, 5].map((n) => `<option value="${n}"${n === Number(value) ? " selected" : ""}>Peso ${n}</option>`).join("")}</select>`;
  }

  function renderConfigSources() {
    const counts = new Map((state.digest?.sources || []).map((s) => [s.name, s]));
    const t = cfg.test;
    const result = cfg.testing ? `<div class="tip">Probando… puede tardar unos segundos.</div>` : !t ? "" : !t.ok
      ? `<div class="tip cfg-bad">✕ ${esc(t.error || "No funciona")}</div>`
      : `<div class="tip cfg-good">
          <strong>✓ Funciona.</strong> ${t.recent} noticias en las últimas 12 horas; ${t.useful} pasan los filtros y ${t.with_section} encajan en alguna sección.
          ${t.via === "google news" ? "<br>No tiene RSS propio: se leerá a través de Google News." : t.via === "rss de la web" ? "<br>He encontrado su RSS en la web." : ""}
          <ul class="cfg-examples">${t.examples.map((e) => `<li>${esc(e)}</li>`).join("")}</ul>
          <div class="cfg-row">
            <input type="text" id="cfg-new-name" value="${esc(t.suggested_name)}" aria-label="Nombre del medio" placeholder="Nombre">
            ${sectionSelect("", 'id="cfg-new-section"')}
            ${weightSelect(3, 'id="cfg-new-weight"')}
            <button class="btn btn-primary" type="button" data-action="cfg-add-source">Añadir</button>
          </div>
        </div>`;
    return `
      <div class="drawer-section"><h3>Añadir un medio</h3>
        <form class="cfg-row" id="cfg-test-form">
          <input type="text" id="cfg-test-url" placeholder="Pega su RSS o su web (ej. meneame.net)" aria-label="RSS o web del medio" value="${esc(cfg.testUrl || "")}">
          <button class="btn btn-ghost" type="submit"${cfg.testing ? " disabled" : ""}>Probar</button>
        </form>
        ${result}
      </div>
      <div class="drawer-section"><h3>Medios (${cfg.draft.medios.length})</h3>
        <p class="cfg-help">La sección fija suma puntos para esa sección. El peso (0 a 5) decide qué medio da el titular cuando varios publican lo mismo. El número es cuántas noticias aporta a la portada.</p>
        ${cfg.draft.medios.map((m, i) => {
          const s = counts.get(m.nombre);
          return `<div class="cfg-source">
            <div class="cfg-source-name"><strong>${esc(m.nombre)}</strong><small>${esc(m.url.includes("news.google.com") ? "vía Google News" : new URL(m.url).hostname)}${s?.error ? ` · <span class="warn-text">⚠ ${esc(s.error)}</span>` : ""}</small></div>
            <span class="n" title="Noticias en la portada">${s ? s.count : "–"}</span>
            ${sectionSelect(m.seccion, `data-cfg-source="${i}" data-field="seccion"`)}
            ${weightSelect(m.peso, `data-cfg-source="${i}" data-field="peso"`)}
            <button type="button" class="chip-del" data-action="cfg-del-source" data-index="${i}" aria-label="Quitar ${esc(m.nombre)}">✕</button>
          </div>`;
        }).join("")}
      </div>`;
  }

  function renderConfigSections() {
    const inPortada = new Map();
    state.all.forEach((a) => inPortada.set(a.category, (inPortada.get(a.category) || 0) + 1));
    const names = draftSections();
    return `
      <div class="tip">Cada noticia va a la sección cuyas palabras clave encajan mejor. Si quitas una sección, sus noticias pasan a otra o, si no encajan en ninguna, salen de la portada (salvo que las publiquen 5 medios o más, que van a «${esc(sectionLabel(cfg.payload.fallback || "LO MÁS COMENTADO"))}»).</div>
      <div class="drawer-section"><h3>Nueva sección</h3>
        <form class="cfg-row" id="cfg-new-section-form">
          <input type="text" id="cfg-sec-name" placeholder="Nombre (ej. Moda y belleza)" aria-label="Nombre de la sección" maxlength="40">
          <input type="text" id="cfg-sec-words" placeholder="Palabras fuertes, separadas por comas" aria-label="Palabras fuertes">
          <button class="btn btn-ghost" type="submit">Crear</button>
        </form>
      </div>
      <div class="drawer-section"><h3>Secciones (${names.length})</h3>
        <p class="cfg-help">Los puntos extra suben todas las noticias de la sección en la portada. El número es cuántas noticias tiene ahora en la portada.</p>
        ${names.map((n) => {
          const g = cfg.draft.secciones[n];
          return `<div class="cfg-source" style="--c:${colorFor(n)}">
            <span class="cfg-dot"></span>
            <div class="cfg-source-name"><strong>${esc(sectionLabel(n))}</strong><small>${g.fuertes.length} palabras fuertes · ${g.apoyo.length} de apoyo</small></div>
            <span class="n" title="Noticias en la portada">${inPortada.get(n) ?? 0}</span>
            <select data-cfg-section="${esc(n)}" title="Puntos extra">${[0, 1, 2, 3, 4, 5, 6, 8, 10].map((x) => `<option value="${x}"${x === Number(g.extra ?? 0) ? " selected" : ""}>+${x} puntos</option>`).join("")}</select>
            <button class="btn btn-ghost btn-sm" type="button" data-action="cfg-sec-words" data-name="${esc(n)}">Palabras</button>
            <button class="btn btn-ghost btn-sm" type="button" data-action="cfg-sec-rename" data-name="${esc(n)}">Renombrar</button>
            <button type="button" class="chip-del" data-action="cfg-sec-del" data-name="${esc(n)}" aria-label="Quitar ${esc(n)}">✕</button>
          </div>`;
        }).join("")}
      </div>`;
  }

  /** Cambia el nombre de una sección en el borrador, también en los medios que la usan. */
  function renameSection(oldName, newName) {
    const entries = Object.entries(cfg.draft.secciones).map(([k, v]) => [k === oldName ? newName : k, v]);
    cfg.draft.secciones = Object.fromEntries(entries);
    cfg.draft.medios.forEach((m) => { if (m.seccion === oldName) m.seccion = newName; });
    if (cfg.list === `sec:${oldName}`) cfg.list = `sec:${newName}`;
  }

  function sectionNameProblem(name, except = "") {
    if (!name) return "Escribe un nombre.";
    if (name.length > 40) return "El nombre es demasiado largo.";
    if (normalize(name) === normalize(cfg.payload.fallback || "LO MÁS COMENTADO")) return "Ese nombre ya lo usa el digest.";
    if (draftSections().some((s) => s !== except && normalize(s) === normalize(name))) return "Ya hay una sección con ese nombre.";
    return "";
  }

  function renderConfigBackups() {
    const b = cfg.payload.backups;
    return `
      <div class="tip">Cada vez que guardas, la configuración anterior se copia en <strong>copias_seguridad/configuracion</strong> (se guardan las 30 últimas). Si algo sale mal, el digest usa la configuración original.</div>
      <div class="drawer-section"><h3>Configuración original</h3>
        <p class="cfg-help">Las palabras y los medios con los que se preparó el digest. Tu configuración actual quedará en las copias.</p>
        <button class="btn btn-ghost" type="button" data-action="cfg-reset" style="color:var(--danger)">Volver a la configuración original</button>
      </div>
      <div class="drawer-section"><h3>Copias anteriores (${b.length})</h3>
        ${b.length ? b.map((name) => {
          const m = name.match(/^(\d{4})-(\d{2})-(\d{2})_(\d{2})(\d{2})(\d{2})/);
          const label = m ? `${m[3]}/${m[2]}/${m[1]} a las ${m[4]}:${m[5]}:${m[6]}` : name;
          return `<div class="source-row"><div class="name">${esc(label)}</div><button class="btn btn-ghost" type="button" data-action="cfg-restore" data-name="${esc(name)}">Restaurar</button></div>`;
        }).join("") : `<p class="cfg-help">Todavía no hay copias: se crean al guardar el primer cambio.</p>`}
      </div>`;
  }

  function renderConfig() {
    if (!cfg.draft) return;
    const scroll = els.drawerBody.scrollTop;
    const status = cfg.payload.status === "original" ? "Configuración original"
      : cfg.payload.status === "personalizada" ? "Configuración personalizada" : `⚠ ${cfg.payload.status}`;
    els.drawerBody.innerHTML = `
      <div class="cfg-tabs" role="tablist">
        ${[["secciones", "Secciones"], ["palabras", "Palabras clave"], ["medios", "Medios"], ["copias", "Copias"]].map(([k, l]) =>
          `<button type="button" class="seg${cfg.tab === k ? " active" : ""}" data-action="cfg-tab" data-tab="${k}">${l}</button>`).join("")}
      </div>
      <p class="cfg-status">${esc(status)}${IS_SERVER ? " · Los cambios que guardes los verá todo el equipo." : ""}</p>
      ${cfg.errors.length ? `<div class="tip cfg-bad"><strong>No se ha guardado:</strong><ul>${cfg.errors.map((e) => `<li>${esc(e)}</li>`).join("")}</ul></div>` : ""}
      ${cfg.tab === "secciones" ? renderConfigSections() : cfg.tab === "palabras" ? renderConfigWords() : cfg.tab === "medios" ? renderConfigSources() : renderConfigBackups()}
      <div class="cfg-bar${cfgDirty() ? " dirty" : ""}">
        <span>${cfgDirty() ? "Tienes cambios sin guardar" : "Sin cambios"}</span>
        <button class="btn btn-ghost" type="button" data-action="cfg-discard"${cfgDirty() ? "" : " disabled"}>Descartar</button>
        <button class="btn btn-primary" type="button" data-action="cfg-save"${cfgDirty() && !cfg.busy ? "" : " disabled"}>Guardar</button>
      </div>`;
    els.drawerBody.scrollTop = scroll;
  }

  async function cfgCall(path, body, okMessage) {
    cfg.busy = true;
    try {
      const res = await api(path, { method: "POST", body: JSON.stringify(body || {}) });
      if (!res.ok) { cfg.errors = res.errors || ["No se ha podido guardar."]; renderConfig(); return false; }
      cfg.errors = [];
      const tab = cfg.tab;
      await openConfig();
      cfg.tab = tab; renderConfig();
      if (confirm(`${okMessage}\n\nSe aplica en la próxima actualización. ¿Actualizar las noticias ahora?`)) { closeDrawer(true); startRefresh(); }
      return true;
    } catch (err) {
      cfg.errors = [`Error: ${err.message}`]; renderConfig(); return false;
    } finally { cfg.busy = false; }
  }

  function addTerms(path, text) {
    const list = getList(path);
    const norm = (t) => normalize(t);
    text.split(",").map((t) => t.trim().toLowerCase()).filter(Boolean).forEach((t) => {
      if (!list.some((x) => norm(x) === norm(t))) list.push(t);
    });
    renderConfig();
  }

  /** Clics de la pestaña de configuración. Devuelve true si lo ha gestionado. */
  async function onConfigAction(kind, el) {
    if (!kind.startsWith("cfg-")) return false;
    if (kind === "cfg-tab") { cfg.tab = el.dataset.tab; els.drawerBody.scrollTop = 0; renderConfig(); }
    else if (kind === "cfg-del") { const l = getList(el.dataset.path); l.splice(l.indexOf(el.dataset.term), 1); renderConfig(); }
    else if (kind === "cfg-edit") {
      const l = getList(el.dataset.path), i = l.indexOf(el.dataset.term);
      const value = prompt("Cambiar la palabra (déjala vacía para quitarla):", el.dataset.term);
      if (value === null) return true;
      if (value.trim()) l[i] = value.trim().toLowerCase(); else l.splice(i, 1);
      renderConfig();
    }
    else if (kind === "cfg-del-source") {
      const m = cfg.draft.medios[Number(el.dataset.index)];
      if (confirm(`¿Quitar ${m.nombre} de los medios?`)) { cfg.draft.medios.splice(Number(el.dataset.index), 1); renderConfig(); }
    }
    else if (kind === "cfg-add-source") {
      const name = $("cfg-new-name").value.trim();
      if (!name) { showToast("Ponle un nombre al medio"); return true; }
      if (cfg.draft.medios.some((m) => m.nombre.toLowerCase() === name.toLowerCase())) { showToast("Ya hay un medio con ese nombre"); return true; }
      if (cfg.draft.medios.some((m) => m.url === cfg.test.feed_url)) { showToast("Ese medio ya está en la lista"); return true; }
      cfg.draft.medios.push({ nombre: name, url: cfg.test.feed_url, seccion: $("cfg-new-section").value, peso: Number($("cfg-new-weight").value) });
      cfg.test = null; cfg.testUrl = "";
      renderConfig();
      showToast(`${name} añadido. Pulsa Guardar para aplicarlo.`);
    }
    else if (kind === "cfg-sec-words") { cfg.list = `sec:${el.dataset.name}`; cfg.tab = "palabras"; els.drawerBody.scrollTop = 0; renderConfig(); }
    else if (kind === "cfg-sec-rename") {
      const value = prompt("Nuevo nombre de la sección:", sectionLabel(el.dataset.name));
      if (value === null) return true;
      const name = value.replace(/\s+/g, " ").trim().toUpperCase();
      const problem = sectionNameProblem(name, el.dataset.name);
      if (problem) { showToast(problem); return true; }
      renameSection(el.dataset.name, name); renderConfig();
    }
    else if (kind === "cfg-sec-del") {
      const n = el.dataset.name;
      if (draftSections().length <= 1) { showToast("Tiene que quedar al menos una sección"); return true; }
      const used = cfg.draft.medios.filter((m) => m.seccion === n).length;
      if (!confirm(`¿Quitar la sección ${sectionLabel(n)}?${used ? `\n\n${used} medios la tienen como sección fija y se quedarán sin ella.` : ""}`)) return true;
      delete cfg.draft.secciones[n];
      cfg.draft.medios.forEach((m) => { if (m.seccion === n) m.seccion = ""; });
      renderConfig();
    }
    else if (kind === "cfg-discard") { cfg.draft = JSON.parse(cfg.saved); cfg.errors = []; renderConfig(); }
    else if (kind === "cfg-save") { await cfgCall("/api/config", { config: cfg.draft }, "Cambios guardados. La configuración anterior queda en las copias."); }
    else if (kind === "cfg-reset") {
      if (confirm("¿Volver a la configuración original? Tu configuración actual quedará guardada en las copias.")) await cfgCall("/api/config/reset", {}, "Has vuelto a la configuración original.");
    }
    else if (kind === "cfg-restore") {
      if (confirm("¿Restaurar esta copia? La configuración actual también quedará guardada en las copias.")) await cfgCall("/api/config/restore", { name: el.dataset.name }, "Copia restaurada.");
    }
    return true;
  }

  function bindConfigEvents() {
    els.drawerBody.addEventListener("submit", async (e) => {
      if (!cfg.draft) return;
      e.preventDefault();
      if (e.target.classList.contains("chip-add")) {
        const input = e.target.querySelector("input");
        addTerms(e.target.dataset.path, input.value);
        els.drawerBody.querySelector(`.chip-add[data-path="${CSS.escape(e.target.dataset.path)}"] input`)?.focus();
      } else if (e.target.id === "cfg-new-section-form") {
        const name = $("cfg-sec-name").value.replace(/\s+/g, " ").trim().toUpperCase();
        const words = $("cfg-sec-words").value.split(",").map((t) => t.trim().toLowerCase()).filter(Boolean);
        const problem = sectionNameProblem(name) || (words.length ? "" : "Añade al menos una palabra fuerte.");
        if (problem) { showToast(problem); return; }
        cfg.draft.secciones[name] = { fuertes: [...new Set(words)], apoyo: [], extra: 3 };
        showToast(`Sección ${sectionLabel(name)} creada. Pulsa Guardar para aplicarla.`);
        renderConfig();
      } else if (e.target.id === "cfg-test-form") {
        cfg.testUrl = $("cfg-test-url").value.trim();
        if (!cfg.testUrl) return;
        cfg.testing = true; cfg.test = null; renderConfig();
        try { cfg.test = await api("/api/config/test-feed", { method: "POST", body: JSON.stringify({ url: cfg.testUrl }) }); }
        catch (err) { cfg.test = { ok: false, error: err.message }; }
        cfg.testing = false; renderConfig();
      }
    });
    els.drawerBody.addEventListener("change", (e) => {
      if (!cfg.draft) return;
      if (e.target.id === "cfg-list") { cfg.list = e.target.value; els.drawerBody.scrollTop = 0; renderConfig(); }
      else if (e.target.id === "cfg-byuse") { cfg.byUse = e.target.checked; renderConfig(); }
      else if (e.target.dataset.cfgSection !== undefined) {
        cfg.draft.secciones[e.target.dataset.cfgSection].extra = Number(e.target.value);
        renderConfig();
      }
      else if (e.target.dataset.cfgSource !== undefined) {
        const m = cfg.draft.medios[Number(e.target.dataset.cfgSource)];
        m[e.target.dataset.field] = e.target.dataset.field === "peso" ? Number(e.target.value) : e.target.value;
        renderConfig();
      }
    });
  }

  // ── Actualización (escritorio y servidor: en directo · web: última publicada) ──
  async function startRefresh() {
    if (!CAN_REFRESH) return refreshWeb();
    if (state.job?.running) { showOverlay(); return; }
    try {
      state.overlayMinimized = false;
      const job = await api("/api/refresh", { method: "POST", body: "{}" });
      attachToJob(job);
    } catch (error) {
      showToast(`No se pudo iniciar la actualización (${error.message})`);
    }
  }

  async function refreshWeb() {
    setRefreshBusy(true, "Comprobando…");
    const before = state.digest?.generated_at;
    const data = await loadDigest({ quiet: true });
    setRefreshBusy(false);
    if (!data) return;
    if (data.generated_at === before) showToast("Ya tienes la última versión publicada");
    else showToast(state.newIds.size ? `${plural(state.newIds.size, "noticia nueva", "noticias nuevas")}` : "Digest actualizado");
  }

  function setRefreshBusy(busy, label) {
    els.refreshBtn.classList.toggle("busy", busy);
    els.refreshBtn.disabled = busy && !CAN_REFRESH;
    els.refreshLabel.textContent = busy ? (label || "Actualizando…") : "Actualizar";
  }

  function attachToJob(job) {
    state.job = job;
    state.jobStartedAt = Date.parse(job.started_at || "") || Date.now();
    buildSourceGrid(job.sources);
    if (!state.overlayMinimized) showOverlay();
    setRefreshBusy(true);
    renderJob(job);
    clearInterval(state.pollTimer);
    state.pollTimer = setInterval(pollJob, IS_SERVER ? 1000 : 300);
  }

  async function pollJob() {
    try {
      const job = await api("/api/status");
      state.job = job;
      if (job.phase === "idle") {              // el servidor se ha reiniciado a mitad
        clearInterval(state.pollTimer);
        setRefreshBusy(false);
        els.miniProgress.hidden = true;
        hideOverlay();
        showToast("La actualización se ha interrumpido. Pulsa Actualizar para repetirla.", 4200);
        return;
      }
      renderJob(job);
      if (!job.running) {
        clearInterval(state.pollTimer);
        await finishJob(job);
      }
    } catch { /* el siguiente sondeo lo reintentará */ }
  }

  function buildSourceGrid(sources) {
    els.sourceGrid.innerHTML = sources.map((s, i) =>
      `<div class="src-pill" data-i="${i}" title="${esc(s.name)}"><i></i><span class="name">${esc(s.name)}</span><span class="n"></span></div>`).join("");
  }

  function renderJob(job) {
    const pct = job.total ? Math.round((job.done / job.total) * 100) : 0;
    const shown = job.phase === "processing" ? 100 : pct;
    const circumference = 326.73;
    els.ringFill.style.strokeDashoffset = String(circumference * (1 - (job.phase === "done" ? 1 : shown / 100)));
    els.ringValue.textContent = `${shown}%`;
    els.ring.classList.toggle("processing", job.phase === "processing");
    els.ring.classList.toggle("done", job.phase === "done");
    els.ring.classList.toggle("error", job.phase === "error");

    const elapsed = Math.max(0, Math.round((Date.now() - state.jobStartedAt) / 1000));
    els.rcSources.textContent = `${job.done}/${job.total}`;
    els.rcArticles.textContent = job.phase === "done" ? job.total_articles : job.articles_so_far;
    els.rcTime.textContent = `${elapsed} s`;
    els.rcArticles.nextElementSibling.textContent = job.phase === "done" ? "noticias en el digest" : "noticias halladas";

    const loading = job.sources.filter((s) => s.state === "loading").map((s) => s.name);
    if (job.phase === "fetching") {
      els.refreshTitle.textContent = "Buscando noticias";
      els.refreshSub.textContent = loading.length ? `Consultando ${loading.slice(0, 2).join(", ")}${loading.length > 2 ? ` y ${loading.length - 2} más` : ""}…` : "Conectando con las fuentes…";
    } else if (job.phase === "processing") {
      els.refreshTitle.textContent = "Ordenando el digest";
      els.refreshSub.textContent = "Clasificando por categorías y quitando duplicados…";
    } else if (job.phase === "done") {
      els.refreshTitle.textContent = "¡Noticias listas!";
      els.refreshSub.textContent = `${plural(job.total_articles, "noticia", "noticias")} en ${elapsed} s${job.sources_with_errors ? ` · ${job.sources_with_errors} fuentes con aviso` : ""}`;
    } else if (job.phase === "error") {
      els.refreshTitle.textContent = "No se pudo completar";
      els.refreshSub.textContent = job.error || "Revisa la conexión a internet e inténtalo de nuevo.";
    }

    const order = ["fetch", "process", "done"];
    const current = { fetching: 0, processing: 1, done: 3, error: -1 }[job.phase] ?? 0;
    els.steps.querySelectorAll("li").forEach((li) => {
      const i = order.indexOf(li.dataset.step);
      li.classList.toggle("done", i < current);
      li.classList.toggle("active", i === current);
    });

    job.sources.forEach((s, i) => {
      const pill = els.sourceGrid.children[i];
      if (!pill) return;
      const cls = s.state === "done" && !s.count ? "empty" : s.state;
      if (pill.dataset.state !== cls) {
        pill.className = `src-pill ${cls}`;
        pill.dataset.state = cls;
        pill.querySelector(".n").textContent = s.state === "done" || s.state === "warning" ? (s.count || (s.state === "warning" ? "!" : "0")) : "";
        if (s.error) pill.title = `${s.name}: ${s.error}`;
      }
    });

    els.miniFill.style.width = `${shown}%`;
    els.miniText.textContent = job.phase === "processing" ? "Ordenando…" : `${job.done}/${job.total} fuentes · ${job.articles_so_far} noticias`;
    els.miniProgress.hidden = !(job.running && state.overlayMinimized);
    els.refreshCloseBtn.hidden = job.running;
    els.minimizeBtn.hidden = !job.running;
    els.refreshCloseBtn.textContent = job.phase === "error" ? "Cerrar" : "Ver noticias";
    updateFreshness();
  }

  async function finishJob(job) {
    setRefreshBusy(false);
    els.miniProgress.hidden = true;
    if (job.phase === "done") {
      await loadDigest({ quiet: true });
      const nuevos = state.newIds.size;
      showToast(nuevos ? `✓ ${plural(nuevos, "noticia nueva", "noticias nuevas")}` : "✓ Digest actualizado", 3200);
      if (!els.overlay.hidden) setTimeout(() => { if (!state.job?.running) hideOverlay(); }, 1800);
    } else {
      showOverlay();
    }
    updateFreshness();
  }

  function showOverlay() {
    state.overlayMinimized = false;
    els.overlay.hidden = false;
    els.miniProgress.hidden = true;
  }
  function hideOverlay() { els.overlay.hidden = true; }
  function minimizeOverlay() {
    state.overlayMinimized = true;
    hideOverlay();
    if (state.job?.running) els.miniProgress.hidden = false;
  }

  // ── Tema y vista ──────────────────────────────────────────────────────────
  function applyTheme(theme) {
    if (theme) document.documentElement.dataset.theme = theme;
    else delete document.documentElement.dataset.theme;
  }
  function toggleTheme() {
    const current = document.documentElement.dataset.theme
      || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    const next = current === "dark" ? "light" : "dark";
    applyTheme(next);
    storage.set(KEYS.theme, next);
  }
  function setView(view) {
    document.body.classList.toggle("view-list", view === "list");
    document.querySelectorAll("[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    storage.set(KEYS.view, view);
  }

  // ── Eventos ───────────────────────────────────────────────────────────────
  function bindEvents() {
    els.refreshBtn.addEventListener("click", startRefresh);
    els.themeBtn.addEventListener("click", toggleTheme);
    els.savedBtn.addEventListener("click", () => openDrawer("saved"));
    els.freshness.addEventListener("click", () => (state.job?.running ? showOverlay() : openDrawer("sources")));
    els.miniProgress.addEventListener("click", showOverlay);
    els.minimizeBtn.addEventListener("click", minimizeOverlay);
    els.refreshCloseBtn.addEventListener("click", hideOverlay);
    els.drawerClose.addEventListener("click", () => closeDrawer());
    els.drawerOverlay.addEventListener("click", (e) => { if (e.target === els.drawerOverlay) closeDrawer(); });
    els.overlay.addEventListener("click", (e) => { if (e.target === els.overlay) (state.job?.running ? minimizeOverlay() : hideOverlay()); });

    let searchTimer;
    els.search.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { state.filters.query = els.search.value; renderAll(); }, 120);
    });
    els.sort.addEventListener("change", () => { state.filters.sort = els.sort.value; renderAll(); });
    els.source.addEventListener("change", () => { state.filters.source = els.source.value; renderAll(); });
    document.querySelectorAll("[data-sensitive]").forEach((btn) => btn.addEventListener("click", () => setSensitive(btn.dataset.sensitive)));
    document.querySelectorAll("[data-view]").forEach((btn) => btn.addEventListener("click", () => setView(btn.dataset.view)));
    els.tabs.addEventListener("click", (e) => {
      const tab = e.target.closest(".tab");
      if (!tab) return;
      state.filters.category = tab.dataset.category;
      renderAll();
      tab.scrollIntoView({ inline: "center", block: "nearest", behavior: "smooth" });
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
    els.selectAll.addEventListener("click", selectVisible);
    els.clearFilters.addEventListener("click", clearFilters);

    $("copy-btn").addEventListener("click", () => exportSelection("copy"));
    $("save-btn").addEventListener("click", () => exportSelection("save"));
    $("md-btn").addEventListener("click", () => exportSelection("md"));
    $("json-btn").addEventListener("click", () => exportSelection("json"));
    $("deselect-btn").addEventListener("click", clearSelection);

    document.addEventListener("click", onDocumentClick);
    bindConfigEvents();
    els.content.addEventListener("submit", (e) => {
      if (e.target.id !== "trend-search") return;
      e.preventDefault();
      openTrend($("trend-search-input").value);
    });
    els.content.addEventListener("change", (e) => {
      if (e.target.id === "trend-hours") trendUi.hours = Number(e.target.value);
      else if (e.target.id === "trend-geo") trendUi.geo = e.target.value;
      else return;
      saveTrendPrefs();
      renderAll();
    });
    document.addEventListener("keydown", onKey);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) updateFreshness(); });
  }

  function setSensitive(value) {
    state.filters.sensitive = value;
    document.querySelectorAll("[data-sensitive]").forEach((b) => b.classList.toggle("active", b.dataset.sensitive === value));
    renderAll();
  }

  function clearFilters() {
    state.filters = { ...state.filters, category: "", source: "", sensitive: "", query: "" };
    els.search.value = "";
    els.source.value = "";
    setSensitive("");
  }

  async function onDocumentClick(e) {
    const check = e.target.closest(".card-check");
    if (check) { e.preventDefault(); toggleSelected(check.closest(".card").dataset.id); return; }

    // Pinchar una tarjeta abre su desglose; desde ahí se va a cada medio.
    const cardLink = e.target.closest(".card-link");
    if (cardLink && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
      e.preventDefault();
      return openDrawer("story", cardLink.closest(".card").dataset.id);
    }

    const action = e.target.closest("[data-action]");
    if (action) {
      const kind = action.dataset.action;
      if (kind === "config") return openConfig();
      if (kind === "open-story") return openDrawer("story", action.dataset.id);
      if (kind === "open-trend") return openTrend(action.dataset.term);
      if (kind === "show-trends") { state.filters.category = TRENDS_TAB; renderAll(); window.scrollTo({ top: 0, behavior: "smooth" }); return; }
      if (await onConfigAction(kind, action)) return;
      if (kind === "refresh") return startRefresh();
      if (kind === "clear-filters") return clearFilters();
      if (kind === "sources") return openDrawer("sources");
      if (kind === "help") return openDrawer("help");
      if (kind === "sensitive") return setSensitive(state.filters.sensitive === "yes" ? "" : "yes");
      if (kind === "saved-remove") {
        storage.set(KEYS.saved, storage.get(KEYS.saved, []).filter((a) => a.id !== action.dataset.id));
        updateSavedBadge(); return renderSavedDrawer();
      }
      if (kind === "saved-copy") return showToast((await copyText(toPlainText(storage.get(KEYS.saved, [])))) ? "Guardadas copiadas" : "No se pudo copiar");
      if (kind === "saved-md") return saveFile(`ac2ality-guardadas-${stamp()}.md`, toMarkdown(storage.get(KEYS.saved, []), "Noticias guardadas — AC2ALITY"), "text/markdown");
      if (kind === "saved-clear") {
        if (confirm("¿Vaciar todas las noticias guardadas?")) { storage.set(KEYS.saved, []); updateSavedBadge(); renderSavedDrawer(); }
        return;
      }
    }

    // En la app de escritorio los enlaces se abren en el navegador del sistema.
    const link = e.target.closest('a[href^="http"]');
    if (link && IS_DESKTOP) {
      e.preventDefault();
      api("/api/open", { method: "POST", body: JSON.stringify({ url: link.href }) }).catch(() => window.open(link.href, "_blank"));
    }
  }

  function onKey(e) {
    const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || "");
    if (e.key === "Escape") {
      if (!els.drawerOverlay.hidden) return closeDrawer();
      if (!els.overlay.hidden) return state.job?.running ? minimizeOverlay() : hideOverlay();
      if (typing && els.search.value) { els.search.value = ""; state.filters.query = ""; return renderAll(); }
      if (state.selected.size) return clearSelection();
    }
    if (typing || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "/") { e.preventDefault(); els.search.focus(); }
    if (e.key.toLowerCase() === "r") startRefresh();
  }

  /** Se une a la actualización en marcha o, si las noticias son viejas, empieza una. */
  async function refreshIfOld() {
    try {
      const job = await api("/api/status");
      if (job.running) attachToJob(job);
      else if (!state.digest || digestAgeMinutes() > AUTO_REFRESH_AFTER_MIN) await startRefresh();
    } catch { /* sin conexión con la app: modo lectura */ }
  }

  // ── Arranque ──────────────────────────────────────────────────────────────
  async function boot() {
    applyTheme(storage.get(KEYS.theme, null));
    setView(storage.get(KEYS.view, "grid"));
    bindEvents();
    updateSavedBadge();
    renderFooter();
    if (!CAN_REFRESH) els.refreshBtn.title = "Traer la última versión publicada";
    $("config-btn").hidden = !CAN_REFRESH;   // en modo solo lectura no hay dónde guardarla

    await loadDigest({ quiet: true });

    if (CAN_REFRESH) await refreshIfOld();
    if (IS_DESKTOP) {
      // Latido para que la app sepa que la ventana sigue abierta (modo navegador).
      setInterval(() => { if (!state.job?.running) fetch("/api/status", { cache: "no-store" }).catch(() => {}); }, 20000);
    } else {
      if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost")) {
        navigator.serviceWorker.register("sw.js").catch(() => {});
      }
      // Al volver a la app en el iPad o el iPhone, trae la última versión si ha pasado un rato.
      document.addEventListener("visibilitychange", async () => {
        if (document.hidden || state.job?.running || digestAgeMinutes() <= 30) return;
        await loadDigest({ quiet: true });
        if (IS_SERVER) await refreshIfOld();
      });
    }

    setInterval(updateFreshness, 60000);
  }

  boot();
})();
