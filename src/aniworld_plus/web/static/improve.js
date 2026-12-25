/* The improve page: missing episodes, better versions, what still waits.
 *
 * Four tabs over four APIs (/api/library/check, /api/upgrades,
 * /api/audio-tags and /api/watchlist). The tab is kept in the address, so a push can link to one.
 */
(function () {
  const page = document.getElementById("improvePage");
  if (!page) return;

  /* ===== Shared ===== */
  const byId = (id) => document.getElementById(id);
  const locale = window.UI_LANGUAGE || undefined;

  function when(value, utc) {
    if (!value) return "";
    // The database stores UTC without saying so, the report names its zone
    const date = new Date(utc ? String(value).replace(" ", "T") + "Z" : value);
    if (isNaN(date.getTime())) return "";
    return date.toLocaleString(locale, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  }

  function lastRun(node, value, utc) {
    const text = when(value, utc);
    node.textContent = text ? t("watchlist.last_run", "Last check {when}", { when: text }) : "";
  }

  function setCount(name, n) {
    document.querySelectorAll(`[data-count="${name}"]`).forEach((node) => {
      node.textContent = n || n === 0 ? n : "";
    });
  }

  function poster(url, title) {
    const initial = esc((String(title).trim()[0] || "?").toUpperCase());
    return `<span class="imp-poster" aria-hidden="true"><span>${initial}</span>${
      url ? `<img loading="lazy" decoding="async" alt="" src="${esc(url)}" referrerpolicy="no-referrer" onerror="this.remove()" />` : ""
    }</span>`;
  }

  const empty = (icon, text) =>
    `<div class="empty-state imp-empty"><i class="fa-solid ${icon}" aria-hidden="true"></i><p>${esc(text)}</p></div>`;

  const byTitle = (a, b) => String(a.title).localeCompare(String(b.title), undefined, { sensitivity: "base" });

  /* A re-render must not throw the keyboard back to the top of the page */
  function paint(node, html) {
    if (node._html === html) return;
    const active = node.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    const open = [...node.querySelectorAll("details[data-group][open]")].map((d) => d.dataset.group);
    node.innerHTML = html;
    node._html = html;
    node.querySelectorAll("details[data-group]").forEach((d) => (d.open = open.includes(d.dataset.group)));
    if (active) [...node.querySelectorAll("[data-key]")].find((n) => n.dataset.key === active)?.focus({ preventScroll: true });
  }

  /* ===== Tabs ===== */
  const tabs = [...page.querySelectorAll("[data-tab]")];

  function showTab(name, focus) {
    const tab = tabs.find((node) => node.dataset.tab === name) || tabs[0];
    tabs.forEach((node) => {
      const on = node === tab;
      node.setAttribute("aria-selected", String(on));
      node.tabIndex = on ? 0 : -1;
      byId(`panel-${node.dataset.tab}`).hidden = !on;
    });
    if (focus) tab.focus();
  }

  function pickTab(name, focus) {
    history.replaceState(null, "", `#${name}`);
    showTab(name, focus);
  }

  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => pickTab(tab.dataset.tab));
    tab.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      pickTab(tabs[(index + step + tabs.length) % tabs.length].dataset.tab, true);
    });
  });
  window.addEventListener("hashchange", () => showTab(location.hash.slice(1)));
  showTab(location.hash.slice(1));

  /* ===== Missing episodes, and titles whose dub is still to come ===== */
  if (page.dataset.library === "1") missingTab();

  function missingTab() {
    const list = byId("missList");
    const all = byId("missAll");
    const checkBtn = byId("missCheck");
    const pickBar = byId("missPick");
    const loadBtn = byId("missPickLoad");
    const picked = new Set();
    const places = new Map(); // library name -> query of its posters
    let watched = {}; // folder name -> when it was last watched, and what is left
    let rows = [];
    let running = false;
    let job = null;
    let timer = null;
    let jobTimer = null;

    const keyOf = (row) => `${row.where || ""}|${row.folder}`;
    const nameOf = (row) => row.matched_title || row.folder;
    const seriesHref = (row) =>
      `/series?folder=${encodeURIComponent(row.folder)}&where=${encodeURIComponent(row.where || "")}`;

    function posterOf(row) {
      if (!places.has(row.where || "")) return "";
      const params = new URLSearchParams(places.get(row.where || ""));
      params.set("folder", row.folder);
      return `/api/library/poster?${params}`;
    }

    function queuedOf(row) {
      const missing = new Set(row.missing_episodes || []);
      return (row.queued_episodes || []).filter((url) => missing.has(url)).length;
    }
    const openOf = (row) => Math.max(0, (row.missing || 0) - queuedOf(row));

    function notes(row) {
      const parts = [t("improve.have", "{have} of {total}", { have: row.have, total: row.online_total })];
      const queued = queuedOf(row);
      if (queued) parts.push(t("improve.queued_n", "{n} in the queue", { n: queued }));
      if (row.waiting) parts.push(t("improve.waiting_n", "{n} wait for the dub", { n: row.waiting }));
      return parts.join(" · ");
    }

    /* Seen lately first, the rest by how much is missing */
    const seenOf = (row) => watched[row.folder];
    const inOrder = (a, b) =>
      (seenOf(b)?.at || "").localeCompare(seenOf(a)?.at || "") ||
      b.missing - a.missing || nameOf(a).localeCompare(nameOf(b));

    function seenNote(row) {
      const seen = seenOf(row);
      if (!seen) return "";
      const days = Math.floor((Date.now() - new Date(seen.at)) / 864e5);
      const last = days < 1 ? t("improve.seen_today", "Watched today")
        : days === 1 ? t("improve.seen_yesterday", "Watched yesterday")
          : t("improve.seen_days", "Watched {n} days ago", { n: days });
      const left = !seen.left ? t("improve.left_none", "nothing left to watch")
        : seen.left === 1 ? t("improve.left_one", "1 episode left")
          : t("improve.left_n", "{n} episodes left", { n: seen.left });
      return `<span class="imp-meta imp-seen${seen.left ? "" : " is-out"}"><i class="fa-solid fa-play" aria-hidden="true"></i> ${esc(last)} · ${esc(left)}</span>`;
    }

    function bar(row) {
      const percent = row.online_total ? Math.min(100, Math.floor((row.have / row.online_total) * 100)) : 0;
      return `<span class="imp-track"><span style="width:${percent}%"></span></span>`;
    }

    function missingRow(row) {
      const key = keyOf(row);
      const title = nameOf(row);
      const n = openOf(row);
      const text = row.missing === 1
        ? t("improve.missing_one", "1 missing") : t("improve.missing_n", "{n} missing", { n: row.missing });
      return `<div class="imp-row imp-miss" role="listitem">
        <label class="imp-check"><input type="checkbox" data-pick="${esc(key)}" data-key="p${esc(key)}" ${picked.has(key) ? "checked" : ""} ${n && !job ? "" : "disabled"}
          aria-label="${esc(t("improve.select_one", "Select {title}", { title }))}" /></label>
        ${poster(posterOf(row), title)}
        <div class="imp-main">
          <a class="imp-name" href="${esc(seriesHref(row))}">${esc(title)}</a>
          ${bar(row)}
          <span class="imp-meta">${esc(notes(row))}</span>
          ${seenNote(row)}
        </div>
        <span class="imp-number">${esc(text)}</span>
        <button type="button" class="btn btn-secondary imp-btn" data-load="${esc(key)}" data-key="l${esc(key)}" ${n && !job ? "" : "disabled"}
          aria-label="${esc(t("improve.load_title", "{title}: load {n} missing episodes", { title, n }))}">${esc(t("improve.load", "Load"))}</button>
      </div>`;
    }

    const LANGUAGES_DE = {
      "German Dub": "Deutsch", "German Sub": "Deutsch mit Untertiteln",
      "English Dub": "Englisch", "English Sub": "Englisch mit Untertiteln"
    };
    function dubRow(row) {
      const title = nameOf(row);
      const lang = (row.languages || []).map((name) => (window.UI_LANGUAGE === "de" && LANGUAGES_DE[name]) || name).join(", ");
      const text = row.waiting === 1
        ? t("improve.dub_one", "1 episode not out in {lang} yet", { lang })
        : t("improve.dub_n", "{n} episodes not out in {lang} yet", { n: row.waiting, lang });
      return `<div class="imp-row" role="listitem">
        ${poster(posterOf(row), title)}
        <div class="imp-main">
          <a class="imp-name" href="${esc(seriesHref(row))}">${esc(title)}</a>
          <span class="imp-meta">${esc(text)}</span>
        </div></div>`;
    }

    function renderPick() {
      const chosen = rows.filter((row) => picked.has(keyOf(row)));
      const free = rows.filter(openOf);
      const n = chosen.reduce((sum, row) => sum + openOf(row), 0);
      byId("missAllWrap").hidden = free.length < 2;
      all.disabled = Boolean(job);
      all.checked = free.length > 0 && chosen.length === free.length;
      all.indeterminate = chosen.length > 0 && chosen.length < free.length;
      pickBar.hidden = !job && !chosen.length;
      loadBtn.hidden = Boolean(job);
      byId("missPickText").textContent = job
        ? t("improve.queueing", "Queueing... {done}/{total}", { done: job.done || 0, total: job.total || "?" })
        : chosen.length === 1
          ? t("improve.picked_one", "1 series · {n} episodes", { n })
          : t("improve.picked_n", "{m} series · {n} episodes", { m: chosen.length, n });
    }

    let checked = false;
    function render() {
      const missing = rows;
      missing.forEach((row) => { if (!openOf(row)) picked.delete(keyOf(row)); });
      setCount("missing", checked ? missing.length : null);
      paint(list, missing.length
        ? missing.map(missingRow).join("")
        : empty("fa-circle-check", checked
          ? t("improve.nothing_missing", "Nothing is missing.")
          : t("improve.not_checked", "The library was not checked yet. Start with \"Check now\".")));
      renderPick();
    }

    async function load() {
      clearTimeout(timer);
      let data;
      try {
        data = await apiFetch("/api/library/check/status");
      } catch (error) {
        if (!checked) paint(list, `<div class="empty-state">${esc(error.message)}</div>`);
        if (running) timer = setTimeout(load, 5000); // a dropped poll is retried
        return;
      }
      running = Boolean(data.running);
      const report = data.report;
      checked = Boolean(report);
      const results = (report && report.results) || [];
      rows = results
        .filter((row) => row.missing && row.series_url && !row.unavailable)
        .sort(inOrder);
      const known = new Set(rows.map(keyOf));
      picked.forEach((key) => { if (!known.has(key)) picked.delete(key); });
      const dubs = results.filter((row) => row.waiting && !row.missing && !row.unavailable);
      byId("dubWrap").hidden = !dubs.length;
      paint(byId("dubList"), dubs.map(dubRow).join(""));
      setCount("dub", dubs.length);
      waitingCount("dub", dubs.length);

      checkBtn.disabled = false;
      checkBtn.querySelector("span").textContent = running
        ? t("improve.check_stop", "Stop check") : t("improve.check", "Check now");
      if (running) {
        const p = data.progress || {};
        byId("missLast").textContent = t("improve.checking", "Checking... {done}/{total}", { done: p.done || 0, total: p.total || "?" });
        timer = setTimeout(load, 2000);
      } else {
        lastRun(byId("missLast"), report && report.finished_at);
      }
      render();
    }

    /* Queueing runs on the server; closing the page does not stop it */
    async function follow(quiet) {
      clearTimeout(jobTimer);
      let status;
      try {
        status = await apiFetch("/api/library/queue-all-missing/status", { timeoutMs: 15000 });
      } catch (error) {
        jobTimer = setTimeout(() => follow(quiet), 3000);
        return;
      }
      if (status.running) {
        job = status;
        render();
        jobTimer = setTimeout(() => follow(false), 1500);
        return;
      }
      job = null;
      if (!quiet) {
        const result = status.result || {};
        const failed = (result.results || []).find((entry) => entry.error || entry.reason);
        showToast(status.error || (result.queued
          ? t("library.queue_all_done", "{n} episode(s) from {m} series queued", { n: result.queued, m: result.titles })
          : (failed && (failed.error || failed.reason)) || t("library.queue_all_nothing", "Nothing new was queued")));
        await load();
      }
      render();
    }

    async function start(keys) {
      const titles = rows.filter((row) => keys.has(keyOf(row))).map((row) => ({ folder: row.folder, where: row.where || "" }));
      if (!titles.length || job) return;
      job = { done: 0, total: titles.length };
      render();
      try {
        await apiSend("/api/library/queue-all-missing/start", "POST", { titles });
      } catch (error) {
        job = null;
        showToast(error.message);
        render();
        return;
      }
      keys.forEach((key) => picked.delete(key));
      follow(false);
    }

    list.addEventListener("change", (event) => {
      const key = event.target.dataset.pick;
      if (key === undefined) return;
      if (event.target.checked) picked.add(key);
      else picked.delete(key);
      list._html = null; // the ticks changed under the last markup
      renderPick();
    });
    list.addEventListener("click", (event) => {
      const button = event.target.closest("[data-load]");
      if (button) start(new Set([button.dataset.load]));
    });
    all.addEventListener("change", () => {
      picked.clear();
      if (all.checked) rows.filter(openOf).forEach((row) => picked.add(keyOf(row)));
      list._html = null;
      render();
    });
    loadBtn.addEventListener("click", () => start(new Set(picked)));
    checkBtn.addEventListener("click", async () => {
      checkBtn.disabled = true;
      try {
        await apiSend(running ? "/api/library/check/cancel" : "/api/library/check", "POST", {});
        if (running) showToast(t("library.check_stopping", "Stopping after the current title..."));
      } catch (error) {
        if (error.status !== 409) showToast(error.message);
      }
      load();
    });

    load();
    follow(true);
    apiFetch("/api/library/locations").then((data) => {
      (data.locations || []).forEach((loc) => {
        const params = new URLSearchParams();
        if (loc.custom_path_id) params.set("path_id", loc.custom_path_id);
        if (loc.lang_folder) params.set("lang_folder", loc.lang_folder);
        places.set(loc.where || loc.label || "", params.toString());
      });
      load();
    }).catch(() => { /* the list works without posters */ });
    apiFetch("/api/library/watched", { timeoutMs: 40000 }).then((data) => {
      watched = data.titles || {};
      rows.sort(inOrder);
      if (Object.keys(watched).length) render();
    }).catch(() => { /* only the order */ });
  }

  /* The tab "Waiting" sums up two lists that load on their own */
  const waitingParts = {};
  function waitingCount(name, n) {
    waitingParts[name] = n;
    setCount("waiting", Object.values(waitingParts).reduce((sum, part) => sum + part, 0));
  }

  /* ===== Better versions ===== */
  (function betterTab() {
    const box = byId("upList");
    const checkBtn = byId("upCheck");
    let entries = [];
    let progress = new Map(); // queue id -> percent, null while it waits
    let timer = null;
    let swapping = false;

    const fileName = (path) => String(path || "").split("/").pop();

    function sizeName(facts) {
      const w = facts.width || 0, h = facts.height || 0;
      if (w >= 3000 || h >= 1900) return "4K";
      if (w >= 1800 || h >= 1000) return "1080p";
      if (w >= 1200 || h >= 700) return "720p";
      return w || h ? "SD" : "";
    }
    const channelsOf = (facts) => Math.max(0, ...(facts.audio || []).map((track) => track[1] || 0));
    const rateOf = (facts) => (facts.bitrate
      ? `${(facts.bitrate / 1e6).toLocaleString(locale, { maximumFractionDigits: 1 })} Mbit/s` : "");
    const soundOf = (facts) => {
      const channels = channelsOf(facts);
      const languages = new Set((facts.audio || []).map((track) => track[0]).filter((l) => l && l !== "und"));
      return [channels >= 6 ? "5.1" : channels ? "Stereo" : "", languages.size > 1 ? [...languages].join("+") : ""]
        .filter(Boolean).join(" ");
    };

    /* "720p · 1.5 Mbit/s · Stereo · 104 min" */
    function factsText(facts) {
      if (!facts || facts.broken) return "";
      return [sizeName(facts), rateOf(facts), String(facts.codec || "").toUpperCase(), soundOf(facts),
        facts.duration ? `${Math.round(facts.duration / 60)} min` : ""].filter(Boolean).join(" · ");
    }

    const SITES = { moflix: "Moflix", megakino: "MegaKino", filmpalast: "FilmPalast", filmo: "filmo", kinox: "KinoX", mediathek: "Mediathek" };
    const isFilm = (entry) => entry.kind === "library" || entry.kind === "quality";
    const titleOf = (entry) => entry.title || fileName(entry.path);
    const oldText = (entry) => (entry.reason === "broken"
      ? t("upgrades.broken", "File cannot be played") : factsText(entry.old) || entry.label || "");

    /* Old and new next to each other, green where the new one wins */
    function side(name, facts, other, label, extra) {
      const usable = facts && !facts.broken ? facts : null;
      const wins = (value) => other && usable && value(usable) > value(other.broken ? {} : other);
      const lines = usable
        ? [
            ["fa-display", sizeName(usable), wins((f) => (f.width || 0) * (f.height || 0))],
            ["fa-gauge-high", rateOf(usable), wins((f) => f.bitrate || 0)],
            ["fa-volume-high", soundOf(usable), wins(channelsOf)]
          ]
        : [["fa-file-video", label || "?", Boolean(other)]];
      return `<div class="imp-side${other ? " is-new" : ""}"><h4>${esc(name)}</h4><ul>${lines
        .filter((line) => line[1])
        .map(([icon, text, better]) => `<li${better ? ' class="is-better"' : ""}><i class="fa-solid ${icon}" aria-hidden="true"></i>${esc(text)}</li>`)
        .join("")}</ul>${extra ? `<small>${esc(extra)}</small>` : ""}</div>`;
    }

    function compare(entry) {
      const broken = entry.reason === "broken";
      const old = side(t("improve.now", "Now"), entry.old, null, broken ? t("upgrades.broken", "File cannot be played") : entry.label);
      const fresh = side(t("improve.new", "New"), entry.new, entry.old || {}, entry.new_label || (isFilm(entry) ? "HD" : "German Dub"),
        entry.new && entry.new.site ? t("improve.source", "from {site}", { site: SITES[entry.new.site] || entry.new.site }) : "");
      return `<div class="imp-compare">${old}<i class="fa-solid fa-arrow-right" aria-hidden="true"></i>${fresh}</div>`;
    }

    function lossText(entry) {
      const names = { eng: "Englisch", jpn: "Japanisch", fre: "Französisch", fra: "Französisch", spa: "Spanisch", ita: "Italienisch" };
      const german = window.UI_LANGUAGE === "de";
      const lost = (entry.losses || []).map((l) => (l === "surround" ? "5.1" : (german && names[l]) || l));
      return lost.length ? t("upgrades.losses", "Sound lost in the swap: {what}", { what: lost.join(", ") }) : "";
    }

    const ERRORS_DE = {
      "The download failed; the old file is back": "Der Download ist gescheitert, die alte Datei ist wieder da",
      "The new download was not better; the old file is back": "Die neue Fassung war nicht besser, die alte Datei ist wieder da",
      "The download waited for a captcha too long": "Der Download hat zu lange auf ein Captcha gewartet",
      "The swap was called off; the old file is in place": "Der Tausch wurde abgebrochen, die alte Datei ist an ihrem Platz"
    };
    const errorText = (entry) =>
      (window.UI_LANGUAGE === "de" && ERRORS_DE[entry.last_error]) || entry.last_error || "";

    /* What the last search of a film without a better copy looked at */
    function searchText(entry) {
      if (!entry.checked_at) return t("watchlist.s_pending", "Not checked yet");
      const s = entry.search;
      const parts = [];
      if (s) {
        if (!s.complete) parts.push(t("upgrades.s_partly", "Not everything answered, checked again soon"));
        if (s.measured) parts.push(t("upgrades.n_measured", "{n} measured, none better", { n: s.measured }));
        if (s.cinema) parts.push(t("upgrades.n_cinema", "{n} cinema copy or unclear", { n: s.cinema }));
        if (s.dead) parts.push(t("upgrades.n_dead", "Dead links: {n}", { n: s.dead }));
        if (!parts.length) parts.push(t("upgrades.no_page", "on none of the sites"));
      }
      parts.push(t("watchlist.checked_at", "checked {when}", { when: when(entry.checked_at, true) }));
      return parts.join(" · ");
    }

    const button = (action, entry, cls, icon, text) =>
      `<button type="button" class="btn ${cls} imp-btn" data-act="${action}" data-id="${esc(entry.id)}" data-key="${action}${esc(entry.id)}">${
        icon ? `<i class="fa-solid ${icon}" aria-hidden="true"></i> ` : ""}${esc(text)}</button>`;
    const ignoreBtn = (entry) => button("dismiss", entry, "btn-ghost", "", t("upgrades.dismiss", "Ignore"));

    function card(entry) {
      const loss = lossText(entry);
      return `<article class="imp-card" role="listitem">
        ${poster(entry.poster, titleOf(entry))}
        <div class="imp-main">
          <h3 class="imp-name" title="${esc(entry.path)}">${esc(titleOf(entry))}</h3>
          ${isFilm(entry) ? "" : `<span class="imp-meta">${esc(fileName(entry.path))}</span>`}
          ${loss ? `<span class="imp-meta imp-warn"><i class="fa-solid fa-volume-xmark" aria-hidden="true"></i> ${esc(loss)}</span>` : ""}
        </div>
        ${compare(entry)}
        <div class="imp-actions">${button("swap", entry, "btn-primary", "fa-right-left", t("upgrades.swap", "Swap now"))}${ignoreBtn(entry)}</div>
      </article>`;
    }

    function row(entry, meta, actions, extra) {
      return `<div class="imp-row" role="listitem">
        ${poster(entry.poster, titleOf(entry))}
        <div class="imp-main"><span class="imp-name" title="${esc(entry.path)}">${esc(titleOf(entry))}</span>
          ${extra || ""}${meta ? `<span class="imp-meta">${esc(meta)}</span>` : ""}</div>
        <div class="imp-actions">${actions || ""}</div></div>`;
    }

    function runningRow(entry) {
      const percent = progress.get(entry.queue_id);
      const known = typeof percent === "number";
      return row(entry, known ? `${percent} %` : t("improve.in_queue", "in the queue"), "",
        `<span class="imp-track"><span style="width:${known ? percent : 0}%"></span></span>`);
    }

    function section(icon, cls, title, list, one, action) {
      if (!list.length) return "";
      return `<section class="imp-group"><header><h2 class="imp-h2"><i class="fa-solid ${icon} ${cls}" aria-hidden="true"></i>${esc(title)} <small>${list.length}</small></h2>${action || ""}</header>
        <div class="imp-list" role="list">${list.map(one).join("")}</div></section>`;
    }

    function fold(name, list, title, one) {
      if (!list.length) return "";
      return `<details class="imp-fold" data-group="${name}"><summary>${esc(title)}</summary>
        <div class="imp-list" role="list">${list.map(one).join("")}</div></details>`;
    }

    function render() {
      const of = (status) => entries.filter((entry) => entry.status === status).sort(byTitle);
      const ready = of("available");
      const watching = of("watching");
      const quiet = watching.filter((entry) => entry.kind === "library");
      setCount("better", ready.length);
      if (!entries.length) {
        paint(box, empty("fa-circle-check", t("upgrades.empty", "Nothing to watch: every film is in HD and no subtitled episode waits for its dub.")));
        return;
      }
      const swapAll = ready.length > 1
        ? `<button type="button" class="btn btn-secondary imp-btn" data-act="swap-all" data-key="all" ${swapping ? "disabled" : ""}>${esc(t("improve.swap_all", "Swap all {n}", { n: ready.length }))}</button>` : "";
      paint(box,
        section("fa-circle-up", "is-ok", t("improve.ready", "Ready to swap"), ready, card, swapAll) +
        section("fa-arrows-rotate", "is-run", t("improve.running", "Being swapped"), of("queued"), runningRow) +
        section("fa-circle-exclamation", "is-bad", t("improve.failed", "Failed"), of("failed"), (entry) =>
          row(entry, errorText(entry), button("swap", entry, "btn-secondary", "fa-rotate-right", t("improve.retry", "Try again")) + ignoreBtn(entry))) +
        section("fa-hourglass-half", "is-wait", t("improve.waits", "Waiting for a better copy"), watching.filter((entry) => !quiet.includes(entry)), (entry) =>
          row(entry, [entry.label, searchText(entry)].filter(Boolean).join(" · "), ignoreBtn(entry))) +
        section("fa-circle-check", "is-ok", t("improve.done", "Swapped"), of("done"), (entry) =>
          row(entry, [oldText(entry), factsText(entry.new) || entry.new_label].filter(Boolean).join(" → ")),
          `<button type="button" class="btn btn-ghost imp-btn" data-act="clear" data-key="clear">${esc(t("upgrades.clear", "Clear finished"))}</button>`) +
        fold("quiet", quiet, t("upgrades.waiting", "{n} films of the library have no better copy yet", { n: quiet.length }), (entry) =>
          row(entry, [oldText(entry), searchText(entry)].filter(Boolean).join(" · "), ignoreBtn(entry))) +
        fold("ignored", of("dismissed"), t("upgrades.ignored", "Ignored ({n})", { n: of("dismissed").length }), (entry) =>
          row(entry, oldText(entry), button("watch", entry, "btn-ghost", "", t("upgrades.watch_again", "Watch again")))));
    }

    async function loadProgress() {
      const wanted = new Set(entries.filter((e) => e.status === "queued").map((e) => e.queue_id));
      progress = new Map();
      if (!wanted.size) return;
      try {
        const data = await apiFetch("/api/queue?status=running&limit=100");
        const ffmpeg = data.ffmpeg_progress || {};
        (data.items || []).forEach((item) => {
          if (!wanted.has(item.id) || item.status !== "running") return;
          const part = ffmpeg.active ? (ffmpeg.percent || 0) / 100 : 0;
          progress.set(item.id, Math.min(100, Math.round((((item.current_episode || 0) + part) / (item.total_episodes || 1)) * 100)));
        });
      } catch (error) {
        /* only the bar is missing */
      }
    }

    async function load() {
      clearTimeout(timer);
      let data;
      try {
        data = await apiFetch("/api/upgrades");
      } catch (error) {
        if (!entries.length) paint(box, `<div class="empty-state">${esc(error.message)}</div>`);
        else timer = setTimeout(load, 10000);
        return;
      }
      entries = data.entries || [];
      lastRun(byId("upLast"), data.last_run, true);
      checkBtn.disabled = Boolean(data.running);
      await loadProgress();
      render();
      clearTimeout(timer);
      if (data.running || entries.some((entry) => entry.status === "queued")) timer = setTimeout(load, 5000);
    }

    async function swapAll() {
      const ready = entries.filter((entry) => entry.status === "available").sort(byTitle);
      const lines = ready.slice(0, 12).map((entry) => {
        const loss = lossText(entry);
        return `• ${titleOf(entry)}${loss ? ` (${loss})` : ""}`;
      });
      if (ready.length > 12) lines.push(`… +${ready.length - 12}`);
      if (!window.confirm(`${t("improve.swap_all_confirm", "Swap these {n} files?", { n: ready.length })}\n\n${lines.join("\n")}`)) return;
      swapping = true;
      render();
      let done = 0;
      let failed = "";
      for (const entry of ready) {
        try {
          await apiSend(`/api/upgrades/${entry.id}/swap`, "POST", {});
          done += 1;
        } catch (error) {
          failed = `${titleOf(entry)}: ${error.message}`;
        }
      }
      swapping = false;
      showToast([done ? t("improve.swap_all_done", "{n} queued; the old files stay until the new ones play", { n: done }) : "", failed]
        .filter(Boolean).join(" · "));
      load();
    }

    box.addEventListener("click", async (event) => {
      const btn = event.target.closest("[data-act]");
      if (!btn) return;
      const action = btn.dataset.act;
      if (action === "swap-all") {
        swapAll();
        return;
      }
      btn.disabled = true;
      try {
        if (action === "clear") await apiSend("/api/upgrades/finished", "DELETE");
        else await apiSend(`/api/upgrades/${btn.dataset.id}/${action}`, "POST", {});
        if (action === "swap") showToast(t("upgrades.swap_started", "Queued; the old file stays until the new one plays"));
      } catch (error) {
        showToast(error.message);
      }
      box._html = null; // a refused click must enable its button again
      load();
    });

    checkBtn.addEventListener("click", async () => {
      checkBtn.disabled = true;
      try {
        const data = await apiSend("/api/upgrades/check", "POST", {});
        showToast(data.started
          ? t("upgrades.check_started", "Looking for better versions…")
          : t("watchlist.check_running", "A check is already running"));
      } catch (error) {
        showToast(error.message);
      }
      setTimeout(load, 2000);
    });

    load();
  })();

  /* ===== Audio tracks that do not say their language ===== */
  if (page.dataset.library === "1") soundTab();

  function soundTab() {
    const box = byId("sndList");
    const all = byId("sndAll");
    const checkBtn = byId("sndCheck");
    const saveBtn = byId("sndPickSave");
    const track = byId("sndTrack");
    const picked = new Set();
    const chosen = new Map(); // title -> language picked by hand
    let data = { titles: [], written: [] };
    let timer = null;

    const FLAGS = { deu: "de", jpn: "jp", eng: "gb" };
    const NAMES = {
      deu: t("sound.deu", "German"), jpn: t("sound.jpn", "Japanese"), eng: t("sound.eng", "English"),
      fra: t("sound.fra", "French"), spa: t("sound.spa", "Spanish"), ita: t("sound.ita", "Italian"),
      kor: t("sound.kor", "Korean"), zho: t("sound.zho", "Chinese")
    };
    const ERRORS = {
      "The file has changed since the check": t("sound.e_changed", "changed since the check"),
      "The file is still being written": t("sound.e_writing", "still being written"),
      "The file is shared with another program (hard link)": t("sound.e_shared", "shared with a torrent client"),
      "This file type cannot hold a language": t("sound.e_type", "file type cannot hold a language"),
      "The file could not be changed": t("sound.e_failed", "could not be changed"),
      "Copying would lose something of the picture or sound": t("sound.e_loss", "left alone, copying would lose something")
    };
    const files = (n) => (n === 1 ? t("sound.file_one", "1 file") : t("sound.file_n", "{n} files", { n }));
    const known = (row) => Object.keys(row.languages).some(Boolean);
    const ready = (row) => Boolean(chosen.get(row.key)) || known(row);

    function chips(row) {
      const { "": unknown = 0, ...found } = row.languages;
      const list = Object.entries(found);
      if (unknown > row.pending) list.push(["", unknown - row.pending]);
      if (row.pending) list.push(["?", row.pending]);
      return list.sort((a, b) => b[1] - a[1]).map(([code, n]) => {
        if (code === "?") {
          return `<span class="imp-chip"><i class="fa-regular fa-clock" aria-hidden="true"></i>${esc(t("sound.pending", "not checked yet"))}${list.length > 1 ? ` <b>${n}</b>` : ""}</span>`;
        }
        const flag = FLAGS[code] ? `<img src="/static/flags/${FLAGS[code]}.svg" alt="" width="18" height="12" />`
          : code ? "" : '<i class="fa-regular fa-circle-question" aria-hidden="true"></i>';
        const name = code ? NAMES[code] || code : t("sound.unsure", "not certain");
        return `<span class="imp-chip${code ? "" : " is-unsure"}">${flag}${esc(name)}${list.length > 1 ? ` <b>${n}</b>` : ""}</span>`;
      }).join("");
    }

    function picker(row) {
      if (!row.choice) return "";
      const now = chosen.get(row.key) || "";
      const first = known(row) ? t("sound.as_found", "As recognised") : t("sound.choose", "Choose a language");
      const options = [["", first], ...Object.entries(NAMES)].map(([code, name]) =>
        `<option value="${code}" ${code === now ? "selected" : ""}>${esc(name)}</option>`).join("");
      return `<select class="imp-select" data-lang="${esc(row.key)}" data-key="s${esc(row.key)}" ${data.running ? "disabled" : ""}
        aria-label="${esc(t("sound.lang_of", "Language of {title}", { title: row.title }))}">${options}</select>`;
    }

    function openRow(row) {
      const errors = Object.entries(row.errors).map(([text, n]) => `${files(n)}: ${ERRORS[text] || text}`).join(" · ");
      const usable = ready(row) && !data.running;
      return `<div class="imp-row imp-sound" role="listitem">
        <label class="imp-check"><input type="checkbox" data-pick="${esc(row.key)}" data-key="p${esc(row.key)}" ${picked.has(row.key) ? "checked" : ""} ${usable ? "" : "disabled"}
          aria-label="${esc(t("improve.select_one", "Select {title}", { title: row.title }))}" /></label>
        ${poster(row.poster, row.title)}
        <div class="imp-main"><span class="imp-name">${esc(row.title)}</span>
          <span class="imp-chips"><span class="imp-meta">${esc(files(row.files))}</span>${chips(row)}</span>
          ${row.by_name ? `<span class="imp-meta">${esc(t("sound.by_name", "{files} only by the file name", { files: files(row.by_name) }))}</span>` : ""}
          ${row.repack ? `<span class="imp-meta">${esc(t("sound.repack", "{files}: AVI, becomes MKV when saved, without any loss", { files: files(row.repack) }))}</span>` : ""}
          ${errors ? `<span class="imp-meta imp-warn">${esc(errors)}</span>` : ""}</div>
        <div class="imp-actions">${picker(row)}<button type="button" class="btn btn-secondary imp-btn" data-save="${esc(row.key)}" data-key="b${esc(row.key)}" ${usable ? "" : "disabled"}
          aria-label="${esc(t("sound.save_title", "Save the language of {title}", { title: row.title }))}">${esc(t("sound.save", "Save"))}</button></div>
      </div>`;
    }

    function writtenRow(row) {
      return `<div class="imp-row" role="listitem">${poster(row.poster, row.title)}
        <div class="imp-main"><span class="imp-name">${esc(row.title)}</span>
          <span class="imp-chips"><span class="imp-meta">${esc(files(row.files))} · ${esc(when(row.at, true))}</span>${chips(row)}</span></div>
        <div class="imp-actions"><button type="button" class="btn btn-ghost imp-btn" data-undo="${esc(row.key)}" data-key="u${esc(row.key)}" ${data.running ? "disabled" : ""}
          aria-label="${esc(t("sound.undo_title", "Take back the language of {title}", { title: row.title }))}">${esc(t("sound.undo", "Undo"))}</button></div></div>`;
    }

    function emptyBox() {
      if (!data.checked) return empty("fa-headphones", t("sound.not_checked", "The audio tracks were not checked yet. Start with \"Check now\"."));
      return `<div class="empty-state imp-empty"><img class="imp-art" src="/static/art/sound-ok.webp" alt="" width="200" height="200" />
        <p>${esc(t("sound.empty", "Every audio track says which language it is in."))}</p></div>`;
    }

    function status() {
      const n = { done: data.done, total: data.total };
      if (data.running) {
        return { read: t("sound.p_read", "Reading files {done}/{total}", n), listen: t("sound.p_listen", "Listening for the language {done}/{total}", n),
          write: t("sound.p_write", "Saving {done}/{total}", n), undo: t("sound.p_undo", "Taking back {done}/{total}", n) }[data.phase] || t("common.loading", "Loading...");
      }
      const parts = [data.last_run ? t("watchlist.last_run", "Last check {when}", { when: when(data.last_run, true) }) : ""];
      if (data.note === "speech") parts.push(t("sound.no_model", "the speech model could not be loaded"));
      else if (data.note) parts.push(t("watchlist.s_error", "Check failed"));
      else if (!data.speech) parts.push(t("sound.no_speech", "speech recognition is not installed"));
      return parts.filter(Boolean).join(" · ");
    }

    function renderPick() {
      const free = data.titles.filter(ready);
      const rows = free.filter((row) => picked.has(row.key));
      const n = rows.reduce((sum, row) => sum + (chosen.get(row.key) ? row.files : row.files - (row.languages[""] || 0)), 0);
      byId("sndAllWrap").hidden = free.length < 2;
      all.disabled = Boolean(data.running);
      all.checked = free.length > 0 && rows.length === free.length;
      all.indeterminate = rows.length > 0 && rows.length < free.length;
      byId("sndPick").hidden = Boolean(data.running) || !rows.length;
      byId("sndPickText").textContent = rows.length === 1
        ? `${t("sound.title_one", "1 title")} · ${files(n)}` : `${t("sound.title_n", "{n} titles", { n: rows.length })} · ${files(n)}`;
    }

    function render() {
      const rows = data.titles.sort((a, b) => b.files - a.files || byTitle(a, b));
      const keys = new Set(rows.filter(ready).map((row) => row.key));
      picked.forEach((key) => { if (!keys.has(key)) picked.delete(key); });
      setCount("sound", data.checked ? rows.length : null);
      byId("sndLast").textContent = status();
      track.hidden = !data.running;
      track.firstElementChild.style.width = `${data.total ? Math.round((data.done / data.total) * 100) : 0}%`;
      const icon = data.running ? "fa-stop" : "fa-arrows-rotate";
      paint(checkBtn, `<i class="fa-solid ${icon}" aria-hidden="true"></i> <span>${esc(data.running ? t("sound.stop", "Stop") : t("improve.check", "Check now"))}</span>`);
      const written = data.written.sort((a, b) => String(b.at).localeCompare(String(a.at)) || byTitle(a, b));
      paint(box, (rows.length ? `<div class="imp-list" role="list">${rows.map(openRow).join("")}</div>` : emptyBox()) +
        (written.length ? `<details class="imp-fold" data-group="written"><summary>${esc(t("sound.written", "Saved ({n})", { n: written.length }))}</summary>
          <div class="imp-list" role="list">${written.map(writtenRow).join("")}</div></details>` : ""));
      renderPick();
    }

    async function load() {
      clearTimeout(timer);
      try {
        data = await apiFetch("/api/audio-tags");
      } catch (error) {
        if (!data.titles.length) paint(box, `<div class="empty-state">${esc(error.message)}</div>`);
        timer = setTimeout(load, 10000);
        return;
      }
      render();
      clearTimeout(timer);
      if (data.running) timer = setTimeout(load, 3000);
    }

    async function send(what, body) {
      try {
        const answer = await apiSend(`/api/audio-tags/${what}`, "POST", body || {});
        if (answer.started === false) showToast(t("watchlist.check_running", "A check is already running"));
      } catch (error) {
        showToast(error.message);
      }
      setTimeout(load, 400);
    }

    const save = (keys) => send("apply", { titles: Object.fromEntries(keys.map((key) => [key, chosen.get(key) || null])) });

    box.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-save], [data-undo]");
      if (!btn) return;
      if (btn.dataset.save) save([btn.dataset.save]);
      else send("undo", { titles: [btn.dataset.undo] });
    });
    box.addEventListener("change", (event) => {
      const { pick, lang } = event.target.dataset;
      if (lang) {
        if (event.target.value) chosen.set(lang, event.target.value);
        else chosen.delete(lang);
        render();
      } else if (pick) {
        if (event.target.checked) picked.add(pick);
        else picked.delete(pick);
        renderPick();
      }
    });
    all.addEventListener("change", () => {
      picked.clear();
      if (all.checked) data.titles.filter(ready).forEach((row) => picked.add(row.key));
      box._html = null;
      render();
    });
    saveBtn.addEventListener("click", () => save([...picked]));
    checkBtn.addEventListener("click", () => send(data.running ? "stop" : "check"));

    load();
  }

  /* ===== Audio tracks that do not run in time with each other ===== */
  if (page.dataset.library === "1") syncPart();

  function syncPart() {
    const box = byId("synList");
    const checkBtn = byId("synCheck");
    const track = byId("synTrack");
    const first = new Map(); // title -> the first track is the one to move
    let data = { titles: [], moved: [] };
    let timer = null;

    const NAMES = {
      deu: t("sound.deu", "German"), jpn: t("sound.jpn", "Japanese"), eng: t("sound.eng", "English"),
      fra: t("sound.fra", "French"), spa: t("sound.spa", "Spanish"), ita: t("sound.ita", "Italian"),
      kor: t("sound.kor", "Korean"), zho: t("sound.zho", "Chinese")
    };
    const ERRORS = {
      "The file has changed since the check": t("sound.e_changed", "changed since the check"),
      "The file is still being written": t("sound.e_writing", "still being written"),
      "The file is shared with another program (hard link)": t("sound.e_shared", "shared with a torrent client"),
      "The file could not be changed": t("sound.e_failed", "could not be changed"),
      "Copying would lose something of the picture or sound": t("sound.e_loss", "left alone, copying would lose something"),
      "Only MKV files can be changed, and MKVToolNix has to be installed": t("sync.e_mkv", "only MKV files can be changed, with MKVToolNix installed"),
      "The moved track did not end up in time": t("sync.e_time", "left alone, the moved track was still out of time"),
      "The start of the track would be cut off": t("sync.e_start", "left alone, the start of the track would be lost")
    };
    const files = (n) => (n === 1 ? t("sound.file_one", "1 file") : t("sound.file_n", "{n} files", { n }));
    const name = (code) => NAMES[code] || code || t("sync.unnamed", "Track without a language");
    const seconds = (n) => Math.abs(n).toLocaleString(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

    function range([low, high]) {
      const [a, b] = [seconds(low), seconds(high)].sort((x, y) => x.localeCompare(y, undefined, { numeric: true }));
      return a === b ? a : `${a}–${b}`;
    }

    function shiftText(row, code, shift) {
      const values = { track: name(code), against: name(row.against), n: range(shift) };
      if (shift[0] < 0 && shift[1] > 0) return t("sync.mixed", "{track} is up to {n} s off {against}", values);
      return shift[0] > 0
        ? t("sync.late", "{track} runs {n} s behind {against}", values)
        : t("sync.early", "{track} runs {n} s ahead of {against}", values);
    }

    function openRow(row) {
      const errors = Object.entries(row.errors).map(([text, n]) => `${files(n)}: ${ERRORS[text] || text}`).join(" · ");
      const lines = Object.entries(row.shifts).map(([code, shift]) => shiftText(row, code, shift));
      if (row.apart) lines.push(t("sync.apart", "{files} with differently cut tracks, moving does not help", { files: files(row.apart) }));
      const codes = Object.keys(row.shifts);
      const other = codes.length === 1 ? name(codes[0]) : t("sync.others", "the other tracks");
      const choice = row.fixable && row.first
        ? `<select class="imp-select" data-first="${esc(row.key)}" data-key="f${esc(row.key)}" ${data.running ? "disabled" : ""}
            aria-label="${esc(t("sync.which", "Which track of {title} to move", { title: row.title }))}">
            <option value="0">${esc(t("sync.move", "Move {track}", { track: other }))}</option>
            <option value="1" ${first.get(row.key) ? "selected" : ""}>${esc(t("sync.move", "Move {track}", { track: name(row.against) }))}</option></select>`
        : "";
      return `<div class="imp-row" role="listitem">${poster(row.poster, row.title)}
        <div class="imp-main"><span class="imp-name">${esc(row.title)}</span>
          <span class="imp-meta">${esc(files(row.files))} · ${esc(lines.join(" · "))}</span>
          ${errors ? `<span class="imp-meta imp-warn">${esc(errors)}</span>` : ""}</div>
        <div class="imp-actions">${choice}${row.fixable ? `<button type="button" class="btn btn-secondary imp-btn" data-fix="${esc(row.key)}" data-key="x${esc(row.key)}" ${data.running ? "disabled" : ""}
          aria-label="${esc(t("sync.fix_title", "Correct {title}", { title: row.title }))}">${esc(t("sync.fix", "Correct"))}</button>` : ""}</div></div>`;
    }

    function movedRow(row) {
      return `<div class="imp-row" role="listitem">${poster(row.poster, row.title)}
        <div class="imp-main"><span class="imp-name">${esc(row.title)}</span>
          <span class="imp-meta">${esc(files(row.files))} · ${esc(when(row.at, true))} · ${esc(Object.entries(row.shifts).map(([code, shift]) =>
            t("sync.moved_by", "{track} moved by {n} s", { track: name(code), n: range(shift) })).join(" · "))}</span></div>
        <div class="imp-actions"><button type="button" class="btn btn-ghost imp-btn" data-back="${esc(row.key)}" data-key="k${esc(row.key)}" ${data.running ? "disabled" : ""}
          aria-label="${esc(t("sync.undo_title", "Take back the correction of {title}", { title: row.title }))}">${esc(t("sound.undo", "Undo"))}</button></div></div>`;
    }

    function status() {
      const n = { done: data.done, total: data.total };
      if (data.running) {
        return { read: t("sound.p_read", "Reading files {done}/{total}", n), compare: t("sync.p_compare", "Comparing tracks {done}/{total}", n),
          move: t("sync.p_move", "Moving tracks {done}/{total}", n), undo: t("sound.p_undo", "Taking back {done}/{total}", n) }[data.phase] || t("common.loading", "Loading...");
      }
      if (data.note === "numpy") return t("sync.no_numpy", "The Python package numpy is needed for this check");
      const parts = [data.last_run ? t("watchlist.last_run", "Last check {when}", { when: when(data.last_run, true) }) : ""];
      if (data.note) parts.push(t("watchlist.s_error", "Check failed"));
      if (data.unknown) parts.push(t("sync.unknown", "{files} could not be compared", { files: files(data.unknown) }));
      return parts.filter(Boolean).join(" · ");
    }

    function render() {
      const rows = data.titles.sort((a, b) => b.fixable - a.fixable || byTitle(a, b));
      byId("synLast").textContent = status();
      track.hidden = !data.running;
      track.firstElementChild.style.width = `${data.total ? Math.round((data.done / data.total) * 100) : 0}%`;
      paint(checkBtn, `<i class="fa-solid ${data.running ? "fa-stop" : "fa-arrows-rotate"}" aria-hidden="true"></i> <span>${esc(data.running ? t("sound.stop", "Stop") : t("improve.check", "Check now"))}</span>`);
      paint(box, (rows.length ? `<div class="imp-list" role="list">${rows.map(openRow).join("")}</div>`
        : empty("fa-wave-square", data.checked ? t("sync.empty", "Every track runs in time.") : t("sync.not_checked", "Not checked yet. Start with \"Check now\"."))) +
        (data.moved.length ? `<details class="imp-fold" data-group="moved"><summary>${esc(t("sync.moved", "Corrected ({n})", { n: data.moved.length }))}</summary>
          <div class="imp-list" role="list">${data.moved.map(movedRow).join("")}</div></details>` : ""));
    }

    async function load() {
      clearTimeout(timer);
      try {
        data = await apiFetch("/api/sound-sync");
      } catch (error) {
        if (!data.titles.length) paint(box, `<div class="empty-state">${esc(error.message)}</div>`);
        timer = setTimeout(load, 10000);
        return;
      }
      render();
      clearTimeout(timer);
      if (data.running) timer = setTimeout(load, 3000);
    }

    async function send(what, body) {
      try {
        const answer = await apiSend(`/api/sound-sync/${what}`, "POST", body || {});
        if (answer.started === false) showToast(t("watchlist.check_running", "A check is already running"));
      } catch (error) {
        showToast(error.message);
      }
      setTimeout(load, 400);
    }

    box.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-fix], [data-back]");
      if (!btn) return;
      if (btn.dataset.fix) send("apply", { titles: { [btn.dataset.fix]: Boolean(first.get(btn.dataset.fix)) } });
      else send("undo", { titles: [btn.dataset.back] });
    });
    box.addEventListener("change", (event) => {
      const key = event.target.dataset.first;
      if (key) first.set(key, event.target.value === "1");
    });
    checkBtn.addEventListener("click", () => send(data.running ? "stop" : "check"));
    load();
  }

  /* ===== Watch list: series waiting for the German dub ===== */
  (function watchTab() {
    const list = byId("wlGrid");
    const checkBtn = byId("wlCheck");
    let timer = null;

    function state(row) {
      if (row.last_error) return ["is-bad", "fa-circle-exclamation", t("watchlist.s_error", "Check failed")];
      if (row.found_at) return ["is-ok", "fa-circle-check", t("watchlist.s_found", "Out in German · {n} queued", { n: row.queued_count })];
      if (row.checked_at) return ["is-wait", "fa-hourglass-half", t("watchlist.s_waiting", "Waiting for German")];
      return ["is-wait", "fa-clock", t("watchlist.s_pending", "Not checked yet")];
    }

    function rowOf(row) {
      const [cls, icon, text] = state(row);
      const title = row.title || row.series_url;
      const checked = row.checked_at ? t("watchlist.checked_at", "checked {when}", { when: when(row.checked_at, true) }) : "";
      return `<div class="imp-row" role="listitem">
        ${poster(row.poster_url, title)}
        <div class="imp-main">
          <a class="imp-name" href="${esc(row.series_url)}" target="_blank" rel="noopener noreferrer">${esc(title)}</a>
          <span class="imp-meta" title="${esc(row.last_error || "")}"><span class="${cls}"><i class="fa-solid ${icon}" aria-hidden="true"></i> ${esc(text)}</span>${checked ? ` · ${esc(checked)}` : ""}</span>
        </div>
        <div class="imp-actions"><label class="imp-sub" title="${esc(t("watchlist.meanwhile_hint", "Episodes not dubbed yet are loaded with German subtitles. The dub joins the file once it is out."))}">
          <input type="checkbox" data-sub="${esc(row.id)}" data-key="s${esc(row.id)}" ${row.meanwhile ? "checked" : ""}
            aria-label="${esc(t("watchlist.meanwhile_for", "Load {title} with subtitles until then", { title }))}"> ${esc(t("watchlist.meanwhile", "Subtitles until then"))}</label>
        <button type="button" class="btn btn-ghost imp-btn" data-remove="${esc(row.id)}" data-key="r${esc(row.id)}" data-title="${esc(title)}">${esc(t("watchlist.remove", "Remove"))}</button></div>
      </div>`;
    }

    async function load() {
      clearTimeout(timer);
      let data;
      try {
        data = await apiFetch("/api/watchlist");
      } catch (error) {
        paint(list, `<div class="empty-state">${esc(error.message)}</div>`);
        return;
      }
      const rows = data.entries || [];
      // Those already out in German come after the waiting ones
      rows.sort((a, b) => (a.found_at ? 1 : 0) - (b.found_at ? 1 : 0) || byTitle(a, b));
      setCount("wl", rows.length);
      waitingCount("wl", rows.filter((row) => !row.found_at).length);
      lastRun(byId("wlLast"), data.last_run, true);
      checkBtn.disabled = Boolean(data.running);
      if (data.running) timer = setTimeout(load, 4000);
      paint(list, rows.length ? rows.map(rowOf).join("") : empty("fa-star", t("watchlist.empty", "Nothing on the watch list yet.")));
    }

    list.addEventListener("change", async (event) => {
      const box = event.target.closest("[data-sub]");
      if (!box) return;
      box.disabled = true;
      try {
        await apiSend(`/api/watchlist/${box.dataset.sub}`, "PUT", { meanwhile: box.checked });
        showToast(box.checked
          ? t("watchlist.meanwhile_on", "Episodes with German subtitles are loaded until the dub is out")
          : t("watchlist.meanwhile_off", "Waiting for the dub only"));
      } catch (error) {
        showToast(error.message);
      }
      list._html = null;
      load();
    });

    list.addEventListener("click", async (event) => {
      const btn = event.target.closest("[data-remove]");
      if (!btn) return;
      if (!window.confirm(t("watchlist.remove_confirm", "Remove {title} from the watch list?", { title: btn.dataset.title }))) return;
      btn.disabled = true;
      try {
        await apiSend(`/api/watchlist/${btn.dataset.remove}`, "DELETE");
        showToast(t("watchlist.removed", "Removed from the watch list"));
      } catch (error) {
        showToast(error.message);
      }
      list._html = null;
      load();
    });

    checkBtn.addEventListener("click", async () => {
      checkBtn.disabled = true;
      try {
        const data = await apiSend("/api/watchlist/check", "POST", {});
        showToast(data.started
          ? t("watchlist.check_started", "Checking the watch list…")
          : t("watchlist.check_running", "A check is already running"));
      } catch (error) {
        showToast(error.message);
      }
      setTimeout(load, 1500);
    });

    load();
  })();
})();
