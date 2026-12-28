/* Settings page. */

(function () {
  const el = (id) => document.getElementById(id);

  const SITE_OPTIONS = [
    ["aniworld", "AniWorld"],
    ["sto", "SerienStream"],
    ["burningseries", "BurningSeries"],
    ["megakino", "MegaKino"],
    ["moflix", "Moflix"],
    ["kinox", "Kinox"],
    ["filmpalast", "FilmPalast"],
    ["filmo", "Filmo"],
    ["mediathek", "Mediathek"],
    ["archive", "Internet Archive"],
    ["htv", "Hanime"],
    ["hentaitv", "HentaiTV"],
    ["hentaihaven", "HentaiHaven"],
    ["mangafire", "MangaFire"]
  ];

  const SECRET_PLACEHOLDER = "••••••••";

  let providerOrder = [];

  // Until the settings arrived the forms are empty: saving them then would
  // send blanks and wipe what is stored (secrets included)
  let settingsLoaded = false;
  const SAVE_BUTTONS = [
    "saveDownloadPathBtn",
    "saveAutosyncScheduleBtn",
    "saveDiscordBtn",
    "saveWebhookBtn",
    "testWebhookBtn",
    "findTelegramChatBtn",
    "saveTelegramBtn",
    "testTelegramBtn"
  ];

  function setSaveEnabled(enabled) {
    SAVE_BUTTONS.forEach((id) => {
      const button = document.getElementById(id);
      if (button) button.disabled = !enabled;
    });
  }
  setSaveEnabled(false);

  // A secret field shows a mask; typing next to it would save mask + text
  function maskedSecret(value) {
    return value !== SECRET_PLACEHOLDER && value.includes(SECRET_PLACEHOLDER[0]);
  }

  async function save(payload, message) {
    if (!settingsLoaded) {
      showToast(
        t("settings.not_loaded", "The settings did not load. Reload the page before saving.")
      );
      return false;
    }
    try {
      await apiSend("/api/settings", "PUT", payload);
      showToast(message || t("settings.saved", "Saved"));
      return true;
    } catch (error) {
      showToast(`${t("settings.save_failed", "Could not save")}: ${error.message}`);
      return false;
    }
  }

  /* ===== Sections =====
     One pane at a time. The tab row drives it and the URL carries it, so a
     reload lands back where you were, including the reload a site toggle
     triggers. Panes stay in the DOM: the rest of this file reaches into
     fields that live in sections nobody has opened yet. */
  const settingsNav = el("settingsNav");
  const navItems = Array.from(settingsNav.querySelectorAll(".sv3-tab"));
  const DEFAULT_SECTION = "downloads";
  // Links and bookmarks from before the tabs were grouped still land right
  const SECTION_ALIASES = {
    sites: "general",
    appearance: "advanced",
    autosync: "library",
    users: "advanced",
    access: "advanced",
    api: "advanced",
    integrations: "notifications",
    webhook: "notifications",
    discord: "notifications",
    telegram: "notifications",
    administration: "advanced",
    window: "downloads"
  };

  // The card an alias points at inside its tab (the id of its heading)
  const ALIAS_CARDS = {
    sites: "h-sites",
    appearance: "h-appearance",
    autosync: "h-autosync",
    users: "h-users",
    access: "h-access",
    api: "h-api",
    integrations: "h-webhook",
    webhook: "h-webhook",
    telegram: "h-telegram",
    discord: "h-discord",
    administration: "h-users",
    window: "h-window"
  };

  // Scroll to the card and put the focus on its heading, so a link like
  // settings#api lands on the API keys and not on the top of the tab
  function revealCard(headingId) {
    const heading = el(headingId);
    if (!heading) return;
    const card = heading.closest(".sv3-card") || heading;
    if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
    const go = () => {
      card.scrollIntoView({ block: "start" });
      heading.focus({ preventScroll: true });
    };
    requestAnimationFrame(go);
    // the cards above it fill in from the API and push it down; follow once
    // more unless the user has moved on in the meantime
    setTimeout(() => {
      if (document.activeElement === heading) card.scrollIntoView({ block: "start" });
    }, 600);
  }

  function showSection(name, { focus = false } = {}) {
    const wanted = SECTION_ALIASES[name] || name;
    const known = navItems.some((item) => item.dataset.pane === wanted);
    const target = known ? wanted : DEFAULT_SECTION;

    navItems.forEach((item) => {
      const active = item.dataset.pane === target;
      item.classList.toggle("active", active);
      item.setAttribute("aria-selected", String(active));
      // roving tabindex: one stop for the whole row, arrows do the rest
      item.tabIndex = active ? 0 : -1;
      const pane = el(`pane-${item.dataset.pane}`);
      if (pane) pane.hidden = !active;
      if (active) {
        if (focus) item.focus();
        // on a phone the row scrolls sideways, keep the chosen tab in view
        if (settingsNav.scrollWidth > settingsNav.clientWidth) {
          settingsNav.scrollTo({
            left: item.offsetLeft - (settingsNav.clientWidth - item.offsetWidth) / 2,
            behavior: "smooth"
          });
        }
      }
    });

    const alias = known && name !== target && ALIAS_CARDS[name];
    if (alias) {
      // the alias stays in the URL: a reload lands on the same card again
      revealCard(alias);
    } else if (window.location.hash.slice(1) !== target) {
      // replace, not push: the back button should leave the settings page
      history.replaceState(null, "", `#${target}`);
    }
  }

  settingsNav.addEventListener("click", (event) => {
    const item = event.target.closest(".sv3-tab");
    if (item) showSection(item.dataset.pane);
  });

  settingsNav.addEventListener("keydown", (event) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    let next = null;
    if (step) {
      const index = navItems.findIndex((item) => item.classList.contains("active"));
      next = (index + step + navItems.length) % navItems.length;
    } else if (event.key === "Home") {
      next = 0;
    } else if (event.key === "End") {
      next = navItems.length - 1;
    }
    if (next === null) return;
    event.preventDefault();
    showSection(navItems[next].dataset.pane, { focus: true });
  });

  window.addEventListener("hashchange", () => showSection(window.location.hash.slice(1)));
  showSection(window.location.hash.slice(1));

  /* ===== Load ===== */
  async function load() {
    let settings;
    try {
      settings = await apiFetch("/api/settings");
    } catch (error) {
      showToast(
        `${t("settings.not_loaded", "The settings did not load. Reload the page before saving.")} (${error.message})`
      );
      return;
    }

    el("downloadPath").value = settings.download_path || "";
    el("tempDir").value = settings.temp_dir || "";
    el("requestLimit").value = settings.request_limit || 0;
    el("requestFree").value = settings.request_free || 0;
    el("jellyfinUrl").value = settings.jellyfin_url || "";
    el("jellyfinKey").value = settings.jellyfin_key_set ? SECRET_PLACEHOLDER : "";
    el("uiLanguage").value = settings.ui_language;
    el("outputFormat").value = settings.output_format;

    document.querySelectorAll("[data-setting]").forEach((box) => {
      box.checked = Boolean(settings[box.dataset.setting]);
    });

    // Sites from addons are only known to the server
    (settings.available_sites || []).forEach((site) => {
      if (!SITE_OPTIONS.some(([key]) => key === site.key)) SITE_OPTIONS.push([site.key, esc(site.label)]);
    });

    showPathPreview(settings.path_preview);

    providerOrder = settings.provider_fallback_order || [];
    savedOrder = providerOrder.slice();
    renderProviderOrder();
    applyAutosyncSchedule(settings);
    applyDiscord(settings.discord || {});
    applyTelegram(settings.telegram || {});
    applyWebhook(settings.webhook || {});
    settingsLoaded = true;
    setSaveEnabled(true);
  }

  /* ===== Login and requests ===== */
  [["requestLimit", "request_limit"], ["requestFree", "request_free"], ["jellyfinUrl", "jellyfin_url"]].forEach(([id, key]) => {
    el(id).addEventListener("change", () => save({ [key]: el(id).value.trim() }));
  });

  // Says at once whether Jellyfin takes the key
  el("jellyfinKey").addEventListener("change", async () => {
    const key = el("jellyfinKey").value.trim();
    if (key === SECRET_PLACEHOLDER || !(await save({ jellyfin_key: key })) || !key) return;
    el("jellyfinKey").value = SECRET_PLACEHOLDER;
    try {
      const data = await apiFetch("/api/library/watched?fresh=1", { timeoutMs: 40000 });
      showToast(!data.on
        ? t("settings.jellyfin_no_url", "Saved. The Jellyfin address is still missing.")
        : {
            refused: t("settings.jellyfin_refused", "Jellyfin does not accept this key"),
            unreachable: t("settings.jellyfin_unreachable", "Jellyfin cannot be reached"),
            failed: t("settings.jellyfin_failed", "Jellyfin gave an unexpected answer")
          }[data.error] || t("settings.jellyfin_ok", "Connected, {n} series watched lately", { n: Object.keys(data.titles).length }));
    } catch (error) {
      showToast(error.message);
    }
  });

  /* ===== Backups ===== */
  const BACKUP_ERRORS = {
    "This backup is not there any more": "settings.backup_e_gone",
    "This is not a backup of AniWorld-Downloader Plus": "settings.backup_e_other",
    "The backup is too large": "settings.backup_e_large",
    "The backup is damaged": "settings.backup_e_damaged"
  };

  function paintBackups(data) {
    el("backupWaiting").hidden = !data.waiting;
    el("backupList").innerHTML = data.backups.length
      ? data.backups.map((entry) => {
          const when = entry.made ? new Date(entry.made).toLocaleString(window.UI_LANGUAGE || undefined, { dateStyle: "medium", timeStyle: "short" }) : entry.name;
          return `<li><span><strong>${esc(when)}</strong><small>${esc(entry.version || "?")} · ${esc(formatSize(entry.size))}</small></span>
            <button type="button" class="btn btn-secondary btn-xs" data-restore="${esc(entry.name)}" data-when="${esc(when)}"
              aria-label="${esc(t("settings.backup_restore_one", "Restore {when}", { when }))}">${esc(t("settings.backup_restore", "Restore"))}</button></li>`;
        }).join("")
      : `<li class="muted">${esc(t("settings.backup_none", "No backup yet"))}</li>`;
  }

  async function backupCall(button, job, message) {
    button.disabled = true;
    try {
      paintBackups(await job());
      if (message) showToast(message);
    } catch (error) {
      const key = BACKUP_ERRORS[error.message];
      showToast(key ? t(key, error.message) : error.message);
    }
    button.disabled = false;
  }

  const askRestore = (when) => window.confirm(t("settings.backup_confirm",
    "Go back to {when}? What happened since then is gone from the queue, the history and the lists, and everybody has to sign in again. Your videos stay as they are. The present state is backed up first.", { when }));
  const restoredText = () => t("settings.backup_waiting", "The backup is ready. Restart AniWorld-Downloader Plus to use it.");

  el("backupMake").addEventListener("click", () => backupCall(el("backupMake"),
    () => apiSend("/api/backup", "POST", {}), t("settings.backup_made", "Backup made")));
  el("backupKeep").addEventListener("click", () => backupCall(el("backupKeep"), () => apiSend("/api/backup/restore", "DELETE", {})));
  el("backupList").addEventListener("click", (event) => {
    const button = event.target.closest("[data-restore]");
    if (button && askRestore(button.dataset.when)) {
      backupCall(button, () => apiSend("/api/backup/restore", "POST", { name: button.dataset.restore }), restoredText());
    }
  });
  el("backupUpload").addEventListener("click", () => el("backupFile").click());
  el("backupFile").addEventListener("change", () => {
    const file = el("backupFile").files[0];
    el("backupFile").value = "";
    if (file && askRestore(file.name)) {
      backupCall(el("backupUpload"), () => apiFetch("/api/backup/upload", {
        method: "POST", headers: { "Content-Type": "application/zip" }, body: file
      }), restoredText());
    }
  });
  apiFetch("/api/backup").then(paintBackups).catch(() => { /* the buttons still work */ });

  /* ===== Simple toggles and selects ===== */
  document.querySelectorAll("[data-setting]").forEach((box) => {
    box.addEventListener("change", async () => {
      const ok = await save({ [box.dataset.setting]: box.checked });
      if (!ok) {
        box.checked = !box.checked;
        return;
      }
      // Enabling or disabling a tab changes the navbar and home page
      if (box.dataset.reload) setTimeout(() => window.location.reload(), 400);
    });
  });

  el("saveDownloadPathBtn").addEventListener("click", async () => {
    if (await save({ download_path: el("downloadPath").value.trim() })) loadDiskSpace();
  });

  el("downloadPath").addEventListener("keydown", (event) => {
    if (event.key === "Enter") el("saveDownloadPathBtn").click();
  });

  el("saveTempDirBtn").addEventListener("click", () => {
    save({ temp_dir: el("tempDir").value.trim() });
  });

  el("tempDir").addEventListener("keydown", (event) => {
    if (event.key === "Enter") el("saveTempDirBtn").click();
  });

  /* ===== Free space under the download path =====
     Measured on the server at the saved path (or its nearest existing
     parent), so it is the disk a download would really write to. */
  async function loadDiskSpace() {
    const line = el("diskSpace");
    let data;
    try {
      data = await apiFetch("/api/settings/disk-space");
    } catch (error) {
      line.hidden = true;
      return;
    }
    line.hidden = false;
    line.classList.remove("is-low", "is-gone");
    if (data.free === null || data.total === null) {
      line.classList.add("is-gone");
      line.textContent = t("settings.v3.disk_unreadable", "Free space cannot be read (storage unreachable?)");
      return;
    }
    const low = data.min_free > 0 && data.free < data.min_free;
    line.classList.toggle("is-low", low);
    const parts = [
      t("settings.v3.disk_free", "Free space: {size}", { size: formatBytes(data.free) }),
      t("settings.v3.disk_total", "Total: {size}", { size: formatBytes(data.total) })
    ];
    line.innerHTML = parts.map((part) => `<span>${esc(part)}</span>`).join('<span aria-hidden="true">•</span>');
    if (low) {
      const warn = document.createElement("span");
      warn.className = "sv3-disk-warn";
      warn.textContent = t(
        "settings.v3.disk_low",
        "Below the {size} minimum, new downloads are refused",
        { size: formatBytes(data.min_free) }
      );
      line.appendChild(warn);
    }
    line.title = data.measured_at;
  }

  /* ===== Where a download lands =====
     The path is put together on the server, by the same rules the downloader
     follows, so this cannot drift from what actually happens. */
  function showPathPreview(preview) {
    if (!preview) return;
    const box = el("pathPreview");
    const problem = el("pathPreviewError");

    // A template the downloader cannot fill in has no path to show, only a
    // reason, and that reason is what would break the first download
    box.hidden = Boolean(preview.error);
    problem.hidden = !preview.error;
    problem.textContent = preview.error || "";

    el("previewEpisode").textContent = preview.episode || "";
    el("previewMovie").textContent = preview.movie || "";
  }

  let previewPathTimer = null;

  function refreshPathPreview() {
    clearTimeout(previewPathTimer);
    previewPathTimer = setTimeout(async () => {
      const typed = el("downloadPath").value.trim();
      try {
        showPathPreview(
          await apiFetch(`/api/settings/path-preview?download_path=${encodeURIComponent(typed)}`)
        );
      } catch (error) {
        /* the box keeps the last good answer */
      }
    }, 250);
  }

  el("downloadPath").addEventListener("input", refreshPathPreview);
  el("outputFormat").addEventListener("change", refreshPathPreview);
  ["langSeparation", "movieFolder"].forEach((id) => {
    el(id).addEventListener("change", refreshPathPreview);
  });

  el("uiLanguage").addEventListener("change", async () => {
    if (await save({ ui_language: el("uiLanguage").value })) {
      setTimeout(() => window.location.reload(), 400);
    }
  });

  el("outputFormat").addEventListener("change", () => {
    save({ output_format: el("outputFormat").value });
  });

  /* ===== Provider fallback order =====
     Rows are dragged with pointer events so it works with a mouse and on
     touch alike. Arrow keys do the same thing for keyboard users. */
  const providerList = el("providerOrder");

  function renderProviderOrder() {
    providerList.innerHTML = providerOrder
      .map(
        (provider, index) => `
        <div class="provider-row" tabindex="0" role="listitem"
          aria-label="${esc(provider)}">
          <span class="drag-grip" aria-hidden="true"></span>
          <span class="provider-rank">${index + 1}</span>
          <span class="provider-name">${esc(provider)}</span>
        </div>`
      )
      .join("");
  }

  function refreshRanks() {
    Array.from(providerList.children).forEach((row, index) => {
      row.querySelector(".provider-rank").textContent = index + 1;
    });
  }

  // Moves the row in the DOM instead of re-rendering, so the node being
  // dragged survives and keeps its pointer capture.
  function moveRow(from, to) {
    if (from === to) return;
    const rows = Array.from(providerList.children);
    const reference = from < to ? rows[to].nextSibling : rows[to];
    providerList.insertBefore(rows[from], reference);
    providerOrder.splice(to, 0, providerOrder.splice(from, 1)[0]);
    refreshRanks();
  }

  let savedOrder = [];
  let drag = null;

  async function commitOrder() {
    if (providerOrder.join() === savedOrder.join()) return;
    if (await save({ provider_fallback_order: providerOrder })) {
      savedOrder = providerOrder.slice();
    } else {
      providerOrder = savedOrder.slice();
      renderProviderOrder();
    }
  }

  providerList.addEventListener("pointerdown", (event) => {
    const row = event.target.closest(".provider-row");
    if (!row || event.button !== 0 || drag) return;

    const rows = Array.from(providerList.children);
    const rect = row.getBoundingClientRect();
    // rows are uniform, so one row plus the flex gap is a full step
    const gap = parseFloat(getComputedStyle(providerList).rowGap) || 0;
    drag = {
      row,
      pointerId: event.pointerId,
      startY: event.clientY,
      startIndex: rows.indexOf(row),
      step: rect.height + gap
    };
    drag.index = drag.startIndex;
    row.setPointerCapture(event.pointerId);
    row.classList.add("dragging");
    event.preventDefault();
  });

  providerList.addEventListener("pointermove", (event) => {
    if (!drag || event.pointerId !== drag.pointerId) return;

    const delta = event.clientY - drag.startY;
    let target = drag.startIndex + Math.round(delta / drag.step);
    target = Math.max(0, Math.min(providerOrder.length - 1, target));
    if (target !== drag.index) {
      moveRow(drag.index, target);
      drag.index = target;
    }
    // the row has already shifted by whole slots, only show what is left over
    const settled = (drag.index - drag.startIndex) * drag.step;
    drag.row.style.transform = `translateY(${delta - settled}px)`;
  });

  function endDrag() {
    if (!drag) return;
    drag.row.style.transform = "";
    drag.row.classList.remove("dragging");
    const moved = drag.index !== drag.startIndex;
    drag = null;
    if (moved) commitOrder();
  }

  providerList.addEventListener("pointerup", endDrag);
  providerList.addEventListener("pointercancel", endDrag);

  providerList.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    const row = event.target.closest(".provider-row");
    if (!row) return;

    const index = Array.from(providerList.children).indexOf(row);
    const target = index + (event.key === "ArrowUp" ? -1 : 1);
    if (target < 0 || target >= providerOrder.length) return;

    event.preventDefault();
    moveRow(index, target);
    row.focus();
    commitOrder();
  });

  /* ===== Auto-Sync schedule =====
     The day chips and the times field build a phrase ("every mon,fri at
     22:00") and the server hands cron back. Cron the chips cannot show, a
     step or a day of the month, leaves them empty and is edited as text. */
  const WEEKDAYS = [
    [1, "settings.day_mon", "Mon"],
    [2, "settings.day_tue", "Tue"],
    [3, "settings.day_wed", "Wed"],
    [4, "settings.day_thu", "Thu"],
    [5, "settings.day_fri", "Fri"],
    [6, "settings.day_sat", "Sat"],
    [0, "settings.day_sun", "Sun"]
  ];
  const CRON_DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];

  const dayPicker = el("autosyncDays");
  dayPicker.innerHTML = WEEKDAYS.map(
    ([number, key, fallback]) => `
      <label class="day-chip">
        <input type="checkbox" value="${number}" />
        <span>${esc(t(key, fallback))}</span>
      </label>`
  ).join("");

  function pad(value) {
    return String(value).padStart(2, "0");
  }

  /* A cron field as plain numbers, or null for anything with a * / - in it. */
  function numberList(field, max) {
    const values = [];
    for (const part of field.split(",")) {
      if (!/^\d+$/.test(part)) return null;
      const value = Number(part);
      if (value > max) return null;
      values.push(value);
    }
    return values;
  }

  /* "0 8,22 * * 1,5" -> {days: [1, 5], times: ["08:00", "22:00"]} */
  function readCron(expression) {
    const lines = String(expression || "")
      .split(";")
      .map((line) => line.trim())
      .filter(Boolean);

    const times = new Set();
    let days = null;

    for (const line of lines) {
      const fields = line.split(/\s+/);
      if (fields.length !== 5) return null;
      const [minute, hour, monthDay, month, weekday] = fields;
      if (monthDay !== "*" || month !== "*") return null;

      const minutes = numberList(minute, 59);
      const hours = numberList(hour, 23);
      const picked = weekday === "*" ? [] : numberList(weekday, 6);
      if (!minutes || !hours || !picked) return null;

      // Lines that disagree on the days are not one row of chips
      const key = picked.join(",");
      if (days === null) days = key;
      else if (days !== key) return null;

      hours.forEach((h) => minutes.forEach((m) => times.add(`${pad(h)}:${pad(m)}`)));
    }

    if (!times.size) return null;
    return {
      days: days ? days.split(",").map(Number) : [],
      times: Array.from(times).sort()
    };
  }

  /* The reading the server last sent, shown whenever nothing is being typed */
  let savedSummary = "";

  function showSummary(text, invalid) {
    const summary = el("autosyncScheduleSummary");
    summary.textContent = text;
    summary.classList.toggle("invalid", Boolean(invalid));
  }

  function applyAutosyncSchedule(settings) {
    const mode = settings.autosync_mode === "cron" ? "cron" : "interval";
    el("autosyncMode").value = mode;
    el("autosyncIntervalRow").hidden = mode !== "interval";
    el("autosyncCronRow").hidden = mode === "interval";

    const seconds = Number(settings.autosync_interval_seconds) || 24 * 3600;
    const hourly = seconds % 3600 === 0;
    el("autosyncIntervalValue").value = hourly
      ? seconds / 3600
      : Math.round(seconds / 60);
    el("autosyncIntervalUnit").value = hourly ? "h" : "m";

    const expression = settings.autosync_cron || "";
    el("autosyncCron").value = expression;

    const parsed = readCron(expression);
    dayPicker.querySelectorAll("input").forEach((box) => {
      box.checked = Boolean(parsed && parsed.days.includes(Number(box.value)));
    });
    el("autosyncTimes").value = parsed ? parsed.times.join(", ") : "";

    // Nothing the chips can show, so point at the text field instead
    const custom = Boolean(expression) && !parsed;
    dayPicker.hidden = custom;
    el("autosyncTimes").closest(".inline-form").hidden = custom;
    if (custom) el("autosyncCronDetails").open = true;

    savedSummary = settings.autosync_schedule
      ? t("settings.autosync_runs", "Auto-Sync runs: {schedule}", {
        schedule: settings.autosync_schedule
      })
      : "";
    showSummary(savedSummary, false);
  }

  /* ===== Reading back what is on screen =====
     The parser lives on the server, so the fields ask it what they would mean
     while they are edited. Nothing here saves: that is the Save button, the
     same as the download path. Only the newest answer is shown, a slow reply
     to an older keystroke would otherwise land on top of a newer one. */
  let previewTimer = null;
  let previewToken = 0;

  /* Exactly what Save would send, so the reading cannot disagree with it. */
  function scheduleFields() {
    if (el("autosyncMode").value === "interval") {
      const amount = el("autosyncIntervalValue").value.trim();
      return amount
        ? { autosync_interval: amount + el("autosyncIntervalUnit").value }
        : null;
    }
    const typed = el("autosyncCron").value.trim();
    return typed ? { autosync_cron: typed } : null;
  }

  function preview(normalise) {
    clearTimeout(previewTimer);
    const token = ++previewToken;
    const fields = scheduleFields();
    if (!fields) {
      showSummary(savedSummary, false);
      return;
    }

    previewTimer = setTimeout(async () => {
      try {
        const data = await apiSend("/api/settings/schedule-preview", "POST", fields);
        if (token !== previewToken) return;
        // A time the pickers could not write as cron comes back as cron here
        if (normalise && data.cron) el("autosyncCron").value = data.cron;

        // Only worth appending when it says something the reading does not:
        // a sentence that became cron, not the same cron spaced differently
        const bare = (value) => String(value || "").replace(/\s+/g, "");
        const cron =
          data.cron &&
            data.cron !== data.description &&
            bare(data.cron) !== bare(fields.autosync_cron)
            ? ` (${data.cron})`
            : "";

        showSummary(
          t("settings.autosync_runs", "Auto-Sync runs: {schedule}", {
            schedule: data.description
          }) + cron,
          false
        );
      } catch (error) {
        if (token !== previewToken) return;
        showSummary(
          t("settings.autosync_invalid", "Not a schedule: {error}", {
            error: error.message
          }),
          true
        );
      }
    }, 250);
  }

  el("autosyncMode").addEventListener("change", () => {
    const mode = el("autosyncMode").value;
    el("autosyncIntervalRow").hidden = mode !== "interval";
    el("autosyncCronRow").hidden = mode === "interval";
    preview();
  });

  el("autosyncIntervalValue").addEventListener("input", preview);
  el("autosyncIntervalUnit").addEventListener("change", preview);

  /* The chips and the times write the text field, so what gets saved is
     always the one thing you can also read, and it reads as cron. */
  function cronFromPickers() {
    const days = Array.from(dayPicker.querySelectorAll("input:checked"))
      .map((box) => Number(box.value))
      .sort((a, b) => a - b);
    const dayField = days.length ? days.join(",") : "*";

    const written = el("autosyncTimes").value.trim() || "00:00";
    const parts = written
      .split(",")
      .map((part) => part.trim())
      .filter(Boolean);
    const clock = parts.map((part) => /^(\d{1,2}):(\d{2})$/.exec(part));

    // Anything not written as HH:MM ("8am", "noon") is left to the server:
    // the phrase goes out and comes back as cron with the reading
    if (clock.some((match) => !match)) {
      const named = days.length ? days.map((day) => CRON_DAYS[day]).join(",") : "day";
      return `every ${named} at ${written}`;
    }

    // Cron cannot put 08:00 and 22:30 on one line, they would cross-multiply
    // into four runs, so a minute of its own gets a line of its own
    const byMinute = new Map();
    clock.forEach((match) => {
      const minute = Number(match[2]);
      if (!byMinute.has(minute)) byMinute.set(minute, []);
      byMinute.get(minute).push(Number(match[1]));
    });

    return Array.from(byMinute.entries())
      .sort((a, b) => a[0] - b[0])
      .map(
        ([minute, hours]) =>
          `${minute} ${hours.sort((a, b) => a - b).join(",")} * * ${dayField}`
      )
      .join("; ");
  }

  function pickersChanged() {
    el("autosyncCron").value = cronFromPickers();
    preview(true);
  }

  dayPicker.addEventListener("change", pickersChanged);
  el("autosyncTimes").addEventListener("input", pickersChanged);
  el("autosyncCron").addEventListener("input", () => preview(false));

  const saveScheduleBtn = el("saveAutosyncScheduleBtn");

  saveScheduleBtn.addEventListener("click", async () => {
    const payload = scheduleFields() || {};
    payload.autosync_mode = el("autosyncMode").value;
    saveScheduleBtn.disabled = true;
    try {
      // only the schedule is read back: a full load() would throw away
      // unsaved edits in every other card
      if (await save(payload)) {
        try {
          applyAutosyncSchedule(await apiFetch("/api/settings"));
        } catch (error) {
          /* the saved values stay on screen */
        }
      }
    } finally {
      saveScheduleBtn.disabled = false;
    }
  });

  [el("autosyncTimes"), el("autosyncCron"), el("autosyncIntervalValue")].forEach(
    (field) => {
      field.addEventListener("keydown", (event) => {
        if (event.key === "Enter") saveScheduleBtn.click();
      });
    }
  );

  /* ===== Custom paths ===== */
  function renderCustomPaths(paths) {
    const body = el("customPathsBody");
    if (!paths.length) {
      body.innerHTML = `<tr class="empty-row"><td colspan="4">${t("library.empty", "Nothing here yet.")}</td></tr>`;
      return;
    }

    body.innerHTML = paths
      .map((path) => {
        const enabled = (path.default_sites || "").split(",");
        const toggles = SITE_OPTIONS.map(
          ([key, label]) => `
            <label class="site-toggle">
              <input type="checkbox" data-path="${path.id}" data-site="${key}"
                ${enabled.includes(key) ? "checked" : ""} />
              <span>${label}</span>
            </label>`
        ).join("");

        return `
          <tr>
            <td>${esc(path.name)}</td>
            <td><code>${esc(path.path)}</code></td>
            <td><div class="site-toggles">${toggles}</div></td>
            <td>
              <button class="btn btn-danger" data-delete-path="${path.id}"
                data-name="${esc(path.name)}">${t("common.remove", "Remove")}</button>
            </td>
          </tr>`;
      })
      .join("");
  }

  async function loadCustomPaths() {
    try {
      const data = await apiFetch("/api/custom-paths");
      renderCustomPaths(data.paths || []);
    } catch (error) {
      showToast(error.message);
    }
  }

  el("addPathBtn").addEventListener("click", async () => {
    const name = el("newPathName").value.trim();
    const path = el("newPathValue").value.trim();
    if (!name || !path) {
      showToast(t("settings.path_required", "Name and path are required"));
      return;
    }
    try {
      await apiSend("/api/custom-paths", "POST", { name, path });
      el("newPathName").value = "";
      el("newPathValue").value = "";
      loadCustomPaths();
    } catch (error) {
      showToast(error.message);
    }
  });

  el("customPathsBody").addEventListener("change", async (event) => {
    const box = event.target.closest("[data-site]");
    if (!box) return;

    const pathId = box.dataset.path;
    const sites = Array.from(
      el("customPathsBody").querySelectorAll(`[data-path="${pathId}"]:checked`)
    ).map((checked) => checked.dataset.site);

    try {
      await apiSend(`/api/custom-paths/${pathId}`, "PUT", { default_sites: sites });
    } catch (error) {
      showToast(error.message);
      box.checked = !box.checked;
    }
  });

  el("customPathsBody").addEventListener("click", async (event) => {
    const button = event.target.closest("[data-delete-path]");
    if (!button) return;

    const message = t("settings.confirm_delete_path", 'Remove path "{name}"?', {
      name: button.dataset.name
    });
    if (!window.confirm(message)) return;

    try {
      await apiSend(`/api/custom-paths/${button.dataset.deletePath}`, "DELETE");
      loadCustomPaths();
    } catch (error) {
      showToast(error.message);
    }
  });

  /* ===== Discord ===== */
  function applyDiscord(discord) {
    el("discordEnabled").checked = Boolean(discord.enabled);
    // Never send the real token to the browser, show a placeholder instead
    el("discordToken").value = discord.token_set ? SECRET_PLACEHOLDER : "";
    el("discordOwner").value = discord.owner_id || "";
    el("discordMode").value = discord.mode || "standard";
    el("discordLanguage").value = discord.language || "en";
    el("discordRole").value = discord.request_role_id || "";
    el("discordGuild").value = discord.guild_id || "";
    el("discordAnnounce").value = discord.announce_channel_id || "";
  }

  el("saveDiscordBtn").addEventListener("click", async () => {
    if (maskedSecret(el("discordToken").value)) {
      showToast(t("settings.secret_masked", "Clear the field first and paste the whole value."));
      return;
    }
    const payload = {
      discord: {
        enabled: el("discordEnabled").checked,
        token: el("discordToken").value,
        owner_id: el("discordOwner").value.trim(),
        mode: el("discordMode").value,
        language: el("discordLanguage").value,
        request_role_id: el("discordRole").value.trim(),
        guild_id: el("discordGuild").value.trim(),
        announce_channel_id: el("discordAnnounce").value.trim()
      }
    };
    if (await save(payload)) setTimeout(loadDiscordStatus, 1500);
  });

  async function loadDiscordStatus() {
    const status = el("discordStatus");
    try {
      const data = await apiFetch("/api/discord/status");
      if (data.available === false) {
        status.textContent = t("settings.discord.unavailable", "discord.py is not installed");
        status.className = "status-pill status-cancelled";
        return;
      }
      if (data.running) {
        status.textContent = t("settings.discord.running", "Running as {user}", {
          user: data.user || "bot"
        });
        status.className = "status-pill status-completed";
        return;
      }
      status.textContent = data.error || t("settings.discord.stopped", "Stopped");
      status.className = data.error ? "status-pill status-failed" : "status-pill status-queued";
    } catch (error) {
      status.textContent = "";
    }
  }

  /* ===== Webhook =====
     The headers usually hold a token, so like the Discord token they never
     come back to the browser once saved. A placeholder stands in for them and
     is sent back as it is when the field was left alone, which keeps them. */
  function applyWebhook(webhook) {
    el("webhookUrl").value = webhook.url || "";
    el("webhookMethod").value = webhook.method || "POST";
    el("webhookHeaders").value = webhook.headers_set ? SECRET_PLACEHOLDER : "";
    el("webhookBody").value = webhook.body || "";
    el("webhookEvery").value = String(webhook.every || 0);
  }

  function webhookPayload() {
    return {
      webhook: {
        url: el("webhookUrl").value.trim(),
        method: el("webhookMethod").value,
        headers: el("webhookHeaders").value.trim(),
        body: el("webhookBody").value.trim(),
        every: el("webhookEvery").value
      }
    };
  }

  async function reloadWebhook() {
    try {
      const settings = await apiFetch("/api/settings");
      applyWebhook(settings.webhook || {});
    } catch (error) {
      // the fields keep what was typed, nothing is lost
    }
  }

  function showWebhookResult(text, state, body) {
    const status = el("webhookStatus");
    status.textContent = text;
    status.className = text ? `status-pill status-${state}` : "status-pill";
    const detail = el("webhookTestBody");
    detail.textContent = body || "";
    detail.hidden = !body;
  }

  // Focusing a masked secret selects it, so typing replaces the mask
  ["discordToken", "webhookHeaders", "telegramToken", "jellyfinKey"].forEach((id) => {
    const field = document.getElementById(id);
    if (!field) return;
    field.addEventListener("focus", () => {
      if (field.value === SECRET_PLACEHOLDER) field.select();
    });
  });

  function webhookMasked() {
    if (!maskedSecret(el("webhookHeaders").value)) return false;
    showToast(t("settings.secret_masked", "Clear the field first and paste the whole value."));
    return true;
  }

  el("saveWebhookBtn").addEventListener("click", async () => {
    if (webhookMasked()) return;
    showWebhookResult("");
    if (await save(webhookPayload())) reloadWebhook();
  });

  // Saves first, so what gets sent is what is on screen
  el("testWebhookBtn").addEventListener("click", async () => {
    const button = el("testWebhookBtn");
    if (webhookMasked()) return;
    showWebhookResult("");
    if (!(await save(webhookPayload()))) return;
    reloadWebhook();

    button.disabled = true;
    showWebhookResult(t("settings.webhook.sending", "Sending..."), "queued");
    try {
      const result = await apiSend("/api/webhook/test", "POST", {});
      if (result.error) {
        showWebhookResult(result.error, "failed", result.detail);
      } else if (result.ok) {
        showWebhookResult(result.status, "completed");
      } else {
        // the answer is often the only place a service says what it disliked
        showWebhookResult(result.status, "failed", result.body);
      }
    } catch (error) {
      showWebhookResult(error.message, "failed");
    } finally {
      button.disabled = false;
    }
  });

  /* ===== Telegram ===== */
  const TELEGRAM_ERRORS = {
    not_set: "Enter a token and a chat ID first",
    no_token: "Enter the bot token first",
    token: "Telegram does not know this token",
    chat: "The bot may not write to this chat. Send it a message first.",
    busy: "Another program reads this bot's messages. Enter the chat ID by hand.",
    network: "Telegram did not answer",
    failed: "Telegram refused the request"
  };

  function applyTelegram(telegram) {
    el("telegramToken").value = telegram.token_set ? SECRET_PLACEHOLDER : "";
    el("telegramChat").value = telegram.chat_id || "";
    // The shipped default points at this computer, a phone cannot open that
    const stored = telegram.public_url || "";
    const local = /^https?:\/\/(localhost|127\.)/.test(stored);
    el("telegramUrl").value = local ? window.location.origin : stored;
    el("telegramFile").hidden = telegram.source !== "file";
    const [from = "", to = ""] = (telegram.quiet || "").split("-");
    el("telegramQuietFrom").value = from;
    el("telegramQuietTo").value = to;
    const on = telegram.events || [];
    el("telegramEvents").querySelectorAll("input").forEach((box) => {
      box.checked = on.includes(box.value);
    });
  }

  function telegramPayload() {
    const [from, to] = [el("telegramQuietFrom").value, el("telegramQuietTo").value];
    return {
      telegram: {
        quiet: from || to ? `${from}-${to}` : "",
        token: el("telegramToken").value.trim(),
        chat_id: el("telegramChat").value.trim(),
        public_url: el("telegramUrl").value.trim(),
        events: Array.from(el("telegramEvents").querySelectorAll("input:checked"), (box) => box.value)
      }
    };
  }

  function showTelegram(text, state) {
    const status = el("telegramStatus");
    status.textContent = text;
    status.className = text ? `status-pill status-${state}` : "status-pill";
  }

  function telegramError(code) {
    const known = TELEGRAM_ERRORS[code] ? code : "failed";
    showTelegram(t(`settings.telegram.err_${known}`, TELEGRAM_ERRORS[known]), "failed");
  }

  function telegramMasked() {
    if (!maskedSecret(el("telegramToken").value)) return false;
    showToast(t("settings.secret_masked", "Clear the field first and paste the whole value."));
    return true;
  }

  async function saveTelegram() {
    if (telegramMasked()) return false;
    showTelegram("");
    if (!(await save(telegramPayload()))) return false;
    try {
      applyTelegram((await apiFetch("/api/settings")).telegram || {});
    } catch (error) {
      // the fields keep what was typed, nothing is lost
    }
    return true;
  }

  el("saveTelegramBtn").addEventListener("click", saveTelegram);

  // Saves first, so the message goes where the page says
  el("testTelegramBtn").addEventListener("click", async () => {
    const button = el("testTelegramBtn");
    if (!(await saveTelegram())) return;
    button.disabled = true;
    showTelegram(t("settings.webhook.sending", "Sending..."), "queued");
    try {
      const result = await apiSend("/api/telegram/test", "POST", {});
      if (result.ok) showTelegram(t("settings.telegram.sent", "Sent, look at your phone"), "completed");
      else telegramError(result.error);
    } catch (error) {
      telegramError("network");
    } finally {
      button.disabled = false;
    }
  });

  function pickTelegramChat(id) {
    el("telegramChat").value = id;
    el("telegramChats").hidden = true;
    showTelegram(t("settings.telegram.found", "Chat found, now save"), "completed");
  }

  el("findTelegramChatBtn").addEventListener("click", async () => {
    const button = el("findTelegramChatBtn");
    if (telegramMasked()) return;
    const list = el("telegramChats");
    list.hidden = true;
    showTelegram("");
    button.disabled = true;
    try {
      const result = await apiSend("/api/telegram/chats", "POST", { token: el("telegramToken").value.trim() });
      if (!result.ok) {
        telegramError(result.error);
      } else if (!result.chats.length) {
        showTelegram(t("settings.telegram.none", "No message yet. Write to your bot, then try again."), "failed");
      } else if (result.chats.length === 1) {
        pickTelegramChat(result.chats[0].id);
      } else {
        list.innerHTML = result.chats
          .map((chat) => `<button type="button" class="btn btn-secondary" data-chat="${esc(chat.id)}">${esc(chat.name || chat.id)}</button>`)
          .join("");
        list.hidden = false;
      }
    } catch (error) {
      telegramError("network");
    } finally {
      button.disabled = false;
    }
  });

  el("telegramChats").addEventListener("click", (event) => {
    const button = event.target.closest("[data-chat]");
    if (button) pickTelegramChat(button.dataset.chat);
  });

  /* ===== Users ===== */
  function renderUsers(users) {
    const body = el("userTableBody");
    if (!body) return;

    body.innerHTML = users
      .map(
        (user) => `
        <tr>
          <td>${user.id}</td>
          <td>${esc(user.username)}</td>
          <td>
            <select data-role-for="${user.id}">
              <option value="user"${user.role === "user" ? " selected" : ""}>${esc(t("shell.account.role_user", "User"))}</option>
              <option value="admin"${user.role === "admin" ? " selected" : ""}>Admin</option>
            </select>
          </td>
          <td>${esc(user.auth_method)}</td>
          <td>${
            user.role === "admin"
              ? `<span class="muted">${esc(t("settings.users_always", "not needed"))}</span>`
              : `<label class="toggle-inline" title="${esc(t("settings.users_auto_hint", "Downloads skip the request step"))}">
                  <input type="checkbox" data-auto-for="${user.id}"${user.auto_approve ? " checked" : ""} />
                  <span>${esc(t("settings.users_auto", "Auto-approve"))}</span></label>`
          }</td>
          <td>
            ${user.auth_method === "local" ? `<button class="btn btn-secondary btn-xs" data-password-for="${user.id}"
              data-name="${esc(user.username)}">${esc(t("settings.new_password", "New password"))}</button>` : ""}
            <button class="btn btn-danger" data-delete-user="${user.id}"
              data-name="${esc(user.username)}">${t("common.delete", "Delete")}</button>
          </td>
        </tr>`
      )
      .join("");
  }

  async function loadUsers() {
    try {
      const data = await apiFetch("/admin/api/users");
      renderUsers(data.users || []);
    } catch (error) {
      showToast(error.message);
    }
  }

  if (window.AUTH_ENABLED) {
    const addUserBtn = el("addUserBtn");
    if (addUserBtn) {
      addUserBtn.addEventListener("click", async () => {
        try {
          await apiSend("/admin/api/users", "POST", {
            username: el("newUsername").value.trim(),
            password: el("newPassword").value,
            role: el("newRole").value
          });
          el("newUsername").value = "";
          el("newPassword").value = "";
          loadUsers();
        } catch (error) {
          showToast(error.message);
        }
      });
    }

    const userBody = el("userTableBody");
    userBody.addEventListener("change", async (event) => {
      const auto = event.target.closest("[data-auto-for]");
      if (auto) {
        try {
          await apiSend(`/admin/api/users/${auto.dataset.autoFor}/auto-approve`, "PUT", {
            enabled: auto.checked
          });
        } catch (error) {
          showToast(error.message);
          loadUsers();
        }
        return;
      }
      const select = event.target.closest("[data-role-for]");
      if (!select) return;

      try {
        await apiSend(`/admin/api/users/${select.dataset.roleFor}/role`, "PUT", {
          role: select.value
        });
      } catch (error) {
        showToast(error.message);
        loadUsers();
      }
    });

    userBody.addEventListener("click", async (event) => {
      const reset = event.target.closest("[data-password-for]");
      if (reset) {
        const password = window.prompt(
          t("settings.new_password_for", "New password for {name} (at least 8 characters):", { name: reset.dataset.name })
        );
        if (!password) return;
        try {
          await apiSend(`/admin/api/users/${reset.dataset.passwordFor}/password`, "PUT", { password });
          showToast(t("settings.password_saved", "Password saved, the user has to sign in again"));
        } catch (error) {
          showToast(error.message);
        }
        return;
      }
      const button = event.target.closest("[data-delete-user]");
      if (!button) return;

      const message = t("settings.confirm_delete_user", 'Delete user "{name}"?', {
        name: button.dataset.name
      });
      if (!window.confirm(message)) return;

      try {
        await apiSend(`/admin/api/users/${button.dataset.deleteUser}`, "DELETE");
        loadUsers();
      } catch (error) {
        showToast(error.message);
      }
    });

    loadUsers();
  }

  /* ===== API keys ===== */
  const SCOPE_LABELS = {
    read: () => t("settings.scope_read", "Read only"),
    write: () => t("settings.scope_write", "Read and download"),
    admin: () => t("settings.scope_admin", "Full access")
  };

  function formatKeyDate(value) {
    if (!value) return "-";
    // sqlite hands back "YYYY-MM-DD HH:MM:SS" in UTC
    const date = new Date(value.replace(" ", "T") + "Z");
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString(document.documentElement.lang || undefined);
  }

  function renderApiKeys(keys) {
    const body = el("apiKeysBody");
    if (!keys.length) {
      body.innerHTML = `<tr class="empty-row"><td colspan="6">${t("settings.no_keys", "No API keys yet.")}</td></tr>`;
      return;
    }

    body.innerHTML = keys
      .map((key) => {
        const scope = (SCOPE_LABELS[key.scope] || (() => key.scope))();
        const expires = key.expired
          ? `<span class="key-expired">${t("settings.api_key_expired", "Expired")}</span>`
          : esc(key.expires_at ? formatKeyDate(key.expires_at) : t("settings.expiry_never", "Never expires"));
        return `
          <tr>
            <td>${esc(key.name)}</td>
            <td><code>${esc(key.prefix)}...</code></td>
            <td>${esc(scope)}</td>
            <td>${esc(formatKeyDate(key.last_used_at))}</td>
            <td>${expires}</td>
            <td>
              <button class="btn btn-danger" data-delete-key="${key.id}"
                data-name="${esc(key.name)}">${t("common.delete", "Delete")}</button>
            </td>
          </tr>`;
      })
      .join("");
  }

  async function loadApiKeys() {
    try {
      const data = await apiFetch("/api/keys");
      renderApiKeys(data.keys || []);
    } catch (error) {
      showToast(error.message);
    }
  }

  el("addKeyBtn").addEventListener("click", async () => {
    const name = el("newKeyName").value.trim();
    if (!name) {
      showToast(t("settings.key_name_required", "Give the key a name"));
      return;
    }

    const button = el("addKeyBtn");
    button.disabled = true;
    try {
      const data = await apiSend("/api/keys", "POST", {
        name,
        scope: el("newKeyScope").value,
        expires_days: el("newKeyExpiry").value
      });
      el("newKeyName").value = "";
      el("newKeyValue").textContent = data.key;
      el("newKeyResult").hidden = false;
      loadApiKeys();
    } catch (error) {
      showToast(error.message);
    } finally {
      button.disabled = false;
    }
  });

  el("copyKeyBtn").addEventListener("click", async () => {
    const value = el("newKeyValue").textContent;
    try {
      await navigator.clipboard.writeText(value);
      showToast(t("settings.copied", "Copied"));
    } catch (error) {
      // Clipboard needs https or localhost, select the text so it can be copied by hand
      const range = document.createRange();
      range.selectNodeContents(el("newKeyValue"));
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
  });

  el("apiKeysBody").addEventListener("click", async (event) => {
    const button = event.target.closest("[data-delete-key]");
    if (!button) return;

    const message = t("settings.confirm_delete_key", 'Delete API key "{name}"? Anything using it stops working.', {
      name: button.dataset.name
    });
    if (!window.confirm(message)) return;

    try {
      await apiSend(`/api/keys/${button.dataset.deleteKey}`, "DELETE");
      loadApiKeys();
    } catch (error) {
      showToast(error.message);
    }
  });

  /* ===== Custom CSS ===== */
  const cssBox = el("customCss");

  function showCssSize() {
    const bytes = new TextEncoder().encode(cssBox.value).length;
    if (!bytes) {
      el("cssSize").textContent = "";
      return;
    }
    // a short theme in KB reads "0.0", which tells nobody anything
    el("cssSize").textContent =
      bytes < 1024
        ? t("settings.css_size_bytes", "{size} bytes", { size: bytes })
        : t("settings.css_size", "{size} KB", { size: (bytes / 1024).toFixed(1) });
  }

  /* A browser drops a stylesheet that did not arrive as text/css, and says
     nothing anywhere, so the only place this can be caught is here. */
  function showCssWarnings(warnings) {
    const box = el("cssWarning");
    box.textContent = "";
    box.hidden = !warnings || !warnings.length;
    if (box.hidden) return;

    warnings.forEach((warning) => {
      const line = document.createElement("p");
      line.textContent = t(
        "settings.css_import_blocked",
        "{host} sends files as plain text, so browsers ignore this import.",
        { host: warning.host }
      );
      box.appendChild(line);

      if (!warning.suggestion) return;
      const fix = document.createElement("p");
      fix.textContent = `${t("settings.css_import_try", "Use this instead:")} `;
      const code = document.createElement("code");
      code.textContent = warning.suggestion;
      fix.appendChild(code);
      box.appendChild(fix);
    });
  }

  /* Point the tag at the new hash so the browser fetches the saved sheet
     instead of the cached one, and drop it entirely once the box is empty. */
  function applyCustomCss(version) {
    const existing = document.querySelector("link[data-custom-css]");
    if (!version) {
      if (existing) existing.remove();
      return;
    }
    if (existing) {
      existing.href = `/custom.css?v=${version}`;
      return;
    }
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.dataset.customCss = "1";
    link.href = `/custom.css?v=${version}`;
    document.head.appendChild(link);
  }

  async function loadCustomCss() {
    try {
      const data = await apiFetch("/api/custom-css");
      cssBox.value = data.css || "";
      showCssSize();
      showCssWarnings(data.warnings);
    } catch (error) {
      showToast(error.message);
    }
  }

  async function saveCustomCss() {
    try {
      const data = await apiSend("/api/custom-css", "PUT", { css: cssBox.value });
      // the server hoists imports, so show back what it actually stored
      cssBox.value = data.css || "";
      showCssSize();
      showCssWarnings(data.warnings);
      applyCustomCss(data.version);
      showToast(t("settings.saved", "Saved"));
    } catch (error) {
      showToast(`${t("settings.save_failed", "Could not save")}: ${error.message}`);
    }
  }

  cssBox.addEventListener("input", showCssSize);
  el("saveCssBtn").addEventListener("click", saveCustomCss);
  el("resetCssBtn").addEventListener("click", () => {
    cssBox.value = "";
    saveCustomCss();
  });

  /* ===== Background shader =====
     Compiled here before it is saved, purely so a mistake comes back as a GLSL
     error with a line number instead of a black screen. The server stores the
     source and never runs it. */
  const shaderBox = el("customShader");

  const SHADER_PRELUDE = `#version 300 es
precision highp float;
uniform vec2 u_resolution;
uniform float u_time;
out vec4 fragColor;
`;

  function compileShader(source) {
    const canvas = document.createElement("canvas");
    const gl = canvas.getContext("webgl2");
    if (!gl) return { ok: true, skipped: true };

    const shader = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(shader, SHADER_PRELUDE + source);
    gl.compileShader(shader);
    const ok = gl.getShaderParameter(shader, gl.COMPILE_STATUS);
    const log = ok ? "" : gl.getShaderInfoLog(shader) || "";
    gl.deleteShader(shader);
    // the prelude sits above the author's code, so reported lines are offset
    const offset = SHADER_PRELUDE.split("\n").length - 1;
    return {
      ok,
      log: log.replace(/(\d+):(\d+)/g, (m, col, line) => `${col}:${line - offset}`)
    };
  }

  function showShaderError(text) {
    const box = el("shaderError");
    box.textContent = text || "";
    box.hidden = !text;
  }

  function applyShader(version) {
    const existing = document.getElementById("themeShader");
    if (existing) existing.remove();
    if (!version) return;
    // the runner is only on the page once a shader exists, so reload to start it
    showToast(t("settings.shader_reload", "Saved. Reload to see it."));
  }

  async function loadShader() {
    if (!shaderBox) return;
    try {
      const data = await apiFetch("/api/custom-shader");
      shaderBox.value = data.shader || "";
      showShaderError("");
    } catch (error) {
      showToast(error.message);
    }
  }

  async function saveShader() {
    const source = shaderBox.value.trim();
    if (source) {
      const result = compileShader(source);
      if (!result.ok) {
        showShaderError(result.log.trim());
        el("shaderStatus").textContent = t("settings.shader_bad", "Not saved");
        return;
      }
    }
    showShaderError("");
    try {
      const data = await apiSend("/api/custom-shader", "PUT", { shader: source });
      shaderBox.value = data.shader || "";
      el("shaderStatus").textContent = "";
      applyShader(data.version);
      if (!data.version) showToast(t("settings.saved", "Saved"));
    } catch (error) {
      showToast(`${t("settings.save_failed", "Could not save")}: ${error.message}`);
    }
  }

  if (shaderBox) {
    el("saveShaderBtn").addEventListener("click", saveShader);
    el("clearShaderBtn").addEventListener("click", () => {
      shaderBox.value = "";
      saveShader();
    });
    shaderBox.addEventListener("input", () => {
      showShaderError("");
      el("shaderStatus").textContent = "";
    });
  }

  /* ===== Download window =====
     The same daily window the queue page sets, through the same API. There
     is no separate on/off: an empty window means "around the clock", so the
     switch sends the two selects or an empty window. The last window is
     remembered in the browser so switching it back on restores it. */
  const WINDOW_KEY = "aw.settings.lastWindow";
  const windowEnabled = el("windowEnabled");
  const windowFromSel = el("windowFromSel");
  const windowToSel = el("windowToSel");
  let windowState = null;

  function halfHours() {
    const list = [];
    for (let minutes = 0; minutes < 24 * 60; minutes += 30) {
      list.push(`${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`);
    }
    return list;
  }

  function fillTimes(select, value) {
    const times = halfHours();
    if (value && !times.includes(value)) {
      times.push(value);
      times.sort();
    }
    select.innerHTML = times.map((time) => `<option value="${time}">${time}</option>`).join("");
    if (value) select.value = value;
  }

  function minutesOf(time) {
    const [h, m] = time.split(":").map(Number);
    return h * 60 + m;
  }

  function rememberedWindow() {
    try {
      const saved = localStorage.getItem(WINDOW_KEY) || "";
      if (/^\d{2}:\d{2}-\d{2}:\d{2}$/.test(saved)) return saved;
    } catch (error) {
      /* private mode: fall back to the default */
    }
    return "23:00-07:00";
  }

  function paintWindowBar(from, to, on) {
    const track = el("windowBarTrack");
    const start = (minutesOf(from) / 1440) * 100;
    const end = (minutesOf(to) / 1440) * 100;
    // past midnight the range is two pieces: to the end of the day and from its start
    const pieces = start < end ? [[start, end]] : [[start, 100], [0, end]];
    track.innerHTML = pieces
      .filter(([a, b]) => b > a)
      .map(([a, b]) => `<span class="sv3-bar-fill" style="left:${a}%;width:${b - a}%"></span>`)
      .join("");
    el("windowBar").classList.toggle("is-off", !on);
  }

  function paintWindow() {
    if (!windowState) return;
    const on = Boolean(windowState.window);
    const [from, to] = (windowState.window || rememberedWindow()).split("-");
    windowEnabled.disabled = false;
    windowEnabled.checked = on;
    fillTimes(windowFromSel, from);
    fillTimes(windowToSel, to);
    paintWindowRange(from, to, on);

    const status = el("windowStatus");
    const blocked = windowState.blocked;
    let text = "";
    if (blocked && blocked.reason === "window" && blocked.until) {
      const at = new Date(blocked.until * 1000).toLocaleTimeString(document.documentElement.lang || undefined, {
        hour: "2-digit",
        minute: "2-digit"
      });
      text = t("settings.v3.window_waiting", "Outside the window right now, the queue continues at {time}.", { time: at });
    } else if (windowState.paused) {
      text = t("settings.v3.window_paused", "The queue is also paused by hand. That switch is on the queue page.");
    }
    status.textContent = text;
    status.hidden = !text;
  }

  function paintWindowRange(from, to, on) {
    const range = el("windowActiveRange");
    if (on) {
      const nextDay = minutesOf(to) <= minutesOf(from);
      range.textContent = nextDay
        ? t("settings.v3.window_range_next", "{from} – {to} (next day)", { from, to })
        : `${from} – ${to}`;
    } else {
      range.textContent = t("settings.v3.window_off", "Off, downloads run around the clock");
    }
    el("windowActiveLabel").hidden = !on;
    windowFromSel.disabled = false;
    windowToSel.disabled = false;
    paintWindowBar(from, to, on);
  }

  async function loadWindow() {
    try {
      windowState = await apiFetch("/api/queue/pause");
      paintWindow();
    } catch (error) {
      el("windowStatus").textContent = error.message;
      el("windowStatus").hidden = false;
    }
  }

  async function sendWindow(value) {
    try {
      windowState = await apiSend("/api/queue/pause", "POST", { window: value });
      if (value) rememberWindow(value);
      showToast(t("settings.saved", "Saved"));
    } catch (error) {
      showToast(`${t("settings.save_failed", "Could not save")}: ${error.message}`);
    }
    paintWindow();
  }

  function windowFromSelects() {
    const from = windowFromSel.value;
    const to = windowToSel.value;
    if (from === to) {
      showToast(t("queue.window.invalid", "Pick two different times"));
      return null;
    }
    return `${from}-${to}`;
  }

  function rememberWindow(value) {
    if (!/^\d{2}:\d{2}-\d{2}:\d{2}$/.test(value || "")) return;
    try {
      localStorage.setItem(WINDOW_KEY, value);
    } catch (error) {
      /* nothing to remember it in */
    }
  }

  windowEnabled.addEventListener("change", async () => {
    if (!windowEnabled.checked) {
      // Remember the window that is really active before it is cleared, so
      // switching back on restores it. Asked fresh: the queue page may have
      // changed it since this page loaded.
      windowEnabled.disabled = true;
      let current = windowState;
      try {
        current = await apiFetch("/api/queue/pause", { timeoutMs: 8000 });
      } catch (error) {
        /* the state from page load has to do */
      }
      rememberWindow(current && current.window);
      windowEnabled.disabled = false;
      sendWindow("");
      return;
    }
    const value = windowFromSelects();
    if (value) sendWindow(value);
    else windowEnabled.checked = false;
  });

  [windowFromSel, windowToSel].forEach((select) => {
    select.addEventListener("change", () => {
      const on = windowEnabled.checked;
      paintWindowRange(windowFromSel.value, windowToSel.value, on);
      if (!on) {
        // off: only a draft for when it gets switched on
        if (windowFromSel.value !== windowToSel.value) {
          try {
            localStorage.setItem(WINDOW_KEY, `${windowFromSel.value}-${windowToSel.value}`);
          } catch (error) {
            /* fine, it is only a draft */
          }
        }
        return;
      }
      const value = windowFromSelects();
      if (value) sendWindow(value);
      else paintWindow();
    });
  });

  /* ===== IP check (never runs on its own) ===== */
  el("revealIpBtn").addEventListener("click", async () => {
    const value = el("publicIpValue");
    const meta = el("publicIpMeta");
    const button = el("revealIpBtn");

    button.disabled = true;
    value.textContent = t("settings.ip_loading", "Looking up...");
    meta.textContent = "";
    try {
      const data = await apiFetch("/api/settings/public-ip");
      value.textContent = data.ip;
      meta.textContent = t("settings.ip_source", "Source: {source}", {
        source: data.source
      });
      button.textContent = t("common.refresh", "Refresh");
    } catch (error) {
      value.textContent = t("settings.ip_failed", "Could not resolve IP");
      meta.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });

  const clearCacheBtn = el("clearCompletenessCacheBtn");
  if (clearCacheBtn) {
    clearCacheBtn.addEventListener("click", async () => {
      clearCacheBtn.disabled = true;
      try {
        await apiSend("/api/library/cache/clear", "POST");
        showToast(t("settings.cache_cleared", "Completeness cache cleared"));
      } catch (error) {
        showToast(
          `${t("settings.cache_clear_failed", "Could not clear cache")}: ${error.message}`
        );
      } finally {
        clearCacheBtn.disabled = false;
      }
    });
  }

  load();
  loadDiskSpace();
  loadWindow();
  loadCustomCss();
  loadShader();
  loadCustomPaths();
  loadDiscordStatus();
  loadApiKeys();
})();
