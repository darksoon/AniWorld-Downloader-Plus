/* Film series on the library page: which parts are missing.
 *
 * Loads when the section is opened. A missing part is searched on the film
 * sites by button; a hit opens the normal download dialog on the start page.
 */
(function () {
  const box = document.getElementById("filmSeries");
  if (!box) return;
  const list = document.getElementById("filmSeriesList");
  const filters = document.getElementById("filmSeriesFilters");
  const summary = document.getElementById("filmSeriesSummary");
  const checkBtn = document.getElementById("filmSeriesCheck");
  const POLL_MS = 3000;
  const PER_SITE = 4;
  const SITES = [
    ["moflix", "Moflix"],
    ["megakino", "MegaKino"],
    ["filmpalast", "FilmPalast"],
    ["filmo", "filmo"],
    ["kinox", "KinoX"],
    ["mediathek", "Mediathek"]
  ];
  const FILTERS = {
    missing: (s) => !s.hidden && s.missing > 0,
    upcoming: (s) => !s.hidden && !s.missing && s.upcoming > 0,
    complete: (s) => !s.hidden && !s.missing && !s.upcoming,
    hidden: (s) => s.hidden
  };
  const FILTER_TEXT = {
    missing: ["fseries.f_missing", "Incomplete"],
    upcoming: ["fseries.f_upcoming", "More to come"],
    complete: ["fseries.f_complete", "Complete"],
    hidden: ["fseries.f_hidden", "Hidden"]
  };

  let data = null;
  let filter = "missing";
  let timer = null;

  function dateText(date) {
    if (!date) return t("fseries.no_date", "no date yet");
    if (date.length < 10) return date.length === 7 ? `${date.slice(5)}/${date.slice(0, 4)}` : date;
    const locale = window.UI_LANGUAGE === "de" ? "de-DE" : "en-GB";
    return new Date(`${date}T12:00:00`).toLocaleDateString(locale, {
      day: "2-digit", month: "2-digit", year: "numeric"
    });
  }

  function partRow(part, index) {
    const other = part.other && part.state !== "have" ? `<span class="fseries-other">${esc(part.other)}</span>` : "";
    const when = part.state === "upcoming" ? dateText(part.date) : part.date.slice(0, 4);
    const search =
      part.state === "missing"
        ? `<button type="button" class="btn btn-secondary btn-xs" data-search="${index}"><i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i> ${esc(t("fseries.search", "Search"))}</button>`
        : "";
    return `
      <li class="fseries-part" data-state="${part.state}">
        <div class="fseries-line">
          <span class="fseries-name">${esc(part.title)}${other}</span>
          <span class="fseries-when">${esc(when)}</span>
          ${search}
        </div>
        <div class="fseries-hits" hidden></div>
      </li>`;
  }

  function group(series, state, key, fallback) {
    const rows = series.parts
      .map((part, index) => (part.state === state ? partRow(part, index) : ""))
      .join("");
    return rows ? `<h4 class="fseries-sub">${esc(t(key, fallback))}</h4><ul class="fseries-parts">${rows}</ul>` : "";
  }

  function seriesRow(series) {
    const notes = [];
    if (series.missing) {
      notes.push(`<span class="fseries-tag is-missing">${esc(t(series.missing === 1 ? "fseries.one_missing" : "fseries.n_missing", "{n} missing", { n: series.missing }))}</span>`);
    }
    if (series.upcoming) {
      notes.push(`<span class="fseries-tag">${esc(t(series.upcoming === 1 ? "fseries.one_upcoming" : "fseries.n_upcoming", "{n} to come", { n: series.upcoming }))}</span>`);
    }
    const hide = window.IS_ADMIN
      ? `<button type="button" class="btn btn-ghost btn-xs" data-hide>${esc(
          series.hidden ? t("fseries.show", "Show again") : t("fseries.hide", "Hide series")
        )}</button>`
      : "";
    return `
      <details class="fseries-item" data-id="${esc(series.id)}">
        <summary>
          <span class="fseries-title">${esc(series.name)}</span>
          <span class="fseries-tags">${notes.join("")}</span>
          <span class="fseries-count">${series.have}/${series.parts.length}</span>
        </summary>
        <div class="fseries-body">
          ${group(series, "missing", "fseries.missing", "Missing")}
          ${group(series, "upcoming", "fseries.upcoming", "Not released yet")}
          ${group(series, "have", "fseries.have", "On disk")}
          ${hide}
        </div>
      </details>`;
  }

  function note(text) {
    return `<p class="fseries-note">${esc(text)}</p>`;
  }

  function render() {
    const all = data.series;
    const count = (name) => all.filter(FILTERS[name]).length;
    checkBtn.hidden = !window.IS_ADMIN || !data.films;
    checkBtn.disabled = data.running;
    summary.textContent = all.length
      ? t("fseries.sum", "{missing} incomplete · {complete} complete", {
          missing: count("missing"),
          complete: count("complete") + count("upcoming")
        })
      : t("fseries.closed", "Which parts are missing?");
    if (!count(filter) && filter === "hidden") filter = "missing";
    filters.innerHTML = all.length
      ? Object.keys(FILTERS)
          .filter((name) => name !== "hidden" || count(name))
          .map(
            (name) =>
              `<button type="button" class="chip${name === filter ? " is-active" : ""}" data-filter="${name}" aria-pressed="${name === filter}">${esc(t(...FILTER_TEXT[name]))} <span class="chip-count">${count(name)}</span></button>`
          )
          .join("")
      : "";

    let html = "";
    if (data.running) html += note(t("fseries.running", "Comparing with Wikidata, this takes about a minute …"));
    else if (data.error) html += note(t(`fseries.e_${data.error_code}`, data.error));
    if (!data.films) {
      html += note(t("fseries.no_films", "No film with an IMDb or TMDB number found."));
    } else if (all.length) {
      const shown = all.filter(FILTERS[filter]);
      html += shown.length ? shown.map(seriesRow).join("") : note(t("fseries.none", "Nothing here."));
    } else if (!data.running && !data.error) {
      html += note(data.checked_at ? t("fseries.none", "Nothing here.") : t("fseries.not_yet", "Not checked yet."));
    }
    list.innerHTML = html;
  }

  async function load() {
    clearTimeout(timer);
    try {
      data = await apiFetch(`/api/library/film-series?lang=${window.UI_LANGUAGE === "de" ? "de" : "en"}`);
    } catch (error) {
      if (!data) list.innerHTML = note(t("fseries.load_failed", "The film series could not be loaded."));
      return;
    }
    if (data.due && window.IS_ADMIN) {
      check();
      return;
    }
    render();
    if (data.running) timer = setTimeout(load, POLL_MS);
  }

  async function check() {
    try {
      await apiSend("/api/library/film-series/check", "POST", {});
      data.running = true;
      data.due = false;
    } catch (error) {
      showToast(error.message);
    }
    render();
    if (data.running) timer = setTimeout(load, POLL_MS);
  }

  /* ===== Searching one part ===== */
  // Sites cut titles differently: the full title, the other language, then the
  // part before the subtitle
  function keywords(part) {
    const short = part.title.split(/\s+[–—-]\s+|:\s+/)[0];
    return [...new Set([part.title.replace(/\s+[–—]\s+/g, " "), part.other, short].filter(Boolean))];
  }

  async function searchSite(site, part) {
    for (const keyword of keywords(part)) {
      const found = await apiSend("/api/search", "POST", { keyword, site }, { timeoutMs: 60000 });
      // the number settles it, where the site names one
      const hits = (found.results || []).filter((hit) => !hit.imdb_id || !part.imdb || hit.imdb_id === part.imdb);
      const sure = hits.filter((hit) => hit.imdb_id && hit.imdb_id === part.imdb);
      if (sure.length) return sure.map((hit) => ({ ...hit, sure: true }));
      if (hits.length) return hits.slice(0, PER_SITE);
    }
    return [];
  }

  async function search(button, part) {
    const target = button.closest(".fseries-part").querySelector(".fseries-hits");
    button.disabled = true;
    target.hidden = false;
    target.innerHTML = note(t("fseries.searching", "Searching the film sites …"));
    const results = await Promise.allSettled(SITES.map(([site]) => searchSite(site, part)));
    const hits = [];
    const failed = [];
    results.forEach((result, index) => {
      const [site, name] = SITES[index];
      if (result.status === "rejected") failed.push(name);
      else result.value.forEach((hit) => hits.push({ ...hit, site, name }));
    });
    hits.sort((a, b) => Number(Boolean(b.sure)) - Number(Boolean(a.sure)));
    let html = hits
      .map((hit) => {
        const link = `/?site=${encodeURIComponent(hit.site)}&open=${encodeURIComponent(hit.url)}`;
        const sure = hit.sure
          ? ` <i class="fa-solid fa-circle-check fseries-sure" title="${esc(t("fseries.sure", "Same IMDb number"))}" aria-label="${esc(t("fseries.sure", "Same IMDb number"))}"></i>`
          : "";
        return `<a class="fseries-hit" href="${esc(link)}"><span>${esc(hit.title)}${sure}</span><small>${esc(hit.name)}</small></a>`;
      })
      .join("");
    if (!hits.length && failed.length < SITES.length) html = note(t("fseries.no_hit", "None of the film sites has it."));
    if (failed.length) html += note(t("fseries.site_failed", "No answer from: {sites}", { sites: failed.join(", ") }));
    target.innerHTML = html;
    button.disabled = false;
  }

  /* ===== Events ===== */
  box.addEventListener("toggle", () => {
    if (box.open && !data) {
      list.innerHTML = note(t("common.loading", "Loading..."));
      load();
    } else if (box.open && data && data.running) load();
    else if (!box.open) clearTimeout(timer);
  });
  checkBtn.addEventListener("click", check);
  filters.addEventListener("click", (event) => {
    const chip = event.target.closest("[data-filter]");
    if (!chip) return;
    filter = chip.dataset.filter;
    render();
    filters.querySelector(".is-active")?.focus();
  });
  list.addEventListener("click", async (event) => {
    const item = event.target.closest("[data-id]");
    const series = item && data.series.find((s) => s.id === item.dataset.id);
    if (!series) return;
    const searchBtn = event.target.closest("[data-search]");
    if (searchBtn) {
      search(searchBtn, series.parts[Number(searchBtn.dataset.search)]);
      return;
    }
    const hideBtn = event.target.closest("[data-hide]");
    if (!hideBtn) return;
    hideBtn.disabled = true;
    try {
      await apiSend("/api/library/film-series/hide", "POST", { id: series.id, hidden: !series.hidden });
      series.hidden = !series.hidden;
      if (series.hidden) showToast(t("fseries.hidden_done", "{name} is hidden", { name: series.name }));
      render();
    } catch (error) {
      hideBtn.disabled = false;
      showToast(error.message);
    }
  });
})();
