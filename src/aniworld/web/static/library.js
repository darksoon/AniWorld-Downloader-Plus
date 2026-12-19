/* Library tree.
 *
 * location -> series/movies -> title folders -> seasons/episodes of one title
 */

(function () {
  const tree = document.getElementById("libraryTree");
  const refreshBtn = document.getElementById("libraryRefresh");

  let locations = [];

  function locationQuery(location) {
    const params = new URLSearchParams();
    if (location.custom_path_id) params.set("path_id", location.custom_path_id);
    if (location.lang_folder) params.set("lang_folder", location.lang_folder);
    return params.toString();
  }

  function locationName(location) {
    return location.lang_folder
      ? `${location.label} / ${location.lang_folder}`
      : location.label;
  }

  function message(text) {
    return `<div class="empty-state">${esc(text)}</div>`;
  }

  function escAttr(value) {
    return esc(value).replaceAll('"', "&quot;").replaceAll("\r", "&#13;");
  }

  function seasonLabel(key) {
    return key === "movie"
      ? t("library.movies", "Movies")
      : `${t("index.season", "Season")} ${esc(key)}`;
  }

  /* ===== Level 1: locations ===== */
  async function load() {
    tree.innerHTML = message(t("common.loading", "Loading..."));
    try {
      const data = await apiFetch("/api/library/locations");
      locations = data.locations || [];
    } catch (error) {
      tree.innerHTML = message(t("library.load_failed", "Failed to load library."));
      return;
    }

    if (!locations.length) {
      tree.innerHTML = message(t("library.empty", "No downloaded content found."));
      return;
    }

    tree.innerHTML = locations
      .map(
        (location, index) => `
        <div class="library-node" data-location="${index}">
          <div class="library-row" data-toggle="location">
            <div class="library-row-left">
              <span class="arrow">&#9654;</span>
              <span class="library-name">${esc(locationName(location))}</span>
            </div>
            <div class="library-row-right">
              <span class="library-sub">${esc(location.path)}</span>
            </div>
          </div>
          <div class="library-children" data-level="types"></div>
        </div>`
      )
      .join("");
  }

  function renderTitles(titles) {
    return titles
      .map(
        (folder) => `
        <div class="library-node" data-folder="${escAttr(folder)}">
          <div class="library-row" data-toggle="title">
            <div class="library-row-left">
              <span class="arrow">&#9654;</span>
              <span class="library-name">${esc(folder)}</span>
            </div>
            <div class="library-row-right">
              <span class="library-sub" data-summary></span>
              <button class="icon-btn" data-delete="title" title="${t("common.delete", "Delete")}">&times;</button>
            </div>
          </div>
          <div class="library-children" data-level="title"></div>
        </div>`
      )
      .join("");
  }

  /* ===== Level 2: series / movies ===== */
  async function loadTypes(node) {
    const location = locations[Number(node.dataset.location)];
    const container = node.querySelector('[data-level="types"]');
    container.innerHTML = message(t("common.loading", "Loading..."));

    let titles = [];
    try {
      const data = await apiFetch(`/api/library/titles?${locationQuery(location)}`);
      titles = data.titles || [];
    } catch (error) {
      container.innerHTML = message(t("common.failed", "Failed"));
      return;
    }

    if (!titles.length) {
      container.innerHTML = message(t("library.no_titles", "This folder is empty."));
      return;
    }

    const series = titles
      .filter((entry) => (entry.categories || []).includes("series"))
      .map((entry) => entry.folder);
    const movies = titles
      .filter((entry) => (entry.categories || []).includes("movies"))
      .map((entry) => entry.folder);

    const sections = [
      { key: "series", label: t("library.series", "Series"), titles: series },
      { key: "movies", label: t("library.movies", "Movies"), titles: movies }
    ].filter((section) => section.titles.length);

    container.innerHTML = sections
      .map(
        (section) => `
        <div class="library-node" data-type="${esc(section.key)}">
          <div class="library-row" data-toggle="type">
            <div class="library-row-left">
              <span class="arrow">&#9654;</span>
              <span class="library-name">${esc(section.label)}</span>
            </div>
            <div class="library-row-right">
              <span class="library-sub">${section.titles.length}</span>
            </div>
          </div>
          <div class="library-children" data-level="titles">${renderTitles(section.titles)}</div>
        </div>`
      )
      .join("");
    applyTreeFilter();
  }

  /* Homelab (#5): the check filter of the grid also applies to the list */
  function applyTreeFilter() {
    if (typeof window.LibFilter !== "function") return;
    tree.querySelectorAll(".library-node[data-folder]").forEach((node) => {
      const locNode = node.closest("[data-location]");
      const location = locNode ? locations[Number(locNode.dataset.location)] : null;
      node.hidden = Boolean(location) && !window.LibFilter(locationName(location), node.dataset.folder);
    });
  }
  document.addEventListener("library-filter-changed", applyTreeFilter);

  /* ===== Level 3: seasons, episodes and movies of one title ===== */
  async function loadTitle(node) {
    const locationNode = node.closest("[data-location]");
    const location = locations[Number(locationNode.dataset.location)];
    const container = node.querySelector('[data-level="title"]');
    const folder = node.dataset.folder;
    container.innerHTML = message(t("common.loading", "Loading..."));

    let details;
    try {
      const query = locationQuery(location);
      const encodedFolder = encodeURIComponent(folder);
      details = await apiFetch(
        `/api/library/title?folder=${encodedFolder}${query ? `&${query}` : ""}`
      );
    } catch (error) {
      container.innerHTML = message(t("common.failed", "Failed"));
      return;
    }

    const summary = node.querySelector("[data-summary]");
    if (summary) {
      summary.textContent = `${details.total_episodes} ${t("library.episodes", "ep")} | ${formatSize(details.total_size)}`;
    }

    const seasonKeys = Object.keys(details.seasons).sort((a, b) => {
      if (a === "movie") return 1;
      if (b === "movie") return -1;
      return Number(a) - Number(b);
    });
    if (!seasonKeys.length) {
      container.innerHTML = message(t("library.no_titles", "This folder is empty."));
      return;
    }

    container.innerHTML = seasonKeys
      .map((key) => {
        const episodes = details.seasons[key];
        const size = episodes.reduce((total, episode) => total + episode.size, 0);
        const count = episodes.filter((episode) => episode.is_video !== false).length;

        const rows = episodes
          .map((episode) => {
            const file = episode.movie_path || episode.file;
            return `
            <div class="library-episode" data-episode="${episode.episode}" data-movie-id="${episode.movie_id || ""}" data-file-path="${escAttr(episode.path || "")}">
              <span class="library-ep-num">E${String(episode.episode).padStart(3, "0")}</span>
              <span class="library-ep-file" title="${escAttr(file)}">${esc(file)}</span>
              <span class="library-ep-size">${formatSize(episode.size)}</span>
              <button class="icon-btn" data-delete="episode" title="${t("common.delete", "Delete")}">&times;</button>
            </div>`;
          })
          .join("");

        return `
          <div class="library-node" data-season="${esc(key)}">
            <div class="library-row" data-toggle="season">
              <div class="library-row-left">
                <span class="arrow">&#9654;</span>
                <span class="library-name">${seasonLabel(key)}</span>
              </div>
              <div class="library-row-right">
                <span class="library-sub">${count} ${t("library.episodes", "ep")} | ${formatSize(size)}</span>
                <button class="icon-btn" data-delete="season" title="${t("common.delete", "Delete")}">&times;</button>
              </div>
            </div>
            <div class="library-children">${rows}</div>
          </div>`;
      })
      .join("");
  }

  /* ===== Expanding ===== */
  const LOADERS = { location: loadTypes, title: loadTitle };

  tree.addEventListener("click", async (event) => {
    if (event.target.closest("[data-delete]")) return;

    const row = event.target.closest("[data-toggle]");
    if (!row) return;

    const node = row.parentElement;
    const children = row.nextElementSibling;
    const arrow = row.querySelector(".arrow");
    const expanding = !children.classList.contains("expanded");

    if (row.dataset.toggle === "type") {
      children.classList.toggle("expanded", expanding);
      arrow.classList.toggle("expanded", expanding);
      return;
    }

    if (expanding && !node.dataset.loaded) {
      const loader = LOADERS[row.dataset.toggle];
      if (loader) {
        node.dataset.loaded = "1";
        await loader(node);
      }
    }

    children.classList.toggle("expanded", expanding);
    arrow.classList.toggle("expanded", expanding);
  });

  /* ===== Deleting ===== */
  function confirmMessage(kind, node) {
    const titleNode = node.closest("[data-folder]");
    const name = titleNode ? titleNode.dataset.folder : "";
    if (kind === "title") {
      return t("library.confirm_title", 'Really delete all of "{name}"?', { name });
    }
    if (kind === "season") {
      const season = node.closest("[data-season]").dataset.season;
      if (season === "movie") {
        return t("library.confirm_movies", 'Really delete all movies of "{name}"?', {
          name
        });
      }
      return t("library.confirm_season", 'Really delete season {season} of "{name}"?', {
        season,
        name
      });
    }
    const row = node.closest("[data-episode]");
    const file = row.dataset.filePath || row.querySelector(".library-ep-file").textContent;
    if (row.dataset.movieId) {
      return `${t("library.confirm_movie", "Really delete this movie?")}\n${file}`;
    }
    return `${t("library.confirm_episode_file", "Really delete this file?")}\n${file}`;
  }

  tree.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-delete]");
    if (!button) return;
    event.stopPropagation();

    const kind = button.dataset.delete;
    const titleNode = button.closest("[data-folder]");
    const locationNode = button.closest("[data-location]");
    const location = locations[Number(locationNode.dataset.location)];

    if (!window.confirm(confirmMessage(kind, button))) return;

    const payload = {
      folder: titleNode.dataset.folder,
      custom_path_id: location.custom_path_id,
      lang_folder: location.lang_folder
    };
    if (kind !== "title") {
      const season = button.closest("[data-season]").dataset.season;
      payload.season = season === "movie" ? season : Number(season);
    }
    if (kind === "episode") {
      const row = button.closest("[data-episode]");
      payload.episode = Number(row.dataset.episode);
      if (payload.season === "movie") payload.movie_id = row.dataset.movieId;
      else if (row.dataset.filePath) payload.file_path = row.dataset.filePath;
    }

    try {
      await apiSend("/api/library/delete", "POST", payload);
      showToast(t("library.deleted", "Deleted"));
      await load();
    } catch (error) {
      showToast(error.message);
      if (payload.movie_id) await loadTitle(titleNode);
    }
  });

  if (refreshBtn) {
    refreshBtn.title = t("library.refresh_hint", "Read the library folders again (new or deleted titles)");
    refreshBtn.addEventListener("click", async () => {
      const icon = refreshBtn.querySelector("i");
      refreshBtn.disabled = true;
      icon?.classList.add("fa-spin");
      const done = new Promise((resolve) => {
        document.addEventListener("library-refreshed", resolve, { once: true });
        setTimeout(resolve, 60000);
      });
      document.dispatchEvent(new CustomEvent("library-refresh"));
      await Promise.all([load(), done]);
      icon?.classList.remove("fa-spin");
      refreshBtn.disabled = false;
      showToast(t("library.refreshed", "Library folders read again"));
    });
  }

  /* ===== Completeness check (issue #405) =====
   * Read-only: asks the backend to compare every title against aniworld.to and
   * report what is missing locally. Nothing is ever downloaded here.
   */
  const checkBtn = document.getElementById("libraryCheckBtn");
  const checkPanel = document.getElementById("libraryCheckPanel");
  const checkSummary = document.getElementById("libraryCheckSummary");
  const checkReport = document.getElementById("libraryCheckReport");
  let checkTimer = null;

  const CHECK_STATUS_CLASS = {
    complete: "status-completed",
    incomplete: "status-queued",
    "no-match": "status-cancelled",
    "search-failed": "status-cancelled",
    error: "status-failed",
  };

  function checkStatusLabel(status) {
    const labels = {
      complete: t("library.check_complete", "Complete"),
      incomplete: t("library.check_incomplete", "Incomplete"),
      "no-match": t("library.check_no_match", "Not found online"),
      "search-failed": t("library.check_search_failed", "Search failed"),
      error: t("common.failed", "Failed"),
    };
    return labels[status] || status;
  }

  function checkWaitingNote(row) {
    const parts = [];
    if (row.waiting) {
      parts.push(
        t("library.check_waiting_n", "{n} not out in {lang} yet")
          .replace("{n}", row.waiting)
          .replace("{lang}", esc((row.languages || []).join(", ")))
      );
    }
    if (row.unreleased) {
      parts.push(
        t("library.check_unreleased_n", "{n} not aired yet").replace("{n}", row.unreleased)
      );
    }
    return parts.join(" · ");
  }

  function checkRowDetail(row) {
    const waiting = checkWaitingNote(row);
    if (row.status === "incomplete") {
      return (
        `${row.have}/${row.online_total} ${t("library.episodes", "ep")} · ` +
        missingToggle(row) +
        (waiting ? ` · ${waiting}` : "")
      );
    }
    if (row.status === "complete" && ((row.extras || []).length || waiting)) {
      return (
        `${row.have}/${row.online_total} ${t("library.episodes", "ep")}` +
        ((row.extras || []).length ? ` · ${missingToggle(row)}` : "") +
        (waiting ? ` · ${waiting}` : "")
      );
    }
    if (row.status === "no-match" || row.status === "search-failed") {
      return `${row.have} ${t("library.episodes", "ep")} ${t("library.check_local_only", "on disk")}`;
    }
    return row.reason ? esc(row.reason) : "";
  }

  let showComplete = false;
  // Storage can be blocked (private mode, policies): the page must still work
  const store = {
    get(key) {
      try {
        return localStorage.getItem(key);
      } catch {
        return null;
      }
    },
    set(key, value) {
      try {
        localStorage.setItem(key, value);
      } catch {
        /* remembered for this visit only */
      }
    },
  };
  let hideUnmatched = store.get("aniworld.library.hideUnmatched") === "1";
  // Only "not found": a failed search is worth seeing, the site may be down
  const UNMATCHED = new Set(["no-match"]);
  const matchText = new Map(); // what was typed into an open match box
  const matchHits = new Map(); // its last suggestions, kept across re-renders
  let lastCheckState = null;
  const openMatch = new Set(); // folders whose "match" box is open
  const openEpisodes = new Set(); // folders whose missing-episode list is open
  const pickedEpisodes = new Map(); // folder -> Set of picked episode URLs
  const openProblems = new Set(); // library|folder whose file problems are listed
  const problemKey = (where, folder) => `${where || ""}\u0000${folder}`;

  const PROBLEM_REASONS = {
    unreadable: () => t("library.file_unreadable", "unreadable"),
    "no-video": () => t("library.file_no_video", "no picture"),
    "no-audio": () => t("library.file_no_audio", "no sound"),
    short: () => t("library.file_short", "probably cut off"),
  };

  function fileFacts(item) {
    const parts = [];
    if (item.duration) parts.push(`${Math.round(item.duration / 60)} min`);
    if (item.size) parts.push(`${(item.size / 1048576).toFixed(0)} MB`);
    return parts.join(", ");
  }

  function problemsToggle(row) {
    const problems = row.problems || [];
    if (!problems.length) return "";
    const broken = problems.filter((p) => p.kind === "broken").length;
    const dupes = problems.filter((p) => p.kind === "duplicate").length;
    const parts = [];
    if (broken) parts.push(t("library.file_broken_n", "{n} broken").replace("{n}", broken));
    if (dupes) parts.push(t("library.file_dupes_n", "{n} duplicate").replace("{n}", dupes));
    const open = openProblems.has(problemKey(row.where, row.folder));
    return `<a href="#" class="check-problems-toggle" data-action="problems-toggle"
      data-folder="${esc(row.folder)}" data-where="${esc(row.where || "")}" aria-expanded="${open}">⚠ ${parts.join(" · ")} ${open ? "▴" : "▾"}</a>`;
  }

  /* Homelab icons (drawn for this build), inline so they take the text colour */
  const SVG = (body) =>
    `<svg class="mf-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  const ICON = {
    downloadAll: SVG(
      '<path d="m12 3 8 4-8 4-8-4 8-4Z"/><path d="m4 11 8 4 8-4"/><path d="m4 15 8 4 8-4"/><line x1="12" y1="8" x2="12" y2="13"/><polyline points="9 11 12 14 15 11"/>'
    ),
    repair: SVG(
      '<path d="M13 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h5"/><path d="M13 3v5h5"/><path d="M13 3 18 8"/><path d="M20 14a5 5 0 0 0-8.5-3.5"/><polyline points="11 8 11 11 14 11"/><path d="M12 17a5 5 0 0 0 8.5 3.5"/><polyline points="21 23 21 20 18 20"/>'
    ),
  };

  function fileLine(row, item, note, repairable) {
    if (!item || typeof item.file !== "string") return "";
    const repair = repairable
      ? `<button type="button" class="btn btn-ghost btn-xs" data-action="file-repair"
          data-folder="${esc(row.folder)}" data-where="${esc(row.where || "")}"
          data-file="${esc(item.file)}" title="${esc(t("library.file_repair_hint", "Downloads the episode again. The old file is only removed once the new one reads fine."))}">${ICON.repair} ${t("library.file_repair", "Download again")}</button>`
      : "";
    return `<div class="check-problem">
        <span class="check-problem-file" title="${esc(item.file)}">${esc(item.file.split("/").pop())}</span>
        <span class="check-problem-note">${esc([note, fileFacts(item)].filter(Boolean).join(" · "))}</span>
        <button type="button" class="btn btn-ghost btn-xs" data-action="file-delete"
          data-folder="${esc(row.folder)}" data-where="${esc(row.where || "")}"
          data-file="${esc(item.file)}">${t("library.file_delete", "Delete")}</button>
        ${repair}
      </div>`;
  }

  function problemsList(row) {
    const problems = row.problems || [];
    if (!openProblems.has(problemKey(row.where, row.folder)) || !problems.length) return "";
    const lines = problems.map((p) => {
      if (p.kind === "broken") {
        const why = (PROBLEM_REASONS[p.reason] || (() => p.reason))();
        return `<div class="check-problem-group"><strong>${esc(p.episode)}</strong>${fileLine(row, p, why, Boolean(row.series_url))}</div>`;
      }
      return `<div class="check-problem-group"><strong>${esc(p.episode)}</strong> ${esc(
        t("library.file_twice", "twice")
      )}${(p.files || []).map((f) => fileLine(row, f, "")).join("")}</div>`;
    });
    return `<div class="check-problems">${lines.join("")}</div>`;
  }

  function episodeLabel(url) {
    const episode = /staffel-(\d+)\/episode-(\d+)/.exec(url);
    if (episode) {
      return `S${episode[1].padStart(2, "0")}E${episode[2].padStart(2, "0")}`;
    }
    const film = /filme\/film-(\d+)/.exec(url);
    if (film) return t("library.film_n", "Film {n}").replace("{n}", film[1]);
    return url.split("/").filter(Boolean).pop() || url;
  }

  function pickableEpisodes(row) {
    return [...(row.missing_episodes || []), ...(row.extras || [])];
  }

  function missingToggle(row) {
    const parts = [];
    if (row.missing) {
      parts.push(t("library.check_missing_n", "{n} missing").replace("{n}", row.missing));
    }
    const extras = (row.extras || []).length;
    if (extras) {
      parts.push(t("library.check_extras_n", "+{n} films/specials").replace("{n}", extras));
    }
    const ignoredCount = (row.ignored_episodes || []).length;
    if (ignoredCount) {
      parts.push(t("library.check_ignored_n", "{n} ignored").replace("{n}", ignoredCount));
    }
    const text = parts.join(" · ");
    if (!pickableEpisodes(row).length && !ignoredCount) return text;
    const open = openEpisodes.has(row.folder);
    return `<a href="#" class="check-missing-toggle" data-action="episodes-toggle"
      data-folder="${esc(row.folder)}" aria-expanded="${open}">${text} ${open ? "▴" : "▾"}</a>`;
  }

  function copyText(text) {
    // The UI runs on plain http in a LAN, where navigator.clipboard is missing
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise((resolve, reject) => {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      let ok = false;
      try {
        ok = document.execCommand("copy");
      } catch {
        ok = false;
      }
      area.remove();
      ok ? resolve() : reject(new Error("copy failed"));
    });
  }

  function episodePicker(row) {
    const urls = pickableEpisodes(row);
    const ignoredUrls = row.ignored_episodes || [];
    if (!openEpisodes.has(row.folder) || (!urls.length && !ignoredUrls.length)) return "";
    const queued = new Set(row.queued_episodes || []);
    let picked = pickedEpisodes.get(row.folder);
    if (!picked) {
      // Regular episodes start ticked, films and specials are opt-in.
      // Homelab (#4): what already waits in the queue is never ticked again
      picked = new Set((row.missing_episodes || []).filter((url) => !queued.has(url)));
      pickedEpisodes.set(row.folder, picked);
    }
    queued.forEach((url) => picked.delete(url));
    const boxes = urls
      .map((url) =>
        queued.has(url)
          ? `<label class="check-episode is-queued" title="${esc(t("library.in_queue", "Already in the queue"))}">
          <input type="checkbox" checked disabled />
          <span>${esc(episodeLabel(url))} <i class="fa-solid fa-clock" aria-hidden="true"></i></span></label>`
          : `<label class="check-episode">
          <input type="checkbox" data-action="episode-pick" data-folder="${esc(row.folder)}"
            data-url="${esc(url)}" ${picked.has(url) ? "checked" : ""} />
          <span>${esc(episodeLabel(url))}</span></label>`
      )
      .join("");
    return `<div class="check-episodes" data-folder="${esc(row.folder)}">
        <div class="check-episode-list">${boxes}</div>
        <div class="check-episode-actions">
          <a href="#" data-action="episodes-all" data-folder="${esc(row.folder)}">${t("library.pick_all", "all")}</a>
          · <a href="#" data-action="episodes-none" data-folder="${esc(row.folder)}">${t("library.pick_none", "none")}</a>
          <button type="button" class="btn btn-primary btn-xs" data-action="queue-picked"
            data-folder="${esc(row.folder)}" data-where="${esc(row.where || "")}"
            ${picked.size ? "" : "disabled"}>${t("library.queue_picked", "Download {n} picked").replace("{n}", picked.size)}</button>
          <button type="button" class="btn btn-ghost btn-xs" data-action="ignore-picked"
            data-folder="${esc(row.folder)}" data-where="${esc(row.where || "")}"
            ${picked.size ? "" : "disabled"}>${t("library.ignore_picked", "Ignore {n} picked").replace("{n}", picked.size)}</button>
          <button type="button" class="btn btn-ghost btn-xs" data-action="copy-cli"
            data-folder="${esc(row.folder)}" data-where="${esc(row.where || "")}"
            ${picked.size ? "" : "disabled"}>${t("library.copy_cli", "Copy CLI command")}</button>
        </div>
        ${ignoredUrls.length ? `<div class="check-ignored">
          <span class="sync-row-detail">${esc(t("library.ignored_list", "Ignored"))}:</span>
          ${ignoredUrls
            .map(
              (url) => `<button type="button" class="chip check-ignored-chip" data-action="unignore"
                data-folder="${esc(row.folder)}" data-where="${esc(row.where || "")}" data-url="${esc(url)}"
                title="${esc(t("library.unignore", "Show again"))}">${esc(episodeLabel(url))} ✕</button>`
            )
            .join("")}
        </div>` : ""}
      </div>`;
  }

  const CLOUD_ON =
    '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="currentColor" d="M19.35 10.04A7.49 7.49 0 0 0 12 4C9.11 4 6.6 5.64 5.35 8.04A5.994 5.994 0 0 0 0 14c0 3.31 2.69 6 6 6h13c2.76 0 5-2.24 5-5 0-2.64-2.05-4.78-4.65-4.96z"/></svg>';
  const CLOUD_OFF =
    '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="1.8" d="M19.35 10.04A7.49 7.49 0 0 0 12 4c-1.48 0-2.85.43-4.01 1.17M5.35 8.04A5.994 5.994 0 0 0 1 14c0 3.31 2.69 6 6 6h11.5M22.6 17.3A5 5 0 0 0 19.35 10.04"/><path stroke="currentColor" stroke-width="1.8" d="M3 3l18 18"/></svg>';

  function cloudButton(row) {
    if (!row.series_url) return "";
    const on = row.autosync !== false;
    const globalOff = lastCheckState && lastCheckState.autosync_enabled === false;
    let label = on
      ? t("library.cloud_on", "Auto: new episodes download by themselves. Click for manual.")
      : t("library.cloud_off", "Manual: nothing downloads by itself. Click for auto.");
    if (globalOff) {
      label += " " + t("library.cloud_global_off", "Auto-Sync is switched off in the settings, so this has no effect until it is on.");
    }
    return `<button type="button" class="cloud-btn ${on ? "is-on" : "is-off"}${globalOff ? " is-idle" : ""}" data-action="cloud"
      data-url="${esc(row.series_url)}" data-title="${esc(row.matched_title || row.folder)}"
      data-on="${on ? "1" : "0"}" title="${esc(label)}" aria-label="${esc(label)}">${on ? CLOUD_ON : CLOUD_OFF}</button>`;
  }

  // Homelab: Telegram "new episodes" message per series
  const BELL_ON =
    '<svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path fill="currentColor" d="M12 22a2 2 0 0 0 2-2h-4a2 2 0 0 0 2 2zm6-6V11a6 6 0 0 0-5-5.92V4a1 1 0 1 0-2 0v1.08A6 6 0 0 0 6 11v5l-2 2v1h16v-1l-2-2z"/></svg>';
  const BELL_OFF =
    '<svg viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="1.8" d="M18 16V11a6 6 0 0 0-9.2-5.06M6 11v5l-2 2h13M10 20a2 2 0 0 0 4 0"/><path stroke="currentColor" stroke-width="1.8" d="M3 3l18 18"/></svg>';

  function bellButton(row) {
    if (!row.series_url) return "";
    const on = row.notify !== false;
    const label = on
      ? t("library.bell_on", "Telegram: a message when new episodes arrive. Click to mute.")
      : t("library.bell_off", "Telegram muted for this series. Click to turn on.");
    return `<button type="button" class="cloud-btn bell-btn ${on ? "is-on" : "is-off"}" data-action="bell"
      data-url="${esc(row.series_url)}" data-on="${on ? "1" : "0"}"
      title="${esc(label)}" aria-label="${esc(label)}">${on ? BELL_ON : BELL_OFF}</button>`;
  }

  function rowActions(row) {
    const parts = [];
    if (row.status === "incomplete") {
      parts.push(`<button type="button" class="btn btn-ghost btn-xs" data-action="queue"
        data-folder="${esc(row.folder)}" data-where="${esc(row.where || "")}">${t("library.queue_missing", "Download missing")}</button>`);
    }
    if (row.status === "no-match" || row.status === "search-failed") {
      parts.push(`<button type="button" class="btn btn-ghost btn-xs" data-action="match-open"
        data-folder="${esc(row.folder)}">${t("library.match", "Match")}</button>`);
    }
    parts.push(bellButton(row));
    parts.push(cloudButton(row));
    return `<div class="check-actions">${parts.join("")}</div>`;
  }

  function matchedLine(row) {
    if (!row.series_url) return "";
    const title = esc(row.matched_title || row.series_url);
    if (row.manual) {
      return `<span class="sync-row-detail check-matched">${t("library.matched_manual", "Matched by hand")}: ${title}
        · <a href="#" data-action="match-clear" data-folder="${esc(row.folder)}">${t("library.unmatch", "undo")}</a></span>`;
    }
    return `<span class="sync-row-detail check-matched">→ ${title}</span>`;
  }

  function matchBox(row) {
    if (!openMatch.has(row.folder)) return "";
    const sto = row.site === "sto";
    return `<div class="check-match" data-folder="${esc(row.folder)}" data-site="${sto ? "sto" : "aniworld"}">
        <input type="search" class="check-match-input" value="${esc(
          matchText.has(row.folder) ? matchText.get(row.folder) : row.folder,
        )}"
          placeholder="${esc(
            sto
              ? t("library.match_placeholder_sto", "Search s.to...")
              : t("library.match_placeholder", "Search aniworld.to..."),
          )}" />
        <div class="check-match-results"></div>
      </div>`;
  }

  function checkAge(report) {
    const when = report.finished_at ? new Date(report.finished_at) : null;
    if (!when || Number.isNaN(when.getTime())) return "";
    const stamp = when.toLocaleString(document.documentElement.lang || undefined, {
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
    return " · " + t("library.check_as_of", "as of {when}").replace("{when}", stamp);
  }

  /* v2 page header: one short line from the last report, and the
   * "Download all missing" button only when something is missing. */
  const headSummary = document.getElementById("libraryHeadSummary");
  function renderHeadSummary(state) {
    const report = state && state.report;
    const btn = document.getElementById("libraryQueueAllBtn");
    if (btn) btn.disabled = !(report && report.missing_episodes) || Boolean(state && state.running);
    if (!headSummary) return;
    if (state && state.running) {
      const p = state.progress || {};
      headSummary.textContent =
        t("library.check_running", "Checking...") + (p.total ? ` ${p.done || 0}/${p.total}` : "");
      return;
    }
    if (!report) {
      headSummary.textContent = t("library.v2.not_checked", "Not checked yet. Run a check to see what is missing.");
      return;
    }
    const parts = [
      t("library.v2.sum_titles", "{n} titles").replace("{n}", (report.results || []).length),
      t("library.v2.sum_complete", "{n} complete").replace("{n}", report.complete || 0),
      t("library.v2.sum_missing", "{n} episodes missing").replace("{n}", report.missing_episodes || 0),
    ];
    if (report.problem_titles) {
      parts.push(t("library.v2.sum_problems", "{n} with file problems").replace("{n}", report.problem_titles));
    }
    if ((report.unavailable_roots || []).length) {
      parts.push(
        t("library.v2.sum_unavailable", "Not reachable at the check: {names} (earlier results kept)").replace(
          "{names}",
          report.unavailable_roots.join(", ")
        )
      );
    }
    headSummary.textContent = parts.join(" · ") + checkAge(report);
  }

  /* Homelab (#3): cloud and bell for a whole library at once */
  let bulkWhere = "";
  function bulkTools(rows) {
    const wheres = [...new Set(rows.filter((r) => r.series_url).map((r) => r.where || ""))].sort();
    if (!wheres.length) return "";
    if (bulkWhere && !wheres.includes(bulkWhere)) bulkWhere = "";
    const options = [`<option value="">${esc(t("library.bulk_all", "All libraries"))}</option>`]
      .concat(wheres.map((w) => `<option value="${esc(w)}" ${w === bulkWhere ? "selected" : ""}>${esc(w || t("index.default", "Default"))}</option>`))
      .join("");
    const note = lastCheckState && lastCheckState.autosync_enabled === false
      ? `<span class="check-tools-note">${esc(t("library.autosync_global_off", "Auto-Sync is off in the settings: the clouds only take effect once it is on."))}</span>`
      : "";
    return `<span class="check-bulk">
        <select class="check-bulk-where" data-bulk-where aria-label="${esc(t("library.bulk_for", "Switch for"))}">${options}</select>
        <button type="button" class="btn btn-ghost btn-xs" data-action="bulk" data-kind="cloud" data-on="1" title="${esc(t("library.bulk_cloud_on_hint", "Auto-Sync on for every series of this library"))}">${CLOUD_ON} ${esc(t("library.bulk_on", "all on"))}</button>
        <button type="button" class="btn btn-ghost btn-xs" data-action="bulk" data-kind="cloud" data-on="0" title="${esc(t("library.bulk_cloud_off_hint", "Auto-Sync off for every series of this library"))}">${CLOUD_OFF} ${esc(t("library.bulk_off", "all off"))}</button>
        <button type="button" class="btn btn-ghost btn-xs" data-action="bulk" data-kind="bell" data-on="1" title="${esc(t("library.bulk_bell_on_hint", "Telegram messages on for every series of this library"))}">${BELL_ON} ${esc(t("library.bulk_on", "all on"))}</button>
        <button type="button" class="btn btn-ghost btn-xs" data-action="bulk" data-kind="bell" data-on="0" title="${esc(t("library.bulk_bell_off_hint", "Telegram messages off for every series of this library"))}">${BELL_OFF} ${esc(t("library.bulk_off", "all off"))}</button>
      </span>${note}`;
  }

  /* Homelab (#8): every broken file of a matched title, downloaded again */
  function brokenFiles(rows) {
    const out = [];
    rows.forEach((row) => {
      if (!row.series_url) return;
      (row.problems || []).forEach((p) => {
        if (p.kind === "broken" && typeof p.file === "string") out.push({ folder: row.folder, where: row.where || "", file: p.file });
      });
    });
    return out;
  }
  function repairAllButton(rows) {
    const broken = brokenFiles(rows);
    if (!broken.length) return "";
    return `<button type="button" class="btn btn-secondary btn-xs" data-action="repair-all" title="${esc(
      t("library.file_repair_hint", "Downloads the episode again. The old file is only removed once the new one reads fine.")
    )}">${ICON.repair} ${esc(t("library.repair_all", "Replace all broken files ({n})").replace("{n}", broken.length))}</button>`;
  }

  let lastGridStamp = null;
  function renderCheckReport(state) {
    lastCheckState = state;
    // Homelab: das Poster-Raster frischt seine Markierungen auf, aber nur wenn
    // sich am Report wirklich etwas geändert hat (nicht bei jedem Aufklappen)
    if (state && !state.running && state.report) {
      const stamp = JSON.stringify(
        (state.report.results || []).map((r) => [
          r.where, r.folder, r.status, r.missing, r.autosync, r.have, r.online_total, r.waiting,
          (r.problems || []).length,
        ])
      );
      if (stamp !== lastGridStamp) {
        lastGridStamp = stamp;
        document.dispatchEvent(new CustomEvent("library-check-updated", { detail: state }));
      }
    }
    renderHeadSummary(state);
    // The poll re-renders every 2 s during a run: keep an open box as it was
    const focusedMatch = document.activeElement?.closest?.(".check-match")?.dataset.folder;
    const report = state.report;

    if (state.running) {
      const p = state.progress || {};
      checkSummary.textContent =
        t("library.check_running", "Checking...") +
        (p.total ? ` ${p.done || 0}/${p.total}` : "");
    } else if (report) {
      checkSummary.textContent = t(
        "library.check_summary",
        "{complete} complete, {incomplete} incomplete, {missing} episode(s) missing, {unmatched} not found"
      )
        .replace("{complete}", report.complete)
        .replace("{incomplete}", report.incomplete)
        .replace("{missing}", report.missing_episodes)
        .replace("{unmatched}", report.unmatched) +
        checkAge(report) +
        (report.waiting_episodes
          ? " · " +
            t("library.check_summary_waiting", "{n} waiting for their language").replace(
              "{n}",
              report.waiting_episodes
            )
          : "") +
        (report.problem_titles
          ? " · " +
            t("library.check_summary_problems", "{n} with broken or duplicate files").replace(
              "{n}",
              report.problem_titles
            )
          : "");
    } else {
      checkSummary.textContent = "";
    }

    if (!report) {
      checkReport.innerHTML = state.running
        ? `<div class="empty-state">${t("library.check_running", "Checking...")}</div>`
        : "";
      return;
    }

    const all = report.results || [];
    const rows = all.filter(
      (row) =>
        (showComplete || row.status !== "complete" || (row.problems || []).length) &&
        !(hideUnmatched && UNMATCHED.has(row.status) && !(row.problems || []).length),
    );
    const completeCount = all.filter((row) => row.status === "complete").length;
    const unmatchedCount = all.filter((row) => UNMATCHED.has(row.status)).length;
    const toggle =
      (completeCount
        ? `<button type="button" class="btn btn-ghost btn-xs check-toggle" data-action="toggle-complete">${
            showComplete
              ? t("library.hide_complete", "Hide complete titles")
              : t("library.show_complete", "Show complete titles ({n})").replace("{n}", completeCount)
          }</button>`
        : "") +
      (unmatchedCount
        ? `<button type="button" class="btn btn-ghost btn-xs check-toggle" data-action="toggle-unmatched">${
            hideUnmatched
              ? t("library.show_unmatched", "Show titles not found online ({n})").replace("{n}", unmatchedCount)
              : t("library.hide_unmatched", "Hide titles not found online")
          }</button>`
        : "");

    // Homelab: queue everything, repairs in progress, automatic repair switch
    const repairs = (state.repairs || []).length;
    const tools =
      `<div class="check-tools">` +
      (report.missing_episodes
        ? `<button type="button" class="btn btn-secondary btn-xs" data-action="queue-all">${ICON.downloadAll} ${t(
            "library.queue_all",
            "Download everything missing ({n})"
          ).replace("{n}", report.missing_episodes)}</button>`
        : "") +
      `<button type="button" class="btn btn-ghost btn-xs" data-action="auto-repair" data-on="${state.auto_repair ? "1" : "0"}" title="${esc(
        t(
          "library.auto_repair_hint",
          "After each check, files that cannot be read are downloaded again. The old file stays until the new one reads fine."
        )
      )}">${ICON.repair} ${
        state.auto_repair
          ? t("library.auto_repair_on", "Broken files: reload automatically")
          : t("library.auto_repair_off", "Broken files: only show")
      }</button>` +
      bulkTools(all) +
      repairAllButton(all) +
      (repairs
        ? `<span class="check-tools-note">${t("library.repairs_pending", "{n} file(s) are being downloaded again").replace("{n}", repairs)}</span>`
        : "") +
      `</div>`;

    if (!rows.length) {
      checkReport.innerHTML = `${tools}<div class="empty-state">${t("library.check_all_complete", "Every matched title is complete.")}</div>${toggle}`;
      return;
    }

    checkReport.innerHTML =
      tools +
      rows
        .map((row) => {
          const cls = CHECK_STATUS_CLASS[row.status] || "status-queued";
          const where = row.where
            ? `<span class="sync-row-where">${esc(row.where)}</span>`
            : "";
          return `
          <div class="sync-row check-row" data-check-folder="${esc(row.folder)}">
            <div class="sync-row-main">
              <span class="sync-row-title">${esc(row.folder)}${where}</span>
              <span class="sync-row-detail">${checkRowDetail(row)}</span>
              ${matchedLine(row)}
              ${problemsToggle(row) ? `<span class="sync-row-detail">${problemsToggle(row)}</span>` : ""}
              ${problemsList(row)}
              ${matchBox(row)}
              ${episodePicker(row)}
            </div>
            <div class="check-side">
              <span class="status-pill ${cls}">${esc(checkStatusLabel(row.status))}</span>
              ${rowActions(row)}
            </div>
          </div>`;
        })
        .join("") + toggle;

    checkReport.querySelectorAll(".check-match-input").forEach((input) => {
      wireMatchInput(input, input.closest(".check-match").dataset.folder === focusedMatch);
    });
  }

  function wireMatchInput(input, hadFocus) {
    const box = input.closest(".check-match");
    const folder = box.dataset.folder;
    const results = box.querySelector(".check-match-results");
    const sto = box.dataset.site === "sto";
    let timer = null;
    let seq = 0;
    const run = async () => {
      const keyword = input.value.trim();
      // s.to has no local catalogue: every search goes to the site
      if (keyword.length < (sto ? 3 : 2)) {
        results.innerHTML = "";
        matchHits.delete(folder);
        return;
      }
      const mine = ++seq;
      results.innerHTML = `<div class="sync-row-detail">${t("library.match_searching", "Searching...")}</div>`;
      let data;
      try {
        if (sto) {
          data = await apiSend("/api/search", "POST", { site: "sto", keyword });
        } else {
          // The local catalogue answers at once; the site search is the fallback
          data = await apiFetch(`/api/library/catalog?q=${encodeURIComponent(keyword)}`);
          if (mine === seq && !(data.results || []).length) {
            data = await apiSend("/api/search", "POST", { site: "aniworld", keyword });
          }
        }
      } catch (error) {
        if (mine === seq) results.innerHTML = `<div class="sync-row-detail">${esc(error.message)}</div>`;
        return;
      }
      if (mine !== seq) return;
      const hits = (data.results || []).slice(0, 8);
      results.innerHTML = hits.length
        ? hits
            .map(
              (hit) => `<button type="button" class="check-suggestion" data-action="match-pick"
                data-folder="${esc(box.dataset.folder)}" data-url="${esc(hit.url)}" data-title="${esc(hit.title)}">
                ${hit.poster_url ? `<img src="${esc(hit.poster_url)}" alt="" loading="lazy" />` : ""}
                <span>${esc(hit.title)}</span></button>`
            )
            .join("")
        : `<div class="sync-row-detail">${t("library.match_none", "Nothing found, try another spelling.")}</div>`;
      matchHits.set(folder, results.innerHTML);
    };
    input.addEventListener("input", () => {
      matchText.set(folder, input.value);
      clearTimeout(timer);
      timer = setTimeout(run, sto ? 500 : 150);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        openMatch.delete(folder);
        matchText.delete(folder);
        matchHits.delete(folder);
        renderCheckReport(lastCheckState);
      }
    });
    if (matchHits.has(folder)) {
      // A re-render while the check runs: no new search, same box as before
      results.innerHTML = matchHits.get(folder);
      if (hadFocus) {
        input.focus();
        input.setSelectionRange(input.value.length, input.value.length);
      }
      return;
    }
    input.focus();
    input.select();
    run();
  }

  async function refreshCheckOnce() {
    try {
      renderCheckReport(await apiFetch("/api/library/check/status"));
    } catch (error) {
      showToast(error.message);
    }
  }

  checkReport?.addEventListener("click", (event) => {
    const el = event.target.closest("[data-action]");
    if (!el) return;
    event.preventDefault();
    handleCheckAction(el);
  });

  // v2 header: "Download all missing" runs the same preview + confirmation
  const queueAllBtn = document.getElementById("libraryQueueAllBtn");
  queueAllBtn?.addEventListener("click", () => handleCheckAction(queueAllBtn));

  async function handleCheckAction(el) {
    const action = el.dataset.action;
    if (action === "toggle-complete") {
      showComplete = !showComplete;
      renderCheckReport(lastCheckState);
      return;
    }
    if (action === "toggle-unmatched") {
      hideUnmatched = !hideUnmatched;
      store.set("aniworld.library.hideUnmatched", hideUnmatched ? "1" : "0");
      renderCheckReport(lastCheckState);
      return;
    }
    if (action === "problems-toggle") {
      const key = problemKey(el.dataset.where, el.dataset.folder);
      if (openProblems.has(key)) openProblems.delete(key);
      else openProblems.add(key);
      renderCheckReport(lastCheckState);
      return;
    }
    if (action === "file-delete") {
      const name = el.dataset.file.split("/").pop();
      const question = t("library.file_delete_confirm", "Delete {file} from {folder}?")
        .replace("{file}", name)
        .replace("{folder}", el.dataset.folder);
      if (!window.confirm(question)) {
        return;
      }
    }
    if (action === "file-repair") {
      const name = el.dataset.file.split("/").pop();
      const question = t(
        "library.file_repair_confirm",
        "Download {file} again? The old file is kept until the new one reads fine."
      ).replace("{file}", name);
      if (!window.confirm(question)) return;
    }
    if (action === "queue-all") {
      el.disabled = true;
      let overview;
      try {
        overview = await apiFetch("/api/library/queue-all-missing");
      } catch (error) {
        showToast(error.message);
        el.disabled = false;
        return;
      }
      el.disabled = false;
      const titles = overview.titles || [];
      if (!titles.length) {
        showToast(t("library.queue_all_none", "Nothing is missing"));
        return;
      }
      const lines = titles.slice(0, 12).map((entry) => `• ${entry.title}: ${entry.missing}`);
      if (titles.length > 12) lines.push(`… +${titles.length - 12}`);
      if (overview.skipped) {
        lines.push(
          t("library.queue_all_skipped", "{n} more series come with the next click").replace(
            "{n}",
            overview.skipped
          )
        );
      }
      const question =
        t("library.queue_all_confirm", "Queue {n} episode(s) from {m} series?")
          .replace("{n}", overview.episodes)
          .replace("{m}", titles.length) +
        "\n\n" +
        lines.join("\n");
      if (!window.confirm(question)) return;
    }
    if (action === "episodes-toggle") {
      const folder = el.dataset.folder;
      if (openEpisodes.has(folder)) openEpisodes.delete(folder);
      else openEpisodes.add(folder);
      renderCheckReport(lastCheckState);
      return;
    }
    if (action === "episode-pick") {
      const picked = pickedEpisodes.get(el.dataset.folder) || new Set();
      if (el.checked) picked.add(el.dataset.url);
      else picked.delete(el.dataset.url);
      pickedEpisodes.set(el.dataset.folder, picked);
      renderCheckReport(lastCheckState);
      return;
    }
    if (action === "episodes-all" || action === "episodes-none") {
      const row = (lastCheckState?.report?.results || []).find(
        (r) => r.folder === el.dataset.folder
      );
      pickedEpisodes.set(
        el.dataset.folder,
        new Set(action === "episodes-all" && row ? pickableEpisodes(row) : [])
      );
      renderCheckReport(lastCheckState);
      return;
    }
    if (action === "copy-cli") {
      const row = (lastCheckState?.report?.results || []).find(
        (r) => r.folder === el.dataset.folder && (r.where || "") === (el.dataset.where || "")
      );
      const urls = [...(pickedEpisodes.get(el.dataset.folder) || [])];
      if (!urls.length) return;
      const preferred = ["German Dub", "German Sub", "English Dub", "English Sub"];
      const have = row?.languages || [];
      const language = preferred.find((label) => have.includes(label)) || have[0];
      const quote = (value) => `'${String(value).replace(/'/g, "'\\''")}'`;
      const command = [
        "aniworldplus --no-menu --action Download",
        language ? `--language ${quote(language)}` : "",
        ...urls.map(quote),
      ]
        .filter(Boolean)
        .join(" ");
      copyText(command).then(
        () =>
          showToast(
            t("library.copied_cli", "Command copied ({n} episodes)").replace("{n}", urls.length)
          ),
        () => window.prompt(t("library.copy_cli", "Copy CLI command"), command)
      );
      return;
    }
    if (action === "bulk") {
      const enabled = el.dataset.on === "1";
      const scope = bulkWhere ? `"${bulkWhere}"` : t("library.bulk_all", "All libraries");
      const what = el.dataset.kind === "cloud" ? "Auto-Sync" : "Telegram";
      const question = t("library.bulk_confirm", "{what} {state} for every series in {scope}?")
        .replace("{what}", what)
        .replace("{state}", enabled ? t("library.bulk_on", "all on") : t("library.bulk_off", "all off"))
        .replace("{scope}", scope);
      if (!window.confirm(question)) return;
      el.disabled = true;
      try {
        const body = { kind: el.dataset.kind, enabled };
        if (bulkWhere) body.where = bulkWhere;
        const res = await apiSend("/api/library/bulk-toggle", "POST", body);
        showToast(t("library.bulk_done", "{n} series switched").replace("{n}", res.changed));
      } catch (error) {
        showToast(error.message);
      }
      refreshCheckOnce();
      return;
    }
    if (action === "repair-all") {
      const broken = brokenFiles(lastCheckState?.report?.results || []);
      if (!broken.length) return;
      const question = t(
        "library.repair_all_confirm",
        "Download {n} broken file(s) again? Each old file is only removed once its new one reads fine."
      ).replace("{n}", broken.length);
      if (!window.confirm(question)) return;
      el.disabled = true;
      let ok = 0;
      let failed = 0;
      for (const item of broken) {
        try {
          await apiSend("/api/library/file/repair", "POST", item);
          ok += 1;
        } catch (error) {
          failed += 1;
        }
      }
      showToast(
        t("library.repair_all_done", "{n} file(s) are being downloaded again").replace("{n}", ok) +
          (failed ? ` · ${t("library.repair_all_failed", "{n} failed").replace("{n}", failed)}` : "")
      );
      refreshCheckOnce();
      return;
    }
    if (action === "match-open") {
      openMatch.add(el.dataset.folder);
      matchText.delete(el.dataset.folder);
      matchHits.delete(el.dataset.folder);
      renderCheckReport(lastCheckState);
      return;
    }
    el.disabled = true;
    try {
      if (action === "bell") {
        const enabled = el.dataset.on !== "1";
        await apiSend("/api/library/notify", "POST", { series_url: el.dataset.url, enabled });
        showToast(
          enabled
            ? t("library.bell_now_on", "Telegram: you get a message for new episodes")
            : t("library.bell_now_off", "Telegram: no more messages for this series")
        );
      } else if (action === "cloud") {
        const enabled = el.dataset.on !== "1";
        await apiSend("/api/library/autosync", "POST", {
          series_url: el.dataset.url,
          title: el.dataset.title,
          enabled,
        });
        showToast(
          enabled
            ? t("library.cloud_now_on", "Auto: this series now downloads by itself")
            : t("library.cloud_now_off", "Manual: this series no longer downloads by itself")
        );
      } else if (action === "queue" || action === "queue-picked") {
        const body = { folder: el.dataset.folder, where: el.dataset.where };
        if (action === "queue-picked") {
          body.episodes = [...(pickedEpisodes.get(el.dataset.folder) || [])];
        }
        const res = await apiSend("/api/library/queue-missing", "POST", body);
        if (action === "queue-picked" && res.status === "queued") {
          // Homelab (#4): keep the list open, the queued ones show as queued
          // and nothing else is ticked again
          pickedEpisodes.set(el.dataset.folder, new Set());
        }
        showToast(
          res.status === "queued"
            ? t("library.queued_n", "{n} episode(s) queued").replace("{n}", res.episodes)
            : res.reason ||
                (res.status === "up-to-date"
                  ? t("library.queue_uptodate", "Already complete, the list was updated")
                  : t("library.queue_nothing", "Nothing to queue"))
        );
      } else if (action === "match-pick") {
        await apiSend("/api/library/match", "POST", {
          folder: el.dataset.folder,
          series_url: el.dataset.url,
          title: el.dataset.title,
        });
        openMatch.delete(el.dataset.folder);
        matchText.delete(el.dataset.folder);
        matchHits.delete(el.dataset.folder);
        showToast(t("library.match_saved", "Matched"));
      } else if (action === "file-repair") {
        const res = await apiSend("/api/library/file/repair", "POST", {
          folder: el.dataset.folder,
          where: el.dataset.where,
          file: el.dataset.file,
        });
        showToast(
          t("library.file_repair_started", "{episode} is being downloaded again").replace(
            "{episode}",
            res.episode || ""
          )
        );
      } else if (action === "auto-repair") {
        const enabled = el.dataset.on !== "1";
        await apiSend("/api/library/auto-repair", "POST", { enabled });
        showToast(
          enabled
            ? t("library.auto_repair_now_on", "Broken files are downloaded again after each check")
            : t("library.auto_repair_now_off", "Broken files are only shown")
        );
      } else if (action === "queue-all") {
        // runs in the background (minutes with the pacing), progress is polled
        await apiSend("/api/library/queue-all-missing/start", "POST", {});
        watchQueueAll();
        return;
      } else if (action === "file-delete") {
        await apiSend("/api/library/file/delete", "POST", {
          folder: el.dataset.folder,
          where: el.dataset.where,
          file: el.dataset.file,
        });
        showToast(t("library.file_deleted", "Deleted"));
      } else if (action === "ignore-picked" || action === "unignore") {
        const ignore = action === "ignore-picked";
        const episodes = ignore
          ? [...(pickedEpisodes.get(el.dataset.folder) || [])]
          : [el.dataset.url];
        await apiSend("/api/library/check/ignore", "POST", {
          folder: el.dataset.folder,
          where: el.dataset.where,
          episodes,
          ignore,
        });
        pickedEpisodes.delete(el.dataset.folder);
        showToast(
          ignore
            ? t("library.ignored_now", "{n} episode(s) ignored").replace("{n}", episodes.length)
            : t("library.unignored_now", "Shown again")
        );
      } else if (action === "match-clear") {
        await apiSend("/api/library/match/clear", "POST", { folder: el.dataset.folder });
      }
    } catch (error) {
      showToast(error.message);
      el.disabled = false;
      return;
    }
    refreshCheckOnce();
  }

  /* "Download everything missing" runs as a background job on the server */
  let queueAllTimer = null;

  function paintQueueAll(job) {
    const busy = Boolean(job && job.running);
    document.querySelectorAll('[data-action="queue-all"]').forEach((button) => {
      if (busy) {
        if (!button.dataset.idleHtml) button.dataset.idleHtml = button.innerHTML;
        button.disabled = true;
        button.textContent = t("library.queue_all_progress", "Queueing {done}/{total}...")
          .replace("{done}", job.done || 0)
          .replace("{total}", job.total || "?");
        if (job.current) button.title = job.current;
      } else if (button.dataset.idleHtml) {
        button.innerHTML = button.dataset.idleHtml;
        delete button.dataset.idleHtml;
        button.removeAttribute("title");
        button.disabled = false;
      }
    });
  }

  function reportQueueAll(job) {
    if (job.error) {
      showToast(job.error);
      return;
    }
    const res = job.result || {};
    showToast(
      res.queued
        ? t("library.queue_all_done", "{n} episode(s) from {m} series queued")
            .replace("{n}", res.queued)
            .replace("{m}", res.titles)
        : t("library.queue_all_nothing", "Nothing new was queued")
    );
  }

  async function watchQueueAll(quiet) {
    clearTimeout(queueAllTimer);
    let job;
    try {
      job = await apiFetch("/api/library/queue-all-missing/status", { timeoutMs: 15000 });
    } catch (error) {
      // a dropped poll is retried, the job runs on regardless
      queueAllTimer = setTimeout(() => watchQueueAll(quiet), 3000);
      return;
    }
    paintQueueAll(job);
    if (job.running) {
      queueAllTimer = setTimeout(() => watchQueueAll(false), 1500);
      return;
    }
    if (!quiet) {
      reportQueueAll(job);
      refreshCheckOnce();
    }
  }

  let checkRunning = false;
  async function pollCheck() {
    let state;
    try {
      state = await apiFetch("/api/library/check/status");
    } catch (error) {
      checkBtn.disabled = false;
      setCheckLabel(false);
      return;
    }
    const wasRunning = checkRunning;
    renderCheckReport(state);
    // Homelab (#6): while it runs the button stops it
    checkBtn.disabled = false;
    setCheckLabel(state.running);
    if (state.running) checkTimer = setTimeout(pollCheck, 2000);
    else if (wasRunning && state.report && state.report.cancelled) {
      showToast(t("library.check_cancelled", "Check stopped, the titles checked so far are kept"));
    }
  }

  const checkLabel = checkBtn?.querySelector("[data-check-label]");
  function setCheckLabel(running) {
    checkRunning = Boolean(running);
    const text = running ? t("library.check_cancel", "Stop check") : t("library.v2.run_check", "Run check");
    checkBtn.classList.toggle("is-cancel", Boolean(running));
    if (checkLabel) checkLabel.textContent = text;
    else checkBtn.textContent = text;
  }

  if (checkBtn) {
    checkBtn.addEventListener("click", async () => {
      if (checkRunning) {
        checkBtn.disabled = true;
        try {
          await apiSend("/api/library/check/cancel", "POST", {});
          showToast(t("library.check_stopping", "Stopping after the current title..."));
        } catch (error) {
          showToast(error.message);
          checkBtn.disabled = false;
        }
        return;
      }
      checkPanel.hidden = false;
      checkBtn.disabled = true;
      setCheckLabel(true);
      const scope = document.getElementById("libraryCheckScope");
      const body = {};
      if (scope && scope.value) body.path_ids = [scope.value];
      if (!lastCheckState || !lastCheckState.report) {
        checkReport.innerHTML = `<div class="empty-state">${t("library.check_running", "Checking...")}</div>`;
      }
      try {
        await apiSend("/api/library/check", "POST", body);
      } catch (error) {
        // 409: a check is already running (another tab, Auto-Sync): follow it
        if (error.status !== 409) {
          showToast(error.message);
          checkBtn.disabled = false;
          setCheckLabel(false);
          return;
        }
      }
      if (checkTimer) clearTimeout(checkTimer);
      pollCheck();
    });
  }

  checkReport.addEventListener("change", (event) => {
    const select = event.target.closest("[data-bulk-where]");
    if (select) bulkWhere = select.value;
  });

  // A report from an earlier run (or one still running) shows up right away
  apiFetch("/api/library/check/status")
    .then((state) => {
      if (state.report || state.running) {
        checkPanel.hidden = false;
        renderCheckReport(state);
        if (state.running) pollCheck();
      } else {
        renderHeadSummary(state);
      }
    })
    .catch(() => renderHeadSummary(null));
  // Homelab (#6): check one library or all of them
  (async function fillScope() {
    const scope = document.getElementById("libraryCheckScope");
    if (!scope) return;
    try {
      const data = await apiFetch("/api/library/locations");
      const seen = new Set();
      (data.locations || []).forEach((loc) => {
        const id = loc.custom_path_id ? String(loc.custom_path_id) : "default";
        if (seen.has(id) || loc.exists === false) return;
        seen.add(id);
        const option = document.createElement("option");
        option.value = id;
        option.textContent = loc.label;
        scope.appendChild(option);
      });
      scope.hidden = seen.size < 2;
    } catch (e) {
      scope.hidden = true;
    }
  })();

  // a "download everything missing" started earlier may still be running
  watchQueueAll(true);

  load();
})();
