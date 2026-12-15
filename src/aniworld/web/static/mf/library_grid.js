/* Bibliothek als Poster-Raster (Homelab, Gestaltung nach MediaForge,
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

  const state = {
    view: store.get("aw-lib-view", "grid"),
    location: store.get("aw-lib-location", ""),
    filter: store.get("aw-lib-filter", "all"),
    sort: store.get("aw-lib-sort", "name"),
    q: "",
  };
  let locations = [];
  let titles = [];
  let report = new Map();

  const viewSwitch = document.getElementById("libraryViewSwitch");
  const toolbar = root.querySelector(".lib-toolbar");
  const locationChips = root.querySelector("[data-lib-locations]");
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

  function current() {
    return locations.find((loc) => locKey(loc) === state.location) || locations[0];
  }

  function reportRow(folder) {
    const loc = current();
    return loc ? report.get(`${loc.label}|${folder}`) : null;
  }

  // Zustand eines Titels für Filter und Markierung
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
    if (!locations.some((loc) => locKey(loc) === state.location)) {
      // Am sinnvollsten startet man in der größten Serien-Bibliothek
      const anime = locations.find((loc) => /anime/i.test(loc.label));
      state.location = locKey(anime || locations[0] || {});
    }
  }

  async function loadTitles() {
    const loc = current();
    if (!loc) {
      titles = [];
      return;
    }
    if (window.MFSkeleton) window.MFSkeleton.show(grid, "cards", 12);
    try {
      const data = await apiFetch(`/api/library/titles?${locQuery(loc)}`);
      titles = data.titles || [];
    } catch (e) {
      titles = [];
      grid.innerHTML = `<div class="empty-state">${esc(t("library.load_failed", "Failed to load library."))}</div>`;
      throw e;
    }
  }

  /* ===== Zeichnen ===== */
  function renderLocations() {
    locationChips.innerHTML = locations
      .map(
        (loc) =>
          `<button type="button" class="chip${locKey(loc) === state.location ? " is-active" : ""}" data-loc="${esc(locKey(loc))}">${esc(loc.lang_folder ? `${loc.label} / ${loc.lang_folder}` : loc.label)}</button>`
      )
      .join("");
  }

  function renderFilters() {
    const counts = { all: 0, incomplete: 0, complete: 0, problem: 0, unmatched: 0 };
    titles.forEach((entry) => {
      counts.all += 1;
      const flag = flagOf(reportRow(entry.folder));
      if (flag in counts) counts[flag] += 1;
    });
    if (state.filter !== "all" && !counts[state.filter]) state.filter = "all";
    filterChips.querySelectorAll("[data-filter]").forEach((chip) => {
      chip.classList.toggle("is-active", chip.dataset.filter === state.filter);
      const count = chip.querySelector(".chip-count");
      if (count) count.textContent = counts[chip.dataset.filter] || 0;
      chip.hidden = chip.dataset.filter !== "all" && !counts[chip.dataset.filter];
    });
  }

  function visibleTitles() {
    const q = state.q.toLowerCase();
    const rows = titles
      .map((entry) => ({ entry, row: reportRow(entry.folder) }))
      .filter(({ entry, row }) => {
        if (q && !entry.folder.toLowerCase().includes(q)) return false;
        return state.filter === "all" || flagOf(row) === state.filter;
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

  function card({ entry, row }) {
    const loc = current();
    const flag = flagOf(row);
    const poster = `/api/library/poster?${locQuery(loc)}${locQuery(loc) ? "&" : ""}folder=${encodeURIComponent(entry.folder)}`;
    const isMovie = (entry.categories || []).includes("movies") && !(entry.categories || []).includes("series");
    const sub = row && row.online_total ? `${row.have}/${row.online_total} ${t("library.episodes", "ep")}` : isMovie ? t("library.movie", "Movie") : "";
    const initial = esc((entry.folder.trim()[0] || "?").toUpperCase());
    return `
      <button type="button" class="lib-card lib-flag-${flag}" data-folder="${esc(entry.folder)}" title="${esc(entry.folder)}">
        <div class="lib-card-poster">
          <span class="lib-card-initial">${initial}</span>
          <img loading="lazy" decoding="async" alt="" src="${esc(poster)}" onerror="this.remove()" />
          ${flag === "complete" ? `<span class="lib-card-check" title="${esc(flagLabel(flag, row))}">&#10003;</span>` : ""}
          ${flag === "unchecked" || flag === "complete" ? "" : `<span class="lib-card-flag">${esc(flagLabel(flag, row))}</span>`}
          ${row && row.series_url && row.autosync === false ? `<span class="lib-card-manual" title="${esc(t("library.grid.manual_hint", "Manual: does not download new episodes by itself"))}">${esc(t("library.grid.manual", "Manual"))}</span>` : ""}
        </div>
        <div class="lib-card-title">${esc(entry.folder)}</div>
        <div class="lib-card-sub">${esc(sub)}</div>
      </button>`;
  }

  function renderGrid() {
    renderFilters();
    const rows = visibleTitles();
    if (!titles.length) {
      grid.innerHTML = `<div class="empty-state">${esc(t("library.no_titles", "This folder is empty."))}</div>`;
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

  async function openDetail(folder) {
    const loc = current();
    const row = reportRow(folder);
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

  /* ===== Ansicht ===== */
  function applyView() {
    const grid_ = state.view === "grid";
    root.querySelector("[data-lib-body]").hidden = !grid_;
    toolbar.hidden = !grid_;
    if (tree) tree.hidden = grid_;
    viewSwitch.querySelectorAll("[data-view]").forEach((btn) => {
      btn.classList.toggle("is-active", btn.dataset.view === state.view);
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

  locationChips.addEventListener("click", async (event) => {
    const chip = event.target.closest("[data-loc]");
    if (!chip || chip.dataset.loc === state.location) return;
    state.location = chip.dataset.loc;
    store.set("aw-lib-location", state.location);
    state.filter = "all";
    store.set("aw-lib-filter", "all");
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
    state.filter = chip.dataset.filter;
    store.set("aw-lib-filter", state.filter);
    renderGrid();
  });

  let searchTimer = null;
  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.q = searchInput.value.trim();
      renderGrid();
    }, 150);
  });

  sortSelect.value = state.sort;
  sortSelect.addEventListener("change", () => {
    state.sort = sortSelect.value;
    store.set("aw-lib-sort", state.sort);
    renderGrid();
  });

  grid.addEventListener("click", (event) => {
    const cardNode = event.target.closest(".lib-card");
    if (cardNode) openDetail(cardNode.dataset.folder);
  });

  detailBody.addEventListener("click", (event) => {
    const btn = event.target.closest("[data-jump]");
    if (btn) jumpToCheck(btn.dataset.jump);
  });

  // Nach einem Check die Markierungen auffrischen
  document.addEventListener("library-check-updated", (event) => {
    setReport(event.detail);
    if (titles.length) renderGrid();
  });

  /* ===== Start ===== */
  (async function start() {
    applyView();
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
