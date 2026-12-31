/* The queue page: one page of rows at a time, with filters, search and sort,
 * plus the captcha viewer that queue rows link into.
 *
 * Only ever asks for PAGE_SIZE rows. The whole queue used to come down on every
 * poll, which grew without bound because nothing prunes finished downloads.
 */

(function () {
  const list = document.getElementById("queueList");
  if (!list) return;

  const filters = document.getElementById("queueFilters");
  const searchInput = document.getElementById("queueSearch");
  const sortSelect = document.getElementById("queueSort");
  const pager = document.getElementById("queuePager");
  const pagerLabel = document.getElementById("pagerLabel");
  const badge = document.getElementById("queueBadge");
  const clearBtn = document.getElementById("clearCompletedBtn");

  const PAGE_SIZE = 25;
  const POLL = 1500;
  // Long enough for a loaded server, short enough that a wedged request cannot
  // sit there forever holding the poller shut.
  const TIMEOUT = 10000;

  const ACTIVE = ["queued", "running"];

  // A little longer than the poll, so the bar is still gliding towards the
  // last value when the next one arrives and never comes to a stop.
  list.style.setProperty("--progress-step", `${POLL + 200}ms`);

  const state = { status: "", q: "", sort: "smart", page: 0 };
  let total = 0;
  let timer = null;
  let pauseState = null;
  let inFlight = false;
  let loaded = false;

  /* ===== Formatting ===== */
  const STATUS_LABELS = {
    queued: "Queued",
    running: "Running",
    completed: "Done",
    failed: "Failed",
    cancelled: "Cancelled"
  };

  function statusLabel(status) {
    return t(`queue.status.${status}`, STATUS_LABELS[status] || status);
  }

  // A running item that was asked to stop keeps downloading until the current
  // episode is written, so it needs a state of its own.
  function isStopping(item) {
    return item.status === "running" && Boolean(item.cancel_requested);
  }

  function progressPercent(item, ffmpeg) {
    const count = item.total_episodes || 1;
    const done = item.current_episode || 0;
    if (item.status === "completed") return 100;
    // ffmpeg reports one percentage for the file it is writing right now, and
    // the worker only ever runs one item, so it belongs to the running one
    const partial =
      item.status === "running" && ffmpeg.active ? (ffmpeg.percent || 0) / 100 : 0;
    return Math.min(100, Math.round(((done + partial) / count) * 100));
  }

  /* "bandwidth" is bytes off the wire, already formatted as MB/s by both the
     ffmpeg and the segment path. It needs two size samples, so it is empty for
     the first moment of a download. ffmpeg also reports a "speed=" multiplier
     against real time, but showing that in the gap swaps the unit under the
     reader a second later, so the reading stays in MB/s and just starts at 0. */
  function speedLabel(item, ffmpeg) {
    if (item.status !== "running") return "";
    return (ffmpeg.active && ffmpeg.bandwidth) || "0 MB/s";
  }

  /* Size of the file being written: "1.24 GB / ~2.00 GB". The total carries
     a "~" unless the server knows it for sure (HTTP Content-Length). Empty
     until the first bytes are counted. */
  const MB = 1024 * 1024;
  const GB = 1024 * MB;

  function formatBytes(bytes) {
    if (bytes >= GB) return `${(bytes / GB).toFixed(2)} GB`;
    if (bytes >= MB) return `${Math.round(bytes / MB)} MB`;
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  function sizeLabel(item, ffmpeg) {
    if (item.status !== "running" || !ffmpeg.active || !ffmpeg.bytes_done) return "";
    const done = formatBytes(ffmpeg.bytes_done);
    if (!ffmpeg.bytes_total) return done;
    const total = formatBytes(ffmpeg.bytes_total);
    return `${done} / ${ffmpeg.bytes_total_exact ? "" : "~"}${total}`;
  }

  function formatRemaining(seconds) {
    const s = Math.max(0, Math.round(seconds));
    if (s < 60) return t("queue.v2.left_s", "{s} s", { s });
    const m = Math.floor(s / 60);
    // seconds only while they still matter
    if (m < 10) return t("queue.v2.left_ms", "{m} min {s} s", { m, s: s % 60 });
    if (m < 60) return t("queue.v2.left_m", "{m} min", { m });
    return t("queue.v2.left_hm", "{h} h {m} min", { h: Math.floor(m / 60), m: m % 60 });
  }

  /* Time left for the file being written; always an estimate, so always "~".
     With more than one episode it only covers the current one. */
  function etaLabel(item, ffmpeg) {
    if (item.status !== "running" || !ffmpeg.active || ffmpeg.eta_seconds == null) return "";
    const time = formatRemaining(ffmpeg.eta_seconds);
    return (item.total_episodes || 0) > 1
      ? t("queue.v2.eta_episode", "~{time} left in this episode", { time })
      : t("queue.v2.eta", "~{time} remaining", { time });
  }

  function formatDuration(seconds) {
    if (seconds < 60) return t("queue.secs", "{n}s", { n: seconds });
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return t("queue.mins", "{n}min", { n: minutes });
    return t("queue.hours", "{h}h {m}min", {
      h: Math.floor(minutes / 60),
      m: minutes % 60
    });
  }

  // Only counts time spent downloading, waiting in the queue does not show up
  function durationLabel(item) {
    const seconds = item.duration_seconds;
    if (seconds == null) return null;
    const time = formatDuration(seconds);
    return item.status === "running"
      ? t("queue.active_for", "active for {time}", { time })
      : t("queue.took", "took {time}", { time });
  }

  function sep() {
    return ' <span class="q-sep" aria-hidden="true">&bull;</span> ';
  }

  function hostChip(item) {
    if (!item.provider) return "";
    return `<span class="q-host">${esc(t("queue.v2.host", "Host:"))} <span class="q-host-chip">${esc(item.provider)}</span></span>`;
  }

  function episodesLabel(item) {
    const n = item.total_episodes || 0;
    return n === 1
      ? t("queue.v2.episode_one", "1 episode")
      : t("queue.v2.episodes", "{n} episodes", { n });
  }

  /* The grey line under a title. Escaped piece by piece, the host is a chip. */
  /* Where an item came from, when not from the search (#22) */
  const SOURCE_TAGS = {
    repair: ["fa-screwdriver-wrench", "queue.source_repair", "Replaces broken files"],
    autosync: ["fa-cloud", "queue.source_autosync", "Auto-Sync"],
    watchlist: ["fa-star", "queue.source_watchlist", "Watch list"],
    upgrade: ["fa-arrow-up-right-dots", "queue.source_upgrade", "Better version"]
  };
  function sourceTag(item) {
    const tag = SOURCE_TAGS[item.source];
    if (!tag) return "";
    return `<span class="q-source q-source-${esc(item.source)}"><i class="fa-solid ${tag[0]}" aria-hidden="true"></i> ${esc(t(tag[1], tag[2]))}</span>`;
  }

  function metaHtml(item) {
    const parts = [];
    const source = sourceTag(item);
    if (source) parts.push(source);
    if (item.language) parts.push(esc(item.language));
    if (ACTIVE.includes(item.status)) {
      parts.push(
        esc(
          item.status === "running"
            ? t("queue.episode_of", "Episode {current} of {total}", {
                current: Math.min((item.current_episode || 0) + 1, item.total_episodes),
                total: item.total_episodes
              })
            : episodesLabel(item)
        )
      );
    } else {
      parts.push(esc(episodesLabel(item)));
    }
    const host = hostChip(item);
    if (host) parts.push(host);
    if (item.status !== "running") {
      const took = durationLabel(item);
      if (took && !ACTIVE.includes(item.status)) parts.push(esc(took));
    }
    return parts.map((part) => `<span class="q-part">${part}</span>`).join(sep());
  }

  /* ===== Rows ===== */

  // The list re-renders on every poll, so remember which error panels are open
  // or they snap shut under the user a second after they click them.
  const openErrors = new Set();

  list.addEventListener(
    "toggle",
    (event) => {
      const details = event.target.closest("[data-errors-for]");
      if (!details) return;
      const id = Number(details.dataset.errorsFor);
      if (details.open) openErrors.add(id);
      else openErrors.delete(id);
    },
    true // toggle does not bubble
  );

  /* Ursache und nächster Schritt statt nur Rohtext (nach MediaForge,
     GPL-3.0). Die Ursachen-IDs kommen vom Server (error_explain.py). */
  const CAUSES = {
    disk_full: ["Disk full", "Free up space on the target drive, then retry."],
    path_missing: ["Target folder missing", "Check the download path in the settings."],
    permission: ["No write permission", "The target folder is not writable for AniWorld."],
    file_in_use: ["File in use", "Another program holds the file. Retry later."],
    captcha: ["Captcha / bot check", "Retry and solve the captcha in the queue viewer."],
    rate_limited: ["Too many requests", "The site is throttling. Wait a bit, then retry."],
    blocked: ["Blocked by the site", "Access was refused. Retry later or switch hoster."],
    security_blocked: ["Blocked by a safety check", "The address is not allowed."],
    site_no_video: ["The site hands out no video", "It shows an advert for a VPN instead. Try another site."],
    hoster_dead: ["Hoster has no video", "Retry with another hoster."],
    hoster_maintenance: ["Hoster in maintenance", "Retry later."],
    not_implemented: ["Hoster not supported", "Pick another hoster."],
    episode_missing: ["Episode not online", "Nothing to do until the site adds it."],
    cut_differs: ["The audio does not fit the picture", "The other language was cut differently and would be out of sync. Your file stays as it is."],
    language_missing: ["Language not available", "This episode is not out in that language yet."],
    provider_layout: ["Site changed its layout", "Needs a fix in AniWorld itself."],
    dns: ["Name lookup failed", "Check the network or VPN, then retry."],
    tls: ["TLS / certificate error", "Check the network or VPN, then retry."],
    timeout: ["Timed out", "Usually temporary. Retry."],
    connection: ["Connection problem", "Usually temporary. Retry."],
    watchdog_hang: ["Download hung", "Retry."],
    stalled: ["Download stalled", "Retry."],
    cancelled: ["Cancelled", "Retry if you still want it."],
    ffmpeg_missing: ["ffmpeg problem", "Check the ffmpeg install."],
    ffmpeg_failed: ["ffmpeg failed", "The stream was broken. Retry, maybe with another hoster."],
    server_error: ["Server error at the site", "Usually temporary. Retry later."],
    not_found: ["Not found", "The page or file is gone."],
    unknown: ["Unknown error", "See the details below."]
  };

  function causeLine(cause) {
    const fallback = CAUSES[cause.cause] || CAUSES.unknown;
    const label = t(`queue.err.${cause.cause}`, fallback[0]);
    const advice = t(`queue.fix.${cause.cause}`, fallback[1]);
    const count = cause.count > 1 ? ` <span class="queue-cause-count">${cause.count}&times;</span>` : "";
    return `<div class="queue-cause queue-cause-${esc(cause.severity)}"><strong>${esc(label)}</strong>${count}<span>${esc(advice)}</span></div>`;
  }

  function renderErrors(item) {
    let errors = [];
    try {
      errors = JSON.parse(item.errors || "[]");
    } catch (e) {
      errors = [];
    }
    if (!errors.length) return "";

    const captcha = errors.find((entry) => entry.captcha_url);
    const rows = errors
      .slice(0, 8)
      .map((entry) => `<li>${esc(entry.error || "")}</li>`)
      .join("");

    const summary = item.error_summary;
    const causes = summary && summary.causes ? summary.causes.map(causeLine).join("") : "";
    let markup = causes ? `<div class="queue-causes">${causes}</div>` : "";
    markup += `<details class="queue-errors" data-errors-for="${item.id}"${openErrors.has(item.id) ? " open" : ""}><summary>${causes ? t("queue.error_details", "Details") : t("queue.errors", "Errors")} (${errors.length})</summary><ul>${rows}</ul></details>`;
    if (captcha) {
      markup += `<div class="action-row"><a class="btn btn-ghost" href="${esc(captcha.captcha_url)}" target="_blank" rel="noopener noreferrer">${t("queue.open_captcha", "Solve captcha in browser")}</a></div>`;
    }
    return markup;
  }

  /* Reordering only makes sense against the queue's own order, and only when
     the whole queue is on show; a filtered or re-sorted page would move a row
     past a neighbour the reader cannot see. */
  function reorderable() {
    return state.sort === "smart" && !state.status && !state.q;
  }

  /* Icons (drawn for this build), inline so they take the text colour */
  const svg = (body, extra) =>
    `<svg class="mf-ico${extra ? ` ${extra}` : ""}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  const ICON = {
    parked: svg(
      '<path d="M4 4h5.2a2.8 2.8 0 1 1 5.6 0H20v5.2a2.8 2.8 0 1 0 0 5.6V20h-5.2a2.8 2.8 0 1 1-5.6 0H4v-5.2a2.8 2.8 0 1 0 0-5.6V4Z"/>'
    ),
    download: svg('<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>'),
    clock: svg('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'),
    disk: svg('<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>'),
    hourglass: svg('<path d="M6 3h12M6 21h12"/><path d="M7 3v3a5 5 0 0 0 10 0V3"/><path d="M7 21v-3a5 5 0 0 1 10 0v3"/>'),
    more: svg('<circle cx="5" cy="12" r="1.6" fill="currentColor"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><circle cx="19" cy="12" r="1.6" fill="currentColor"/>'),
    check: svg('<path d="m5 12.5 4.5 4.5L19 7.5"/>'),
    ban: svg('<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>'),
    warning: svg('<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17h.01"/>'),
    retry: svg('<path d="M21 12a9 9 0 1 1-2.6-6.4L21 8"/><path d="M21 3v5h-5"/>'),
    up: svg('<path d="m6 15 6-6 6 6"/>'),
    down: svg('<path d="m6 9 6 6 6-6"/>'),
    close: svg('<path d="M6 6l12 12M18 6 6 18"/>'),
    chevron: svg('<path d="m6 9 6 6 6-6"/>', "q-chevron"),
    film: svg('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4"/>'),
    external: svg('<path d="M14 4h6v6"/><path d="M10 14 20 4"/><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>')
  };

  function iconButton(action, id, label, icon, extra, attrs) {
    return `<button type="button" class="icon-btn q-icon-btn${extra ? ` ${extra}` : ""}" data-action="${action}"${attrs || ""} data-id="${id}" title="${esc(label)}" aria-label="${esc(label)}">${icon}</button>`;
  }

  /* The one thing a row asks for, as a filled button. Same actions as before. */
  function primaryAction(item) {
    if (item.can_manage === false) return ""; // someone else's download
    if (isParked(item)) {
      const hint = t("queue.unpark_hint", "Starts it now and opens the captcha");
      return `<button type="button" class="btn btn-primary q-primary" data-action="unpark" data-id="${item.id}" title="${esc(hint)}">${ICON.external}<span>${esc(t("queue.v2.solve", "Solve"))}</span></button>`;
    }
    if (hasLiveCaptcha(item)) {
      return `<button type="button" class="btn btn-primary q-primary" data-action="captcha" data-id="${item.id}">${ICON.external}<span>${esc(t("queue.solve_captcha", "Solve captcha"))}</span></button>`;
    }
    if (ACTIVE.includes(item.status)) return "";
    if (errorCount(item) && (isPartial(item) || item.status === "failed")) {
      const label = t("queue.resume_failed", "Download the {n} failed episodes again").replace(
        "{n}",
        errorCount(item)
      );
      return `<button type="button" class="btn btn-secondary q-primary q-primary-outline" data-action="resume" data-id="${item.id}" title="${esc(label)}">${ICON.retry}<span>${esc(t("queue.v2.retry_missing", "Retry missing"))}</span></button>`;
    }
    if ((item.status === "failed" && !errorCount(item)) || item.status === "cancelled") {
      const cls = item.status === "failed" ? "btn btn-secondary q-primary q-primary-outline" : "btn btn-ghost q-primary";
      return `<button type="button" class="${cls}" data-action="retry" data-id="${item.id}">${ICON.retry}<span>${esc(t("common.retry", "Retry"))}</span></button>`;
    }
    return "";
  }

  /* The "..." button at the end of every row. Cancel, remove and the rest
     live in its menu (see "More menu" below). */
  function renderActions(item) {
    const label = t("queue.v2.more_for", "More actions for {title}", { title: item.title });
    return `<button type="button" class="icon-btn q-icon-btn q-more" data-menu-for="${item.id}" aria-haspopup="menu" aria-expanded="false" title="${esc(t("queue.v2.more", "More actions"))}" aria-label="${esc(label)}">${ICON.more}</button>`;
  }

  function moveButtons(item) {
    if (!window.QUEUE_ADMIN || item.status !== "queued" || isParked(item) || !reorderable()) return "";
    const up = iconButton("move", item.id, t("queue.v2.move_up", "Move up"), ICON.up, "", ' data-direction="up"');
    const down = iconButton("move", item.id, t("queue.v2.move_down", "Move down"), ICON.down, "", ' data-direction="down"');
    return `<div class="q-move">${up}${down}</div>`;
  }

  function ordinal(n) {
    const tens = n % 100;
    if (tens >= 11 && tens <= 13) return `${n}th`;
    return n + ({ 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th");
  }

  /* Place in the line: "next", "2nd", ... Only in the queue's own order. */
  function positionPill(item) {
    if (item._rank == null) return "";
    const text =
      item._rank === 0
        ? t("queue.v2.pos_next", "In queue (next)")
        : t("queue.v2.pos_nth", "In queue ({ord})", { ord: ordinal(item._rank + 1), n: item._rank + 1 });
    return `<span class="q-pos">${ICON.clock}<span>${esc(text)}</span></span>`;
  }

  function statusPill(item) {
    const stopping = isStopping(item);
    const pill = stopping
      ? "status-cancelled"
      : isParked(item)
        ? "status-parked"
        : isPartial(item)
          ? "status-failed"
          : `status-${item.status}`;
    const label = stopping
      ? t("queue.status.stopping", "Stopping after this episode")
      : isParked(item)
        ? t("queue.status.parked", "Parked: captcha not solved")
        : isPartial(item)
          ? t("queue.status.partial", "{ok} of {total}, {failed} failed")
              .replace("{ok}", Math.max(0, (item.total_episodes || 0) - errorCount(item)))
              .replace("{total}", item.total_episodes || 0)
              .replace("{failed}", errorCount(item))
          : item.status === "running" && pauseState && pauseState.blocked
            ? t("queue.status.paused", "Paused")
            : statusLabel(item.status);
    return `<span class="status-pill ${pill}">${esc(label)}</span>`;
  }

  function thumb(item, big) {
    return `<div class="q-thumb${big ? " q-thumb-hero" : ""}">${ICON.film}<img class="queue-hero-poster" alt="" data-series="${esc(item.series_url || "")}" hidden /></div>`;
  }

  /* When a parked item goes on by itself, as HH:MM ("" when it does not).
     Rounded up to five minutes, so the row does not repaint on every poll. */
  function portionTime(item) {
    if (!isParked(item) || item.portion_in == null) return "";
    const step = 300000;
    const at = new Date(Math.ceil((Date.now() + item.portion_in * 1000) / step) * step);
    return at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  /* What a row in "Needs attention" says about itself, in one line */
  function attentionText(item) {
    const next = portionTime(item);
    if (next) {
      return [
        t("queue.portion", "Parked: goes on by itself in portions"),
        t("queue.portion_note", "Next around {time}, as far as the site asks for no captcha. Solving it is faster.", { time: next })
      ];
    }
    if (isParked(item)) {
      return [
        t("queue.status.parked", "Parked: captcha not solved"),
        t("queue.parked_note", "Nobody solved the captcha in time. These episodes wait here while other downloads go on.")
      ];
    }
    const failed = errorCount(item);
    if (isPartial(item) || (item.status === "failed" && failed)) {
      const lead =
        failed === 1
          ? t("queue.v2.failed_one", "1 episode failed")
          : t("queue.v2.failed_n", "{n} episodes failed", { n: failed });
      const ok = Math.max(0, (item.total_episodes || 0) - failed);
      return [lead, t("queue.v2.ok_of", "{ok} of {total} downloaded", { ok, total: item.total_episodes || 0 })];
    }
    return [t("queue.v2.failed", "Download failed"), item.language || ""];
  }

  function kindOf(item) {
    if (item.status === "running") return "hero";
    if (isParked(item) || item.status === "failed" || isPartial(item)) return "attn";
    if (item.status === "queued") return "wait";
    return "done";
  }

  function renderItem(item, ffmpeg) {
    const kind = kindOf(item);
    const errors = renderErrors(item);

    if (kind === "hero") {
      const percent = progressPercent(item, ffmpeg);
      const primary = primaryAction(item);
      return `
      <div class="queue-item queue-hero q-row" data-item="${item.id}" data-kind="hero">
        ${thumb(item, true)}
        <div class="queue-item-body">
          <div class="queue-item-head">
            <div class="q-head-text">
              <div class="queue-item-title">${esc(item.title)}</div>
              <div class="queue-item-meta">${metaHtml(item)}</div>
            </div>
            <div class="queue-item-actions">${statusPill(item)}${renderActions(item)}</div>
          </div>
          <div class="q-progress">
            <div class="progress-track"><div class="progress-fill" data-percent="${percent}" style="width:${percent}%"></div></div>
            <span class="q-percent" data-progress-percent>${percent}%</span>
          </div>
          <div class="progress-stats q-stats">
            <span class="q-stat">${ICON.download}<span data-progress-speed>${esc(speedLabel(item, ffmpeg))}</span></span>
            <span class="q-stat" data-progress-size-wrap title="${esc(t("queue.v2.size_hint", "Size of the file being written now"))}"${sizeLabel(item, ffmpeg) ? "" : " hidden"}>${ICON.disk}<span data-progress-size>${esc(sizeLabel(item, ffmpeg))}</span></span>
            <span class="q-stat" data-progress-eta-wrap${etaLabel(item, ffmpeg) ? "" : " hidden"}>${ICON.hourglass}<span data-progress-eta>${esc(etaLabel(item, ffmpeg))}</span></span>
            <span class="q-stat" data-progress-time-wrap${durationLabel(item) ? "" : " hidden"}>${ICON.clock}<span data-progress-time>${esc(durationLabel(item) || "")}</span></span>
          </div>
          ${primary ? `<div class="action-row">${primary}</div>` : ""}
          ${errors}
        </div>
      </div>`;
    }

    if (kind === "attn") {
      const [lead, rest] = attentionText(item);
      const parked = isParked(item);
      return `
      <div class="queue-item q-row q-attn" data-item="${item.id}" data-kind="attn">
        ${moveButtons(item)}
        <div class="q-badge ${parked ? "q-badge-captcha" : "q-badge-error"}">${parked ? ICON.parked : ICON.warning}</div>
        <div class="q-main">
          <div class="queue-item-title">${esc(item.title)}</div>
          <div class="q-attn-text"><span class="q-attn-lead">${esc(lead)}</span>${rest ? ` <span class="q-attn-rest">&ndash; ${esc(rest)}</span>` : ""}</div>
          <div class="queue-item-meta">${metaHtml(item)}</div>
        </div>
        <div class="queue-item-actions">${primaryAction(item)}${renderActions(item)}</div>
        ${errors ? `<div class="q-extra">${errors}</div>` : ""}
      </div>`;
    }

    if (kind === "wait") {
      return `
      <div class="queue-item q-row q-wait" data-item="${item.id}" data-kind="wait">
        ${moveButtons(item)}
        ${thumb(item, false)}
        <div class="q-main">
          <div class="queue-item-title">${esc(item.title)}</div>
          <div class="queue-item-meta">${metaHtml(item)}</div>
        </div>
        <div class="queue-item-actions">${positionPill(item) || statusPill(item)}${renderActions(item)}</div>
        ${errors ? `<div class="q-extra">${errors}</div>` : ""}
      </div>`;
    }

    const cancelled = item.status === "cancelled";
    return `
      <div class="queue-item q-row q-done" data-item="${item.id}" data-kind="done">
        <div class="q-badge ${cancelled ? "q-badge-muted" : "q-badge-ok"}">${cancelled ? ICON.ban : ICON.check}</div>
        <div class="q-main">
          <div class="queue-item-title">${esc(item.title)}</div>
          <div class="queue-item-meta">${metaHtml(item)}</div>
        </div>
        <div class="queue-item-actions">${primaryAction(item)}<span class="status-pill status-${esc(item.status)}">${cancelled ? "" : ICON.check}${esc(statusLabel(item.status))}</span>${renderActions(item)}</div>
        ${errors ? `<div class="q-extra">${errors}</div>` : ""}
      </div>`;
  }

  /* Posters, one request per series and only a few at a time (the server
     caches them anyway). Finished rows go without, they are the long tail. */
  const posters = new Map();
  const posterWaiting = [];
  let postersBusy = 0;
  const POSTER_PARALLEL = 3;

  function nextPoster() {
    while (postersBusy < POSTER_PARALLEL && posterWaiting.length) {
      const job = posterWaiting.shift();
      postersBusy += 1;
      apiFetch(`/api/series?url=${encodeURIComponent(job.url)}`, { timeoutMs: 15000 })
        .then((data) => data.poster_url || "")
        .catch(() => "")
        .then((src) => {
          postersBusy -= 1;
          job.resolve(src);
          nextPoster();
        });
    }
  }

  function posterFor(url) {
    if (!posters.has(url)) {
      posters.set(
        url,
        new Promise((resolve) => {
          posterWaiting.push({ url, resolve });
          nextPoster();
        })
      );
    }
    return posters.get(url);
  }

  async function fillPoster(node) {
    const img = node.querySelector(".queue-hero-poster");
    if (!img || !img.dataset.series) return;
    const src = await posterFor(img.dataset.series);
    if (src && img.isConnected) {
      img.onload = () => img.closest(".q-thumb")?.classList.add("has-poster");
      img.src = src;
      img.hidden = false;
    }
  }

  /* Gruppen in der normalen Ansicht: was läuft, was wartet, was Hilfe braucht. */
  const GROUPS = {
    running: ["queue.v2.group.running", "Downloading"],
    queued: ["queue.v2.group.queued", "Waiting"],
    failed: ["queue.v2.group.failed", "Needs attention"],
    done: ["queue.v2.group.done", "Done"]
  };

  function errorCount(item) {
    try {
      const errors = JSON.parse(item.errors || "[]");
      return Array.isArray(errors) ? errors.length : 0;
    } catch (e) {
      return 0;
    }
  }

  /* A running item says it waits for a captcha only while the viewer can
     really show one. When the viewer found the session gone (expired,
     skipped, parked) the stale captcha_url no longer counts. */
  const goneCaptcha = new Map(); // queue id -> captcha_url the viewer found closed
  function hasLiveCaptcha(item) {
    return (
      item.status === "running" &&
      Boolean(item.captcha_url) &&
      goneCaptcha.get(item.id) !== item.captcha_url
    );
  }

  /* Episodes whose captcha nobody solved wait here, the queue goes on */
  function isParked(item) {
    return item.status === "queued" && Boolean(item.parked);
  }

  /* "completed" with failed episodes still needs a hand */
  function isPartial(item) {
    return item.status === "completed" && errorCount(item) > 0;
  }

  function groupOf(item) {
    if (isParked(item)) return "failed";
    if (item.status === "running" || item.status === "queued" || item.status === "failed") {
      return item.status;
    }
    return isPartial(item) ? "failed" : "done";
  }

  /* Whole-queue numbers per group, from the counts the server sends along */
  function groupCount(key, counts) {
    if (!counts) return null;
    if (key === "done") return (counts.completed || 0) + (counts.cancelled || 0);
    return counts[key] || 0;
  }

  /* Folded groups stay folded across visits */
  const COLLAPSE_KEY = "aw-queue-collapsed";
  const collapsed = new Set();
  try {
    JSON.parse(localStorage.getItem(COLLAPSE_KEY) || "[]").forEach((key) => collapsed.add(key));
  } catch (e) {}

  function saveCollapsed() {
    try {
      localStorage.setItem(COLLAPSE_KEY, JSON.stringify(Array.from(collapsed)));
    } catch (e) {}
  }

  function groupHeader(key) {
    const [k, fallback] = GROUPS[key];
    const open = !collapsed.has(key);
    return `<button type="button" class="queue-group-head" data-item="g-${key}" data-group="${key}" aria-expanded="${open}">${ICON.chevron}<span class="q-group-label">${esc(t(k, fallback))}</span><span class="q-group-count"></span></button>`;
  }

  function paintGroupHeader(head, key, counts) {
    const count = groupCount(key, counts);
    const node = head.querySelector(".q-group-count");
    if (node && count != null) node.textContent = `(${count})`;
    head.setAttribute("aria-expanded", collapsed.has(key) ? "false" : "true");
  }

  /* Rows under a folded header are hidden; they are siblings in one list */
  function applyCollapse() {
    let fold = false;
    Array.from(list.children).forEach((child) => {
      if (child.classList.contains("queue-group-head")) {
        fold = collapsed.has(child.dataset.group);
        return;
      }
      child.classList.toggle("is-collapsed", fold);
    });
  }

  /* ===== Painting =====
     A running item changes on every poll, so rewriting the list would rebuild
     the button under the pointer a second at a time and make it flicker. Only
     the parts that actually moved are touched. */

  /* Everything except the numbers that tick while a download runs. reorderable()
     belongs here too: a row that survives a sort or filter change would
     otherwise keep the move arrows it was built with. */
  function structure(item) {
    return JSON.stringify([
      item.title,
      item.status,
      item.status === "running" && Boolean(pauseState && pauseState.blocked),
      Boolean(item.parked),
      portionTime(item),
      isStopping(item),
      item.errors,
      item.captcha_url || "",
      item.can_manage !== false,
      hasLiveCaptcha(item),
      item.total_episodes,
      item.provider,
      item.language,
      item._rank,
      reorderable()
    ]);
  }

  function setProgress(node, percent) {
    const fill = node.querySelector(".progress-fill");
    const previous = Number(fill.dataset.percent);
    // only animate forwards, a reset should land straight back at the start
    fill.classList.toggle("no-transition", percent < previous);
    fill.style.width = `${percent}%`;
    fill.dataset.percent = percent;
  }

  /* status decides whether the row is there at all and is part of structure(),
     so by the time we get here it only ever needs its numbers refreshed. */
  function setStats(node, item, ffmpeg, percent) {
    const percentNode = node.querySelector("[data-progress-percent]");
    if (!percentNode) return;
    percentNode.textContent = `${percent}%`;
    node.querySelector("[data-progress-speed]").textContent = speedLabel(item, ffmpeg);
    const fill = (name, text) => {
      const wrap = node.querySelector(`[data-progress-${name}-wrap]`);
      if (!wrap) return;
      wrap.hidden = !text;
      wrap.querySelector(`[data-progress-${name}]`).textContent = text || "";
    };
    fill("size", sizeLabel(item, ffmpeg));
    fill("eta", etaLabel(item, ffmpeg));
    fill("time", durationLabel(item));
  }

  function paint(node, item, ffmpeg) {
    if (node.dataset.structure !== structure(item)) {
      // trimmed, the markup is indented and would leave text nodes behind
      node.outerHTML = renderItem(item, ffmpeg).trim();
      return list.querySelector(`[data-item="${item.id}"]`);
    }
    const percent = progressPercent(item, ffmpeg);
    const meta = metaHtml(item);
    const metaNode = node.querySelector(".queue-item-meta");
    if (metaNode && metaNode.dataset.meta !== meta) {
      metaNode.innerHTML = meta;
      metaNode.dataset.meta = meta;
    }
    if (node.querySelector(".progress-fill")) setProgress(node, percent);
    setStats(node, item, ffmpeg, percent);
    return node;
  }

  function renderNotice(markup) {
    list.innerHTML = markup;
    syncMenu();
  }

  function render(items, ffmpeg, counts) {
    if (!items.length) {
      const message =
        state.status || state.q
          ? t("queue.no_matches", "Nothing here matches that filter.")
          : t("queue.empty", "The download queue is empty.");
      const art =
        state.status || state.q
          ? ""
          : '<img class="empty-art is-painted" src="/static/art/empty-queue.webp" alt="" />';
      renderNotice(`<div class="empty-state">${art}<p>${message}</p></div>`);
      return;
    }

    if (list.querySelector(".empty-state, .queue-error")) list.innerHTML = "";

    const wanted = new Set();
    const grouped = state.sort === "smart" && !state.status && !state.q;
    // place in line of every waiting row: the smart order puts the running
    // rows first, then the waiting ones, across pages
    const running = (counts && counts.running) || 0;
    items.forEach((item, i) => {
      item._rank =
        grouped && item.status === "queued" && !isParked(item)
          ? state.page * PAGE_SIZE + i - running
          : null;
      if (item._rank != null && item._rank < 0) item._rank = null;
    });
    itemsById.clear();
    items.forEach((item) => itemsById.set(item.id, item));
    let index = 0;
    let lastGroup = null;
    items.forEach((item) => {
      if (grouped && groupOf(item) !== lastGroup) {
        lastGroup = groupOf(item);
        const key = `g-${lastGroup}`;
        wanted.add(key);
        let head = list.querySelector(`[data-item="${key}"]`);
        if (!head) {
          list.insertAdjacentHTML("beforeend", groupHeader(lastGroup));
          head = list.lastElementChild;
        }
        paintGroupHeader(head, lastGroup, counts);
        if (list.children[index] !== head) list.insertBefore(head, list.children[index] || null);
        index += 1;
      }
      wanted.add(String(item.id));
      let node = list.querySelector(`[data-item="${item.id}"]`);
      const before = node;
      if (node) {
        node = paint(node, item, ffmpeg);
      } else {
        list.insertAdjacentHTML("beforeend", renderItem(item, ffmpeg).trim());
        node = list.lastElementChild;
      }
      if (node !== before) fillPoster(node);
      node.dataset.structure = structure(item);
      // moving an existing node keeps it alive, so hover and focus survive
      if (list.children[index] !== node) {
        list.insertBefore(node, list.children[index] || null);
      }
      index += 1;
    });

    Array.from(list.children).forEach((child) => {
      if (!wanted.has(child.dataset.item)) child.remove();
    });
    applyCollapse();
    syncMenu();
  }

  /* ===== Controls ===== */
  function pageCount() {
    return Math.max(1, Math.ceil(total / PAGE_SIZE));
  }

  function paintControls(counts) {
    if (counts) {
      filters.querySelectorAll("[data-count]").forEach((node) => {
        node.textContent = counts[node.dataset.count] || 0;
      });
      const active = counts.active || 0;
      document.body.dataset.queue = active ? "active" : "idle";
      document.body.dataset.queueCount = String(active);
      if (badge) {
        badge.textContent = String(active);
        badge.hidden = active === 0;
      }
    }

    const pages = pageCount();
    pager.hidden = total <= PAGE_SIZE;
    pagerLabel.textContent = t("queue.page_of", "Page {page} of {pages}", {
      page: state.page + 1,
      pages: pages
    });
    pager.querySelector('[data-page="prev"]').disabled = state.page === 0;
    pager.querySelector('[data-page="next"]').disabled = state.page + 1 >= pages;
  }

  /* ===== Loading ===== */
  function query() {
    const params = new URLSearchParams({
      limit: String(PAGE_SIZE),
      offset: String(state.page * PAGE_SIZE),
      sort: state.sort
    });
    if (state.status) params.set("status", state.status);
    if (state.q) params.set("q", state.q);
    params.set("view", "1"); // tells the server that somebody is looking
    return `/api/queue?${params.toString()}`;
  }

  async function refresh() {
    if (document.hidden || inFlight) return;
    inFlight = true;
    try {
      const data = await apiFetch(query(), { timeoutMs: TIMEOUT });
      total = data.total || 0;

      // Deleting the last row of the last page would otherwise strand the
      // reader on an empty page with no way back except the pager.
      const pages = pageCount();
      if (state.page > 0 && state.page >= pages) {
        state.page = pages - 1;
        inFlight = false;
        return refresh();
      }

      pauseState = data.pause || null;
      render(data.items || [], data.ffmpeg_progress || {}, data.counts);
      paintControls(data.counts);
      paintPause();
      captchaItems = data.items || [];
      openCaptchaFromLink(data.items || []);
      openAwaitedCaptcha(data.items || []);
      loaded = true;
    } catch (error) {
      // Keep whatever is already on screen; only a first load has nothing to
      // show, and either way say what went wrong instead of sitting on
      // "Loading..." forever.
      if (!loaded) {
        renderNotice(
          `<div class="queue-error">
             <p>${esc(error.message)}</p>
             <button class="btn btn-secondary" data-action="reload">${t("common.retry", "Retry")}</button>
           </div>`
        );
      }
    } finally {
      inFlight = false;
    }
  }

  function reload(resetPage) {
    if (resetPage) state.page = 0;
    refresh();
  }

  function schedule() {
    clearInterval(timer);
    timer = setInterval(refresh, POLL);
  }

  /* ===== Events ===== */
  filters.addEventListener("click", (event) => {
    const chip = event.target.closest("[data-status]");
    if (!chip) return;
    filters.querySelectorAll(".chip").forEach((node) => node.classList.remove("is-active"));
    chip.classList.add("is-active");
    state.status = chip.dataset.status;
    reload(true);
  });

  let searchTimer = null;
  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.q = searchInput.value.trim();
      reload(true);
    }, 300);
  });

  sortSelect.addEventListener("change", () => {
    state.sort = sortSelect.value;
    reload(true);
  });

  pager.addEventListener("click", (event) => {
    const button = event.target.closest("[data-page]");
    if (!button || button.disabled) return;
    const pages = pageCount();
    state.page =
      button.dataset.page === "next"
        ? Math.min(state.page + 1, pages - 1)
        : Math.max(state.page - 1, 0);
    list.scrollIntoView({ block: "start", behavior: "smooth" });
    refresh();
  });

  const ENDPOINTS = {
    unpark: (id) => [`/api/queue/${id}/unpark`, "POST"],
    cancel: (id) => [`/api/queue/${id}/cancel`, "POST"],
    force: (id) => [`/api/queue/${id}/force-cancel`, "POST"],
    retry: (id) => [`/api/queue/${id}/retry`, "POST"],
    resume: (id) => [`/api/queue/${id}/resume`, "POST"],
    remove: (id) => [`/api/queue/${id}`, "DELETE"]
  };

  list.addEventListener("click", async (event) => {
    const head = event.target.closest(".queue-group-head");
    if (head) {
      const key = head.dataset.group;
      if (collapsed.has(key)) collapsed.delete(key);
      else collapsed.add(key);
      saveCollapsed();
      head.setAttribute("aria-expanded", collapsed.has(key) ? "false" : "true");
      applyCollapse();
      return;
    }
    const trigger = event.target.closest("[data-menu-for]");
    if (trigger) {
      if (menuState.trigger === trigger) closeMenu(false);
      else openMenu(trigger, "first");
      return;
    }
    const button = event.target.closest("[data-action]");
    if (!button) return;
    runAction(button.dataset.action, button.dataset.id, button.dataset.direction);
  });

  async function runAction(action, id, direction) {
    if (action === "reload") {
      refresh();
      return;
    }
    if (action === "captcha") {
      openCaptcha(Number(id));
      return;
    }

    try {
      if (action === "move") {
        await apiSend(`/api/queue/${id}/move`, "POST", { direction });
      } else {
        const [url, method] = ENDPOINTS[action](id);
        await apiSend(url, method);
        // the viewer opens by itself as soon as the captcha shows up
        if (action === "unpark") autoCaptcha = { id: Number(id), until: Date.now() + 900000 };
      }
      refresh();
    } catch (error) {
      showToast(error.message);
    }
  }

  /* ===== More menu =====
     One menu for the whole page, filled from the row it was opened on. It sits
     in <body> so the list can re-render under it every poll without closing
     it. Keyboard: Enter/Space/arrows open it, arrows/Home/End move, Esc and
     Tab close it; a tap or click elsewhere closes it too. */
  const itemsById = new Map();
  const menu = document.createElement("div");
  menu.className = "q-menu";
  menu.id = "queueMenu";
  menu.setAttribute("role", "menu");
  menu.hidden = true;
  document.body.appendChild(menu);
  const menuState = { trigger: null, id: null, signature: "" };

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
      } catch (e) {
        ok = false;
      }
      area.remove();
      if (ok) resolve();
      else reject(new Error(t("queue.v2.copy_failed", "Could not copy the link")));
    });
  }

  function seriesPage(item) {
    const lib = item.library;
    if (!lib || !lib.folder) return "";
    return `/series?folder=${encodeURIComponent(lib.folder)}&where=${encodeURIComponent(lib.where || "")}`;
  }

  /* Only http(s) links leave the page; anything else in series_url is ignored */
  function siteUrl(item) {
    return /^https?:\/\//i.test(item.series_url || "") ? item.series_url : "";
  }

  function menuEntries(item) {
    const entries = [];
    const add = (entry) => entries.push(entry);
    const mine = item.can_manage !== false;
    if (window.QUEUE_ADMIN && item.status === "queued" && !isParked(item) && reorderable()) {
      add({ action: "move", direction: "up", icon: "fa-arrow-up", label: t("queue.v2.move_up", "Move up") });
      add({ action: "move", direction: "down", icon: "fa-arrow-down", label: t("queue.v2.move_down", "Move down") });
    }
    if (mine && hasLiveCaptcha(item)) {
      add({ action: "captcha", icon: "fa-puzzle-piece", label: t("queue.solve_captcha", "Solve captcha") });
    }
    if (mine && isParked(item)) {
      add({ action: "unpark", icon: "fa-puzzle-piece", label: t("queue.unpark_hint", "Starts it now and opens the captcha") });
    }
    const failed = errorCount(item);
    if (mine && failed && (isPartial(item) || item.status === "failed")) {
      add({
        action: "resume",
        icon: "fa-rotate-right",
        label: t("queue.resume_failed", "Download the {n} failed episodes again").replace("{n}", failed)
      });
    }
    if (mine && (item.status === "failed" || item.status === "cancelled")) {
      add({
        action: "retry",
        icon: "fa-rotate",
        label: failed ? t("queue.v2.retry_all", "Retry the whole download") : t("common.retry", "Retry")
      });
    }
    if (failed) {
      add({ action: "details", icon: "fa-circle-info", label: t("queue.v2.show_errors", "Show error details") });
    }
    const page = seriesPage(item);
    const site = siteUrl(item);
    if (page || site) {
      add({ sep: true });
      if (page) {
        add({ href: page, icon: "fa-tv", label: t("queue.v2.open_series", "Open series page") });
      } else {
        add({ href: site, external: true, icon: "fa-arrow-up-right-from-square", label: t("queue.v2.open_site", "Open series page on the site") });
      }
      if (site) add({ action: "copy", icon: "fa-link", label: t("queue.v2.copy_link", "Copy series link") });
    }
    add({ sep: true });
    if (!mine) {
      /* only look, no actions */
    } else if (ACTIVE.includes(item.status)) {
      const stopping = isStopping(item);
      add({
        action: stopping ? "force" : "cancel",
        icon: "fa-xmark",
        danger: true,
        label: stopping ? t("queue.force_cancel", "Force cancel") : t("common.cancel", "Cancel")
      });
    } else {
      add({ action: "remove", icon: "fa-trash-can", danger: true, label: t("common.remove", "Remove") });
    }
    // no separators at the start, the end or twice in a row
    return entries.filter(
      (entry, i) => !entry.sep || (i > 0 && i < entries.length - 1 && !entries[i - 1].sep)
    );
  }

  function menuMarkup(entries) {
    return entries
      .map((entry) => {
        if (entry.sep) return '<div class="q-menu-sep" role="separator"></div>';
        const icon = `<i class="fa-solid ${entry.icon}" aria-hidden="true"></i>`;
        const cls = `q-menu-item${entry.danger ? " is-danger" : ""}`;
        const label = `<span>${esc(entry.label)}</span>`;
        if (entry.href) {
          const ext = entry.external ? ' target="_blank" rel="noopener noreferrer"' : "";
          return `<a class="${cls}" role="menuitem" tabindex="-1" href="${esc(entry.href)}"${ext}>${icon}${label}</a>`;
        }
        const dir = entry.direction ? ` data-direction="${entry.direction}"` : "";
        return `<button type="button" class="${cls}" role="menuitem" tabindex="-1" data-menu-action="${entry.action}"${dir}>${icon}${label}</button>`;
      })
      .join("");
  }

  function menuItems() {
    return Array.from(menu.querySelectorAll('[role="menuitem"]'));
  }

  function focusMenuItem(index) {
    const items = menuItems();
    if (!items.length) return;
    items[(index + items.length) % items.length].focus();
  }

  function placeMenu() {
    const trigger = menuState.trigger;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const width = menu.offsetWidth;
    const height = menu.offsetHeight;
    const vw = document.documentElement.clientWidth;
    const vh = window.innerHeight;
    const left = Math.min(Math.max(8, rect.right - width), vw - width - 8);
    let top = rect.bottom + 6;
    if (top + height > vh - 8 && rect.top - height - 6 >= 8) top = rect.top - height - 6;
    // fits neither below nor above: pin it so its own scrollbar shows all of it
    if (top + height > vh - 8) top = Math.max(8, vh - height - 8);
    menu.style.left = `${Math.max(8, left)}px`;
    menu.style.top = `${Math.max(8, top)}px`;
  }

  function fillMenu(item) {
    const entries = menuEntries(item);
    menuState.signature = JSON.stringify(entries);
    menu.innerHTML = menuMarkup(entries);
  }

  function openMenu(trigger, focus) {
    const id = Number(trigger.dataset.menuFor);
    const item = itemsById.get(id);
    if (!item) return;
    closeMenu(false);
    menuState.trigger = trigger;
    menuState.id = id;
    fillMenu(item);
    menu.setAttribute("aria-label", item.title || "");
    menu.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    trigger.setAttribute("aria-controls", menu.id);
    placeMenu();
    focusMenuItem(focus === "last" ? -1 : 0);
  }

  function closeMenu(returnFocus) {
    const trigger = menuState.trigger;
    if (!trigger) return;
    menu.hidden = true;
    menu.innerHTML = "";
    trigger.setAttribute("aria-expanded", "false");
    menuState.trigger = null;
    menuState.id = null;
    if (returnFocus && trigger.isConnected) trigger.focus();
  }

  /* After a poll: follow the row if its button was rebuilt, refresh the
     entries if what the row allows changed, close if the row is gone. */
  function syncMenu() {
    if (!menuState.trigger) return;
    const item = itemsById.get(menuState.id);
    let trigger = menuState.trigger;
    if (!trigger.isConnected) {
      trigger = list.querySelector(`[data-menu-for="${menuState.id}"]`);
    }
    if (!item || !trigger || trigger.closest(".is-collapsed")) {
      menuState.trigger = trigger || menuState.trigger;
      closeMenu(Boolean(trigger) && menu.contains(document.activeElement));
      return;
    }
    menuState.trigger = trigger;
    trigger.setAttribute("aria-expanded", "true");
    trigger.setAttribute("aria-controls", menu.id);
    if (JSON.stringify(menuEntries(item)) !== menuState.signature) {
      const focused = menuItems().indexOf(document.activeElement);
      fillMenu(item);
      if (focused >= 0) focusMenuItem(Math.min(focused, menuItems().length - 1));
    }
    placeMenu();
  }

  function showErrorDetails(id) {
    const details = list.querySelector(`[data-errors-for="${id}"]`);
    if (!details) return;
    const row = details.closest(".queue-item");
    if (row && row.classList.contains("is-collapsed")) {
      // unfold its group first, or there is nothing to show
      let head = row.previousElementSibling;
      while (head && !head.classList.contains("queue-group-head")) head = head.previousElementSibling;
      if (head) {
        collapsed.delete(head.dataset.group);
        saveCollapsed();
        head.setAttribute("aria-expanded", "true");
        applyCollapse();
      }
    }
    details.open = true;
    openErrors.add(Number(id));
    const summary = details.querySelector("summary");
    details.scrollIntoView({ block: "nearest", behavior: "smooth" });
    if (summary) summary.focus({ preventScroll: true });
  }

  menu.addEventListener("click", (event) => {
    const entry = event.target.closest('[role="menuitem"]');
    if (!entry) return;
    const id = menuState.id;
    const item = itemsById.get(id);
    if (entry.tagName === "A") {
      closeMenu(false);
      return; // the browser follows the link
    }
    const action = entry.dataset.menuAction;
    if (action === "details") {
      closeMenu(false);
      showErrorDetails(id);
      return;
    }
    if (action === "copy") {
      closeMenu(true);
      copyText(item ? siteUrl(item) : "")
        .then(() => showToast(t("queue.v2.copied", "Link copied")))
        .catch((error) => showToast(error.message));
      return;
    }
    closeMenu(true);
    runAction(action, String(id), entry.dataset.direction);
  });

  menu.addEventListener("keydown", (event) => {
    const items = menuItems();
    const index = items.indexOf(document.activeElement);
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        focusMenuItem(index + 1);
        break;
      case "ArrowUp":
        event.preventDefault();
        focusMenuItem(index - 1);
        break;
      case "Home":
        event.preventDefault();
        focusMenuItem(0);
        break;
      case "End":
        event.preventDefault();
        focusMenuItem(-1);
        break;
      case "Escape":
        event.preventDefault();
        event.stopPropagation();
        closeMenu(true);
        break;
      case "Tab":
        event.preventDefault();
        closeMenu(true);
        break;
      case " ":
        // links do not react to Space by themselves
        if (document.activeElement && document.activeElement.tagName === "A") {
          event.preventDefault();
          document.activeElement.click();
        }
        break;
      default:
        break;
    }
  });

  list.addEventListener("keydown", (event) => {
    const trigger = event.target.closest("[data-menu-for]");
    if (!trigger || (event.key !== "ArrowDown" && event.key !== "ArrowUp")) return;
    event.preventDefault();
    openMenu(trigger, event.key === "ArrowUp" ? "last" : "first");
  });

  // Esc also works while the focus is still on the "..." button
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && menuState.trigger && !menu.contains(event.target)) {
      closeMenu(true);
    }
  });

  document.addEventListener("pointerdown", (event) => {
    if (!menuState.trigger) return;
    if (menu.contains(event.target) || menuState.trigger.contains(event.target)) return;
    closeMenu(false);
  });

  window.addEventListener("scroll", () => menuState.trigger && placeMenu(), { passive: true, capture: true });
  window.addEventListener("resize", () => closeMenu(false));

  if (clearBtn) {
    clearBtn.addEventListener("click", async () => {
      try {
        await apiSend("/api/queue/completed", "DELETE");
        reload(true);
      } catch (error) {
        showToast(error.message);
      }
    });
  }

  /* ===== Captcha viewer ===== */
  const captchaOverlay = document.getElementById("captchaOverlay");
  const captchaImage = document.getElementById("captchaScreenshot");
  const captchaTitle = document.getElementById("captchaTitle");
  const captchaClock = document.getElementById("captchaClock");
  const captchaClockText = document.getElementById("captchaClockText");
  let captchaId = null;
  let captchaTimer = null;
  let captchaSince = null;
  let captchaItems = [];

  // "S01E05" / "Film 2" of the episode the worker is on
  function captchaEpisode(url) {
    let m = /staffel[-=](\d+)(?:\/episode-|&folge=)(\d+)/.exec(url || "");
    if (m) return `S${m[1].padStart(2, "0")}E${m[2].padStart(2, "0")}`;
    m = /\/filme?\/film-(\d+)/.exec(url || "");
    return m ? `Film ${m[1]}` : "";
  }

  function paintCaptchaHead() {
    const item = captchaItems.find((entry) => entry.id === captchaId);
    const what = item ? [item.title, captchaEpisode(item.current_url || item.captcha_url)].filter(Boolean).join(" ") : "";
    captchaTitle.textContent = what
      ? t("captcha.needed_for", "Captcha needed – {what}", { what })
      : t("captcha.needed", "Captcha needed");
  }

  // How long the browser has been waiting: the backend knows when it opened,
  // not when it gives up, so this counts up instead of down
  function paintCaptchaClock() {
    if (!captchaSince) {
      captchaClock.hidden = true;
      return;
    }
    const seconds = Math.max(0, Math.floor(Date.now() / 1000 - captchaSince));
    const clock = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
    captchaClockText.textContent = t("captcha.open_for", "Open for {time}", { time: clock });
    captchaClock.hidden = false;
  }

  const captchaGone = document.getElementById("captchaGone");
  const captchaSkip = document.getElementById("captchaSkip");
  const captchaDone = document.getElementById("captchaDone");
  const captchaHint = captchaOverlay.querySelector(".cap-hint");
  let captchaSeen = false; // the session was open at least once while watching
  let captchaLoading = 0; // when the screenshot on its way was asked for, 0 = none
  const CAPTCHA_FRAME_STALE_MS = 10000; // a frame that never arrives stops blocking
  let captchaFails = 0; // status polls in a row that failed
  const CAPTCHA_MAX_FAILS = 3;
  let captchaAsking = null; // the item whose status is being asked for

  captchaImage.addEventListener("load", () => {
    captchaLoading = 0;
  });
  captchaImage.addEventListener("error", () => {
    captchaLoading = 0;
  });

  function resetCaptchaView() {
    captchaSeen = false;
    captchaLoading = 0;
    captchaFails = 0;
    captchaImage.hidden = false;
    captchaImage.removeAttribute("src");
    captchaGone.hidden = true;
    if (captchaHint) captchaHint.hidden = false;
    captchaSkip.hidden = false;
    captchaSkip.disabled = false;
    captchaDone.textContent = t("captcha.v3.done", "Done");
  }

  // Opened on a captcha that is already over: say so instead of an empty frame
  function showCaptchaGone() {
    clearInterval(captchaTimer);
    captchaTimer = null;
    captchaSince = null;
    paintCaptchaClock();
    captchaImage.hidden = true;
    captchaImage.removeAttribute("src");
    captchaLoading = 0;
    captchaGone.hidden = false;
    // "click into the picture" no longer applies, nor does "Captcha needed"
    if (captchaHint) captchaHint.hidden = true;
    captchaTitle.textContent = t("captcha.v3.gone_title", "Captcha no longer open");
    captchaSkip.hidden = true;
    captchaDone.textContent = t("captcha.v3.close", "Close");
    const item = captchaItems.find((entry) => entry.id === captchaId);
    if (item && item.captcha_url) {
      goneCaptcha.set(item.id, item.captcha_url);
      refresh();
    }
  }

  function openCaptcha(queueId) {
    clearInterval(captchaTimer);
    captchaTimer = null;
    captchaId = queueId;
    captchaSince = null;
    resetCaptchaView();
    paintCaptchaHead();
    paintCaptchaClock();
    openModal("captchaOverlay");
    tickCaptcha();
    captchaTimer = setInterval(tickCaptcha, 700);
  }

  async function tickCaptcha() {
    if (captchaId == null) return;
    const id = captchaId;
    paintCaptchaHead();
    // one look at a time, or a slow answer counts as several failed ones
    if (captchaAsking === id) return;
    captchaAsking = id;
    let status;
    try {
      status = await apiFetch(`/api/captcha/${id}/status`, {
        timeoutMs: TIMEOUT
      });
    } catch (e) {
      // a dropped poll on a shaky phone connection is no reason to close
      if (captchaId === id && ++captchaFails >= CAPTCHA_MAX_FAILS) closeCaptcha();
      return;
    } finally {
      if (captchaAsking === id) captchaAsking = null;
    }
    if (captchaId !== id) return;
    captchaFails = 0;
    if (!status.active || status.done) {
      // watched it end (solved, timed out, skipped): the viewer has done its job
      if (captchaSeen) closeCaptcha();
      else showCaptchaGone();
      return;
    }
    captchaSeen = true;
    // the picture only once the session is known to be there, never a 404 frame;
    // the next one only after the last arrived, so slow links do not pile up
    if (!captchaLoading || Date.now() - captchaLoading > CAPTCHA_FRAME_STALE_MS) {
      captchaLoading = Date.now();
      captchaImage.src = `/api/captcha/${id}/screenshot?ts=${Date.now()}`;
    }
    if (status.since) captchaSince = status.since;
    paintCaptchaClock();
  }

  function closeCaptcha() {
    clearInterval(captchaTimer);
    captchaTimer = null;
    captchaId = null;
    captchaSince = null;
    closeModal("captchaOverlay");
  }

  captchaOverlay.addEventListener("modal-closed", () => {
    clearInterval(captchaTimer);
    captchaTimer = null;
    captchaId = null;
    captchaSince = null;
  });

  // Done: the backend notices a solved check by itself, so this only closes
  // the viewer and says what happens if the page is not through yet
  captchaDone.addEventListener("click", async () => {
    const id = captchaId;
    const wasGone = !captchaGone.hidden;
    closeCaptcha();
    if (id == null || wasGone) return;
    try {
      const status = await apiFetch(`/api/captcha/${id}/status`, { timeoutMs: TIMEOUT });
      if (status.active && !status.done) {
        showToast(t("captcha.still_open", "The check is still open. The download goes on as soon as it is passed."));
      }
    } catch (e) {
      /* nothing to say */
    }
  });

  // Skip: tells the waiting browser to give up now. The worker parks the
  // episode right away (as if the time had run out) and the queue goes on.
  captchaSkip.addEventListener("click", async () => {
    const id = captchaId;
    if (id == null) return;
    captchaSkip.disabled = true;
    try {
      await apiSend(`/api/captcha/${id}/skip`, "POST", undefined, { timeoutMs: TIMEOUT });
      closeCaptcha();
      showToast(t("captcha.skipped_now", "Skipped. The episode is parked and the queue goes on."));
      refresh();
    } catch (error) {
      captchaSkip.disabled = false;
      if (captchaId !== id) return;
      // 404: the captcha closed in the meantime; anything else may pass
      if (error.status === 404) showCaptchaGone();
      else showToast(error.message);
    }
  });

  // Forward clicks to the real browser, scaled to its viewport size
  captchaImage.addEventListener("click", async (event) => {
    if (captchaId == null) return;
    const rect = captchaImage.getBoundingClientRect();
    const scaleX = captchaImage.naturalWidth / rect.width || 1;
    const scaleY = captchaImage.naturalHeight / rect.height || 1;
    try {
      await apiSend(`/api/captcha/${captchaId}/click`, "POST", {
        x: Math.round((event.clientX - rect.left) * scaleX),
        y: Math.round((event.clientY - rect.top) * scaleY)
      });
    } catch (error) {
      showToast(error.message);
    }
  });

  /* ===== Pause switch, time window, throttle back-off ===== */
  const pauseBox = document.getElementById("queuePause");
  const pauseText = document.getElementById("pauseText");
  const pauseSwitch = document.getElementById("pauseToggleBtn");
  const windowBtn = document.getElementById("windowToggleBtn");
  const windowPanel = document.getElementById("pauseWindow");
  const windowLabel = document.getElementById("windowLabel");
  const windowFrom = document.getElementById("windowFrom");
  const windowTo = document.getElementById("windowTo");
  let windowTouched = false;

  function clock(seconds) {
    const date = new Date(seconds * 1000);
    const time = date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const sameDay = date.toDateString() === new Date().toDateString();
    return sameDay
      ? time
      : `${date.toLocaleDateString([], { weekday: "short" })} ${time}`;
  }

  /* The switch is on whenever downloads are held back, whatever the reason.
     Turning it off is the old "Download now" (lifts every pause for now),
     turning it on is the old "Pause". The line below says why it is on. */
  function paintPause() {
    if (!pauseBox || !pauseState) return;
    pauseBox.hidden = false;
    const blocked = pauseState.blocked;
    let text = "";
    if (!blocked) {
      text = "";
    } else if (blocked.reason === "manual") {
      text = t("queue.pause.manual", "Paused by you");
    } else if (blocked.reason === "disk") {
      text = t("queue.pause.disk", "The disk is full, downloads go on once there is room");
    } else if (blocked.reason === "throttle") {
      text = t("queue.pause.throttle", "The site is throttling, paused until {time}").replace(
        "{time}",
        clock(blocked.until)
      );
    } else {
      text = t("queue.pause.window", "Outside the download window, continues at {time}").replace(
        "{time}",
        clock(blocked.until)
      );
    }
    pauseText.textContent = text;
    pauseText.hidden = !text;
    pauseText.classList.toggle("is-paused", Boolean(blocked));
    pauseBox.classList.toggle("is-paused", Boolean(blocked));
    pauseSwitch.checked = Boolean(blocked);
    pauseSwitch.title = blocked
      ? t("queue.v2.switch_resume", "Switch off to download now")
      : t("queue.v2.switch_pause", "Switch on to pause the queue");
    windowLabel.textContent = pauseState.window
      ? t("queue.v2.window_on", "Downloads {window}", {
          window: pauseState.window.replace("-", "–")
        })
      : t("queue.v2.window_always", "Downloads around the clock");
    // the poll must never overwrite times someone is typing: time inputs
    // only fire "input" once a full value is there, so an open panel or a
    // focused field counts as being edited too
    const editing =
      windowTouched || !windowPanel.hidden || windowPanel.contains(document.activeElement);
    if (!editing) fillWindowInputs();
  }

  function fillWindowInputs() {
    const [from, to] = ((pauseState && pauseState.window) || "-").split("-");
    windowFrom.value = from || "";
    windowTo.value = to || "";
  }

  async function sendPause(body) {
    try {
      pauseState = await apiSend("/api/queue/pause", "POST", body);
      windowTouched = false;
      paintPause();
      refresh();
      return true;
    } catch (error) {
      showToast(error.message);
      paintPause(); // the switch goes back to what is true
      return false;
    }
  }

  function setWindowOpen(open) {
    // opening shows what is saved; closing without saving drops the edit
    if (open && !windowTouched) fillWindowInputs();
    if (!open) windowTouched = false;
    windowPanel.hidden = !open;
    windowBtn.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) windowFrom.focus();
    else paintPause();
  }

  if (pauseBox) {
    pauseSwitch.addEventListener("change", () =>
      sendPause(pauseSwitch.checked ? { paused: true } : { run_now: true })
    );
    [windowFrom, windowTo].forEach((input) =>
      ["input", "change", "keydown"].forEach((type) =>
        input.addEventListener(type, () => {
          windowTouched = true;
        })
      )
    );
    windowBtn.addEventListener("click", () => setWindowOpen(windowPanel.hidden));
    document.addEventListener("click", (event) => {
      if (!windowPanel.hidden && !event.target.closest(".queue-window-wrap")) setWindowOpen(false);
    });
    windowPanel.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        setWindowOpen(false);
        windowBtn.focus();
      }
    });
    document.getElementById("windowSaveBtn").addEventListener("click", async () => {
      if (!windowFrom.value || !windowTo.value || windowFrom.value === windowTo.value) {
        showToast(t("queue.window.invalid", "Pick two different times"));
        return;
      }
      if (await sendPause({ window: `${windowFrom.value}-${windowTo.value}` })) setWindowOpen(false);
    });
    document.getElementById("windowOffBtn").addEventListener("click", async () => {
      if (await sendPause({ window: "" })) setWindowOpen(false);
    });
  }

  /* After "Solve now" the viewer opens as soon as the captcha is there */
  let autoCaptcha = null;
  function openAwaitedCaptcha(items) {
    if (!autoCaptcha) return;
    if (Date.now() > autoCaptcha.until) {
      autoCaptcha = null;
      return;
    }
    const id = autoCaptcha.id;
    const item = items.find((entry) => entry.id === id);
    if (item && !["queued", "running"].includes(item.status)) {
      autoCaptcha = null; // finished without a captcha
    } else if (item && hasLiveCaptcha(item) && captchaId == null) {
      autoCaptcha = null;
      openCaptcha(id);
    } else if (!item && captchaId == null) {
      // not on this page or behind a filter: ask for this one item directly
      apiFetch(`/api/captcha/${id}/status`, { timeoutMs: TIMEOUT })
        .then((status) => {
          if (status.active && !status.done && autoCaptcha && autoCaptcha.id === id) {
            autoCaptcha = null;
            openCaptcha(id);
          }
        })
        .catch(() => {});
    }
  }

  /* A captcha push links to /queue#captcha=<id>: open the viewer right away */
  let captchaLinkDone = false;
  function openCaptchaFromLink(items) {
    if (captchaLinkDone) return;
    const match =
      /^#captcha=(\d+)$/.exec(window.location.hash) ||
      /[?&]captcha=(\d+)(?:&|$)/.exec(window.location.search);
    if (!match) {
      captchaLinkDone = true;
      return;
    }
    captchaLinkDone = true;
    const id = Number(match[1]);
    const rest = new URLSearchParams(window.location.search);
    rest.delete("captcha");
    const query = rest.toString();
    history.replaceState(null, "", window.location.pathname + (query ? `?${query}` : ""));
    const item = items.find((entry) => entry.id === id);
    // the episodes may have been parked since the push was sent
    const waiting = items.find(
      (entry) => isParked(entry) && (entry.id === id || entry.parked_from === id)
    );
    if (item && hasLiveCaptcha(item)) {
      openCaptcha(id);
    } else if (
      waiting &&
      // a link alone never starts a download: ask first
      window.confirm(t("queue.captcha_resume", "Resume the parked download and open its captcha?"))
    ) {
      apiSend(`/api/queue/${waiting.id}/unpark`, "POST")
        .then(() => {
          autoCaptcha = { id: waiting.id, until: Date.now() + 900000 };
          refresh();
        })
        .catch((error) => showToast(error.message));
    } else {
      showToast(t("queue.captcha_gone", "This captcha is no longer open"));
    }
  }

  // Replaces the badge-only refresh from queue-badge.js while this page is up
  window.refreshQueue = refresh;

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refresh();
  });

  renderNotice(`<div class="empty-state">${t("common.loading", "Loading...")}</div>`);
  refresh();
  schedule();
})();
