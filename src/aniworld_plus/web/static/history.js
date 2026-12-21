// Download history and statistics page.
(function () {
  "use strict";
  const el = (id) => document.getElementById(id);
  const PAGE = 50;
  const RANGES = ["week", "month", "30d", "all"];
  const RANGE_KEY = "aw-history-range";
  const lang = document.documentElement.lang || undefined;
  let offset = 0;
  let items = [];
  let shown = [];
  let searchTimer = null;
  let range = "week";
  let rangeData = null;
  let rangeToken = 0;
  let listToken = 0;

  const STATUS_CLASS = {
    ok: "status-completed",
    present: "status-cancelled",
    retry: "status-queued",
    failed: "status-failed"
  };
  const STATUS_ICON = {
    ok: "fa-check",
    present: "fa-folder-closed",
    retry: "fa-rotate-right",
    failed: "fa-xmark"
  };

  function rangeName(name) {
    return t("history.v2.range." + name, {
      week: "This week",
      month: "This month",
      "30d": "Last 30 days",
      all: "All time"
    }[name]);
  }

  function statusLabel(status) {
    const english = { ok: "Loaded", retry: "Retried", failed: "Failed", present: "Already there" };
    return t("history.status." + status, english[status] || status);
  }

  function episodesText(n) {
    return n === 1
      ? t("history.v2.one_episode", "1 episode")
      : t("history.n_episodes", "{n} episodes", { n: n });
  }

  function parseUtc(iso) {
    if (!iso) return null;
    const d = new Date(iso.replace(" ", "T") + "Z");
    return isNaN(d) ? null : d;
  }

  function localDay(isoDate) {
    return new Date(isoDate + "T00:00:00");
  }

  function sameDay(a, b) {
    return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  }

  function when(iso) {
    const d = parseUtc(iso);
    if (!d) return iso || "";
    const time = d.toLocaleTimeString(lang, { hour: "2-digit", minute: "2-digit" });
    const today = new Date();
    const yesterday = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
    if (sameDay(d, today)) return t("history.v2.today_at", "Today, {time}", { time: time });
    if (sameDay(d, yesterday)) return t("history.v2.yesterday_at", "Yesterday, {time}", { time: time });
    const opts = { day: "2-digit", month: "2-digit" };
    if (d.getFullYear() !== today.getFullYear()) opts.year = "numeric";
    return d.toLocaleDateString(lang, opts) + ", " + time;
  }

  function duration(seconds) {
    if (!seconds) return "";
    const s = Math.round(seconds);
    return s >= 60 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} min` : `${s} s`;
  }

  function speed(bytesPerSecond) {
    return bytesPerSecond ? formatSize(bytesPerSecond) + "/s" : "";
  }

  // S01E05 -> "S1 · E05", anything else (Film 2) stays as it is
  function episodeText(label) {
    const m = /^S(\d+)E(\d+)$/.exec(label || "");
    return m ? `S${Number(m[1])} · E${m[2]}` : label || "";
  }

  function rateClass(rate) {
    if (rate == null) return "hv2-rate-none";
    if (rate >= 90) return "hv2-rate-good";
    if (rate >= 70) return "hv2-rate-mid";
    return "hv2-rate-bad";
  }

  function empty(message) {
    return `<div class="empty-state">${esc(message)}</div>`;
  }

  /* ===== Range tabs ===== */

  function tabs() {
    return Array.from(document.querySelectorAll("#histRanges [data-range]"));
  }

  function selectRange(name, focus) {
    if (!RANGES.includes(name)) name = "week";
    range = name;
    try {
      localStorage.setItem(RANGE_KEY, name);
    } catch (e) { /* private mode */ }
    tabs().forEach((tab) => {
      const on = tab.dataset.range === name;
      tab.setAttribute("aria-selected", on ? "true" : "false");
      tab.tabIndex = on ? 0 : -1;
      tab.classList.toggle("is-active", on);
      if (on && focus) tab.focus();
    });
    loadRange();
  }

  el("histRanges").addEventListener("click", (event) => {
    const tab = event.target.closest("[data-range]");
    if (tab) selectRange(tab.dataset.range);
  });
  el("histRanges").addEventListener("keydown", (event) => {
    const keys = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };
    let index = RANGES.indexOf(range);
    if (event.key in keys) index = (index + keys[event.key] + RANGES.length) % RANGES.length;
    else if (event.key === "Home") index = 0;
    else if (event.key === "End") index = RANGES.length - 1;
    else return;
    event.preventDefault();
    selectRange(RANGES[index], true);
  });

  /* ===== KPIs ===== */

  function renderKpis(data) {
    const totals = data.totals || {};
    el("kpiRangeLabel").textContent = rangeName(data.range);
    el("kpiEpisodes").textContent = episodesText(totals.episodes || 0);
    el("kpiBytes").textContent = formatSize(totals.bytes || 0);
    el("kpiRate").textContent = totals.rate == null ? "–" : totals.rate + " %";
    const failed = totals.failed || 0;
    const retry = totals.retry || 0;
    el("kpiRateNote").textContent = totals.attempts
      ? t("history.v2.rate_note", "{failed} failed · {retry} retried", { failed: failed, retry: retry })
      : t("history.v2.no_attempts", "No attempts in this range");
  }

  function renderHevc(hevc) {
    el("kpiHevcTile").hidden = !hevc;
    if (!hevc) return;
    el("kpiHevc").textContent = formatSize((hevc.saved_mb || 0) * 1024 * 1024);
    el("kpiHevcNote").textContent = t("history.v2.hevc_note", "{n} files converted, all time", { n: hevc.files || 0 });
  }

  /* ===== Chart ===== */

  function niceScale(max) {
    if (max <= 0) return { top: 4, step: 1 };
    const rough = max / 4;
    const power = Math.pow(10, Math.floor(Math.log10(rough)));
    const step = [1, 2, 5, 10].map((f) => f * power).find((s) => s >= rough && s >= 1) || Math.max(1, power * 10);
    return { top: Math.ceil(max / step) * step, step: step };
  }

  function bucketLabels(bucket, unit, rangeKey, roomy) {
    const day = localDay(bucket.date);
    if (unit === "week") {
      return [
        t("history.v2.week_of", "Wk {date}", { date: day.toLocaleDateString(lang, { day: "2-digit", month: "2-digit" }) }),
        ""
      ];
    }
    if (rangeKey === "week") {
      return [
        day.toLocaleDateString(lang, { weekday: "short" }),
        day.toLocaleDateString(lang, roomy ? { day: "numeric", month: "short" } : { day: "2-digit", month: "2-digit" })
      ];
    }
    return [day.toLocaleDateString(lang, { day: "2-digit", month: "2-digit" }), ""];
  }

  function longDate(bucket, unit) {
    const day = localDay(bucket.date);
    const text = day.toLocaleDateString(lang, { weekday: "short", day: "numeric", month: "long", year: "numeric" });
    return unit === "week" ? t("history.v2.week_starting", "Week of {date}", { date: text }) : text;
  }

  function renderChart(data) {
    const buckets = data.buckets || [];
    const unit = data.unit;
    const totals = data.totals || {};
    el("histChartName").textContent = unit === "week"
      ? t("history.v2.per_week", "Downloads per week")
      : t("history.v2.per_day", "Downloads per day");
    el("histChartRange").textContent = `(${rangeName(data.range)})`;
    el("histChartTotal").innerHTML = `${esc(t("history.v2.total", "Total:"))} <strong>${esc(episodesText(totals.episodes || 0))}</strong>`;

    const chart = el("histChart");
    if (!buckets.length) {
      chart.innerHTML = empty(t("history.empty_stats", "No downloads recorded yet."));
      el("histChartAlt").textContent = "";
      return;
    }
    const max = Math.max(0, ...buckets.map((b) => b.episodes || 0));
    const scale = niceScale(max);
    const width = chart.clientWidth || 600;
    const plotWidth = Math.max(120, width - 36);
    const colWidth = plotWidth / buckets.length;
    const showValues = colWidth >= 14;
    const labelEvery = Math.max(1, Math.ceil((data.range === "week" ? 38 : 54) / colWidth));
    const dense = buckets.length > 10;

    const grid = [];
    for (let v = 0; v <= scale.top; v += scale.step) {
      const pct = (100 * v) / scale.top;
      grid.push(`<span class="hv2-grid-line" style="bottom:${pct}%"></span>`);
      grid.push(`<span class="hv2-y-label" style="bottom:${pct}%">${v}</span>`);
    }
    const bars = buckets
      .map((b, i) => {
        const value = b.episodes || 0;
        const pct = (100 * value) / scale.top;
        const tip = `${longDate(b, unit)}: ${episodesText(value)}${value ? " · " + formatSize(b.bytes || 0) : ""}`;
        const label = showValues && !b.future && value ? `<span class="hv2-bar-value">${value}</span>` : "";
        const bar = value ? `<span class="hv2-bar" style="height:${pct}%">${label}</span>` : "";
        return `<div class="hv2-col${b.future ? " is-future" : ""}" title="${esc(tip)}">${bar}</div>`;
      })
      .join("");
    const xLabels = buckets
      .map((b, i) => {
        const [first, second] = bucketLabels(b, unit, data.range, colWidth >= 64);
        const shown = i % labelEvery === 0;
        return `<span class="hv2-x${b.future ? " is-future" : ""}">${shown ? `<span>${esc(first)}</span>${second ? `<small>${esc(second)}</small>` : ""}` : ""}</span>`;
      })
      .join("");
    chart.innerHTML = `<div class="hv2-plot${dense ? " is-dense" : ""}">
        <div class="hv2-plot-area">${grid.join("")}<div class="hv2-bars">${bars}</div></div>
        <div class="hv2-x-row">${xLabels}</div>
      </div>`;

    // Text alternative: the same numbers as a table for screen readers
    const caption = t("history.v2.chart_alt", "{chart}, {range}: {total} in total.", {
      chart: el("histChartName").textContent,
      range: rangeName(data.range),
      total: episodesText(totals.episodes || 0)
    });
    const rows = buckets
      .filter((b) => !b.future)
      .map((b) => `<tr><th scope="row">${esc(longDate(b, unit))}</th><td>${esc(episodesText(b.episodes || 0))}</td><td>${esc(formatSize(b.bytes || 0))}</td></tr>`)
      .join("");
    el("histChartAlt").innerHTML = `<span>${esc(caption)}</span>
      <table><thead><tr><th scope="col">${esc(unit === "week" ? t("history.v2.week", "Week") : t("history.v2.day", "Day"))}</th>
      <th scope="col">${esc(t("history.v2.episodes", "Episodes"))}</th><th scope="col">${esc(t("history.v2.size", "Size"))}</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
  }

  /* ===== Hosters ===== */

  function renderHosters(data) {
    el("histHosterRange").textContent = `(${rangeName(data.range)})`;
    const hosters = data.hosters || [];
    if (!hosters.length) {
      el("histHosters").innerHTML = empty(t("history.v2.no_hosters", "No hoster attempts in this range."));
      return;
    }
    el("histHosters").innerHTML = `<table class="hv2-table hv2-hoster-table">
      <thead><tr>
        <th scope="col">${esc(t("history.hoster", "Hoster"))}</th>
        <th scope="col">${esc(t("history.v2.downloads", "Downloads"))}</th>
        <th scope="col">${esc(t("history.v2.success_rate", "Success rate"))}</th>
        <th scope="col">${esc(t("history.speed", "Avg. speed"))}</th>
      </tr></thead>
      <tbody>${hosters
        .map((h) => {
          const fails = (h.failed || 0) + (h.retry || 0);
          const failNote = fails
            ? `<small class="hv2-sub-note">${esc(t("history.v2.n_failed_tries", "{n} failed tries", { n: fails }))}</small>`
            : "";
          return `<tr>
            <th scope="row"><span class="hv2-hoster"><i class="fa-solid fa-server" aria-hidden="true"></i>${esc(h.hoster)}</span></th>
            <td><span class="hv2-nowrap">${esc(episodesText(h.ok || 0))}</span>${failNote}</td>
            <td><span class="hv2-rate ${rateClass(h.rate)}">${h.rate == null ? "–" : esc(h.rate + " %")}</span></td>
            <td>${esc(speed(h.bytes_per_s) || "–")}</td>
          </tr>`;
        })
        .join("")}</tbody></table>`;
  }

  async function loadRange(live) {
    const token = ++rangeToken;
    const cards = [el("histChart"), el("histHosters")];
    cards.forEach((node) => node.setAttribute("aria-busy", "true"));
    try {
      const data = await apiFetch("/api/history/range?range=" + encodeURIComponent(range));
      if (token !== rangeToken) return;
      rangeData = data;
      renderKpis(data);
      renderChart(data);
      renderHosters(data);
    } catch (error) {
      if (token !== rangeToken || live) return;
      el("histChart").innerHTML = empty(error.message);
      el("histHosters").innerHTML = "";
    } finally {
      if (token === rangeToken) cards.forEach((node) => node.removeAttribute("aria-busy"));
    }
  }

  async function loadHevc(live) {
    try {
      const data = await apiFetch("/api/history/stats?weeks=1");
      renderHevc(data.hevc);
    } catch (error) {
      if (!live) renderHevc(null);
    }
  }

  /* ===== Recent downloads ===== */

  function thumb(row) {
    const initial = (row.title || "?").trim().charAt(0).toUpperCase() || "?";
    const img = row.poster_url
      ? `<img loading="lazy" decoding="async" alt="" src="${esc(row.poster_url)}" onerror="this.remove()" />`
      : "";
    return `<span class="hv2-thumb" aria-hidden="true"><span>${esc(initial)}</span>${img}</span>`;
  }

  function formatCell(row) {
    if (!row.format) return `<span class="hv2-format-none" title="${esc(t("history.v2.format_unknown", "Format not known"))}">—</span>`;
    return `<span class="hv2-format">${esc(row.format)}</span>`;
  }

  /* ===== Row menu ("…") ===== */

  const menu = el("histMenu");
  const menuBackdrop = el("histMenuBackdrop");
  // Out of the content column, so no transformed or clipping parent can
  // catch the fixed position
  document.body.append(menuBackdrop, menu);
  let menuTrigger = null;
  let menuRow = null;
  let errorTrigger = null;

  function rowName(row) {
    return `${row.title || "?"} ${episodeText(row.label)}`.trim();
  }

  function siteUrl(row) {
    return /^https?:\/\//i.test(row.series_url || "") ? row.series_url : "";
  }

  function menuActions(row) {
    const actions = [];
    if (row.library && row.library.folder) {
      const query = new URLSearchParams({ folder: row.library.folder, where: row.library.where || "" });
      actions.push({ id: "series", icon: "fa-tv", label: t("history.v2.menu.series", "Open series page"), href: "/series?" + query });
    }
    if (siteUrl(row)) {
      actions.push({ id: "site", icon: "fa-arrow-up-right-from-square", label: t("history.v2.menu.site", "Open on site"), href: siteUrl(row), external: true });
    }
    if (row.path) {
      actions.push({ id: "copy", icon: "fa-copy", label: t("history.v2.menu.copy_path", "Copy file path") });
    }
    if (row.status === "failed" && row.episode_url && (row.library || siteUrl(row))) {
      actions.push({ id: "again", icon: "fa-rotate-right", label: t("history.v2.menu.again", "Download again") });
    }
    if (row.error) {
      actions.push({ id: "error", icon: "fa-circle-exclamation", label: t("history.v2.menu.error", "Show error") });
    }
    return actions;
  }

  function menuButton(row, index) {
    if (!menuActions(row).length) return "";
    const label = t("history.v2.menu.label", "Actions for {name}", { name: rowName(row) });
    return `<button type="button" class="hv2-menu-btn" data-row="${index}" aria-haspopup="menu" aria-expanded="false"
      aria-controls="histMenu" aria-label="${esc(label)}"><i class="fa-solid fa-ellipsis" aria-hidden="true"></i></button>`;
  }

  function menuItems() {
    return Array.from(menu.querySelectorAll("[role=menuitem]"));
  }

  function isSheet() {
    return window.matchMedia("(max-width: 720px)").matches;
  }

  function placeMenu(button) {
    menu.style.left = menu.style.top = "";
    if (isSheet()) return;
    const rect = button.getBoundingClientRect();
    const width = menu.offsetWidth;
    const height = menu.offsetHeight;
    const left = Math.max(8, Math.min(rect.right - width, window.innerWidth - width - 8));
    let top = rect.bottom + 6;
    if (top + height > window.innerHeight - 8 && rect.top - height - 6 > 8) top = rect.top - height - 6;
    menu.style.left = left + "px";
    menu.style.top = Math.max(8, top) + "px";
  }

  function openMenu(button, focusLast) {
    const row = shown[Number(button.dataset.row)];
    if (!row) return;
    if (menuTrigger === button) {
      closeMenu(true);
      return;
    }
    closeMenu(false);
    const actions = menuActions(row);
    menuRow = row;
    menuTrigger = button;
    menu.setAttribute("aria-label", rowName(row));
    menu.innerHTML = `<div class="hv2-menu-head" aria-hidden="true">${esc(rowName(row))}</div>` +
      actions
        .map((a) => {
          const inner = `<i class="fa-solid ${a.icon}" aria-hidden="true"></i><span>${esc(a.label)}</span>`;
          if (a.href) {
            const ext = a.external ? ` target="_blank" rel="noopener noreferrer"` : "";
            return `<a role="menuitem" tabindex="-1" class="hv2-menu-item" data-action="${a.id}" href="${esc(a.href)}"${ext}>${inner}</a>`;
          }
          return `<button type="button" role="menuitem" tabindex="-1" class="hv2-menu-item" data-action="${a.id}">${inner}</button>`;
        })
        .join("");
    menu.hidden = false;
    menuBackdrop.hidden = !isSheet();
    button.setAttribute("aria-expanded", "true");
    placeMenu(button);
    const list = menuItems();
    const target = focusLast ? list[list.length - 1] : list[0];
    if (target) target.focus({ preventScroll: true });
  }

  function closeMenu(returnFocus) {
    if (menu.hidden) return;
    menu.hidden = true;
    menuBackdrop.hidden = true;
    menu.innerHTML = "";
    const trigger = menuTrigger;
    menuTrigger = null;
    if (trigger) {
      trigger.setAttribute("aria-expanded", "false");
      if (returnFocus && document.contains(trigger)) trigger.focus();
    }
  }

  el("histList").addEventListener("click", (event) => {
    const button = event.target.closest(".hv2-menu-btn");
    if (button) openMenu(button, false);
    const errButton = event.target.closest(".hv2-error[data-error-index]");
    if (errButton) {
      const row = shown[Number(errButton.dataset.errorIndex)];
      if (row) showError(row, errButton);
    }
  });
  el("histList").addEventListener("keydown", (event) => {
    const button = event.target.closest(".hv2-menu-btn");
    if (!button || (event.key !== "ArrowDown" && event.key !== "ArrowUp")) return;
    event.preventDefault();
    if (menuTrigger === button) closeMenu(false);
    openMenu(button, event.key === "ArrowUp");
  });

  menu.addEventListener("keydown", (event) => {
    const list = menuItems();
    const index = list.indexOf(document.activeElement);
    let next = null;
    if (event.key === "ArrowDown") next = list[(index + 1) % list.length];
    else if (event.key === "ArrowUp") next = list[(index - 1 + list.length) % list.length];
    else if (event.key === "Home") next = list[0];
    else if (event.key === "End") next = list[list.length - 1];
    else if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      closeMenu(true);
      return;
    } else if (event.key === "Tab") {
      closeMenu(false);
      return;
    } else if (event.key === " " && document.activeElement && document.activeElement.tagName === "A") {
      event.preventDefault();
      document.activeElement.click();
      return;
    }
    if (next) {
      event.preventDefault();
      next.focus({ preventScroll: true });
    }
  });

  menu.addEventListener("click", (event) => {
    const item = event.target.closest("[data-action]");
    if (!item) return;
    const row = menuRow;
    const trigger = menuTrigger;
    const action = item.dataset.action;
    // links navigate on their own; close the menu either way
    closeMenu(action === "copy" || action === "again");
    if (action === "copy") copyPath(row);
    else if (action === "again") downloadAgain(row, trigger);
    else if (action === "error") showError(row, trigger);
  });

  document.addEventListener("pointerdown", (event) => {
    if (menu.hidden) return;
    if (menu.contains(event.target) || (menuTrigger && menuTrigger.contains(event.target))) return;
    closeMenu(false);
  });
  window.addEventListener("resize", () => closeMenu(false));
  // The page scrolls inside the shell: keep the menu next to its button
  window.addEventListener(
    "scroll",
    () => {
      if (!menu.hidden && menuTrigger) placeMenu(menuTrigger);
    },
    true
  );

  function copyText(text) {
    // The UI runs on plain http in a LAN, where navigator.clipboard is missing
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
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
      } catch (e) {
        ok = false;
      }
      area.remove();
      ok ? resolve() : reject(new Error("copy failed"));
    });
  }

  function copyPath(row) {
    copyText(row.path).then(
      () => showToast(t("history.v2.path_copied", "File path copied")),
      () => showToast(t("history.v2.copy_failed", "Could not copy, the path is: {path}", { path: row.path }))
    );
  }

  async function downloadAgain(row, trigger) {
    if (trigger) trigger.disabled = true;
    try {
      let message;
      if (row.library && window.IS_ADMIN) {
        // Same way the series page queues picked episodes: the library's
        // language and folder decide where it lands
        const res = await apiSend("/api/library/queue-missing", "POST", {
          folder: row.library.folder,
          where: row.library.where || "",
          episodes: [row.episode_url]
        });
        message = res.status === "queued"
          ? t("history.v2.queued", "{name} queued again", { name: rowName(row) })
          : res.reason ||
            (res.status === "up-to-date"
              ? t("history.v2.already_there", "Already in the library, nothing queued")
              : t("history.v2.nothing_queued", "Nothing queued"));
      } else {
        // Not in the library: queue it as it was queued the first time
        const first = row.queued_with || {};
        const body = {
          episodes: [row.episode_url],
          title: row.title,
          series_url: row.series_url,
          language: row.language || "German Dub",
          provider: first.provider || row.hoster || "VOE"
        };
        if (first.custom_path_id != null) body.custom_path_id = first.custom_path_id;
        const res = await apiSend("/api/download", "POST", body);
        message = res && res.requested
          ? t("index.requested", "Request sent. An admin decides; see Requests for its state.")
          : res && res.skipped
          ? t("history.v2.already_queued", "Already in the queue, nothing added")
          : t("history.v2.queued", "{name} queued again", { name: rowName(row) });
      }
      showToast(message);
      if (window.refreshQueue) window.refreshQueue();
    } catch (error) {
      showToast(
        error.message === "already_queued"
          ? t("history.v2.already_queued", "Already in the queue, nothing added")
          : t("history.v2.queue_failed", "Could not queue it: {error}", { error: error.message })
      );
    } finally {
      if (trigger) trigger.disabled = false;
    }
  }

  function showError(row, trigger) {
    errorTrigger = trigger;
    el("histErrorWhat").textContent = [rowName(row), row.hoster, when(row.finished_at)].filter(Boolean).join(" · ");
    el("histErrorText").textContent = row.error || "";
    openModal("histErrorOverlay");
    el("histErrorX").focus();
  }

  el("histErrorCopy").addEventListener("click", () => {
    copyText(el("histErrorText").textContent).then(
      () => showToast(t("history.v2.error_copied", "Error copied")),
      () => showToast(t("history.v2.copy_failed_plain", "Could not copy"))
    );
  });
  el("histErrorOverlay").addEventListener("modal-closed", () => {
    if (errorTrigger && document.contains(errorTrigger)) errorTrigger.focus();
    errorTrigger = null;
  });
  // Keep Tab inside the dialog while it is open (closing is common.js' job)
  el("histErrorOverlay").addEventListener("keydown", (event) => {
    if (event.key !== "Tab") return;
    const focusable = Array.from(el("histErrorOverlay").querySelectorAll("button"));
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });


  // A dead episode used to fill the list: every round of the worker writes a
  // "retry" row before the final one. Fold those into the final row.
  function foldAttempts(list) {
    const out = [];
    const byKey = new Map();
    list.forEach((r) => {
      const key = r.queue_id && r.episode_url ? r.queue_id + "|" + r.episode_url : null;
      const prev = key ? byKey.get(key) : null;
      if (prev && r.status === "retry") {
        prev._attempts = (prev._attempts || 1) + 1;
        return;
      }
      const row = Object.assign({}, r, { _attempts: 1 });
      if (key && r.status !== "retry") byKey.set(key, row);
      out.push(row);
    });
    return out;
  }

  const REASONS = [
    [/language|sprache/i, "history.v2.reason.language", "language missing"],
    [/captcha/i, "history.v2.reason.captcha", "captcha"],
    [/no \S+ video source|no video source|video not found|file not found|file was deleted|404 client error|\b404\b/i, "history.v2.reason.gone", "video removed"],
    [/\b403\b|forbidden|blocked/i, "history.v2.reason.blocked", "blocked"],
    [/\b429\b|too many requests|rate.?limit/i, "history.v2.reason.throttled", "throttled"],
    [/timed? ?out|timeout/i, "history.v2.reason.timeout", "timed out"]
  ];

  function reasonOf(text) {
    // numbers inside URLs ("?id=404") must not decide the reason
    const plain = String(text || "").replace(/https?:\/\/\S+/g, "");
    for (const [re, key, fallback] of REASONS) if (re.test(plain)) return t(key, fallback);
    return "";
  }

  // "Download failed for all providers. VOE: …; Filemoon: 404 …" -> per hoster
  function shortError(err) {
    if (!err) return { text: "", hosters: [] };
    const m = err.match(/failed for all providers\.?\s*(.*)$/is);
    if (m) {
      const parts = m[1].split(/;\s+(?=[A-Z][A-Za-z0-9.]{1,19}:\s)/).map((p) => {
        const i = p.indexOf(":");
        const name = i > 0 ? p.slice(0, i).trim() : "";
        return { name: name, why: reasonOf(i > 0 ? p.slice(i + 1) : p) };
      }).filter((p) => p.name);
      if (parts.length) {
        return {
          text: parts.map((p) => p.name + (p.why ? ": " + p.why : "")).join(" · "),
          hosters: parts.map((p) => p.name)
        };
      }
    }
    const why = reasonOf(err);
    const first = err.replace(/https?:\/\/\S+/g, "").split(/\.\s|\n/)[0].trim();
    return { text: why || (first.length > 70 ? first.slice(0, 68) + "…" : first), hosters: [] };
  }

  function renderList(total) {
    closeMenu(false);
    // shown rows are folded: count those, "+" while the server has more
    const visible = el("histStatus").value === "retry" ? items.length : foldAttempts(items).length;
    el("histCount").textContent = total ? `(${visible}${items.length < total ? "+" : ""})` : "";
    if (!items.length) {
      el("histList").innerHTML = empty(t("history.empty", "Nothing here yet. New downloads show up as they finish."));
      el("histMore").hidden = true;
      return;
    }
    const head = [
      t("history.v2.anime", "Anime"),
      t("history.v2.episode", "Episode"),
      t("history.hoster", "Hoster"),
      t("history.v2.format", "Format"),
      t("history.v2.size", "Size"),
      t("history.v2.status", "Status"),
      t("history.v2.speed", "Speed"),
      t("history.v2.finished", "Finished")
    ];
    const folded = el("histStatus").value === "retry" ? items.map((r) => Object.assign({}, r, { _attempts: 1 })) : foldAttempts(items);
    shown = folded;
    const rows = folded
      .map((r, index) => {
        const rowSpeed = r.size && r.seconds ? speed(r.size / r.seconds) : "";
        const took = duration(r.seconds);
        const short = shortError(r.error);
        const err = r.error
          ? `<button type="button" class="hv2-error" data-error-index="${index}" title="${esc(short.text)}"><i class="fa-solid fa-circle-exclamation" aria-hidden="true"></i><span>${esc(short.text)}</span></button>`
          : "";
        const hosterCell = r.status === "failed" && short.hosters.length > 1 ? short.hosters.join(", ") : r.hoster || "–";
        const tries = r._attempts > 1 ? `<small class="hv2-sub-note">${esc(t("history.v2.attempts", "{n} attempts", { n: r._attempts }))}</small>` : "";
        return `<tr class="hv2-row hv2-status-${esc(r.status)}">
          <td class="hv2-cell-title" data-label="${esc(head[0])}">
            ${thumb(r)}
            <span class="hv2-title-text"><span class="hv2-title">${esc(r.title)}</span>${err}</span>
          </td>
          <td class="hv2-cell-ep" data-label="${esc(head[1])}"><span class="hv2-ep">${esc(episodeText(r.label))}</span>${r.language ? `<small class="hv2-sub-note">${esc(r.language)}</small>` : ""}</td>
          <td data-label="${esc(head[2])}">${esc(hosterCell)}</td>
          <td data-label="${esc(head[3])}">${formatCell(r)}</td>
          <td data-label="${esc(head[4])}">${r.size ? esc(formatSize(r.size)) : "–"}</td>
          <td class="hv2-cell-status" data-label="${esc(head[5])}"><span class="status-pill ${STATUS_CLASS[r.status] || "status-queued"}"><i class="fa-solid ${STATUS_ICON[r.status] || "fa-circle"}" aria-hidden="true"></i>${esc(statusLabel(r.status))}</span>${tries}</td>
          <td data-label="${esc(head[6])}">${esc(rowSpeed || "–")}${took ? `<small class="hv2-sub-note">${esc(took)}</small>` : ""}</td>
          <td class="hv2-cell-when" data-label="${esc(head[7])}"><time datetime="${esc((r.finished_at || "").replace(" ", "T") + "Z")}">${esc(when(r.finished_at))}</time></td>
          <td class="hv2-cell-menu">${menuButton(r, index)}</td>
        </tr>`;
      })
      .join("");
    el("histList").innerHTML = `<table class="hv2-table hv2-recent">
      <thead><tr>${head.map((h) => `<th scope="col">${esc(h)}</th>`).join("")}<th scope="col"><span class="hv2-sr">${esc(t("history.v2.actions", "Actions"))}</span></th></tr></thead>
      <tbody>${rows}</tbody></table>`;
    el("histMore").hidden = items.length >= total;
  }

  let listLoading = false;
  async function loadList(reset, live) {
    const token = ++listToken;
    listLoading = true;
    const start = reset ? 0 : offset;
    const params = new URLSearchParams({
      limit: PAGE,
      offset: start,
      search: el("histSearch").value.trim(),
      status: el("histStatus").value
    });
    el("histMore").disabled = true;
    try {
      const data = await apiFetch("/api/history?" + params);
      if (token !== listToken) return;
      // the user started something while the live refresh was on its way
      if (live && busy(true)) return;
      const before = reset ? 0 : foldAttempts(items).length;
      items = (reset ? [] : items).concat(data.items || []);
      offset = items.length;
      renderList(data.total || 0);
      // "load more" folded entirely into rows already shown: fetch the next page
      if (!reset && !live && foldAttempts(items).length === before && items.length < (data.total || 0) && (data.items || []).length) {
        listLoading = false;
        loadList(false);
        return;
      }
    } catch (error) {
      if (token !== listToken) return;
      if (live) return; // keep what is shown, the next tick tries again
      // "Load more" failing keeps what is already listed
      if (reset || !items.length) el("histList").innerHTML = empty(error.message);
      else showToast(error.message);
    } finally {
      if (token === listToken) listLoading = false;
      el("histMore").disabled = false;
    }
  }

  el("histSearch").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => loadList(true), 300);
  });
  el("histStatus").addEventListener("change", () => loadList(true));
  el("histMore").addEventListener("click", () => loadList(false));

  // The chart thins its labels by width: redraw it when the width changes
  let lastWidth = 0;
  let resizeTimer = null;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      const width = el("histChart").clientWidth;
      if (rangeData && width !== lastWidth) {
        lastWidth = width;
        renderChart(rangeData);
      }
    }, 150);
  });

  // Labels the i18n attributes cannot reach
  el("histRanges").setAttribute("aria-label", t("history.v2.range_label", "Time range"));
  el("histSearch").setAttribute("aria-label", t("history.v2.search_label", "Search the history"));
  el("histStatus").setAttribute("aria-label", t("history.v2.status", "Status"));
  el("histErrorX").setAttribute("aria-label", t("history.v2.close", "Close"));

  let saved = "week";
  try {
    saved = localStorage.getItem(RANGE_KEY) || "week";
  } catch (e) { /* private mode */ }
  selectRange(saved);
  loadHevc();
  loadList(true);

  // Keep an open page current: new downloads show up without a reload.
  // Skips while the user is busy (menu, error dialog, typing, paged further).
  const LIVE_MS = 30000;
  function busy(afterFetch) {
    if (document.hidden || menuTrigger) return true;
    if (!afterFetch && listLoading) return true;
    // a focused control in the list would lose focus when the rows are redrawn
    if (el("histList").contains(document.activeElement)) return true;
    const overlay = el("histErrorOverlay");
    if (overlay && overlay.classList.contains("open")) return true;
    if (document.activeElement === el("histSearch")) return true;
    return items.length > PAGE;
  }
  function liveRefresh() {
    if (document.hidden) return;
    // the tiles, chart and hoster table never disturb what the user is doing
    loadRange(true);
    loadHevc(true);
    // the list is only redrawn when nobody is using it
    if (!busy()) loadList(true, true);
  }
  setInterval(liveRefresh, LIVE_MS);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) liveRefresh();
  });
})();
