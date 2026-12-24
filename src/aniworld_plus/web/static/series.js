/* The page of one title from the completeness report.
 *
 * Opened as /series?folder=<folder>&where=<where>. Everything shown comes from
 * GET /api/library/series (one report row plus the files on disk); every
 * action reuses the endpoint the check panel of the library page calls.
 */
(function () {
  "use strict";

  const page = document.getElementById("seriesPage");
  const body = document.getElementById("seriesBody");
  const crumb = document.getElementById("svCrumbTitle");
  if (!page || !body) return;

  const params = new URLSearchParams(window.location.search);
  const folder = params.get("folder") || "";
  const where = params.get("where") || "";
  const libraryUrl = page.dataset.libraryUrl || "/library";

  const view = {
    data: null,
    season: null,
    picked: null, // Set of picked episode URLs, null until the first render
    matchOpen: false,
    checking: false,
    progress: null,
    menuOpen: false,
    titles: null, // {season: {episode: {de, en, title}}} once loaded, else null
    titlesFor: null, // the series URL the titles were asked for
    listOpen: null // Set of season keys open in the episode list
  };
  const uiLang = window.UI_LANGUAGE === "de" ? "de" : "en";

  /* ===== Small helpers ===== */
  const escape = (value) => window.mfEscape(value);

  function fill(text, values) {
    let out = text;
    Object.keys(values || {}).forEach((key) => {
      out = out.split(`{${key}}`).join(String(values[key]));
    });
    return out;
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

  /* {season, episode} of an episode URL: "1".."n", "0" for specials, "films" */
  function parseUrl(url) {
    const episode = /staffel[-=](\d+)(?:\/episode-|&folge=)(\d+)/.exec(url || "");
    if (episode) return { season: String(Number(episode[1])), episode: Number(episode[2]) };
    const film = /filme\/film-(\d+)/.exec(url || "");
    if (film) return { season: "films", episode: Number(film[1]) };
    return null;
  }

  function episodeLabel(url) {
    const episode = /staffel[-=](\d+)(?:\/episode-|&folge=)(\d+)/.exec(url);
    if (episode) return `S${episode[1].padStart(2, "0")}E${episode[2].padStart(2, "0")}`;
    const film = /filme\/film-(\d+)/.exec(url);
    if (film) return t("library.film_n", "Film {n}").replace("{n}", film[1]);
    return url.split("/").filter(Boolean).pop() || url;
  }

  /* "S01E03" or "S01E03+S01E04" -> [{season, episode}] */
  function parseLabel(label) {
    const found = [];
    const re = /S(\d+)E(\d+)/g;
    let match;
    while ((match = re.exec(label || ""))) {
      found.push({ season: String(Number(match[1])), episode: Number(match[2]) });
    }
    return found;
  }

  function seasonName(key) {
    if (key === "films") return t("series.films", "Films");
    if (key === "0") return t("series.specials", "Specials");
    return t("series.season_n", "Season {n}").replace("{n}", key);
  }

  function seasonOrder(a, b) {
    const rank = (key) => (key === "films" ? 1e6 : key === "0" ? 1e5 : Number(key));
    return rank(a) - rank(b);
  }

  /* The episode title in the UI language (the endpoint picks it), or "" */
  function titleOf(season, episode) {
    const entry = view.titles && view.titles[season] && view.titles[season][String(episode)];
    return (entry && entry.title) || "";
  }

  function titleOfUrl(url) {
    const where = parseUrl(url);
    return where ? titleOf(where.season, where.episode) : "";
  }

  function hasTitles() {
    return Boolean(view.titles && Object.keys(view.titles).length);
  }

  const REASONS = {
    unreadable: () => t("library.file_unreadable", "unreadable"),
    "no-video": () => t("library.file_no_video", "no picture"),
    "no-audio": () => t("library.file_no_audio", "no sound"),
    short: () => t("library.file_short", "probably cut off")
  };

  function fileFacts(item) {
    const parts = [];
    if (item.duration) parts.push(`${Math.round(item.duration / 60)} min`);
    if (item.size) parts.push(formatSize(item.size));
    return parts.join(", ");
  }

  /* ===== The episode model ===== */
  const STATES = {
    present: { icon: "fa-check", label: () => t("series.state_present", "Present") },
    missing: { icon: "fa-circle", regular: true, label: () => t("series.state_missing", "Missing") },
    queued: { icon: "fa-clock-rotate-left", label: () => t("series.state_queued", "In queue") },
    downloading: { icon: "fa-arrow-down", label: () => t("series.state_downloading", "Downloading") },
    extra: { icon: "fa-circle", regular: true, label: () => t("series.state_extra", "Not loaded") },
    orphan: { icon: "fa-shuffle", label: () => t("series.state_orphan", "Not on the site") },
    elsewhere: { icon: "fa-layer-group", label: () => t("series.state_elsewhere", "In another library") },
    waiting: { icon: "fa-clock", regular: true, label: () => t("series.state_waiting", "Dub pending") },
    unreleased: { icon: "fa-hourglass-half", label: () => t("series.state_unreleased", "Not aired") },
    broken: { icon: "fa-circle-exclamation", label: () => t("series.state_broken", "Broken") },
    duplicate: { icon: "fa-clone", regular: true, label: () => t("series.state_duplicate", "Twice") },
    ignored: { icon: "fa-eye-slash", label: () => t("series.state_ignored", "Ignored") },
    unknown: { icon: "fa-question", label: () => t("series.state_unknown", "Unknown") }
  };
  const LEGEND_ORDER = ["present", "elsewhere", "orphan", "downloading", "queued", "missing", "extra", "waiting", "unreleased", "broken", "duplicate", "ignored", "unknown"];

  const GAP_FILL_MAX = 2000; // highest episode number gaps are filled up to

  /* "queued" / "downloading" when the episode is already in the queue (#14) */
  function queueState(data, url) {
    const states = (data && data.queue_states) || {};
    return states[url] || states[String(url || "").replace(/\/+$/, "")] || "";
  }
  /* Downloaded since the last check: the file is there, the report not yet */
  function onDisk(data, url) {
    const where = parseUrl(url);
    if (!where) return false;
    return (data.present || []).some((pair) => String(pair[0]) === where.season && Number(pair[1]) === where.episode);
  }

  /* #20: the file names behind an episode, shown on hover */
  function filesOf(season, number) {
    const files = (view.data && view.data.files) || {};
    const key = `${season === "films" ? 0 : season}:${number}`;
    return (files[key] || []).join("\n");
  }

  function buildSeasons(data) {
    const row = data.row || {};
    const seasons = new Map();
    // aniworld.to keeps its films as season 0 on disk (S00Exx) and lists them
    // as filme/film-N online: both belong under "Films", not "Specials"
    const zeroIsFilms = row.site !== "sto";
    const put = (where, state, extra) => {
      if (!where) return;
      if (zeroIsFilms && where.season === "0") where = { ...where, season: "films" };
      if (!seasons.has(where.season)) seasons.set(where.season, new Map());
      seasons.get(where.season).set(where.episode, { state, ...(extra || {}) });
    };
    const queued = (url, fallback) => queueState(data, url) || fallback;
    (row.missing_episodes || []).forEach((url) => put(parseUrl(url), queued(url, "missing"), { url }));
    (row.extras || []).forEach((url) => put(parseUrl(url), queued(url, "extra"), { url }));
    // #19: on disk in another library of the same series
    Object.entries(row.elsewhere || {}).forEach(([url, where]) => put(parseUrl(url), "elsewhere", { url, where }));
    (data.unreleased_episodes || []).forEach((url) => put(parseUrl(url), "unreleased", { url }));
    (data.waiting_episodes || []).forEach((url) => put(parseUrl(url), queued(url, "waiting"), { url }));
    (row.ignored_episodes || []).forEach((url) => put(parseUrl(url), "ignored", { url }));
    (data.present || []).forEach((pair) => put({ season: String(pair[0]), episode: Number(pair[1]) }, "present"));
    // #21: files under numbers the site does not list (library sorted differently)
    (row.orphans || []).forEach((pair) => put({ season: String(pair[0]), episode: Number(pair[1]) }, "orphan"));
    (row.problems || []).forEach((problem) => {
      const state = problem.kind === "broken" ? "broken" : "duplicate";
      parseLabel(problem.episode).forEach((where) => put(where, state, { problem }));
    });
    // Numbers no list names (numbering the check could not line up) stay visible
    seasons.forEach((episodes) => {
      const last = Math.max(...episodes.keys());
      // a date-like number (S01E20240101) would mean millions of cells
      if (!Number.isFinite(last) || last > GAP_FILL_MAX) return;
      for (let n = 1; n <= last; n += 1) {
        if (!episodes.has(n)) episodes.set(n, { state: "unknown" });
      }
    });
    return seasons;
  }

  function countStates(seasons) {
    const counts = {};
    seasons.forEach((episodes) =>
      episodes.forEach((entry) => {
        counts[entry.state] = (counts[entry.state] || 0) + 1;
      })
    );
    return counts;
  }

  /* ===== Rendering ===== */
  function render() {
    const data = view.data;
    const row = data.row;
    const title = row.matched_title || row.folder;
    crumb.textContent = title;
    document.title = `${title} - AniWorld Downloader`;

    const seasons = buildSeasons(data);
    const keys = [...seasons.keys()].sort(seasonOrder);
    if (!view.season || !seasons.has(view.season)) {
      view.season =
        keys.find((key) =>
          [...seasons.get(key).values()].some((e) => ["missing", "broken", "waiting"].includes(e.state))
        ) || keys[0] || null;
    }
    if (!view.picked) view.picked = new Set(pickable().filter((url) => (row.missing_episodes || []).includes(url)));
    if (!view.listOpen) view.listOpen = new Set(view.season ? [view.season] : []);

    const focusKey = keyOf(document.activeElement);
    // a re-render (a ticked box, a poll) must not throw the page or a
    // scrolled table back to the top
    const pageY = window.scrollY;
    const scrolled = [...body.querySelectorAll(".sv-table-wrap, .sv-list, [data-scroll-keep]")].map(
      (box) => [box.scrollTop, box.scrollLeft]
    );
    body.innerHTML =
      renderHeader(row, data, seasons) +
      (view.matchOpen ? renderMatchBox(row) : "") +
      renderStrip(seasons, keys) +
      `<div class="sv-panels">${renderMissing(row, data)}${renderHealth(row, data)}</div>` +
      renderEpisodeList(seasons, keys);
    const all = body.querySelector('[data-action="pick-all"]');
    if (all && !all.checked) all.indeterminate = pickedUrls().length > 0;
    if (view.matchOpen) wireMatch();
    else if (focusKey) restoreFocus(focusKey);
    [...body.querySelectorAll(".sv-table-wrap, .sv-list, [data-scroll-keep]")].forEach((box, index) => {
      if (!scrolled[index]) return;
      box.scrollTop = scrolled[index][0];
      box.scrollLeft = scrolled[index][1];
    });
    if (window.scrollY !== pageY) window.scrollTo(window.scrollX, pageY);
  }

  /* A re-render replaces the DOM: find the same control again afterwards */
  function keyOf(el) {
    if (!el || !body.contains(el)) return null;
    const target = el.closest("[data-action], summary[data-season]");
    if (!target) return null;
    return {
      action: target.dataset.action || "",
      season: target.dataset.season || "",
      url: target.dataset.url || "",
      file: target.dataset.file || ""
    };
  }

  function restoreFocus(key) {
    const found = [...body.querySelectorAll("[data-action], summary[data-season]")].find(
      (el) =>
        (el.dataset.action || "") === key.action &&
        (el.dataset.season || "") === key.season &&
        (el.dataset.url || "") === key.url &&
        (el.dataset.file || "") === key.file
    );
    if (found) found.focus({ preventScroll: true });
  }

  function ring(percent) {
    const radius = 26;
    const length = 2 * Math.PI * radius;
    const filled = (Math.max(0, Math.min(100, percent)) / 100) * length;
    return `<svg class="sv-ring" viewBox="0 0 64 64" aria-hidden="true">
        <circle class="sv-ring-track" cx="32" cy="32" r="${radius}" />
        <circle class="sv-ring-fill" cx="32" cy="32" r="${radius}"
          stroke-dasharray="${filled.toFixed(2)} ${length.toFixed(2)}" transform="rotate(-90 32 32)" />
      </svg>`;
  }

  const STATUS_CLASS = {
    complete: "status-completed",
    incomplete: "status-queued",
    "no-match": "status-cancelled",
    "search-failed": "status-cancelled",
    error: "status-failed"
  };

  function statusLabel(status) {
    const labels = {
      complete: t("library.check_complete", "Complete"),
      incomplete: t("library.check_incomplete", "Incomplete"),
      "no-match": t("library.check_no_match", "Not found online"),
      "search-failed": t("library.check_search_failed", "Search failed"),
      error: t("common.failed", "Failed")
    };
    return labels[status] || status;
  }

  function siteName(site) {
    return site === "sto" ? "s.to" : "aniworld.to";
  }

  function toggleSwitch(action, on, label, hint, icon) {
    return `<button type="button" class="sv-switch ${on ? "is-on" : ""}" role="switch" aria-checked="${on}"
        data-action="${action}" title="${escape(hint)}">
        <i class="fa-solid ${icon}" aria-hidden="true"></i>
        <span class="sv-switch-label">${escape(label)}</span>
        <span class="sv-switch-track" aria-hidden="true"><span class="sv-switch-knob"></span></span>
      </button>`;
  }

  function renderHeader(row, data, seasons) {
    const title = row.matched_title || row.folder;
    const ignored = (row.ignored_episodes || []).length;
    const matched = Boolean(row.series_url);
    const problems = (row.problems || []).length;
    const sub = [];
    if (row.where) sub.push(`<span><i class="fa-solid fa-folder" aria-hidden="true"></i> ${escape(row.where)}</span>`);
    if (row.site) sub.push(`<span><i class="fa-solid fa-globe" aria-hidden="true"></i> ${escape(siteName(row.site))}</span>`);
    if (matched && row.online_total) {
      sub.push(
        `<span>${escape(
          fill(t("series.have_of", "{have} of {total} episodes"), { have: row.have || 0, total: row.online_total })
        )}</span>`
      );
    } else {
      sub.push(`<span>${escape(fill(t("series.on_disk", "{n} episodes on disk"), { n: row.have || 0 }))}</span>`);
    }
    if ((row.languages || []).length) sub.push(`<span>${escape(row.languages.join(", "))}</span>`);

    let matchedLine = "";
    if (matched) {
      const link = `<a href="${escape(window.mfSafeUrl(row.series_url))}" target="_blank" rel="noopener noreferrer">${escape(
        row.matched_title || row.series_url
      )} <i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i></a>`;
      matchedLine = row.manual
        ? `<p class="sv-matched">${escape(t("library.matched_manual", "Matched by hand"))}: ${link}
            · <button type="button" class="sv-linkbtn" data-action="match-clear">${escape(t("library.unmatch", "undo"))}</button></p>`
        : row.folder === title
          ? `<p class="sv-matched">${link}</p>`
          : `<p class="sv-matched"><span class="sv-folder">${escape(row.folder)}</span> → ${link}</p>`;
    } else {
      matchedLine = `<p class="sv-matched sv-folder">${escape(row.folder)}</p>`;
    }

    let completeness = "";
    if (matched && row.online_total) {
      const total = Math.max(0, row.online_total - ignored);
      const percent = total ? Math.min(100, Math.round(((row.have || 0) / total) * 100)) : 100;
      const counts = [
        fill(t("series.n_present", "{n} present"), { n: row.have || 0 }),
        fill(t("series.n_missing", "{n} missing"), { n: row.missing || 0 }),
        fill(t("series.n_waiting", "{n} dub pending"), { n: row.waiting || 0 }),
        fill(t("series.n_broken", "{n} broken"), { n: problems })
      ];
      if (row.unreleased) counts.push(fill(t("series.n_unreleased", "{n} not aired"), { n: row.unreleased }));
      if (ignored) counts.push(fill(t("series.n_ignored", "{n} ignored"), { n: ignored }));
      completeness = `<div class="sv-complete" role="group" aria-label="${escape(t("series.completeness", "Completeness"))}">
          <div class="sv-ring-wrap">${ring(percent)}<span class="sv-ring-text">${percent}%</span></div>
          <div>
            <div class="sv-complete-title">${escape(t("series.completeness", "Completeness"))}</div>
            <div class="sv-complete-counts">${counts.map((c) => `<span>${escape(c)}</span>`).join("")}</div>
          </div>
        </div>`;
    } else {
      completeness = `<div class="sv-complete sv-complete-none">
          <i class="fa-solid fa-circle-question" aria-hidden="true"></i>
          <div>${escape(
            row.status === "search-failed"
              ? t("series.search_failed", "The search on the site failed during the last check, so nothing can be compared yet.")
              : row.status === "error"
                ? row.reason || t("common.failed", "Failed")
                : t("series.no_match", "This folder was not found online. Match it by hand to compare its episodes.")
          )}</div>
        </div>`;
    }

    const checkLabel = view.checking
      ? t("library.check_running", "Checking...") +
        (view.progress && view.progress.total ? ` ${view.progress.done || 0}/${view.progress.total}` : "")
      : t("series.recheck", "Check library");
    const actions = [
      `<button type="button" class="btn btn-primary sv-check" data-action="check" ${view.checking ? "disabled" : ""}
        title="${escape(t("series.recheck_hint", "Runs the completeness check for the whole library, then shows this title again."))}">
        <i class="fa-solid ${view.checking ? "fa-spinner fa-spin" : "fa-rotate"}" aria-hidden="true"></i> ${escape(checkLabel)}</button>`,
      `<button type="button" class="btn btn-secondary" data-action="check-one" ${view.checking || view.checkingOne ? "disabled" : ""}
        title="${escape(t("series.recheck_one_hint", "Checks only this title against the site again, without the cache."))}">
        <i class="fa-solid ${view.checkingOne ? "fa-spinner fa-spin" : "fa-arrows-rotate"}" aria-hidden="true"></i> ${escape(
          view.checkingOne ? t("library.check_running", "Checking...") : t("series.recheck_one", "Check this title")
        )}</button>`
    ];
    if (matched) {
      const auto = row.autosync !== false;
      actions.push(
        toggleSwitch(
          "cloud",
          auto,
          t("series.autosync", "Auto-Sync"),
          auto
            ? t("library.cloud_on", "Auto: new episodes download by themselves. Click for manual.")
            : t("library.cloud_off", "Manual: nothing downloads by itself. Click for auto."),
          "fa-cloud"
        )
      );
      const bell = row.notify !== false;
      actions.push(
        toggleSwitch(
          "bell",
          bell,
          t("series.telegram", "Telegram"),
          bell
            ? t("library.bell_on", "Telegram: a message when new episodes arrive. Click to mute.")
            : t("library.bell_off", "Telegram muted for this series. Click to turn on."),
          "fa-bell"
        )
      );
    }
    if (!matched || row.status === "no-match" || row.status === "search-failed") {
      actions.push(
        `<button type="button" class="btn btn-secondary" data-action="match-open" aria-expanded="${view.matchOpen}">
          <i class="fa-solid fa-link" aria-hidden="true"></i> ${escape(t("series.match", "Match manually"))}</button>`
      );
    }

    const poster = data.poster
      ? `<img src="${escape(window.mfSafeUrl(data.poster))}" alt="" onerror="this.remove()" />`
      : "";
    return `<header class="sv-head">
        <div class="sv-poster">${poster}<i class="fa-solid fa-film" aria-hidden="true"></i></div>
        <div class="sv-head-main">
          <div class="sv-title-row">
            <h1 class="sv-title">${escape(title)}</h1>
            <span class="status-pill ${STATUS_CLASS[row.status] || "status-queued"}">${escape(statusLabel(row.status))}</span>
            ${renderMenu(row, data, seasons)}
          </div>
          <p class="sv-sub">${sub.join('<span class="sv-dot" aria-hidden="true">·</span>')}</p>
          ${matchedLine}
          ${data.folder_path ? `<p class="sv-path" title="${escape(t("series.folder_hint", "Folder of this title on disk"))}"><i class="fa-regular fa-folder-open" aria-hidden="true"></i> <span class="sv-folder">${escape(data.folder_path)}</span></p>` : ""}
          ${completeness}
          ${renderOrphans(row)}
        </div>
        <div class="sv-actions">${actions.join("")}</div>
      </header>`;
  }

  /* #21: numbers on disk the site does not have */
  function renderOrphans(row) {
    const orphans = row.orphans || [];
    if (!orphans.length) return "";
    const codes = orphans
      .slice(0, 6)
      .map((pair) => `S${String(pair[0]).padStart(2, "0")}E${String(pair[1]).padStart(2, "0")}`)
      .join(", ");
    const more = orphans.length > 6 ? " …" : "";
    const off =
      row.autosync !== false
        ? ` <button type="button" class="sv-linkbtn" data-action="cloud">${escape(
            t("series.orphans_autosync_off", "Turn Auto-Sync off for this title")
          )}</button>`
        : "";
    return `<div class="sv-orphans" role="note">
        <i class="fa-solid fa-shuffle" aria-hidden="true"></i>
        <div>${escape(
          fill(
            t(
              "series.orphans",
              "{n} file(s) use episode numbers the site does not list ({codes}). Your library seems to be sorted differently, so episodes shown as missing may be on disk already. Auto-Sync loads nothing for this title until the numbering matches."
            ),
            { n: orphans.length, codes: codes + more }
          )
        )}${off}</div>
      </div>`;
  }

  /* ===== The "..." menu of the header ===== */
  function seasonMissing(seasons) {
    const current = seasons && view.season ? seasons.get(view.season) : null;
    if (!current) return [];
    return [...current.values()]
      .filter((entry) => (entry.state === "missing" || entry.state === "extra") && entry.url)
      .map((entry) => entry.url);
  }

  function renderMenu(row, data, seasons) {
    const matched = Boolean(row.series_url);
    const item = (action, icon, label, extra) =>
      `<button type="button" class="sv-menu-item" role="menuitem" tabindex="-1" data-action="${action}" ${extra || ""}>
          <i class="fa-solid ${icon}" aria-hidden="true"></i><span>${escape(label)}</span></button>`;
    const groups = [];
    const site = [];
    if (matched) {
      const href = window.mfSafeUrl(row.series_url);
      if (href) {
        site.push(
          `<a class="sv-menu-item" role="menuitem" tabindex="-1" data-action="open-site" href="${escape(href)}"
              target="_blank" rel="noopener noreferrer">
            <i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i><span>${escape(
              fill(t("series.menu_open_site", "Open on {site}"), { site: siteName(row.site) })
            )}</span></a>`
        );
      }
      site.push(item("copy-link", "fa-link", t("series.menu_copy_link", "Copy series link")));
    }
    if (data.folder_path) site.push(item("copy-path", "fa-folder-open", t("series.menu_copy_path", "Copy folder path")));
    if (site.length) groups.push(site);

    const match = [
      item(
        "match-open",
        "fa-magnifying-glass",
        matched ? t("series.menu_rematch", "Match to another series") : t("series.match", "Match manually")
      )
    ];
    if (row.manual) match.push(item("match-clear", "fa-link-slash", t("series.menu_match_clear", "Clear manual match")));
    groups.push(match);

    const episodes = [];
    const missing = seasonMissing(seasons);
    if (missing.length) {
      episodes.push(
        item(
          "ignore-season",
          "fa-ban",
          fill(t("series.menu_ignore_season", "Ignore missing of {season} ({n})"), {
            season: seasonName(view.season),
            n: missing.length
          })
        )
      );
    }
    const ignored = (row.ignored_episodes || []).length;
    if (ignored) {
      episodes.push(
        item("unignore-all", "fa-eye", fill(t("series.menu_unignore_all", "Show all ignored again ({n})"), { n: ignored }))
      );
    }
    episodes.push(
      item("check", "fa-rotate", t("series.recheck", "Check library"), view.checking ? 'aria-disabled="true" disabled' : "")
    );
    groups.push(episodes);

    return `<div class="sv-menu-wrap">
        <button type="button" class="sv-menu-btn" id="svMenuBtn" data-action="menu" aria-haspopup="menu"
          aria-expanded="${view.menuOpen}" aria-controls="svMenu" aria-label="${escape(t("series.menu", "More actions"))}"
          title="${escape(t("series.menu", "More actions"))}">
          <i class="fa-solid fa-ellipsis" aria-hidden="true"></i></button>
        <div class="sv-menu" id="svMenu" role="menu" aria-labelledby="svMenuBtn" ${view.menuOpen ? "" : "hidden"}>
          ${groups.map((group) => group.join("")).join('<div class="sv-menu-sep" role="separator"></div>')}
        </div>
      </div>`;
  }

  function menuItems() {
    return [...body.querySelectorAll("#svMenu .sv-menu-item:not([disabled])")];
  }

  function openMenu(focusLast) {
    view.menuOpen = true;
    const menu = document.getElementById("svMenu");
    const btn = document.getElementById("svMenuBtn");
    if (!menu || !btn) return;
    menu.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    const items = menuItems();
    const target = focusLast ? items[items.length - 1] : items[0];
    if (target) target.focus();
  }

  function closeMenu(returnFocus) {
    if (!view.menuOpen) return;
    view.menuOpen = false;
    const menu = document.getElementById("svMenu");
    const btn = document.getElementById("svMenuBtn");
    if (menu) menu.hidden = true;
    if (btn) {
      btn.setAttribute("aria-expanded", "false");
      if (returnFocus) btn.focus();
    }
  }

  document.addEventListener("click", (event) => {
    if (view.menuOpen && !event.target.closest(".sv-menu-wrap")) closeMenu(false);
  });

  body.addEventListener("keydown", (event) => {
    const btn = event.target.closest("#svMenuBtn");
    if (btn && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      openMenu(event.key === "ArrowUp");
      return;
    }
    if (!view.menuOpen || !event.target.closest(".sv-menu-wrap")) return;
    const items = menuItems();
    const index = items.indexOf(document.activeElement);
    if (event.key === "Escape") {
      event.preventDefault();
      closeMenu(true);
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      const next = items[(index + step + items.length) % items.length];
      if (next) next.focus();
    } else if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      const next = event.key === "Home" ? items[0] : items[items.length - 1];
      if (next) next.focus();
    } else if (event.key === "Tab") {
      closeMenu(false);
    }
  });

  function renderStrip(seasons, keys) {
    if (!keys.length) {
      return `<section class="sv-card sv-strip-card"><div class="empty-state">${escape(
        t("series.no_episodes", "No episode numbers could be read for this title.")
      )}</div></section>`;
    }
    const counts = (key) => {
      const episodes = [...seasons.get(key).values()];
      const have = episodes.filter((e) => ["present", "orphan", "broken", "duplicate"].includes(e.state)).length;
      return { have, total: episodes.length };
    };
    const tabs = keys
      .map((key) => {
        const active = key === view.season;
        return `<button type="button" class="sv-tab ${active ? "is-active" : ""}" role="tab"
            aria-selected="${active}" data-action="season" data-season="${escape(key)}">${escape(seasonName(key))}</button>`;
      })
      .join("");
    const current = seasons.get(view.season);
    const c = counts(view.season);
    const tiles = [...current.entries()]
      .sort((a, b) => a[0] - b[0])
      .map(([number, entry]) => {
        const info = STATES[entry.state];
        const code = view.season === "films" ? `F${String(number).padStart(2, "0")}` : `E${String(number).padStart(2, "0")}`;
        let hint = info.label();
        if (entry.state === "elsewhere" && entry.where) hint += `: ${entry.where}`;
        if (entry.problem && entry.problem.kind === "broken") {
          hint += ` – ${(REASONS[entry.problem.reason] || (() => entry.problem.reason))()}`;
        }
        const name = titleOf(view.season, number);
        const files = filesOf(view.season, number);
        const full = (name ? `${code} · ${name}: ${hint}` : `${code}: ${hint}`) + (files ? `\n${files}` : "");
        return `<li class="sv-tile is-${entry.state}" title="${escape(full)}">
            <span class="sv-tile-code">${escape(code)}</span>
            <i class="${info.regular ? "fa-regular" : "fa-solid"} ${info.icon}" aria-hidden="true"></i>
            <span class="sv-tile-label">${escape(info.label())}</span>
            <span class="sv-sr">${escape(name ? `${name}: ${hint}` : hint)}</span>
          </li>`;
      })
      .join("");
    const seasonCounts = countStates(new Map([[view.season, current]]));
    const legend = LEGEND_ORDER.filter((state) => seasonCounts[state])
      .map(
        (state) => `<span class="sv-legend-item"><span class="sv-swatch is-${state}" aria-hidden="true"></span>${escape(
          STATES[state].label()
        )} (${seasonCounts[state]})</span>`
      )
      .join("");
    return `<section class="sv-card sv-strip-card" aria-label="${escape(t("series.episodes", "Episodes"))}">
        <div class="sv-tabs-row">
          <div class="sv-tabs" role="tablist">${tabs}</div>
          <span class="sv-tab-count">${escape(fill(t("series.season_have", "{have} of {total} episodes"), c))}</span>
          ${((view.data.row || {}).languages || []).length ? `<span class="sv-copy-lang">${escape(t("series.copy_lang", "Your copy"))} ${langBadges(view.data.row.languages)}</span>` : ""}
        </div>
        <ol class="sv-strip">${tiles}</ol>
        <div class="sv-legend">${legend}</div>
      </section>`;
  }

  /* Language flags, the same badges the search dialog uses */
  const LANGUAGE_BADGES = {
    "German Dub": { flags: ["de"], text: "Dub", css: "badge-german-dub" },
    "German Sub": { flags: ["jp", "de"], text: "Sub", css: "badge-german-sub" },
    "English Dub": { flags: ["gb"], text: "Dub", css: "badge-english-dub" },
    "English Sub": { flags: ["jp", "gb"], text: "Sub", css: "badge-english-sub" },
    Japanese: { flags: ["jp"], text: "Dub", css: "badge-german-dub" }
  };

  const LANGUAGE_ORDER = ["German Dub", "German Sub", "English Dub", "English Sub", "Japanese"];

  function langBadges(labels) {
    if (!labels || !labels.length) return "";
    const rank = (label) => {
      const i = LANGUAGE_ORDER.indexOf(label);
      return i < 0 ? LANGUAGE_ORDER.length : i;
    };
    const badges = [...labels]
      .sort((a, b) => rank(a) - rank(b))
      .map((label) => {
        const badge = LANGUAGE_BADGES[label];
        if (!badge) return `<span class="lang-badge" title="${escape(label)}">${escape(label)}</span>`;
        const flags = badge.flags
          .map((flag) => `<img src="/static/flags/${flag}.svg" alt="" aria-hidden="true" />`)
          .join("");
        return `<span class="lang-badge ${badge.css}" title="${escape(label)}">${flags}${badge.text}</span>`;
      })
      .join("");
    return `<span class="lang-badges">${badges}</span>`;
  }

  function statusChip(state) {
    const info = STATES[state];
    return `<span class="sv-chip is-${state}"><i class="${info.regular ? "fa-regular" : "fa-solid"} ${info.icon}" aria-hidden="true"></i><span class="sv-chip-text">${escape(
      info.label()
    )}</span></span>`;
  }

  function renderMissing(row, data) {
    const missing = (row.missing_episodes || []).filter((url) => !onDisk(data, url));
    const extras = (row.extras || []).filter((url) => !onDisk(data, url));
    // what is already in the queue cannot be picked a second time
    const pickable = [...missing, ...extras].filter((url) => !queueState(data, url));
    const waiting = (data.waiting_episodes || []).filter((url) => !onDisk(data, url));
    const unreleased = data.unreleased_episodes || [];
    const ignored = row.ignored_episodes || [];
    const picked = view.picked;
    const n = [...picked].filter((url) => pickable.includes(url)).length;
    const lang = (row.languages || []).join(", ");

    let intro;
    if (!row.series_url) {
      intro = t("series.missing_unmatched", "Without a match there is nothing to compare against.");
    } else if (missing.length) {
      intro = fill(t("series.missing_intro", "{n} episodes are not in your library and can be downloaded."), {
        n: missing.length
      });
    } else {
      intro = t("series.missing_none", "Nothing is missing.");
    }

    const withTitles = hasTitles();
    const line = (url, listKind) => {
      const kind = queueState(data, url) || listKind;
      const selectable = kind === "missing" || kind === "extra";
      const reasons = {
        queued: t("series.reason_queued", "Waiting in the download queue"),
        downloading: t("series.reason_downloading", "Is being downloaded right now"),
        missing: t("series.reason_missing", "Not found in library"),
        extra: t("series.reason_extra", "Film or special, picked only on request"),
        waiting: fill(t("series.reason_waiting", "Not out in {lang} yet"), { lang: lang || "?" }),
        unreleased: t("series.reason_unreleased", "Listed, not aired yet")
      };
      const label = episodeLabel(url);
      const box = selectable
        ? `<input type="checkbox" data-action="pick" data-url="${escape(url)}" ${picked.has(url) ? "checked" : ""}
            aria-label="${escape(fill(t("series.pick_one", "Pick {ep}"), { ep: label }))}" />`
        : "";
      const name = titleOfUrl(url);
      let anyway = "";
      if (kind === "waiting") {
        const have = (data.episode_languages || {})[url] || [];
        const pick = LANGUAGE_ORDER.find((l) => have.includes(l) && l !== "Japanese");
        if (pick) {
          anyway = `<button type="button" class="btn btn-secondary btn-xs sv-anyway" data-action="queue-anyway"
              data-url="${escape(url)}" data-lang="${escape(pick)}"
              title="${escape(t("series.anyway_hint", "Load it now in this language; the folder keeps waiting for its own"))}">
              <i class="fa-solid fa-download" aria-hidden="true"></i> ${escape(fill(t("series.anyway", "Load in {lang}"), { lang: pick }))}</button>`;
        }
      }
      return `<tr class="${selectable ? "" : "is-info"}">
          <td class="sv-col-box">${box}</td>
          <td class="sv-col-ep">${escape(label)}</td>
          ${withTitles ? `<td class="sv-col-title" title="${escape(name)}">${escape(name)}</td>` : ""}
          <td title="${escape(reasons[kind])}">${statusChip(kind)}<span class="sv-reason-sub">${escape(reasons[kind])}</span></td>
          <td class="sv-col-lang">${langBadges((data.episode_languages || {})[url])}${anyway}</td>
        </tr>`;
    };

    const rows = [
      ...missing.map((url) => line(url, "missing")),
      ...extras.map((url) => line(url, "extra")),
      ...waiting.map((url) => line(url, "waiting")),
      ...unreleased.map((url) => line(url, "unreleased"))
    ];
    const allPicked = pickable.length > 0 && pickable.every((url) => picked.has(url));
    const table = rows.length
      ? `<div class="sv-table-wrap"><table class="sv-table">
          <thead><tr>
            <th class="sv-col-box">${
              pickable.length
                ? `<input type="checkbox" data-action="pick-all" ${allPicked ? "checked" : ""}
                    aria-label="${escape(t("series.pick_all", "Pick all"))}" />`
                : ""
            }</th>
            <th>${escape(t("series.col_episode", "Episode"))}</th>
            ${withTitles ? `<th class="sv-col-title">${escape(t("series.col_title", "Title"))}</th>` : ""}
            <th>${escape(t("series.col_status", "Status"))}</th>
            <th class="sv-col-lang">${escape(t("series.col_languages", "Online in"))}</th>
          </tr></thead>
          <tbody>${rows.join("")}</tbody>
        </table></div>`
      : "";

    const actions = pickable.length
      ? `<div class="sv-btn-row">
          <button type="button" class="btn btn-primary" data-action="queue-picked" ${n ? "" : "disabled"}>
            <i class="fa-solid fa-download" aria-hidden="true"></i> ${escape(fill(t("series.download_n", "Download selected ({n})"), { n }))}</button>
          <button type="button" class="btn btn-secondary" data-action="ignore-picked" ${n ? "" : "disabled"}>
            <i class="fa-solid fa-ban" aria-hidden="true"></i> ${escape(t("series.ignore", "Ignore"))}</button>
          <button type="button" class="btn btn-secondary" data-action="copy-cli" ${n ? "" : "disabled"}>
            <i class="fa-solid fa-code" aria-hidden="true"></i> ${escape(t("library.copy_cli", "Copy CLI command"))}</button>
        </div>`
      : "";

    const ignoredList = ignored.length
      ? `<div class="sv-ignored">
          <span class="sv-ignored-label">${escape(t("library.ignored_list", "Ignored"))}:</span>
          ${ignored
            .map(
              (url) => `<button type="button" class="chip" data-action="unignore" data-url="${escape(url)}"
                title="${escape(t("library.unignore", "Show again"))}"
                aria-label="${escape(`${t("library.unignore", "Show again")}: ${episodeLabel(url)}`)}">${escape(
                  episodeLabel(url)
                )} <i class="fa-solid fa-xmark" aria-hidden="true"></i></button>`
            )
            .join("")}
        </div>`
      : "";

    return `<section class="sv-card sv-missing">
        <h2><i class="fa-solid fa-download" aria-hidden="true"></i> ${escape(t("series.missing_title", "Missing episodes"))}</h2>
        <p class="sv-card-hint">${escape(intro)}</p>
        ${table}
        ${actions}
        ${ignoredList}
      </section>`;
  }

  function fileButtons(row, item, repairable, repairing, ignorable) {
    const parts = [];
    if (repairable) {
      parts.push(
        repairing
          ? `<span class="sv-chip is-waiting"><i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i>${escape(
              t("series.repairing", "Downloading again")
            )}</span>`
          : `<button type="button" class="btn btn-secondary btn-xs" data-action="file-repair" data-file="${escape(item.file)}"
              title="${escape(t("library.file_repair_hint", "Downloads the episode again. The old file is only removed once the new one reads fine."))}">
              <i class="fa-solid fa-download" aria-hidden="true"></i> ${escape(t("series.redownload", "Re-download"))}</button>`
      );
    }
    if (ignorable && !repairing) {
      parts.push(
        `<button type="button" class="btn btn-ghost btn-xs" data-action="file-ignore" data-file="${escape(item.file)}"
          title="${escape(t("series.file_ignore_hint", "The file is fine: stop reporting it. A changed or replaced file is checked again."))}">
          <i class="fa-solid fa-eye-slash" aria-hidden="true"></i> ${escape(t("series.file_ignore", "Ignore"))}</button>`
      );
    }
    parts.push(
      `<button type="button" class="btn btn-ghost btn-xs" data-action="file-delete" data-file="${escape(item.file)}">
        <i class="fa-solid fa-trash" aria-hidden="true"></i> ${escape(t("library.file_delete", "Delete"))}</button>`
    );
    return `<div class="sv-problem-actions">${parts.join("")}</div>`;
  }

  /* #22: files the user said are fine */
  function renderIgnoredFiles(row) {
    const names = row.ignored_files || [];
    if (!names.length) return "";
    const items = names
      .map(
        (name) => `<li class="sv-ignored-file">
            <span class="sv-problem-file" title="${escape(name)}">${escape(name.split("/").pop())}</span>
            <button type="button" class="sv-linkbtn" data-action="file-unignore" data-file="${escape(name)}">${escape(
              t("series.file_unignore", "Report again")
            )}</button>
          </li>`
      )
      .join("");
    return `<details class="sv-ignored-files">
        <summary>${escape(fill(t("series.files_ignored", "Ignored files ({n})"), { n: names.length }))}</summary>
        <ul>${items}</ul>
      </details>`;
  }

  function renderHealth(row, data) {
    const problems = row.problems || [];
    const repairing = new Set((data.repairs || []).map((r) => r.file));
    const items = problems
      .map((problem) => {
        if (problem.kind === "broken") {
          const why = (REASONS[problem.reason] || (() => problem.reason))();
          return `<li class="sv-problem is-broken">
              <i class="fa-solid fa-circle-exclamation sv-problem-icon" aria-hidden="true"></i>
              <div class="sv-problem-main">
                <div class="sv-problem-title">${escape(problem.episode)} – ${escape(why)}</div>
                <div class="sv-problem-file" title="${escape(problem.file)}">${escape(problem.file.split("/").pop())}</div>
                <div class="sv-problem-facts">${escape(fileFacts(problem))}</div>
              </div>
              ${fileButtons(row, problem, Boolean(row.series_url), repairing.has(problem.file), true)}
            </li>`;
        }
        const files = (problem.files || [])
          .map(
            (file) => `<div class="sv-dupe">
                <div class="sv-problem-main">
                  <div class="sv-problem-file" title="${escape(file.file)}">${escape(file.file.split("/").pop())}</div>
                  <div class="sv-problem-facts">${escape(fileFacts(file))}</div>
                </div>
                ${fileButtons(row, file, false, false)}
              </div>`
          )
          .join("");
        return `<li class="sv-problem is-duplicate">
            <i class="fa-regular fa-clone sv-problem-icon" aria-hidden="true"></i>
            <div class="sv-problem-main">
              <div class="sv-problem-title">${escape(problem.episode)} – ${escape(t("library.file_twice", "twice"))}</div>
              ${files}
            </div>
          </li>`;
      })
      .join("");

    const affected = new Set();
    problems.forEach((problem) => parseLabel(problem.episode).forEach((w) => affected.add(`${w.season}:${w.episode}`)));
    const issues = affected.size;
    const healthy = Math.max(0, (row.have || 0) - issues);
    const summary = `<div class="sv-summary">
        <h3>${escape(t("series.summary", "Summary"))}</h3>
        <dl>
          <div><dt><i class="fa-solid fa-circle-check is-ok" aria-hidden="true"></i>${escape(t("series.healthy", "Healthy episodes"))}</dt><dd>${healthy}</dd></div>
          <div><dt><i class="fa-solid fa-circle-exclamation is-bad" aria-hidden="true"></i>${escape(t("series.with_issues", "Episodes with file problems"))}</dt><dd>${issues}</dd></div>
          <div><dt><i class="fa-regular fa-circle is-muted" aria-hidden="true"></i>${escape(t("series.missing_files", "Missing episodes"))}</dt><dd>${row.missing || 0}</dd></div>
        </dl>
      </div>`;

    return `<section class="sv-card sv-health">
        <h2><i class="fa-solid fa-heart-pulse" aria-hidden="true"></i> ${escape(t("series.health_title", "File health"))}</h2>
        <p class="sv-card-hint">${escape(
          problems.length
            ? t("series.health_hint", "Problems the last check found in your downloaded files.")
            : t("series.health_ok", "The last check found no broken or duplicate files.")
        )}</p>
        ${items ? `<ul class="sv-problems">${items}</ul>` : ""}
        ${renderIgnoredFiles(row)}
        ${summary}
      </section>`;
  }

  /* ===== Episode list: one collapsible block per season ===== */
  function renderEpisodeList(seasons, keys) {
    if (!keys.length) return "";
    const blocks = keys
      .map((key) => {
        const entries = [...seasons.get(key).entries()].sort((a, b) => a[0] - b[0]);
        const have = entries.filter(([, e]) => ["present", "orphan", "broken", "duplicate"].includes(e.state)).length;
        const items = entries
          .map(([number, entry]) => {
            const name = titleOf(key, number);
            const label =
              key === "films"
                ? t("library.film_n", "Film {n}").replace("{n}", number)
                : fill(t("series.episode_n", "Episode {n}"), { n: number });
            const files = filesOf(key, number);
            return `<li class="sv-ep is-${entry.state}"${files ? ` title="${escape(files)}"` : ""}>
                <span class="sv-ep-num" aria-hidden="true">${escape(String(number).padStart(2, "0"))}</span>
                <span class="sv-ep-main">
                  <span class="sv-ep-label">${escape(label)}</span>
                  ${name ? `<span class="sv-ep-title" title="${escape(name)}">${escape(name)}</span>` : ""}
                </span>
                ${statusChip(entry.state)}
              </li>`;
          })
          .join("");
        const open = view.listOpen.has(key);
        return `<details class="sv-eplist-season" data-season="${escape(key)}" ${open ? "open" : ""}>
            <summary data-season="${escape(key)}">
              <i class="fa-solid fa-chevron-right sv-eplist-caret" aria-hidden="true"></i>
              <span class="sv-eplist-name">${escape(seasonName(key))}</span>
              <span class="sv-eplist-count">${escape(
                fill(t("series.season_have", "{have} of {total} episodes"), { have, total: entries.length })
              )}</span>
            </summary>
            <ol class="sv-eplist-items">${items}</ol>
          </details>`;
      })
      .join("");
    return `<section class="sv-card sv-eplist" aria-label="${escape(t("series.episode_list", "Episode list"))}">
        <h2><i class="fa-solid fa-list-ol" aria-hidden="true"></i> ${escape(t("series.episode_list", "Episode list"))}</h2>
        ${blocks}
      </section>`;
  }

  // "toggle" does not bubble: listen in the capture phase
  body.addEventListener(
    "toggle",
    (event) => {
      const details = event.target;
      if (!details.matches || !details.matches("details.sv-eplist-season") || !view.listOpen) return;
      if (details.open) view.listOpen.add(details.dataset.season);
      else view.listOpen.delete(details.dataset.season);
    },
    true
  );

  /* ===== Manual match (same search as the library check panel) ===== */
  function renderMatchBox(row) {
    const sto = row.site === "sto";
    return `<section class="sv-card sv-match check-match" data-site="${sto ? "sto" : "aniworld"}">
        <label class="sv-match-label" for="svMatchInput">${escape(t("series.match", "Match manually"))}</label>
        <input type="search" id="svMatchInput" class="check-match-input" value="${escape(cleanTitle(row.folder))}"
          placeholder="${escape(
            sto ? t("library.match_placeholder_sto", "Search s.to...") : t("library.match_placeholder", "Search aniworld.to...")
          )}" />
        <p class="sv-card-hint">${escape(
          t("series.match_hint", "Searches aniworld.to and s.to by title. You can also paste a series link from either site.")
        )}</p>
        <div class="check-match-results" id="svMatchResults"></div>
      </section>`;
  }

  /* "Adventure Time (2010) {tvdb-152831}" -> "Adventure Time": tags from
     other tools and dots/underscores only get in the search's way. */
  function cleanTitle(name) {
    return String(name || "")
      .replace(/\s*[([{].*$/, "")
      .replace(/[._;]+|\s+-\s+/g, " ")
      .replace(/\s+/g, " ")
      .trim() || String(name || "");
  }

  /* A pasted link from aniworld.to or s.to, cut back to the series page. */
  function seriesLinkOf(text) {
    let link;
    try {
      link = new URL(text.trim());
    } catch (e) {
      return null;
    }
    const host = link.hostname.replace(/^www\./, "");
    // slugs on both sites are lower case with dashes; "marvels_luke_cage"
    // used to stop at the underscore and match "marvels" (#15)
    const slugOf = (raw) => raw.toLowerCase().replace(/[_\s]+/g, "-").replace(/-+/g, "-").replace(/^-|-$/g, "");
    let m = /^\/anime\/(?:stream\/)?([\w%-]+)/i.exec(link.pathname);
    if (host === "aniworld.to" && m) {
      const slug = slugOf(decodeURIComponent(m[1]));
      return { url: `https://aniworld.to/anime/stream/${slug}`, slug, site: "aniworld.to" };
    }
    m = /^\/serie\/(?:stream\/)?([\w%-]+)/i.exec(link.pathname);
    if (m) {
      const slug = slugOf(decodeURIComponent(m[1]));
      return { url: `${link.protocol}//${link.host}/serie/${slug}`, slug, site: host };
    }
    return null;
  }
  function slugTitle(slug) {
    return slug.replace(/-/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function wireMatch() {
    const box = body.querySelector(".sv-match");
    const input = document.getElementById("svMatchInput");
    const results = document.getElementById("svMatchResults");
    if (!box || !input || !results) return;
    const sto = box.dataset.site === "sto";
    let timer = null;
    let seq = 0;
    const pickButton = (hit, site) => `<button type="button" class="check-suggestion" data-action="match-pick"
        data-url="${escape(hit.url)}" data-title="${escape(hit.title)}">
        ${hit.poster_url && window.mfSafeUrl(hit.poster_url) ? `<img src="${escape(window.mfSafeUrl(hit.poster_url))}" alt="" loading="lazy" />` : ""}
        <span>${escape(hit.title)}</span>${site ? `<small class="sv-match-site">${escape(site)}</small>` : ""}</button>`;
    const run = async () => {
      const raw = input.value.trim();
      const link = seriesLinkOf(raw);
      if (link) {
        seq++;
        results.innerHTML = pickButton({ url: link.url, title: slugTitle(link.slug) }, link.site);
        return;
      }
      const keyword = cleanTitle(raw);
      // s.to has no local catalogue: every search goes to the site
      if (keyword.length < (sto ? 3 : 2)) {
        results.innerHTML = "";
        return;
      }
      const mine = ++seq;
      results.innerHTML = `<div class="sync-row-detail">${escape(t("library.match_searching", "Searching..."))}</div>`;
      // The library's own site first, then the other one: a cartoon can sit
      // in the anime library and still only be on s.to (#11)
      const searchAniworld = async () => {
        let found = await apiFetch(`/api/library/catalog?q=${encodeURIComponent(keyword)}`);
        if (!(found.results || []).length) found = await apiSend("/api/search", "POST", { site: "aniworld", keyword });
        return (found.results || []).map((hit) => ({ hit, site: "aniworld.to" }));
      };
      const searchSto = async () =>
        keyword.length < 3
          ? []
          : ((await apiSend("/api/search", "POST", { site: "sto", keyword })).results || []).map((hit) => ({ hit, site: "s.to" }));
      let hits = [];
      let failed = null;
      for (const search of sto ? [searchSto, searchAniworld] : [searchAniworld, searchSto]) {
        try {
          hits = await search();
        } catch (error) {
          failed = failed || error;
          hits = [];
        }
        if (mine !== seq) return;
        if (hits.length) break;
      }
      if (!hits.length && failed) {
        results.innerHTML = `<div class="sync-row-detail">${escape(failed.message)}</div>`;
        return;
      }
      results.innerHTML = hits.length
        ? hits.slice(0, 8).map(({ hit, site }) => pickButton(hit, site)).join("")
        : `<div class="sync-row-detail">${escape(t("library.match_none", "Nothing found, try another spelling."))}</div>`;
    };
    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(run, sto ? 500 : 150);
    });
    input.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        view.matchOpen = false;
        render();
      }
    });
    input.focus();
    input.select();
    run();
  }

  /* ===== Loading ===== */
  function renderEmpty(message) {
    crumb.textContent = folder || t("series.unknown", "Unknown title");
    body.innerHTML = `<section class="sv-card sv-empty">
        <i class="fa-solid fa-folder-open" aria-hidden="true"></i>
        <h1>${escape(t("series.not_found_title", "This title is not in the last check"))}</h1>
        <p>${escape(message)}</p>
        <a class="btn btn-primary" href="${escape(libraryUrl)}"><i class="fa-solid fa-arrow-left" aria-hidden="true"></i> ${escape(
          t("series.back", "Back to the library")
        )}</a>
      </section>`;
  }

  async function load() {
    if (!folder) {
      renderEmpty(t("series.no_folder", "The link does not name a title folder."));
      return;
    }
    let data;
    try {
      data = await apiFetch(
        `/api/library/series?folder=${encodeURIComponent(folder)}&where=${encodeURIComponent(where)}`,
        { timeoutMs: 30000 }
      );
    } catch (error) {
      renderEmpty(error.message);
      return;
    }
    if (!data.row) {
      renderEmpty(t("series.not_found", "Run the completeness check in the library, or open the title from there again."));
      return;
    }
    view.data = data;
    if (data.running && !view.checking) {
      view.checking = true;
      pollCheck();
    }
    render();
    loadTitles();
    // queued episodes turn into "downloading", then into files (#14)
    clearTimeout(view.queueTimer);
    if (Object.keys(data.queue_states || {}).length) {
      view.queueTimer = setTimeout(() => {
        if (view.matchOpen || view.menuOpen || document.hidden) view.queueTimer = setTimeout(load, 15000);
        else load();
      }, 15000);
    }
  }

  /* Titles come after the page: the first visit may have to load the season pages */
  async function loadTitles() {
    const row = view.data && view.data.row;
    const url = row && row.series_url;
    if (!url) {
      view.titles = null;
      view.titlesFor = null;
      return;
    }
    if (view.titlesFor === url) return;
    view.titlesFor = url;
    let found;
    try {
      found = await apiFetch(
        `/api/library/series/titles?folder=${encodeURIComponent(folder)}&where=${encodeURIComponent(
          where
        )}&lang=${uiLang}`,
        { timeoutMs: 90000 }
      );
    } catch {
      return; // no titles, the page works without them
    }
    if (!view.data || !view.data.row || view.data.row.series_url !== url) return;
    view.titles = found && typeof found.titles === "object" ? found.titles : null;
    if (!hasTitles()) return;
    // Do not pull an open search box or menu out from under the user
    if (!view.matchOpen && !view.menuOpen) render();
  }

  async function pollCheck() {
    let state;
    try {
      state = await apiFetch("/api/library/check/status", { timeoutMs: 15000 });
    } catch (error) {
      view.checking = false;
      showToast(error.message);
      if (view.data) render();
      return;
    }
    view.progress = state.progress;
    if (state.running) {
      view.checking = true;
      // an open manual match (typed text, hits) or menu is not reset every 2 s
      if (view.data && !view.matchOpen && !view.menuOpen) render();
      setTimeout(pollCheck, 2000);
      return;
    }
    view.checking = false;
    view.progress = null;
    view.picked = null;
    await load();
  }

  /* ===== Actions ===== */
  function pickable() {
    const row = view.data.row;
    // in the queue or on disk since the last check: nothing left to pick
    return [...(row.missing_episodes || []), ...(row.extras || [])].filter(
      (url) => !queueState(view.data, url) && !onDisk(view.data, url)
    );
  }

  function pickedUrls() {
    const allowed = new Set(pickable());
    return [...view.picked].filter((url) => allowed.has(url));
  }

  function cliCommand(urls) {
    const preferred = ["German Dub", "German Sub", "English Dub", "English Sub"];
    const have = view.data.row.languages || [];
    const language = preferred.find((label) => have.includes(label)) || have[0];
    const quote = (value) => `'${String(value).replace(/'/g, "'\\''")}'`;
    return ["aniworldplus --no-menu --action Download", language ? `--language ${quote(language)}` : "", ...urls.map(quote)]
      .filter(Boolean)
      .join(" ");
  }

  body.addEventListener("change", (event) => {
    const el = event.target.closest("[data-action]");
    if (!el || !view.data) return;
    if (el.dataset.action === "pick") {
      if (el.checked) view.picked.add(el.dataset.url);
      else view.picked.delete(el.dataset.url);
      render();
    } else if (el.dataset.action === "pick-all") {
      view.picked = new Set(el.checked ? pickable() : []);
      render();
    }
  });

  body.addEventListener("click", async (event) => {
    if (event.target.closest('a[data-action="open-site"]')) {
      closeMenu(false); // the link itself opens the site in a new tab
      return;
    }
    const el = event.target.closest("button[data-action]");
    if (!el || !view.data) return;
    const action = el.dataset.action;
    const row = view.data.row;

    if (action === "menu") {
      if (view.menuOpen) closeMenu(false);
      else openMenu(false);
      return;
    }
    if (el.closest("#svMenu")) closeMenu(false);
    if (action === "copy-link" || action === "copy-path") {
      const text = action === "copy-link" ? row.series_url : view.data.folder_path;
      copyText(text).then(
        () =>
          showToast(
            action === "copy-link"
              ? t("series.copied_link", "Series link copied")
              : t("series.copied_path", "Folder path copied")
          ),
        () => window.prompt(t("series.copy_prompt", "Copy:"), text)
      );
      return;
    }
    if (action === "ignore-season") {
      const seasons = buildSeasons(view.data);
      const urls = seasonMissing(seasons);
      if (!urls.length) return;
      const question = fill(t("series.ignore_season_confirm", "Ignore the {n} missing episodes of {season}?"), {
        n: urls.length,
        season: seasonName(view.season)
      });
      if (!window.confirm(question)) return;
    }
    if (action === "unignore-all") {
      const question = fill(t("series.unignore_all_confirm", "Show all {n} ignored episodes again?"), {
        n: (row.ignored_episodes || []).length
      });
      if (!window.confirm(question)) return;
    }
    if (action === "season") {
      view.season = el.dataset.season;
      render();
      const tab = body.querySelector(`.sv-tab[data-season="${CSS.escape(view.season)}"]`);
      if (tab) tab.focus();
      return;
    }
    if (action === "match-open") {
      view.matchOpen = !view.matchOpen;
      render();
      return;
    }
    if (action === "copy-cli") {
      const urls = pickedUrls();
      if (!urls.length) return;
      const command = cliCommand(urls);
      copyText(command).then(
        () => showToast(t("library.copied_cli", "Command copied ({n} episodes)").replace("{n}", urls.length)),
        () => window.prompt(t("library.copy_cli", "Copy CLI command"), command)
      );
      return;
    }
    if (action === "file-delete") {
      const name = el.dataset.file.split("/").pop();
      const question = t("library.file_delete_confirm", "Delete {file} from {folder}?")
        .replace("{file}", name)
        .replace("{folder}", row.folder);
      if (!window.confirm(question)) return;
    }
    if (action === "file-repair") {
      const name = el.dataset.file.split("/").pop();
      const question = t(
        "library.file_repair_confirm",
        "Download {file} again? The old file is kept until the new one reads fine."
      ).replace("{file}", name);
      if (!window.confirm(question)) return;
    }

    el.disabled = true;
    try {
      if (action === "check-one") {
        view.checkingOne = true;
        render();
        try {
          await apiSend("/api/library/check/one", "POST", { folder, where });
        } finally {
          view.checkingOne = false;
        }
        view.picked = null;
        await load();
        return;
      }
      if (action === "check") {
        await apiSend("/api/library/check", "POST");
        view.checking = true;
        view.progress = null;
        render();
        pollCheck();
        return;
      } else if (action === "cloud") {
        const enabled = row.autosync === false;
        await apiSend("/api/library/autosync", "POST", {
          series_url: row.series_url,
          title: row.matched_title || row.folder,
          enabled
        });
        showToast(
          enabled
            ? t("library.cloud_now_on", "Auto: this series now downloads by itself")
            : t("library.cloud_now_off", "Manual: this series no longer downloads by itself")
        );
      } else if (action === "bell") {
        const enabled = row.notify === false;
        await apiSend("/api/library/notify", "POST", { series_url: row.series_url, enabled });
        showToast(
          enabled
            ? t("library.bell_now_on", "Telegram: you get a message for new episodes")
            : t("library.bell_now_off", "Telegram: no more messages for this series")
        );
      } else if (action === "queue-anyway") {
        const res = await apiSend("/api/library/queue-language", "POST", {
          folder: row.folder,
          where: row.where || "",
          episodes: [el.dataset.url],
          language: el.dataset.lang
        });
        showToast(
          res.status === "queued"
            ? fill(t("series.anyway_queued", "Queued in {lang}"), { lang: el.dataset.lang })
            : t("series.anyway_busy", "This episode is already in the queue")
        );
        if (res.status === "queued") el.disabled = true;
      } else if (action === "queue-picked") {
        const res = await apiSend("/api/library/queue-missing", "POST", {
          folder: row.folder,
          where: row.where || "",
          episodes: pickedUrls()
        });
        if (res.status === "queued") view.picked = null;
        showToast(
          res.status === "queued"
            ? t("library.queued_n", "{n} episode(s) queued").replace("{n}", res.episodes)
            : res.reason ||
                (res.status === "up-to-date"
                  ? t("library.queue_uptodate", "Already complete, the list was updated")
                  : t("library.queue_nothing", "Nothing to queue"))
        );
      } else if (["ignore-picked", "unignore", "ignore-season", "unignore-all"].includes(action)) {
        const ignore = action === "ignore-picked" || action === "ignore-season";
        const episodes =
          action === "ignore-picked"
            ? pickedUrls()
            : action === "ignore-season"
              ? seasonMissing(buildSeasons(view.data))
              : action === "unignore-all"
                ? [...(row.ignored_episodes || [])]
                : [el.dataset.url];
        await apiSend("/api/library/check/ignore", "POST", {
          folder: row.folder,
          where: row.where || "",
          episodes,
          ignore
        });
        view.picked = null;
        showToast(
          ignore
            ? t("library.ignored_now", "{n} episode(s) ignored").replace("{n}", episodes.length)
            : t("library.unignored_now", "Shown again")
        );
      } else if (action === "file-repair") {
        const res = await apiSend("/api/library/file/repair", "POST", {
          folder: row.folder,
          where: row.where || "",
          file: el.dataset.file
        });
        showToast(
          t("library.file_repair_started", "{episode} is being downloaded again").replace("{episode}", res.episode || "")
        );
      } else if (action === "file-ignore" || action === "file-unignore") {
        await apiSend("/api/library/file/ignore", "POST", {
          folder: row.folder,
          where: row.where || "",
          file: el.dataset.file,
          ignore: action === "file-ignore"
        });
        showToast(
          action === "file-ignore"
            ? t("series.file_ignored", "Ignored, the file is no longer reported")
            : t("series.file_reported", "The file is reported again")
        );
      } else if (action === "file-delete") {
        await apiSend("/api/library/file/delete", "POST", {
          folder: row.folder,
          where: row.where || "",
          file: el.dataset.file
        });
        showToast(t("library.file_deleted", "Deleted"));
      } else if (action === "match-pick") {
        // matching re-checks the title online and can take a few seconds (#11)
        body.querySelectorAll('button[data-action="match-pick"]').forEach((b) => (b.disabled = true));
        el.classList.add("is-busy");
        el.insertAdjacentHTML(
          "beforeend",
          `<small class="sv-match-busy"><i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i> ${escape(
            t("series.match_busy", "Matching and checking...")
          )}</small>`
        );
        try {
          await apiSend("/api/library/match", "POST", {
            folder: row.folder,
            where: row.where || "",
            series_url: el.dataset.url,
            title: el.dataset.title
          });
        } catch (error) {
          body.querySelectorAll('button[data-action="match-pick"]').forEach((b) => (b.disabled = false));
          el.classList.remove("is-busy");
          el.querySelector(".sv-match-busy")?.remove();
          if (error.status === 404) {
            showToast(t("series.match_not_found", "The site has no series under this link. Check the spelling."));
            return;
          }
          throw error;
        }
        view.matchOpen = false;
        view.picked = null;
        showToast(t("library.match_saved", "Matched"));
      } else if (action === "match-clear") {
        await apiSend("/api/library/match/clear", "POST", { folder: row.folder });
        view.picked = null;
      } else {
        el.disabled = false;
        return;
      }
    } catch (error) {
      showToast(error.message);
      el.disabled = false;
      return;
    }
    await load();
  });

  load();
})();
