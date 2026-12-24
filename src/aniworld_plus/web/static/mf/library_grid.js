/* Library poster grid (design based on MediaForge,
 * https://github.com/PD-Codes/MediaForge, GPL-3.0-or-later).
 *
 * Liest dieselben APIs wie die Baumansicht und legt den Check-Report als
 * Markierung auf jedes Poster. Die Baumansicht bleibt als "Liste" erhalten.
 */

(function () {
  const root = document.getElementById("libraryGrid");
  if (!root) return;

  const tree = document.getElementById("libraryTree");
  const store = {
    get(key, fallback) {
      try {
        return localStorage.getItem(key) ?? fallback;
      } catch (e) {
        return fallback;
      }
    },
    set(key, value) {
      try {
        localStorage.setItem(key, value);
      } catch (e) {}
    },
  };

  // Before "state": loadFilters() runs while it is built
  const FILTER_KEYS = ["incomplete", "problem", "waiting", "extras", "renumbered", "unmatched", "complete", "sync_on", "sync_off"];

  const state = {
    view: store.get("aw-lib-view", "grid"),
    location: store.get("aw-lib-location", "*"),
    filters: loadFilters(),
    sort: store.get("aw-lib-sort", "name"),
    q: "",
  };
  let locations = [];
  let titles = [];
  let report = new Map();

  const viewSwitch = document.getElementById("libraryViewSwitch");
  const toolbar = root.querySelector(".lib-toolbar");
  const locationPick = root.querySelector("[data-lib-locations]");
  const filterChips = root.querySelector("[data-lib-filters]");
  const searchInput = root.querySelector("[data-lib-search]");
  const sortSelect = root.querySelector("[data-lib-sort]");
  const grid = root.querySelector("[data-lib-grid]");

  /* ===== Hilfen ===== */
  function locKey(loc) {
    return `${loc.custom_path_id || ""}|${loc.lang_folder || ""}`;
  }

  function locQuery(loc) {
    const params = new URLSearchParams();
    if (loc.custom_path_id) params.set("path_id", loc.custom_path_id);
    if (loc.lang_folder) params.set("lang_folder", loc.lang_folder);
    return params.toString();
  }

  /* #19: one more chip shows the titles of every library at once */
  const ALL_KEY = "*";
  function showsAll() {
    return state.location === ALL_KEY && locations.length > 1;
  }

  function current() {
    if (showsAll()) return null;
    return locations.find((loc) => locKey(loc) === state.location) || locations[0];
  }

  function locByKey(key) {
    return locations.find((loc) => locKey(loc) === key) || current();
  }

  function locLabel(loc) {
    return loc.lang_folder ? `${loc.label} / ${loc.lang_folder}` : loc.label;
  }

  function reportRow(folder, loc = current()) {
    // the report names a language folder location "Label / folder"
    return loc ? report.get(`${loc.where || loc.label}|${folder}`) : null;
  }

  // Zustand eines Titels für Filter und Markierung
  /* Filters can be combined: a title shows only if it has every picked tag. */
  function loadFilters() {
    try {
      const saved = JSON.parse(localStorage.getItem("aw-lib-filters") || "null");
      if (Array.isArray(saved)) return saved.filter((key) => FILTER_KEYS.includes(key));
      const old = localStorage.getItem("aw-lib-filter"); // single filter from 5.12.6 and older
      return old && FILTER_KEYS.includes(old) ? [old] : [];
    } catch (e) {
      return [];
    }
  }
  function saveFilters() {
    store.set("aw-lib-filters", JSON.stringify(state.filters));
  }

  /* Every tag that fits a title; unlike flagOf a title can have several. */
  function tagsOf(row) {
    const tags = new Set();
    if (!row) return tags;
    if ((row.problems || []).length) tags.add("problem");
    if ((row.orphans || []).length) tags.add("renumbered");
    if (row.status === "complete" || row.status === "incomplete") {
      tags.add(row.status);
      if (row.waiting) tags.add("waiting");
      if (row.status === "complete" && (row.extras || []).length) tags.add("extras");
    } else {
      tags.add("unmatched");
    }
    if (row.series_url) tags.add(row.autosync === false ? "sync_off" : "sync_on");
    return tags;
  }
  function matchesFilters(row) {
    if (!state.filters.length) return true;
    const tags = tagsOf(row);
    return state.filters.every((key) => tags.has(key));
  }

  function flagOf(row) {
    if (!row) return "unchecked";
    if ((row.problems || []).length) return "problem";
    if (row.status === "complete") return "complete";
    if (row.status === "incomplete") return "incomplete";
    return "unmatched";
  }

  const FLAG_TEXT = {
    complete: ["library.grid.complete", "Complete"],
    incomplete: ["library.grid.missing", "{n} missing"],
    problem: ["library.grid.problem", "File problem"],
    unmatched: ["library.grid.unmatched", "Not found online"],
    unchecked: ["library.grid.unchecked", "Not checked"],
  };

  function flagLabel(flag, row) {
    const [key, fallback] = FLAG_TEXT[flag];
    return t(key, fallback).replace("{n}", row ? row.missing || 0 : 0);
  }

  /* ===== Laden ===== */
  function setReport(data) {
    report = new Map(
      ((data && data.report && data.report.results) || []).map((row) => [`${row.where}|${row.folder}`, row])
    );
  }

  async function loadReport() {
    if (report.size) return; // library.js hat ihn schon geliefert
    try {
      setReport(await apiFetch("/api/library/check/status"));
    } catch (e) {
      report = new Map();
    }
  }

  async function loadLocations() {
    const data = await apiFetch("/api/library/locations");
    locations = (data.locations || []).filter((loc) => loc.exists !== false);
    if (state.location !== ALL_KEY && !locations.some((loc) => locKey(loc) === state.location)) {
      state.location = locations.length > 1 ? ALL_KEY : locKey(locations[0] || {});
    }
  }

  /* The last list of each location is kept in the browser (all tabs, and
     across restarts), so the library paints at once; the fresh list from
     the server follows quietly and replaces it. */
  const CACHE_PREFIX = "aw-lib-titles:v2:";
  const CACHE_MAX_AGE = 30 * 24 * 3600 * 1000; // a month-old list is not worth showing
  function cachedTitles(loc) {
    try {
      const raw = localStorage.getItem(CACHE_PREFIX + locKey(loc));
      if (!raw) return null;
      const entry = JSON.parse(raw);
      if (!entry || !Array.isArray(entry.titles)) return null;
      if (Date.now() - (entry.saved || 0) > CACHE_MAX_AGE) return null;
      return entry.titles;
    } catch (e) {
      return null;
    }
  }
  function storeTitles(loc, list) {
    const key = CACHE_PREFIX + locKey(loc);
    const value = JSON.stringify({ saved: Date.now(), titles: list });
    try {
      localStorage.setItem(key, value);
    } catch (e) {
      // Storage full: drop our old lists and try once more
      dropCachedTitles();
      try {
        localStorage.setItem(key, value);
      } catch (e2) {}
    }
  }
  function dropCachedTitles() {
    try {
      Object.keys(localStorage)
        .filter((key) => key.startsWith("aw-lib-titles:"))
        .forEach((key) => localStorage.removeItem(key));
      // lists from older versions lived in the tab only
      Object.keys(sessionStorage)
        .filter((key) => key.startsWith("aw-lib-titles:"))
        .forEach((key) => sessionStorage.removeItem(key));
    } catch (e) {}
  }

  async function loadAllTitles(useCache) {
    const picked = state.location;
    const lists = await Promise.all(
      locations.map(async (loc) => {
        let list = useCache ? cachedTitles(loc) : null;
        if (!list) {
          try {
            const data = await apiFetch(`/api/library/titles?${locQuery(loc)}`);
            list = data.titles || [];
            storeTitles(loc, list);
          } catch (e) {
            list = cachedTitles(loc) || [];
          }
        }
        return list.map((entry) => ({ ...entry, _loc: loc }));
      })
    );
    if (state.location !== picked) return; // another library was picked meanwhile
    titles = lists.flat();
  }

  async function loadTitles(useCache = true) {
    if (showsAll()) {
      if (window.MFSkeleton) window.MFSkeleton.show(grid, "cards", 12);
      return loadAllTitles(useCache);
    }
    const loc = current();
    if (!loc) {
      titles = [];
      return;
    }
    const cached = useCache ? cachedTitles(loc) : null;
    if (cached) {
      titles = cached.map((entry) => ({ ...entry, _loc: loc }));
      renderGrid();
    } else if (window.MFSkeleton) {
      window.MFSkeleton.show(grid, "cards", 12);
    }
    try {
      const data = await apiFetch(`/api/library/titles?${locQuery(loc)}`);
      storeTitles(loc, data.titles || []);
      if (current() !== loc) return; // another library was picked meanwhile
      titles = (data.titles || []).map((entry) => ({ ...entry, _loc: loc }));
    } catch (e) {
      if (cached) return; // keep showing what we had
      titles = [];
      grid.innerHTML = `<div class="empty-state">${esc(t("library.load_failed", "Failed to load library."))}</div>`;
      throw e;
    }
  }

  /* ===== Zeichnen ===== */
  function renderLocations() {
    // One picker instead of a wall of buttons, #19: the first entry shows all
    const option = (key, label) =>
      `<option value="${esc(key)}"${key === picked ? " selected" : ""}>${esc(label)}</option>`;
    const picked = showsAll() ? ALL_KEY : locKey(current() || {});
    locationPick.innerHTML =
      (locations.length > 1 ? option(ALL_KEY, t("library.v2.all_folders", "All folders")) : "") +
      locations.map((loc) => option(locKey(loc), locLabel(loc))).join("");
    locationPick.hidden = state.view !== "grid" || locations.length < 2;
  }

  /* Four numbers that matter; the rest waits behind "Filter" */
  let better = null; // films with a better copy, null when that cannot be read
  const tiles = document.getElementById("libraryTiles");
  function renderTiles(counts) {
    if (!counts.all && !tiles.childElementCount) return; // not loaded yet
    const tile = (key, icon, label, n) => {
      const on = key === "all" ? !state.filters.length : state.filters.length === 1 && state.filters[0] === key;
      return `<button type="button" class="v2lib-tile" data-tile="${key}" aria-pressed="${on}"><i class="fa-solid ${icon}" aria-hidden="true"></i><span>${esc(label)}</span><strong>${n}</strong></button>`;
    };
    const focused = tiles.contains(document.activeElement) ? document.activeElement.dataset.tile : null;
    tiles.innerHTML =
      tile("all", "fa-layer-group", t("library.v2.t_all", "All"), counts.all) +
      (report.size ? tile("incomplete", "fa-download", t("library.v2.t_missing", "Episodes missing"), counts.incomplete) : "") +
      (better === null
        ? ""
        : `<a class="v2lib-tile" data-tile="better" href="/improve#better"><i class="fa-solid fa-circle-up" aria-hidden="true"></i><span>${esc(t("library.v2.t_better", "Better version"))}</span><strong>${better}</strong></a>`) +
      (report.size ? tile("waiting", "fa-microphone", t("library.v2.dub_pending", "Dub pending"), counts.waiting) : "") +
      (counts.problem ? tile("problem", "fa-triangle-exclamation", t("library.grid.f_problem", "File problems"), counts.problem) : "");
    if (focused) tiles.querySelector(`[data-tile="${focused}"]`)?.focus({ preventScroll: true });
    const n = state.filters.length;
    const badge = document.getElementById("libraryFilterCount");
    badge.hidden = !n;
    badge.textContent = n || "";
  }

  async function loadBetter() {
    if (!window.IS_ADMIN) return;
    try {
      const data = await apiFetch("/api/upgrades");
      better = (data.entries || []).filter((entry) => entry.status === "available").length;
      renderFilters();
    } catch (e) {
      /* the tile stays away */
    }
  }

  function renderFilters() {
    const counts = { all: 0 };
    FILTER_KEYS.forEach((key) => (counts[key] = 0));
    const add = (row) => {
      counts.all += 1;
      tagsOf(row).forEach((key) => (counts[key] += 1));
    };
    if (state.view === "list") {
      // The list shows every library, so count the whole report
      report.forEach(add);
    } else {
      titles.forEach((entry) => add(reportRow(entry.folder, entry._loc)));
    }
    // A picked filter nothing fits any more is dropped, once there is a list
    const kept = counts.all && report.size ? state.filters.filter((key) => counts[key]) : state.filters;
    if (kept.length !== state.filters.length) {
      state.filters = kept;
      saveFilters();
    }
    filterChips.querySelectorAll("[data-filter]").forEach((chip) => {
      const key = chip.dataset.filter;
      const active = key === "all" ? !state.filters.length : state.filters.includes(key);
      chip.classList.toggle("is-active", active);
      chip.setAttribute("aria-pressed", active ? "true" : "false");
      const count = chip.querySelector(".chip-count");
      if (count) count.textContent = counts[key] || 0;
      chip.hidden = key !== "all" && !counts[key];
    });
    renderTiles(counts);
  }

  function visibleTitles() {
    const q = state.q.toLowerCase();
    const rows = titles
      .map((entry) => ({ entry, row: reportRow(entry.folder, entry._loc) }))
      .filter(({ entry, row }) => {
        if (q && !entry.folder.toLowerCase().includes(q)) return false;
        return matchesFilters(row);
      });
    rows.sort((a, b) => {
      if (state.sort === "missing") {
        const diff = ((b.row && b.row.missing) || 0) - ((a.row && a.row.missing) || 0);
        if (diff) return diff;
      }
      return a.entry.folder.localeCompare(b.entry.folder, undefined, { sensitivity: "base" });
    });
    return rows;
  }

  /* v2: one status chip per checked title. File problems beat missing
   * episodes; "dub pending" means nothing is missing but some episodes are
   * not out in the folder's language yet. */
  function plural(n, one, many) {
    return (n === 1 ? t(one[0], one[1]) : t(many[0], many[1])).replace("{n}", n);
  }

  function chipOf(row) {
    if (!row) return null;
    const problems = row.problems || [];
    if (problems.length) {
      const broken = problems.filter((p) => p.kind === "broken").length;
      const text = broken
        ? plural(broken, ["library.v2.broken_one", "1 broken file"], ["library.v2.broken_n", "{n} broken files"])
        : plural(problems.length, ["library.v2.dup_one", "1 duplicate"], ["library.v2.dup_n", "{n} duplicates"]);
      return { kind: "problem", icon: "fa-circle-exclamation", text };
    }
    if (row.status === "complete" || row.status === "incomplete") {
      if (row.missing) {
        return {
          kind: "missing",
          icon: "fa-triangle-exclamation",
          text: t("library.grid.missing", "{n} missing").replace("{n}", row.missing),
        };
      }
      if (row.waiting) {
        return { kind: "waiting", icon: "fa-hourglass-half", text: t("library.v2.dub_pending", "Dub pending") };
      }
      if (row.elsewhere && Object.keys(row.elsewhere).length) {
        return {
          kind: "complete",
          icon: "fa-layer-group",
          text: t("library.v2.complete_elsewhere", "Complete with another library"),
        };
      }
      return { kind: "complete", icon: "fa-check", text: t("library.grid.complete", "Complete") };
    }
    if (row.status === "no-match") {
      return { kind: "unmatched", icon: "fa-circle-question", text: t("library.grid.unmatched", "Not found online") };
    }
    return { kind: "unmatched", icon: "fa-circle-question", text: t("library.v2.check_failed", "Check failed") };
  }

  function seriesHref(row) {
    return `/series?folder=${encodeURIComponent(row.folder)}&where=${encodeURIComponent(row.where || "")}`;
  }

  /* Auto-Sync on/off right on the poster (#18), without opening the series */
  const SYNC_ON =
    '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="currentColor" d="M19.35 10.04A7.49 7.49 0 0 0 12 4C9.11 4 6.6 5.64 5.35 8.04A5.994 5.994 0 0 0 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96z"/></svg>';
  const SYNC_OFF =
    '<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="1.8" d="M19.35 10.04A7.49 7.49 0 0 0 12 4c-1.48 0-2.85.43-4.01 1.17M5.35 8.04A5.994 5.994 0 0 0 1 14c0 3.31 2.69 6 6 6h11.5M22.6 17.3A5 5 0 0 0 19.35 10.04"/><path stroke="currentColor" stroke-width="1.8" d="M3 3l18 18"/></svg>';
  function syncToggle(row) {
    const on = row.autosync !== false;
    const label = on
      ? t("library.cloud_on", "Auto: new episodes download by themselves. Click for manual.")
      : t("library.cloud_off", "Manual: nothing downloads by itself. Click for auto.");
    return `<span class="lib-card-sync ${on ? "is-on" : "is-off"}" role="switch" tabindex="0" aria-checked="${on}"
      data-sync="${esc(row.folder)}" data-where="${esc(row.where || "")}" title="${esc(label)}" aria-label="${esc(label)}">${on ? SYNC_ON : SYNC_OFF}</span>`;
  }

  async function toggleSync(node) {
    const row = report.get(`${node.dataset.where || ""}|${node.dataset.sync}`);
    if (!row || !row.series_url || node.dataset.busy) return;
    const enabled = row.autosync === false;
    node.dataset.busy = "1";
    try {
      await apiSend("/api/library/autosync", "POST", {
        series_url: row.series_url,
        title: row.folder,
        enabled,
      });
    } catch (error) {
      delete node.dataset.busy;
      showToast(error.message);
      return;
    }
    // every row of this series (dub and sub copy) follows
    for (const other of report.values()) {
      if (other.series_url === row.series_url) other.autosync = enabled;
    }
    showToast(
      enabled
        ? t("library.cloud_now_on", "Auto: this series now downloads by itself")
        : t("library.cloud_now_off", "Manual: this series no longer downloads by itself")
    );
    renderGrid();
    filterChanged();
  }

  function card({ entry, row }) {
    const loc = entry._loc || current();
    const flag = flagOf(row);
    const chip = chipOf(row);
    const todo = chip && chip.kind !== "complete" ? chip : null; // a complete title needs no label
    const percent = row && row.online_total ? Math.min(100, Math.floor((row.have / row.online_total) * 100)) : null;
    const poster = `/api/library/poster?${locQuery(loc)}${locQuery(loc) ? "&" : ""}folder=${encodeURIComponent(entry.folder)}`;
    const initial = esc((entry.folder.trim()[0] || "?").toUpperCase());
    const detail = row && row.online_total ? `${entry.folder} · ${row.have}/${row.online_total} ${t("library.episodes", "ep")}` : entry.folder;
    const inner = `
        <div class="lib-card-poster">
          <span class="lib-card-initial" aria-hidden="true">${initial}</span>
          <img loading="lazy" decoding="async" alt="" src="${esc(poster)}" onerror="this.remove()" />
          ${row && row.series_url ? syncToggle(row) : ""}
          ${todo ? `<span class="v2lib-chip v2lib-chip-${todo.kind}"><i class="fa-solid ${todo.icon}" aria-hidden="true"></i>${esc(todo.text)}</span>` : ""}
        </div>
        <div class="v2lib-card-body">
          <div class="lib-card-title">${esc(entry.folder)}</div>
          ${showsAll() ? `<div class="lib-card-where">${esc(locLabel(loc))}</div>` : ""}
          ${percent === null ? "" : `<div class="v2lib-have"><span>${row.have}/${row.online_total}</span><span class="v2lib-track${percent === 100 ? " is-full" : ""}"><span style="width:${percent}%"></span></span></div>`}
        </div>`;
    // Checked titles open the side panel (their series page in a new tab or
    // without scripts); the rest keep the overlay
    if (row && row.folder) {
      return `<a class="lib-card v2lib-card lib-flag-${flag}" href="${esc(seriesHref(row))}" data-folder="${esc(entry.folder)}" data-lockey="${esc(locKey(loc))}" title="${esc(detail)}">${inner}</a>`;
    }
    return `<button type="button" class="lib-card v2lib-card lib-flag-${flag}" data-folder="${esc(entry.folder)}" data-lockey="${esc(locKey(loc))}" title="${esc(detail)}">${inner}</button>`;
  }

  function renderGrid() {
    renderFilters();
    const rows = visibleTitles();
    if (!titles.length) {
      grid.innerHTML = `<div class="empty-state"><img class="empty-art is-painted" src="/static/art/empty-library.webp" alt="" /><p>${esc(t("library.no_titles", "This folder is empty."))}</p></div>`;
      return;
    }
    if (!rows.length) {
      grid.innerHTML = `<div class="empty-state">${esc(t("library.grid.no_match", "Nothing matches this filter."))}</div>`;
      return;
    }
    grid.innerHTML = rows.map(card).join("");
  }

  /* ===== Detail ===== */
  const overlay = document.getElementById("libDetailOverlay");
  const detailBody = document.getElementById("libDetailBody");

  function seasonName(key) {
    return key === "movie" ? t("library.movies", "Movies") : `${t("index.season", "Season")} ${key}`;
  }

  // Dialog: Fokus hinein, Hintergrund unerreichbar, danach zurück zur Karte
  const overlayEl = document.getElementById("libDetailOverlay");
  const background = () =>
    [document.getElementById("sidebar"), document.querySelector(".mobile-topbar"), document.querySelector(".main-content")].filter(Boolean);
  let returnFocus = null;
  function trapFocus() {
    returnFocus = document.activeElement;
    background().forEach((el) => {
      if (!el.contains(overlayEl)) el.inert = true;
    });
    // das Overlay liegt in .main-content, also dessen Geschwister sperren
    const main = document.querySelector(".main-content > .page");
    if (main) [...main.children].forEach((el) => { if (el !== overlayEl) el.inert = true; });
    overlayEl.querySelector(".modal-close")?.focus();
  }
  function releaseFocus() {
    document.querySelectorAll("[inert]").forEach((el) => { el.inert = false; });
    if (returnFocus && document.contains(returnFocus)) returnFocus.focus();
    returnFocus = null;
  }
  overlayEl?.addEventListener("modal-closed", releaseFocus);
  new MutationObserver(() => {
    if (!overlayEl.classList.contains("open") && returnFocus) releaseFocus();
  }).observe(overlayEl, { attributes: true, attributeFilter: ["class"] });

  async function openDetail(folder, loc = current()) {
    const row = reportRow(folder, loc);
    const flag = flagOf(row);
    const poster = `/api/library/poster?${locQuery(loc)}${locQuery(loc) ? "&" : ""}folder=${encodeURIComponent(folder)}`;
    const canJump = row && flag !== "complete";
    detailBody.innerHTML = `
      <div class="lib-detail">
        <img class="lib-detail-poster" alt="" src="${esc(poster)}" onerror="this.remove()" />
        <div class="lib-detail-main">
          <h2 class="modal-title" id="libDetailTitle">${esc(folder)}</h2>
          <div class="lib-detail-meta">
            <span class="lib-detail-flag lib-flag-${flag}">${esc(flagLabel(flag, row))}</span>
            ${row && row.matched_title ? `<span>&rarr; ${esc(row.matched_title)}</span>` : ""}
          </div>
          ${canJump ? `<button type="button" class="btn btn-primary btn-sm" data-jump="${esc(folder)}">${esc(t("library.grid.open_check", "Open in completeness check"))}</button>` : ""}
          <div class="lib-detail-seasons">${esc(t("common.loading", "Loading..."))}</div>
        </div>
      </div>`;
    openModal("libDetailOverlay");
    trapFocus();

    const target = detailBody.querySelector(".lib-detail-seasons");
    try {
      const query = locQuery(loc);
      const details = await apiFetch(
        `/api/library/title?folder=${encodeURIComponent(folder)}${query ? `&${query}` : ""}`
      );
      const keys = Object.keys(details.seasons).sort((a, b) => {
        if (a === "movie") return 1;
        if (b === "movie") return -1;
        return Number(a) - Number(b);
      });
      target.innerHTML =
        `<div class="lib-detail-total">${details.total_episodes} ${esc(t("library.episodes", "ep"))} · ${esc(formatSize(details.total_size))}</div>` +
        keys
          .map((key) => {
            const eps = details.seasons[key];
            const size = eps.reduce((sum, ep) => sum + ep.size, 0);
            const count = eps.filter((ep) => ep.is_video !== false).length;
            return `<div class="lib-detail-season"><span>${esc(seasonName(key))}</span><span>${count} ${esc(t("library.episodes", "ep"))} · ${esc(formatSize(size))}</span></div>`;
          })
          .join("");
    } catch (e) {
      target.textContent = t("common.failed", "Failed");
    }
  }

  // Zum passenden Eintrag im Vollständigkeits-Check springen
  function jumpToCheck(folder) {
    closeModal("libDetailOverlay");
    const panel = document.getElementById("libraryCheckPanel");
    if (panel) panel.hidden = false;
    setCollapsed(false);
    const target = [...document.querySelectorAll(".check-row[data-check-folder]")].find(
      (node) => node.dataset.checkFolder === folder
    );
    if (!target) {
      showToast(t("library.grid.not_in_report", "Not in the current report. Run the check first."));
      return;
    }
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    target.classList.add("check-row-flash");
    setTimeout(() => target.classList.remove("check-row-flash"), 2200);
  }

  /* Der Check-Bericht ist lang; im Raster eingeklappt, bis man ihn braucht. */
  const checkPanel = document.getElementById("libraryCheckPanel");
  const collapseBtn = document.getElementById("libraryCheckCollapse");
  function setCollapsed(collapsed) {
    if (!checkPanel) return;
    checkPanel.classList.toggle("lib-check-collapsed", collapsed);
    if (collapseBtn) {
      collapseBtn.textContent = collapsed
        ? t("library.check_show", "Show report")
        : t("library.check_hide", "Collapse report");
      collapseBtn.setAttribute("aria-expanded", collapsed ? "false" : "true");
    }
    store.set("aw-lib-check-collapsed", collapsed ? "1" : "0");
  }
  collapseBtn?.addEventListener("click", () => {
    setCollapsed(!checkPanel.classList.contains("lib-check-collapsed"));
  });
  setCollapsed(store.get("aw-lib-check-collapsed", "1") === "1");

  /* The list view filters by the same chips */
  window.LibFilter = function (where, folder) {
    const q = state.q.toLowerCase();
    if (q && !String(folder).toLowerCase().includes(q)) return false;
    return matchesFilters(report.get(`${where}|${folder}`));
  };
  function filterChanged() {
    document.dispatchEvent(new CustomEvent("library-filter-changed"));
  }

  /* ===== Ansicht ===== */
  function applyView() {
    const grid_ = state.view === "grid";
    root.querySelector("[data-lib-body]").hidden = !grid_;
    toolbar.hidden = false;
    locationPick.hidden = !grid_ || locations.length < 2;
    sortSelect.closest(".v2lib-option").hidden = !grid_;
    if (tree) tree.hidden = grid_;
    renderFilters();
    filterChanged();
    viewSwitch.querySelectorAll("[data-view]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.view === state.view);
      btn.setAttribute("aria-pressed", btn.dataset.view === state.view ? "true" : "false");
    });
  }

  /* ===== Ereignisse ===== */
  viewSwitch.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-view]");
    if (!btn) return;
    state.view = btn.dataset.view;
    store.set("aw-lib-view", state.view);
    applyView();
  });

  locationPick.addEventListener("change", async () => {
    state.location = locationPick.value;
    store.set("aw-lib-location", state.location);
    state.filters = [];
    saveFilters();
    renderLocations();
    try {
      await loadTitles();
    } catch (e) {
      return;
    }
    renderGrid();
  });

  filterChips.addEventListener("click", (event) => {
    const chip = event.target.closest("[data-filter]");
    if (!chip) return;
    const key = chip.dataset.filter;
    if (key === "all") {
      state.filters = [];
    } else if (state.filters.includes(key)) {
      state.filters = state.filters.filter((other) => other !== key);
    } else {
      state.filters = [...state.filters, key];
    }
    saveFilters();
    renderGrid();
    filterChanged();
  });

  tiles.addEventListener("click", (event) => {
    const tile = event.target.closest("button[data-tile]");
    if (!tile) return;
    const key = tile.dataset.tile;
    state.filters = key === "all" ? [] : [key];
    saveFilters();
    renderGrid();
    filterChanged();
  });

  const filterBtn = document.getElementById("libraryFilterBtn");
  const filterBox = document.getElementById("libraryFilterBox");
  filterBtn.addEventListener("click", () => {
    filterBox.hidden = !filterBox.hidden;
    filterBtn.setAttribute("aria-expanded", String(!filterBox.hidden));
  });

  let searchTimer = null;
  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.q = searchInput.value.trim();
      renderGrid();
      filterChanged();
    }, 150);
  });

  sortSelect.value = state.sort;
  sortSelect.addEventListener("change", () => {
    state.sort = sortSelect.value;
    store.set("aw-lib-sort", state.sort);
    renderGrid();
  });

  grid.addEventListener("click", (event) => {
    const sync = event.target.closest("[data-sync]");
    if (sync) {
      event.preventDefault();
      event.stopPropagation();
      toggleSync(sync);
      return;
    }
    const cardNode = event.target.closest(".lib-card");
    if (!cardNode) return;
    if (cardNode.tagName === "A") {
      // A new tab or window still gets the series page
      if (!window.LibSide || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const loc = titles.find((entry) => cardNode.dataset.lockey === locKey(entry._loc || {}))?._loc || current();
      const row = reportRow(cardNode.dataset.folder, loc);
      if (!row) return;
      event.preventDefault();
      window.LibSide.open(row);
      return;
    }
    openDetail(cardNode.dataset.folder, locByKey(cardNode.dataset.lockey));
  });

  grid.addEventListener("keydown", (event) => {
    const sync = event.target.closest("[data-sync]");
    if (!sync || (event.key !== "Enter" && event.key !== " ")) return;
    event.preventDefault();
    event.stopPropagation();
    toggleSync(sync);
  });

  detailBody.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-jump]");
    if (btn) jumpToCheck(btn.dataset.jump);
  });

  // Nach einem Check die Markierungen auffrischen
  document.addEventListener("library-check-updated", (event) => {
    setReport(event.detail);
    if (titles.length) renderGrid();
    else renderFilters();
    filterChanged();
  });

  // The refresh button reads the folders again, no cache
  document.addEventListener("library-refresh", async () => {
    dropCachedTitles();
    try {
      await loadLocations();
      renderLocations();
      await loadTitles(false);
      renderGrid();
    } catch (e) {}
    document.dispatchEvent(new CustomEvent("library-refreshed"));
  });

  // aria-labels follow the UI language (i18n.js only does text/title/placeholder)
  document.querySelectorAll(".v2lib [data-i18n-aria]").forEach((el) => {
    el.setAttribute("aria-label", t(el.dataset.i18nAria, el.getAttribute("aria-label") || ""));
  });

  /* ===== Start ===== */
  (async function start() {
    applyView();
    loadBetter();
    try {
      await Promise.all([loadLocations(), loadReport()]);
      renderLocations();
      await loadTitles();
    } catch (e) {
      return;
    }
    renderGrid();
  })();
})();
