/* The panel beside the library: one series, season by season.
 *
 * Reads GET /api/library/series, the same answer the series page shows, and
 * queues through /api/library/queue-missing. Rare actions (another match,
 * broken files, ignoring) stay on the series page, one link away.
 */
(function () {
  const side = document.getElementById("libSide");
  const back = document.getElementById("libSideBack");
  if (!side || !back) return;

  const MISSING = new Set(["missing", "extra"]);
  let row = null;
  let seasons = [];
  let picked = new Set(); // episode URLs; empty means every missing episode
  let opened = new Set();
  let poster = null;
  let busy = false;
  let ticket = 0;
  let returnTo = null;

  const seriesHref = () =>
    `/series?folder=${encodeURIComponent(row.folder)}&where=${encodeURIComponent(row.where || "")}`;

  function numbersOf(url) {
    const episode = /staffel[-=](\d+)(?:\/episode-|&folge=)(\d+)/.exec(url);
    if (episode) return [Number(episode[1]), Number(episode[2])];
    const film = /filme\/film-(\d+)/.exec(url);
    return film ? [0, Number(film[1])] : null;
  }

  /* [{number, episodes: [{number, state, url}]}] of files, gaps and announcements */
  function build(data) {
    const found = new Map();
    const put = (season, number, state, url) => {
      if (!found.has(season)) found.set(season, new Map());
      const episodes = found.get(season);
      if (!episodes.has(number)) episodes.set(number, { number, state, url });
    };
    const queued = new Set(data.row.queued_episodes || []);
    (data.present || []).forEach(([season, number]) => put(season, number, "have"));
    [
      [data.row.missing_episodes, "missing"],
      [data.row.extras, "extra"],
      [data.waiting_episodes, "waiting"],
      [data.unreleased_episodes, "unreleased"]
    ].forEach(([urls, state]) =>
      (urls || []).forEach((url) => {
        const numbers = numbersOf(url);
        if (numbers) put(numbers[0], numbers[1], queued.has(url) ? "queued" : state, url);
      })
    );
    return [...found]
      .map(([number, episodes]) => ({
        number,
        episodes: [...episodes.values()].sort((a, b) => a.number - b.number)
      }))
      // Films and specials (season 0) come last
      .sort((a, b) => (a.number || 1e9) - (b.number || 1e9));
  }

  const STATE_TEXT = {
    have: ["library.side.s_have", "on disk"],
    missing: ["library.side.s_missing", "missing"],
    extra: ["library.side.s_extra", "film or special, missing"],
    queued: ["library.side.s_queued", "in the queue"],
    waiting: ["library.side.s_waiting", "dub to come"],
    unreleased: ["library.side.s_unreleased", "not out yet"]
  };

  function box(season, episode) {
    const text = t(season ? "library.side.episode" : "library.side.film", season ? "Episode {n}: {state}" : "Film {n}: {state}", {
      n: episode.number,
      state: t(...STATE_TEXT[episode.state])
    });
    const label = `title="${esc(text)}" aria-label="${esc(text)}"`;
    if (window.IS_ADMIN && MISSING.has(episode.state)) {
      return `<button type="button" class="v2lib-ep is-${episode.state}" data-url="${esc(episode.url)}" aria-pressed="${picked.has(episode.url)}" ${label}>${episode.number}</button>`;
    }
    return `<span class="v2lib-ep is-${episode.state}" role="img" ${label}>${episode.number}</span>`;
  }

  function seasonBlock(season) {
    const total = season.episodes.length;
    const have = season.episodes.filter((episode) => episode.state === "have").length;
    const name = season.number
      ? t("library.side.season", "Season {n}", { n: season.number })
      : t("library.side.specials", "Films & specials");
    return `<details class="v2lib-season" data-season="${season.number}"${opened.has(season.number) ? " open" : ""}>
      <summary><span class="v2lib-season-name">${esc(name)}</span><span>${have}/${total}</span>
        <span class="v2lib-track${have === total ? " is-full" : ""}"><span style="width:${Math.floor((have / total) * 100)}%"></span></span></summary>
      <div class="v2lib-eps">${season.episodes.map((episode) => box(season.number, episode)).join("")}</div></details>`;
  }

  function openUrls() {
    return seasons.flatMap((season) => season.episodes).filter((episode) => episode.state === "missing").map((episode) => episode.url);
  }

  function footer() {
    const link = `<a class="btn btn-secondary v2lib-btn" href="${esc(seriesHref())}">${esc(t("library.side.open", "All about the series"))}</a>`;
    const n = picked.size || openUrls().length;
    if (!window.IS_ADMIN || !n) return link;
    const text = picked.size
      ? n === 1 ? t("library.side.load_picked_one", "Load 1 picked") : t("library.side.load_picked", "Load {n} picked", { n })
      : n === 1 ? t("library.side.load_one", "Load 1 missing episode") : t("library.side.load_n", "Load {n} missing", { n });
    return `<button type="button" class="btn btn-primary v2lib-btn" data-side-load ${busy ? "disabled" : ""}><i class="fa-solid fa-download" aria-hidden="true"></i>${esc(text)}</button>${link}`;
  }

  function render(body) {
    const title = row.matched_title || row.folder;
    const percent = row.online_total ? Math.min(100, Math.floor((row.have / row.online_total) * 100)) : 0;
    const scroll = side.querySelector(".v2lib-side-body")?.scrollTop || 0;
    const active = side.contains(document.activeElement) ? document.activeElement : null;
    const focusUrl = active && active.dataset.url;
    const focusSync = active && active.matches("[data-side-sync]");
    side.innerHTML = `
      <header class="v2lib-side-head">
        <span class="v2lib-side-poster">${poster ? `<img alt="" src="${esc(poster)}" onerror="this.remove()" />` : ""}</span>
        <div>
          <h2 id="libSideTitle">${esc(title)}</h2>
          ${row.online_total ? `<p>${esc(t("library.side.have", "{have} of {total} episodes", { have: row.have, total: row.online_total }))}</p>
          <span class="v2lib-track${percent === 100 ? " is-full" : ""}"><span style="width:${percent}%"></span></span>` : ""}
        </div>
        <button type="button" class="v2lib-icon-btn" data-side-close data-key="close" aria-label="${esc(t("common.close", "Close"))}"><i class="fa-solid fa-xmark" aria-hidden="true"></i></button>
      </header>
      <div class="v2lib-side-body">
        ${window.IS_ADMIN && row.series_url ? `<label class="v2lib-side-sync"><span>${esc(t("library.side.autosync", "Load new episodes by itself"))}</span><input type="checkbox" role="switch" data-side-sync ${row.autosync === false ? "" : "checked"} /></label>` : ""}
        ${body || seasons.map(seasonBlock).join("")}
        ${!body && window.IS_ADMIN && openUrls().length > 1 ? `<p class="v2lib-side-hint">${esc(t("library.side.pick_hint", "Tap missing episodes to load only those."))}</p>` : ""}
      </div>
      <footer class="v2lib-side-foot">${footer()}</footer>`;
    side.querySelector(".v2lib-side-body").scrollTop = scroll;
    if (active) {
      const target = focusUrl ? [...side.querySelectorAll("[data-url]")].find((node) => node.dataset.url === focusUrl)
        : focusSync ? side.querySelector("[data-side-sync]") : null;
      (target || side.querySelector("[data-side-close]")).focus({ preventScroll: true });
    }
  }

  async function load(first) {
    const mine = ++ticket;
    const params = new URLSearchParams({ folder: row.folder, where: row.where || "" });
    let data;
    try {
      data = await apiFetch(`/api/library/series?${params}`);
    } catch (error) {
      if (mine === ticket) render(`<div class="empty-state">${esc(error.message)}</div>`);
      return;
    }
    if (mine !== ticket || !row) return; // closed, or another title by now
    if (!data.row) {
      render(`<div class="empty-state">${esc(t("library.side.gone", "This title is no longer in the report."))}</div>`);
      return;
    }
    row = { ...data.row, autosync: row.autosync };
    poster = data.poster;
    seasons = build(data);
    const open = new Set(seasons.flatMap((season) => season.episodes).filter((e) => MISSING.has(e.state)).map((e) => e.url));
    picked = new Set([...picked].filter((url) => open.has(url)));
    if (first) {
      // Start where something is missing, else at the newest season
      const gap = seasons.find((season) => season.episodes.some((episode) => episode.state === "missing"));
      const start = gap || seasons.filter((season) => season.number).pop() || seasons[0];
      opened = new Set(start ? [start.number] : []);
    }
    render();
  }

  /* While it is open the page behind it is out of reach */
  function lock(on) {
    [document.getElementById("sidebar"), document.getElementById("appTopbar"), document.getElementById("appTabbar")]
      .concat(side.parentElement ? [...side.parentElement.children] : [])
      .forEach((node) => {
        if (node && node !== side && node !== back) node.inert = on;
      });
    document.documentElement.classList.toggle("v2lib-side-open", on);
  }

  function open(next) {
    returnTo = document.activeElement;
    row = { ...next };
    seasons = [];
    picked = new Set();
    poster = null;
    busy = false;
    side.hidden = back.hidden = false;
    render(`<div class="empty-state">${esc(t("common.loading", "Loading..."))}</div>`);
    lock(true);
    side.focus({ preventScroll: true });
    load(true);
  }

  function close() {
    if (side.hidden) return;
    ticket += 1;
    side.hidden = back.hidden = true;
    lock(false);
    // The grid may have been drawn anew meanwhile
    const folder = row && row.folder;
    const target = returnTo && document.contains(returnTo) ? returnTo
      : [...document.querySelectorAll(".lib-card")].find((node) => node.dataset.folder === folder);
    target?.focus({ preventScroll: true });
    row = null;
  }

  /* The badges in the grid follow what was done in here */
  async function refreshGrid() {
    try {
      const state = await apiFetch("/api/library/check/status");
      if (!state.running) document.dispatchEvent(new CustomEvent("library-check-updated", { detail: state }));
    } catch (error) {
      /* the next visit shows it */
    }
  }

  async function queue() {
    const target = row;
    const episodes = picked.size ? [...picked] : openUrls();
    busy = true;
    render();
    try {
      const res = await apiSend("/api/library/queue-missing", "POST", { folder: row.folder, where: row.where || "", episodes });
      showToast(res.status === "queued"
        ? t("library.queued_n", "{n} episode(s) queued", { n: res.episodes })
        : res.reason || (res.status === "up-to-date"
          ? t("library.queue_uptodate", "Already complete, the list was updated")
          : t("library.queue_nothing", "Nothing to queue")));
      if (row === target) picked = new Set();
    } catch (error) {
      showToast(error.message);
    }
    busy = false;
    if (row === target) await load(false);
    refreshGrid();
  }

  side.addEventListener("click", (event) => {
    if (event.target.closest("[data-side-close]")) {
      close();
      return;
    }
    if (event.target.closest("[data-side-load]")) {
      queue();
      return;
    }
    const episode = event.target.closest("button[data-url]");
    if (episode) {
      if (picked.has(episode.dataset.url)) picked.delete(episode.dataset.url);
      else picked.add(episode.dataset.url);
      episode.setAttribute("aria-pressed", String(picked.has(episode.dataset.url)));
      side.querySelector(".v2lib-side-foot").innerHTML = footer();
    }
  });

  // "toggle" does not bubble
  side.addEventListener("toggle", (event) => {
    const season = event.target.dataset && event.target.dataset.season;
    if (season === undefined) return;
    if (event.target.open) opened.add(Number(season));
    else opened.delete(Number(season));
  }, true);

  side.addEventListener("change", async (event) => {
    if (!event.target.matches("[data-side-sync]")) return;
    const input = event.target;
    const target = row;
    const enabled = input.checked;
    input.disabled = true;
    try {
      await apiSend("/api/library/autosync", "POST", { series_url: row.series_url, title: row.folder, enabled });
      target.autosync = enabled;
      showToast(enabled
        ? t("library.cloud_now_on", "Auto: this series now downloads by itself")
        : t("library.cloud_now_off", "Manual: this series no longer downloads by itself"));
      refreshGrid();
    } catch (error) {
      input.checked = !enabled;
      showToast(error.message);
    }
    input.disabled = false;
  });

  back.addEventListener("click", close);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !side.hidden) close();
  });

  window.LibSide = { open, close };
})();
