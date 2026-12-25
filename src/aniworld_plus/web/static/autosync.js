/* Auto-Sync page (v3): status cards, the followed series with their cloud,
   a panel with what the next run would queue for the picked series, and the
   old report / preview / exclusion list folded away below. */

(function () {
  const el = (id) => document.getElementById(id);
  const page = el("autosyncPage");
  const uiLang = window.UI_LANGUAGE === "de" ? "de" : "en";
  const locale = document.documentElement.lang || undefined;

  const exclusionsBody = el("exclusionsBody");
  const listBox = el("asList");
  const listEmpty = el("asListEmpty");
  const panel = el("asPanel");
  let excludedUrls = new Set();

  // While a run is going, poll often enough to feel live
  const IDLE_POLL = 30000;
  const RUNNING_POLL = 3000;
  let timer = null;

  // What the page knows
  let status = null; // /api/autosync/status
  let seriesData = null; // /api/autosync/series
  let selectedKey = null;
  let preview = null; // last /api/autosync/preview answer
  let previewAt = null;
  let previewBusy = false;
  const titleCache = new Map(); // key -> {season: {episode: {title}}} | "loading"

  const STATUS_CLASS = {
    queued: "status-completed",
    "would-queue": "status-completed",
    "up-to-date": "status-queued",
    skipped: "status-cancelled",
    error: "status-failed"
  };

  const STATUS_LABELS = {
    queued: "Queued",
    "would-queue": "Would download",
    "up-to-date": "Up to date",
    skipped: "Skipped",
    error: "Error"
  };

  function statusLabel(value) {
    const key = String(value).replace(/-/g, "_");
    return t(`autosync.status.${key}`, STATUS_LABELS[value] || value);
  }

  const keyOf = (row) => `${row.series_url} | ${row.where || ""}`;

  /* ===== Time formatting ===== */
  function parseDate(value) {
    if (!value) return null;
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function formatTime(value) {
    const date = parseDate(value);
    return date ? date.toLocaleString(locale) : "-";
  }

  // "18:00" today, "Tomorrow 03:00", else "Fri, 1 Jan 03:00"
  function shortWhen(value, compact) {
    const date = parseDate(value);
    if (!date) return "-";
    const clock = date.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" });
    const now = new Date();
    const day = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
    const diff = Math.round((day(date) - day(now)) / 86400000);
    if (diff === 0) return clock;
    if (diff === 1) return t("autosync.v3.tomorrow", "Tomorrow {time}", { time: clock });
    const datePart = date.toLocaleDateString(
      locale,
      compact ? { day: "numeric", month: "short" } : { weekday: "short", day: "numeric", month: "short" }
    );
    return `${datePart} ${clock}`;
  }

  function ago(value) {
    const date = parseDate(value);
    if (!date) return "-";
    const minutes = Math.max(0, Math.round((Date.now() - date.getTime()) / 60000));
    if (minutes < 1) return t("autosync.v3.just_now", "just now");
    if (minutes < 60) return t("autosync.v3.min_ago", "{n} min ago", { n: minutes });
    const hours = Math.round(minutes / 60);
    if (hours < 48) return t("autosync.v3.h_ago", "{n} h ago", { n: hours });
    return t("autosync.v3.d_ago", "{n} days ago", { n: Math.round(hours / 24) });
  }

  function schedule(running) {
    clearTimeout(timer);
    timer = setTimeout(load, running ? RUNNING_POLL : IDLE_POLL);
  }

  /* ===== Report rows (last run and the full preview) ===== */
  function reportRow(row, detail) {
    const where = row.where ? `<span class="sync-row-where">${esc(row.where)}</span>` : "";
    return `
      <div class="sync-row">
        <div class="sync-row-main">
          <span class="sync-row-title">${esc(row.title)}${where}</span>
          <span class="sync-row-detail">${detail}</span>
        </div>
        <span class="status-pill ${STATUS_CLASS[row.status] || "status-queued"}">${esc(statusLabel(row.status))}</span>
      </div>`;
  }

  function renderReport(report) {
    const container = el("syncReport");
    if (!report) {
      container.innerHTML = `<div class="empty-state">${esc(t("autosync.never_ran", "Auto-Sync has not run yet."))}</div>`;
      return;
    }
    if (report.error) {
      container.innerHTML = `<div class="empty-state">${esc(report.error)}</div>`;
      return;
    }
    const rows = report.results || [];
    if (!rows.length) {
      container.innerHTML = `<div class="empty-state">${esc(t("autosync.no_matches", "No titles from the newest episodes matched your library."))}</div>`;
      return;
    }
    container.innerHTML = rows
      .map((row) => {
        const detail = row.reason
          ? esc(row.reason)
          : row.episodes
            ? esc(t("autosync.queued_episodes", "{count} episodes queued in {language}", {
              count: row.episodes,
              language: row.language || ""
            }))
            : esc(row.language || "");
        return reportRow(row, detail);
      })
      .join("");
  }

  /* ===== Status cards ===== */
  function renderStatus(data) {
    el("howFill").hidden = Boolean(data.new_only);
    el("howNewOnly").hidden = !data.new_only;

    el("scheduleValue").textContent = data.schedule || "-";
    const next = el("nextRun");
    next.textContent = data.running ? t("autosync.running", "Running...") : shortWhen(data.next_run);
    next.title = data.running ? "" : formatTime(data.next_run);
    el("lastRun").textContent = data.last_run
      ? t("autosync.v3.last_run_ago", "Last run {when}", { when: ago(data.last_run) })
      : t("autosync.never_ran", "Auto-Sync has not run yet.");
    el("lastRun").title = formatTime(data.last_run);

    const report = data.last_report;
    el("lastResult").textContent = report && !report.error
      ? t("autosync.result", "{queued} of {checked} queued", {
        queued: report.queued,
        checked: report.checked
      })
      : "";
    renderReport(report);
  }

  // What a poll has to change before anything is drawn again. Everything
  // else on the page only ages ("5 min ago"), and that is updated in place:
  // redrawing the list and the panel every few seconds took the keyboard
  // focus away and made screen readers read them again.
  let statusSig = null;

  function signatureOf(data) {
    return JSON.stringify([
      data.running,
      data.next_run,
      data.last_run,
      data.last_report,
      data.schedule,
      data.new_only
    ]);
  }

  async function load() {
    let data;
    try {
      data = await apiFetch("/api/autosync/status");
    } catch (error) {
      schedule(false);
      return;
    }
    const wasRunning = status && status.running;
    status = data;
    const sig = signatureOf(data);
    if (sig === statusSig) {
      refreshTimes();
      schedule(data.running);
      return;
    }
    statusSig = sig;
    renderStatus(data);
    // a run just finished: its results belong in the list
    if (wasRunning && !data.running) loadSeries();
    else renderList();
    renderPanel();
    schedule(data.running);
  }

  /* Only the texts that depend on the clock, no markup is replaced */
  function refreshTimes() {
    if (status) {
      const next = el("nextRun");
      if (!status.running) next.textContent = shortWhen(status.next_run);
      if (status.last_run) {
        el("lastRun").textContent = t("autosync.v3.last_run_ago", "Last run {when}", { when: ago(status.last_run) });
      }
    }
    document.querySelectorAll("[data-ago]").forEach((node) => {
      node.textContent = ago(node.dataset.ago);
    });
    document.querySelectorAll("[data-next-compact]").forEach((node) => {
      node.textContent = shortWhen(node.dataset.nextCompact, true);
    });
    const checked = document.querySelector("[data-checked-at]");
    if (checked) {
      checked.textContent = t("autosync.v3.checked_at", "Checked {when}", { when: ago(checked.dataset.checkedAt) });
    }
    if (previewAt) el("previewWhen").textContent = ago(previewAt);
  }

  /* ===== The followed series ===== */
  async function loadSeries() {
    try {
      seriesData = await apiFetch("/api/autosync/series");
    } catch (error) {
      showListMessage(esc(error.message));
      return;
    }
    const rows = seriesData.series || [];
    if (!rows.some((row) => keyOf(row) === selectedKey)) {
      const first = rows.find((row) => row.autosync) || rows[0];
      selectedKey = first ? keyOf(first) : null;
    }
    renderList();
    renderPanel();
  }

  function currentRow() {
    if (!seriesData || !selectedKey) return null;
    return (seriesData.series || []).find((row) => keyOf(row) === selectedKey) || null;
  }

  // a span: it also sits inside the row's <button>, where a div is not allowed
  function posterMarkup(row, cls) {
    const initial = esc(String(row.title || "?").trim().charAt(0).toUpperCase());
    const img = row.poster
      ? `<img src="${esc(row.poster)}" alt="" loading="lazy" decoding="async" onerror="this.remove()" />`
      : "";
    return `<span class="${cls}" aria-hidden="true"><span>${initial}</span>${img}</span>`;
  }

  // the empty / error text sits beside the list (a role=list holds only listitems)
  function showListMessage(html) {
    listEmpty.innerHTML = html;
    listEmpty.hidden = false;
    listBox.hidden = true;
    listBox.innerHTML = "";
  }

  function siteLabel(row) {
    try {
      return new URL(row.series_url).hostname.replace(/^www\./, "");
    } catch (e) {
      return row.site || "";
    }
  }

  function cloudSwitch(row) {
    const on = row.autosync;
    const label = on
      ? t("library.cloud_on", "Auto: new episodes download by themselves. Click for manual.")
      : t("library.cloud_off", "Manual: nothing downloads by itself. Click for auto.");
    return `<button type="button" class="as-cloud ${on ? "is-on" : ""}" role="switch" aria-checked="${on}"
        data-cloud="${esc(keyOf(row))}" title="${esc(label)}"
        aria-label="${esc(t("autosync.v3.cloud_for", "Auto-Sync for {title}", { title: row.title }))}">
        <i class="fa-solid fa-cloud" aria-hidden="true"></i>
        <span class="as-cloud-knob"></span>
      </button>`;
  }

  function lastSyncNote(row) {
    const ran = row.last_sync;
    if (!ran) return "";
    if (ran.status === "queued") {
      return t("autosync.v3.ran_queued", "Last run queued {n}", { n: ran.episodes || 0 });
    }
    return t("autosync.v3.ran_status", "Last run: {status}", { status: statusLabel(ran.status) });
  }

  function renderList() {
    if (!seriesData) return;
    const rows = seriesData.series || [];
    const on = rows.filter((row) => row.autosync).length;
    el("asCount").textContent = rows.length ? `(${on})` : "";
    el("asCount").title = rows.length
      ? t("autosync.v3.count_hint", "{on} of {all} series switched on", { on, all: rows.length })
      : "";

    if (!rows.length) {
      showListMessage(`${esc(
        seriesData.check_running
          ? t("autosync.v3.check_running", "The library check is running. The list fills in when it is done.")
          : t("autosync.v3.no_series", "No series yet. Run the library check so Auto-Sync knows which series you have.")
      )} <a href="/library">${esc(t("nav.library", "Library"))}</a>`);
      el("asListFoot").textContent = "";
      return;
    }
    listEmpty.hidden = true;
    listBox.hidden = false;

    // keep the keyboard focus on the same control after the redraw
    const active = document.activeElement;
    const focusPick = active && listBox.contains(active) ? active.dataset.pick : undefined;
    const focusCloud = active && listBox.contains(active) ? active.dataset.cloud : undefined;

    const running = status && status.running;
    const nextText = running ? t("autosync.running", "Running...") : shortWhen(status && status.next_run, true);
    // Every run reads the site's new-episodes list once and covers every
    // followed series, so a series was last checked when Auto-Sync last ran.
    const lastRun = seriesData.last_run || (status && status.last_run) || null;
    listBox.innerHTML = rows
      .map((row) => {
        const checkedAt = row.autosync ? lastRun : null;
        const checked = checkedAt ? ago(checkedAt) : "—";
        const key = keyOf(row);
        const selected = key === selectedKey;
        // the state first: on a phone the end of this line gets cut
        const sub = [
          row.missing
            ? `<span class="as-warn">${esc(
              row.missing === 1
                ? t("autosync.v3.missing_n_one", "1 missing")
                : t("autosync.v3.missing_n", "{n} missing", { n: row.missing })
            )}</span>`
            : esc(t("autosync.v3.complete", "complete")),
          esc(siteLabel(row))
        ];
        if (row.where) sub.push(esc(row.where));
        const note = lastSyncNote(row);
        return `
        <div class="as-row ${selected ? "is-selected" : ""} ${row.autosync ? "" : "is-off"}" role="listitem">
          <button type="button" class="as-row-pick" data-pick="${esc(key)}" aria-pressed="${selected}">
            ${posterMarkup(row, "as-thumb")}
            <span class="as-row-text">
              <span class="as-row-title">${esc(row.title)}</span>
              <span class="as-row-sub">${sub.join('<span class="as-dot" aria-hidden="true">·</span>')}</span>
              ${note ? `<span class="as-row-note">${esc(note)}</span>` : ""}
            </span>
            <span class="as-row-col as-row-col-checked">
              <span class="as-col-label">${esc(t("autosync.v3.last_checked", "Last checked"))}</span>
              <span class="as-col-value" title="${esc(checkedAt ? formatTime(checkedAt) : "")}"
                ${checkedAt ? `data-ago="${esc(checkedAt)}"` : ""}>${esc(checked)}</span>
            </span>
            <span class="as-row-col">
              <span class="as-col-label">${esc(t("autosync.next_run", "Next run"))}</span>
              <span class="as-col-value ${row.autosync ? "as-time" : "as-muted"}"
                ${row.autosync && !running && status && status.next_run ? `data-next-compact="${esc(status.next_run)}"` : ""}>${esc(
                row.autosync ? nextText : t("autosync.v3.manual", "Manual")
              )}</span>
            </span>
          </button>
          ${cloudSwitch(row)}
        </div>`;
      })
      .join("");
    if (focusPick !== undefined || focusCloud !== undefined) {
      const again = [...listBox.querySelectorAll(focusPick !== undefined ? "[data-pick]" : "[data-cloud]")].find(
        (node) => (focusPick !== undefined ? node.dataset.pick === focusPick : node.dataset.cloud === focusCloud)
      );
      if (again) again.focus();
    }
    el("asListFoot").textContent = t(
      "autosync.v3.list_foot",
      "\"Last checked\" is the last Auto-Sync run: each run reads the list of new episodes once and so checks every followed series. The cloud switches Auto-Sync on or off per series."
    );
  }

  listBox.addEventListener("click", async (event) => {
    const pick = event.target.closest("[data-pick]");
    if (pick) {
      selectedKey = pick.dataset.pick;
      renderList();
      renderPanel();
      // on a phone the panel sits below the list
      if (window.matchMedia("(max-width: 1100px)").matches) {
        panel.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      return;
    }
    const cloud = event.target.closest("[data-cloud]");
    if (!cloud || !seriesData) return;
    const row = (seriesData.series || []).find((item) => keyOf(item) === cloud.dataset.cloud);
    if (!row) return;
    const enabled = !row.autosync;
    cloud.disabled = true;
    try {
      await apiSend("/api/library/autosync", "POST", {
        series_url: row.series_url,
        title: row.title,
        enabled
      });
      // the cloud is per series, so every copy of it follows
      for (const item of seriesData.series) {
        if (item.series_url === row.series_url) item.autosync = enabled;
      }
      showToast(
        enabled
          ? t("library.cloud_now_on", "Auto: this series now downloads by itself")
          : t("library.cloud_now_off", "Manual: this series no longer downloads by itself")
      );
      renderList();
      renderPanel();
      loadExclusions();
    } catch (error) {
      showToast(error.message);
      cloud.disabled = false;
    }
  });

  /* ===== The panel of the picked series ===== */
  function previewRowFor(row) {
    if (!preview) return null;
    return (
      (preview.results || []).find(
        (item) => item.series_url === row.series_url && (item.where || "") === (row.where || "")
      ) || null
    );
  }

  function parseLabel(label) {
    const m = /^S(\d+)E(\d+)$/.exec(label || "");
    return m ? { season: Number(m[1]), episode: Number(m[2]) } : null;
  }

  function episodeTitle(row, label) {
    const titles = titleCache.get(keyOf(row));
    const nums = parseLabel(label);
    if (!titles || titles === "loading" || !nums) return "";
    const season = titles[String(nums.season)] || {};
    const entry = season[String(nums.episode)];
    return entry && entry.title ? entry.title : "";
  }

  async function loadTitles(row) {
    const key = keyOf(row);
    if (titleCache.has(key)) return;
    titleCache.set(key, "loading");
    try {
      const data = await apiFetch(
        `/api/library/series/titles?folder=${encodeURIComponent(row.folder)}&where=${encodeURIComponent(
          row.where || ""
        )}&lang=${uiLang}`,
        { timeoutMs: 90000 }
      );
      titleCache.set(key, data.titles || {});
    } catch (e) {
      titleCache.set(key, {}); // the list works without titles
    }
    if (selectedKey === key) renderPanel();
  }

  function episodeList(row, hit) {
    const labels = hit.labels || [];
    if (!labels.length) return "";
    const more = (hit.episodes || 0) - labels.length;
    return `
      <h3 class="as-panel-h">${esc(t("autosync.v3.episodes_to_queue", "Episodes to queue"))}</h3>
      <ul class="as-eps">
        ${labels
          .map((label) => {
            const title = episodeTitle(row, label);
            return `<li class="as-ep"><i class="fa-solid fa-download" aria-hidden="true"></i>
              <span class="as-ep-label">${esc(label)}</span>${title ? `<span class="as-ep-title">${esc(title)}</span>` : ""}</li>`;
          })
          .join("")}
      </ul>
      ${more > 0 ? `<p class="as-panel-note">${esc(t("autosync.v3.and_more", "and {n} more", { n: more }))}</p>` : ""}`;
  }

  function verdict(row) {
    if (previewBusy) {
      return `<div class="as-verdict is-busy"><i class="fa-solid fa-spinner fa-spin" aria-hidden="true"></i>
        <div><strong>${esc(t("autosync.preview_running", "Checking..."))}</strong>
        <span>${esc(t("autosync.preview_wait", "Asking the sites what is new. This can take half a minute."))}</span></div></div>`;
    }
    if (!preview) {
      return `<div class="as-verdict is-idle"><i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i>
        <div><strong>${esc(t("autosync.v3.not_checked", "Not checked yet"))}</strong>
        <span>${esc(t("autosync.v3.not_checked_hint", "Ask the sites what the next run would queue. Nothing gets queued."))}</span></div></div>
        <button type="button" class="btn btn-ghost as-panel-btn" data-action="preview">
          <i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i> ${esc(t("autosync.v3.check_now", "Check what would be queued"))}</button>`;
    }
    const hit = previewRowFor(row);
    const when = previewAt
      ? `<p class="as-panel-note"><span data-checked-at="${esc(previewAt)}">${esc(
        t("autosync.v3.checked_at", "Checked {when}", { when: ago(previewAt) })
      )}</span>
          <button type="button" class="as-linkbtn" data-action="preview">${esc(t("autosync.v3.check_again", "Check again"))}</button></p>`
      : "";
    if (hit && hit.status === "would-queue") {
      if (!titleCache.has(keyOf(row))) loadTitles(row);
      return `<div class="as-verdict is-go"><i class="fa-solid fa-download" aria-hidden="true"></i>
        <div><strong>${(Number(hit.episodes) === 1
          ? t("autosync.v3.would_queue_one", "Would queue {n} episode", { n: `<span class="as-big">1</span>` })
          : t("autosync.v3.would_queue", "Would queue {n} episodes", {
            n: `<span class="as-big">${esc(hit.episodes)}</span>`
          }))}</strong>
        <span>${esc(hit.language || "")}</span></div></div>
        ${when}${episodeList(row, hit)}`;
    }
    let text;
    if (hit && hit.reason) text = hit.reason;
    else if (hit && hit.status === "up-to-date") text = t("autosync.v3.up_to_date", "Nothing new: this series is up to date.");
    else if (!row.autosync) text = t("autosync.v3.off_hint", "Auto-Sync is off for this series. Switch the cloud on to include it.");
    else text = t("autosync.v3.nothing", "The next run would not queue anything for this series.");
    const pill = hit ? `<span class="status-pill ${STATUS_CLASS[hit.status] || "status-queued"}">${esc(statusLabel(hit.status))}</span>` : "";
    return `<div class="as-verdict is-idle"><i class="fa-solid fa-circle-check" aria-hidden="true"></i>
      <div><strong>${esc(t("autosync.v3.would_queue_none", "Would queue nothing"))} ${pill}</strong>
      <span>${esc(text)}</span></div></div>${when}`;
  }

  /* The panel is drawn in two parts: the frame (poster, title, run button)
     only when it changes, the verdict into its own live region, so a screen
     reader announces the result of a check and nothing else. */
  let panelSig = null;
  let verdictHtml = null;

  function renderPanel() {
    const row = currentRow();
    if (!row) {
      panelSig = null;
      panel.innerHTML = `<div class="empty-state"><img class="empty-art is-painted" src="/static/art/autosync-cloud.webp" alt="" /><p>${esc(t("autosync.v3.pick", "Pick a series to see what the next run would queue."))}</p></div>`;
      return;
    }
    const running = Boolean(status && status.running);
    const nextRunRaw = (status && status.next_run) || "";
    const sig = JSON.stringify([keyOf(row), row.title, row.folder, row.autosync, row.languages, row.poster, running, nextRunRaw]);
    const verdictBox = el("asVerdict");
    if (sig !== panelSig || !verdictBox) {
      panelSig = sig;
      const hadFocus = panel.contains(document.activeElement) ? document.activeElement.dataset.action : null;
      const seriesUrl = `/series?folder=${encodeURIComponent(row.folder)}&where=${encodeURIComponent(row.where || "")}`;
      const nextRun = nextRunRaw ? shortWhen(nextRunRaw) : "";
      verdictHtml = verdict(row);
      panel.innerHTML = `
      ${posterMarkup(row, "as-hero")}
      <h2 class="as-panel-title">${esc(row.title)}</h2>
      <div class="as-panel-meta">
        <span>${esc(siteLabel(row))}</span>
        ${(row.languages || []).length ? `<span class="as-dot" aria-hidden="true">·</span><span>${esc(row.languages.join(", "))}</span>` : ""}
        <span class="as-chip ${row.autosync ? "is-on" : ""}">${esc(
          row.autosync ? t("autosync.v3.chip_on", "Auto-Sync on") : t("autosync.v3.chip_off", "Auto-Sync off")
        )}</span>
      </div>
      <a class="as-panel-link" href="${esc(seriesUrl)}"><i class="fa-solid fa-arrow-up-right-from-square" aria-hidden="true"></i>
        ${esc(t("autosync.v3.open_series", "Open series page"))}</a>
      <div id="asVerdict" aria-live="polite">${verdictHtml}</div>
      <button type="button" class="btn btn-primary as-run" id="syncNowBtn" data-action="run" ${running ? "disabled" : ""}>
        <i class="fa-solid ${running ? "fa-spinner fa-spin" : "fa-play"}" aria-hidden="true"></i>
        ${esc(running ? t("autosync.running", "Running...") : t("autosync.v3.run_now", "Run now"))}</button>
      <p class="as-panel-foot">${esc(t("autosync.v3.run_hint", "Runs Auto-Sync for all followed series."))}
        ${nextRun ? esc(t("autosync.v3.also_runs", "Also runs by itself: {when}.", { when: nextRun })) : ""}</p>`;
      if (hadFocus) {
        const again = panel.querySelector(`[data-action="${hadFocus}"]`);
        if (again && !again.disabled) again.focus();
      }
      return;
    }
    const html = verdict(row);
    if (verdictHtml !== html) {
      const hadFocus = verdictBox.contains(document.activeElement) ? document.activeElement.dataset.action : null;
      verdictBox.innerHTML = html;
      verdictHtml = html;
      if (hadFocus) {
        const again = verdictBox.querySelector(`[data-action="${hadFocus}"]`);
        if (again) again.focus();
      }
    }
  }

  panel.addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    if (button.dataset.action === "preview") runPreview();
    else if (button.dataset.action === "run") runNow(button);
  });

  async function runNow(button) {
    button.disabled = true;
    try {
      await apiSend("/api/autosync/run", "POST");
      showToast(t("autosync.started", "Sync started"));
      if (status) status.running = true;
      renderPanel();
      schedule(true);
    } catch (error) {
      showToast(error.message);
      button.disabled = false;
    }
  }

  /* ===== Preview of the next run (one dry run feeds the panel and the fold) ===== */
  const previewBtn = el("syncPreviewBtn");

  function renderPreviewFold(data, error) {
    if (error) {
      el("previewSummary").textContent = error;
      el("previewReport").innerHTML = "";
      return;
    }
    el("previewWhen").textContent = previewAt ? ago(previewAt) : "";
    el("previewSummary").textContent = data.would_queue
      ? t("autosync.preview_summary", "{series} series, {episodes} episodes would be queued. Nothing has been queued.", {
        series: data.would_queue,
        episodes: data.episodes
      })
      : t("autosync.preview_nothing", "The next run would not queue anything.");
    const rows = (data.results || [])
      .filter((r) => r.status !== "up-to-date")
      .sort((a, b) => (a.status === "would-queue" ? 0 : 1) - (b.status === "would-queue" ? 0 : 1));
    const fresh = (data.results || []).length - rows.length;
    if (fresh) {
      el("previewSummary").textContent += " " + t("autosync.preview_fresh", "{n} series are up to date.", { n: fresh });
    }
    el("previewReport").innerHTML = rows
      .map((row) => {
        const labels = (row.labels || []).join(", ");
        const more = row.episodes > (row.labels || []).length ? " …" : "";
        const detail = row.status === "would-queue"
          ? `${esc(row.language || "")}: ${esc(labels)}${more}`
          : esc(row.reason || row.language || "");
        return reportRow(row, detail);
      })
      .join("");
  }

  async function runPreview() {
    if (previewBusy) return;
    previewBusy = true;
    previewBtn.disabled = true;
    previewBtn.textContent = t("autosync.preview_running", "Checking...");
    el("previewSummary").textContent = t(
      "autosync.preview_wait",
      "Asking the sites what is new. This can take half a minute."
    );
    el("previewReport").innerHTML = "";
    renderPanel();
    try {
      const data = await apiSend("/api/autosync/preview", "POST", undefined, { timeoutMs: 240000 });
      preview = data;
      previewAt = data.finished_at || new Date().toISOString();
      renderPreviewFold(data);
    } catch (error) {
      renderPreviewFold(null, error.message);
      showToast(error.message);
    } finally {
      previewBusy = false;
      previewBtn.disabled = false;
      previewBtn.textContent = t("autosync.preview", "Preview");
      renderPanel();
    }
  }

  previewBtn.addEventListener("click", runPreview);

  /* ===== The "..." menu ===== */
  const moreBtn = el("asMoreBtn");
  const moreMenu = el("asMoreMenu");

  function setMenu(open) {
    moreMenu.hidden = !open;
    moreBtn.setAttribute("aria-expanded", String(open));
    if (open) {
      const first = moreMenu.querySelector("[role=menuitem]");
      if (first) first.focus();
    }
  }

  moreBtn.addEventListener("click", () => setMenu(moreMenu.hidden));
  document.addEventListener("click", (event) => {
    if (!moreMenu.hidden && !event.target.closest(".as-menu-wrap")) setMenu(false);
  });
  moreMenu.addEventListener("keydown", (event) => {
    const items = [...moreMenu.querySelectorAll("[role=menuitem]")];
    const index = items.indexOf(document.activeElement);
    if (event.key === "Escape") {
      setMenu(false);
      moreBtn.focus();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      items[(index + step + items.length) % items.length].focus();
    }
  });

  const FOLDS = { report: "foldReport", exclusions: "foldExclusions", how: "foldHow", preview: "foldPreview" };
  moreMenu.addEventListener("click", (event) => {
    const item = event.target.closest("[data-menu]");
    if (!item) return;
    setMenu(false);
    openFold(item.dataset.menu);
  });
  el("asPreviewBtn").addEventListener("click", () => {
    openFold("preview");
    if (!preview) runPreview();
  });

  function openFold(name) {
    const fold = el(FOLDS[name]);
    fold.open = true;
    fold.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  /* ===== The master switch: off hides this page, so it goes to the settings ===== */
  const enabledBox = el("asEnabled");
  enabledBox.addEventListener("change", async () => {
    if (enabledBox.checked) return;
    const sure = window.confirm(
      t("autosync.v3.turn_off_confirm", "Turn Auto-Sync off? Nothing gets queued by itself any more. You can turn it back on in the settings.")
    );
    if (!sure) {
      enabledBox.checked = true;
      return;
    }
    enabledBox.disabled = true;
    try {
      await apiSend("/api/settings", "PUT", { enable_autosync: false });
      window.location.href = `${page.dataset.settingsUrl}#autosync`;
    } catch (error) {
      showToast(error.message);
      enabledBox.checked = true;
      enabledBox.disabled = false;
    }
  });

  /* ===== Exclusions ===== */
  /* Watch list, series waiting for the German dub */
  const watchBody = el("watchBody");

  function whenLocal(value) {
    if (!value) return "-";
    const d = new Date(String(value).replace(" ", "T") + "Z");
    return isNaN(d.getTime()) ? value : d.toLocaleString(window.UI_LANGUAGE || undefined, {
      day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"
    });
  }

  let watchPoll = null;
  async function loadWatchlist() {
    if (!watchBody) return;
    let data;
    try {
      data = await apiFetch("/api/watchlist");
    } catch (error) {
      return;
    }
    const rows = data.entries || [];
    clearTimeout(watchPoll);
    if (data.running) watchPoll = setTimeout(loadWatchlist, 4000); // follow a running check
    el("watchCount").textContent = rows.length ? `(${rows.length})` : "";
    if (!rows.length) {
      watchBody.innerHTML = `<tr class="empty-row"><td colspan="4">${esc(t("autosync.watch_empty", "Nothing on the watch list. Star a series in its download dialog."))}</td></tr>`;
      return;
    }
    watchBody.innerHTML = rows.map((row) => {
      let state;
      if (row.last_error) state = t("autosync.watch_error", "Check failed");
      else if (row.found_at) state = t("autosync.watch_found", "Out in German · {n} queued", { n: row.queued_count });
      else if (row.checked_at) state = t("autosync.watch_waiting", "Waiting for German");
      else state = t("autosync.watch_pending", "Not checked yet");
      return `
        <tr>
          <td><a href="${esc(window.mfSafeUrl ? window.mfSafeUrl(row.series_url) : "")}" target="_blank" rel="noopener noreferrer">${esc(row.title || row.series_url)}</a></td>
          <td title="${esc(row.last_error || "")}">${esc(state)}</td>
          <td>${esc(whenLocal(row.checked_at))}</td>
          <td><button class="btn btn-danger" data-unwatch="${esc(row.id)}">${esc(t("common.remove", "Remove"))}</button></td>
        </tr>`;
    }).join("");
  }

  if (watchBody) {
    watchBody.addEventListener("click", async (event) => {
      const btn = event.target.closest("[data-unwatch]");
      if (!btn) return;
      btn.disabled = true;
      try {
        await apiSend(`/api/watchlist/${btn.dataset.unwatch}`, "DELETE");
      } catch (error) {
        showToast(error.message);
      }
      loadWatchlist();
    });
    el("watchCheckBtn").addEventListener("click", async () => {
      try {
        const data = await apiSend("/api/watchlist/check", "POST", {});
        showToast(data.started
          ? t("autosync.watch_check_started", "Checking the watch list…")
          : t("autosync.watch_check_running", "A check is already running"));
        setTimeout(loadWatchlist, 1500);
      } catch (error) {
        showToast(error.message);
      }
    });
  }

  async function loadExclusions() {
    let data;
    try {
      data = await apiFetch("/api/autosync/exclusions");
    } catch (error) {
      showToast(error.message);
      return;
    }

    const rows = data.exclusions || [];
    excludedUrls = new Set(rows.map((row) => row.series_url));
    el("exclusionCount").textContent = rows.length ? `(${rows.length})` : "";
    if (!rows.length) {
      exclusionsBody.innerHTML = `<tr class="empty-row"><td colspan="3">${esc(t("autosync.no_exclusions", "Nothing excluded."))}</td></tr>`;
      return;
    }

    exclusionsBody.innerHTML = rows
      .map(
        (row) => `
        <tr>
          <td>${esc(row.title || "-")}</td>
          <td><a href="${esc(window.mfSafeUrl ? window.mfSafeUrl(row.series_url) : "")}" target="_blank" rel="noopener noreferrer">${esc(row.series_url)}</a></td>
          <td>
            <button class="btn btn-danger" data-remove="${esc(row.id)}">${esc(t("common.remove", "Remove"))}</button>
          </td>
        </tr>`
      )
      .join("");
  }

  /* Auto-Sync keys exclusions by series URL, so titles are looked up through
     the normal aniworld search to get one. */
  const searchInput = el("excludeSearch");
  const searchBtn = el("excludeSearchBtn");
  const searchResults = el("excludeResults");

  async function searchTitles() {
    const keyword = searchInput.value.trim();
    if (!keyword) return;

    searchBtn.disabled = true;
    searchResults.innerHTML = `<div class="empty-state">${esc(t("common.loading", "Loading..."))}</div>`;
    try {
      const data = await apiSend("/api/search", "POST", { keyword, site: "aniworld" });
      renderSearchResults(data.results || []);
    } catch (error) {
      searchResults.innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    } finally {
      searchBtn.disabled = false;
    }
  }

  function renderSearchResults(results) {
    if (!results.length) {
      searchResults.innerHTML = `<div class="empty-state">${esc(t("index.no_results", "No results found."))}</div>`;
      return;
    }
    searchResults.innerHTML = results
      .slice(0, 12)
      .map((item) => {
        const already = excludedUrls.has(item.url);
        const title = decodeEntities(item.title);
        return `
          <div class="exclude-result">
            <span class="exclude-result-title" title="${esc(title)}">${esc(title)}</span>
            <button class="btn btn-ghost" data-add-url="${esc(item.url)}"
              data-add-title="${esc(title)}" ${already ? "disabled" : ""}>
              ${esc(already ? t("autosync.already_excluded", "Excluded") : t("autosync.exclude", "Exclude"))}
            </button>
          </div>`;
      })
      .join("");
  }

  searchBtn.addEventListener("click", searchTitles);
  searchInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") searchTitles();
  });

  searchResults.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-add-url]");
    if (!button) return;
    button.disabled = true;
    try {
      await apiSend("/api/autosync/exclusions", "POST", {
        series_url: button.dataset.addUrl,
        title: button.dataset.addTitle
      });
      showToast(t("autosync.added", "Excluded from Auto-Sync"));
      button.textContent = t("autosync.already_excluded", "Excluded");
      await loadExclusions();
      loadSeries();
    } catch (error) {
      showToast(error.message);
      button.disabled = false;
    }
  });

  exclusionsBody.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-remove]");
    if (!button) return;
    try {
      await apiSend(`/api/autosync/exclusions/${button.dataset.remove}`, "DELETE");
      loadExclusions();
      loadSeries();
    } catch (error) {
      showToast(error.message);
    }
  });

  load();
  loadSeries();
  loadExclusions();
  loadWatchlist();
})();
