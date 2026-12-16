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

  function metaLine(item) {
    const counter = t("queue.episode_of", "Episode {current} of {total}", {
      current: Math.min((item.current_episode || 0) + 1, item.total_episodes),
      total: item.total_episodes
    });
    return [
      item.language,
      item.provider,
      ACTIVE.includes(item.status) ? counter : null,
      durationLabel(item)
    ]
      .filter(Boolean)
      .join(" | ");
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

  /* Homelab: Ursache und nächster Schritt statt nur Rohtext (nach MediaForge,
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
    hoster_dead: ["Hoster has no video", "Retry with another hoster."],
    hoster_maintenance: ["Hoster in maintenance", "Retry later."],
    not_implemented: ["Hoster not supported", "Pick another hoster."],
    episode_missing: ["Episode not online", "Nothing to do until the site adds it."],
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

  function renderActions(item) {
    const buttons = [];
    if (isParked(item)) {
      const hint = t("queue.unpark_hint", "Starts it now and opens the captcha");
      buttons.push(
        `<button class="btn btn-ghost" data-action="unpark" data-id="${item.id}" title="${esc(hint)}">${ICON.parked} ${esc(t("queue.unpark", "Solve now"))}</button>`
      );
    }
    if (item.status === "queued" && !isParked(item) && reorderable()) {
      buttons.push(
        `<button class="icon-btn" data-action="move" data-direction="up" data-id="${item.id}" title="Up">&uarr;</button>`,
        `<button class="icon-btn" data-action="move" data-direction="down" data-id="${item.id}" title="Down">&darr;</button>`
      );
    }
    if (ACTIVE.includes(item.status)) {
      const stopping = isStopping(item);
      const label = stopping
        ? t("queue.force_cancel", "Force cancel")
        : t("common.cancel", "Cancel");
      buttons.push(
        `<button class="icon-btn${stopping ? " icon-btn-danger" : ""}"
          data-action="${stopping ? "force" : "cancel"}" data-id="${item.id}"
          title="${label}" aria-label="${label}">&times;</button>`
      );
    } else {
      if (errorCount(item) && (isPartial(item) || item.status === "failed")) {
        const label = t("queue.resume_failed", "Download the {n} failed episodes again").replace(
          "{n}",
          errorCount(item)
        );
        buttons.push(
          `<button class="btn btn-ghost" data-action="resume" data-id="${item.id}" title="${esc(label)}">&#8635; ${esc(t("queue.resume_short", "Retry failed"))}</button>`
        );
      }
      if ((item.status === "failed" && !errorCount(item)) || item.status === "cancelled") {
        buttons.push(
          `<button class="icon-btn" data-action="retry" data-id="${item.id}" title="${t("common.retry", "Retry")}">&#8635;</button>`
        );
      }
      buttons.push(
        `<button class="icon-btn" data-action="remove" data-id="${item.id}" title="${t("common.remove", "Remove")}">&times;</button>`
      );
    }
    return buttons.join("");
  }

  function renderItem(item, ffmpeg) {
    const percent = progressPercent(item, ffmpeg);
    const meta = metaLine(item);

    const captchaBtn =
      item.status === "running" && item.captcha_url
        ? `<button class="btn btn-ghost" data-action="captcha" data-id="${item.id}">${t("queue.solve_captcha", "Solve captcha")}</button>`
        : "";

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
        ? t("queue.status.parked", "Waiting for captcha")
        : isPartial(item)
        ? t("queue.status.partial", "{ok} of {total}, {failed} failed")
            .replace("{ok}", Math.max(0, (item.total_episodes || 0) - errorCount(item)))
            .replace("{total}", item.total_episodes || 0)
            .replace("{failed}", errorCount(item))
        : item.status === "running" && pauseState && pauseState.blocked
          ? t("queue.status.paused", "Paused")
          : statusLabel(item.status);

    const hero = item.status === "running";
    const poster = hero
      ? `<img class="queue-hero-poster" alt="" data-series="${esc(item.series_url || "")}" hidden />`
      : "";
    return `
      <div class="queue-item${hero ? " queue-hero" : ""}" data-item="${item.id}">
        ${poster}
        <div class="queue-item-body">
        <div class="queue-item-head">
          <div>
            <div class="queue-item-title">${esc(item.title)}</div>
            <div class="queue-item-meta">${esc(meta)}</div>
          </div>
          <div class="queue-item-actions">
            <span class="status-pill ${pill}">${esc(label)}</span>
            ${renderActions(item)}
          </div>
        </div>
        <div class="progress-track"><div class="progress-fill" data-percent="${percent}" style="width:${percent}%"></div></div>
        <div class="progress-stats"${item.status === "running" ? "" : " hidden"}>
          <span data-progress-percent>${percent}%</span>
          <span data-progress-speed>${esc(speedLabel(item, ffmpeg))}</span>
        </div>
        ${captchaBtn ? `<div class="action-row">${captchaBtn}</div>` : ""}
        ${isParked(item) ? `<p class="queue-parked-note">${esc(t("queue.parked_note", "Nobody solved the captcha in time. These episodes wait here while other downloads go on."))}</p>` : ""}
        ${renderErrors(item)}
        </div>
      </div>`;
  }

  /* Poster für die große Karte: einmal pro Serie geholt (Server cacht ohnehin). */
  const posters = new Map();
  async function fillPoster(node) {
    const img = node.querySelector(".queue-hero-poster");
    if (!img || !img.dataset.series) return;
    const url = img.dataset.series;
    if (!posters.has(url)) {
      posters.set(
        url,
        apiFetch(`/api/series?url=${encodeURIComponent(url)}`, { timeoutMs: 15000 })
          .then((data) => data.poster_url || "")
          .catch(() => "")
      );
    }
    const src = await posters.get(url);
    if (src && img.isConnected) {
      img.src = src;
      img.hidden = false;
    }
  }

  /* Gruppen in der normalen Ansicht: was läuft, was wartet, was Hilfe braucht. */
  const GROUPS = {
    running: ["queue.group.running", "Downloading now"],
    queued: ["queue.group.queued", "Waiting"],
    failed: ["queue.group.failed", "Needs attention"],
    done: ["queue.group.done", "Finished"]
  };

  function errorCount(item) {
    try {
      const errors = JSON.parse(item.errors || "[]");
      return Array.isArray(errors) ? errors.length : 0;
    } catch (e) {
      return 0;
    }
  }

  /* Homelab icons (drawn for this build), inline so they take the text colour */
  const ICON = {
    parked:
      '<svg class="mf-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 4h5.2a2.8 2.8 0 1 1 5.6 0H20v5.2a2.8 2.8 0 1 0 0 5.6V20h-5.2a2.8 2.8 0 1 1-5.6 0H4v-5.2a2.8 2.8 0 1 0 0-5.6V4Z"/></svg>'
  };

  /* Homelab: episodes whose captcha nobody solved wait here, the queue goes on */
  function isParked(item) {
    return item.status === "queued" && Boolean(item.parked);
  }

  /* Homelab: "completed" with failed episodes still needs a hand */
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

  function groupHeader(key) {
    const [k, fallback] = GROUPS[key];
    return `<div class="queue-group-head" data-item="g-${key}">${esc(t(k, fallback))}</div>`;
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
      isStopping(item),
      item.errors,
      item.captcha_url || "",
      item.total_episodes,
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
  }

  function paint(node, item, ffmpeg) {
    if (node.dataset.structure !== structure(item)) {
      // trimmed, the markup is indented and would leave text nodes behind
      node.outerHTML = renderItem(item, ffmpeg).trim();
      return list.querySelector(`[data-item="${item.id}"]`);
    }
    const percent = progressPercent(item, ffmpeg);
    node.querySelector(".queue-item-meta").textContent = metaLine(item);
    setProgress(node, percent);
    setStats(node, item, ffmpeg, percent);
    return node;
  }

  function renderNotice(markup) {
    list.innerHTML = markup;
  }

  function render(items, ffmpeg) {
    if (!items.length) {
      const message =
        state.status || state.q
          ? t("queue.no_matches", "Nothing here matches that filter.")
          : t("queue.empty", "The download queue is empty.");
      const art =
        state.status || state.q
          ? ""
          : '<img class="empty-art" src="/static/mf/icons/empty-queue.svg" alt="" />';
      renderNotice(`<div class="empty-state">${art}<p>${message}</p></div>`);
      return;
    }

    if (list.querySelector(".empty-state, .queue-error")) list.innerHTML = "";

    const wanted = new Set();
    const grouped = state.sort === "smart" && !state.status && !state.q;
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
      render(data.items || [], data.ffmpeg_progress || {});
      paintControls(data.counts);
      paintPause();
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
    const button = event.target.closest("[data-action]");
    if (!button) return;
    const id = button.dataset.id;
    const action = button.dataset.action;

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
        await apiSend(`/api/queue/${id}/move`, "POST", {
          direction: button.dataset.direction
        });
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
  });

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
  let captchaId = null;
  let captchaTimer = null;

  function openCaptcha(queueId) {
    captchaId = queueId;
    openModal("captchaOverlay");
    tickCaptcha();
    captchaTimer = setInterval(tickCaptcha, 700);
  }

  async function tickCaptcha() {
    if (captchaId == null) return;
    captchaImage.src = `/api/captcha/${captchaId}/screenshot?ts=${Date.now()}`;
    try {
      const status = await apiFetch(`/api/captcha/${captchaId}/status`, {
        timeoutMs: TIMEOUT
      });
      if (!status.active || status.done) closeCaptcha();
    } catch (e) {
      closeCaptcha();
    }
  }

  function closeCaptcha() {
    clearInterval(captchaTimer);
    captchaTimer = null;
    captchaId = null;
    closeModal("captchaOverlay");
  }

  captchaOverlay.addEventListener("modal-closed", () => {
    clearInterval(captchaTimer);
    captchaTimer = null;
    captchaId = null;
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

  /* ===== Homelab: pause button, time window, throttle back-off ===== */
  const pauseBox = document.getElementById("queuePause");
  const pauseText = document.getElementById("pauseText");
  const pauseToggleBtn = document.getElementById("pauseToggleBtn");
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

  function paintPause() {
    if (!pauseBox || !pauseState) return;
    pauseBox.hidden = false;
    const blocked = pauseState.blocked;
    let text = "";
    if (!blocked) {
      text = pauseState.window
        ? t("queue.pause.window_open", "Downloads run, window {window}").replace(
            "{window}",
            pauseState.window.replace("-", "–")
          )
        : t("queue.pause.running", "Downloads run");
    } else if (blocked.reason === "manual") {
      text = t("queue.pause.manual", "Paused by you");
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
    pauseBox.classList.toggle("is-paused", Boolean(blocked));
    pauseToggleBtn.textContent = blocked
      ? t("queue.pause.resume", "Download now")
      : t("queue.pause.pause", "Pause");
    pauseToggleBtn.dataset.mode = blocked ? "run" : "pause";
    if (!windowTouched) {
      const [from, to] = (pauseState.window || "-").split("-");
      windowFrom.value = from || "";
      windowTo.value = to || "";
    }
  }

  async function sendPause(body) {
    try {
      pauseState = await apiSend("/api/queue/pause", "POST", body);
      windowTouched = false;
      paintPause();
      refresh();
    } catch (error) {
      showToast(error.message);
    }
  }

  if (pauseBox) {
    pauseToggleBtn.addEventListener("click", () =>
      sendPause(pauseToggleBtn.dataset.mode === "run" ? { run_now: true } : { paused: true })
    );
    [windowFrom, windowTo].forEach((input) =>
      input.addEventListener("input", () => {
        windowTouched = true;
      })
    );
    document.getElementById("windowSaveBtn").addEventListener("click", () => {
      if (!windowFrom.value || !windowTo.value || windowFrom.value === windowTo.value) {
        showToast(t("queue.window.invalid", "Pick two different times"));
        return;
      }
      sendPause({ window: `${windowFrom.value}-${windowTo.value}` });
    });
    document.getElementById("windowOffBtn").addEventListener("click", () => sendPause({ window: "" }));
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
    } else if (item && item.status === "running" && item.captcha_url && captchaId == null) {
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
    const match = /^#captcha=(\d+)$/.exec(window.location.hash);
    if (!match) {
      captchaLinkDone = true;
      return;
    }
    captchaLinkDone = true;
    const id = Number(match[1]);
    history.replaceState(null, "", window.location.pathname + window.location.search);
    const item = items.find((entry) => entry.id === id);
    // the episodes may have been parked since the push was sent
    const waiting = items.find(
      (entry) => isParked(entry) && (entry.id === id || entry.parked_from === id)
    );
    if (item && item.status === "running" && item.captcha_url) {
      openCaptcha(id);
    } else if (waiting) {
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
