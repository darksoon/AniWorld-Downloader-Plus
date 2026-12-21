/* The watch list page, series waiting for the German dub. */
(function () {
  const grid = document.getElementById("wlGrid");
  const count = document.getElementById("wlCount");
  const last = document.getElementById("wlLast");
  const checkBtn = document.getElementById("wlCheck");
  let pollTimer = null;

  function when(value) {
    if (!value) return "";
    const d = new Date(String(value).replace(" ", "T") + "Z");
    if (isNaN(d.getTime())) return value;
    return d.toLocaleString(window.UI_LANGUAGE || undefined, {
      day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"
    });
  }

  function state(row) {
    if (row.last_error) return { cls: "bad", icon: "fa-circle-exclamation", text: t("watchlist.s_error", "Check failed") };
    if (row.found_at) {
      return {
        cls: "ok",
        icon: "fa-circle-check",
        text: t("watchlist.s_found", "Out in German · {n} queued", { n: row.queued_count })
      };
    }
    if (row.checked_at) return { cls: "wait", icon: "fa-hourglass-half", text: t("watchlist.s_waiting", "Waiting for German") };
    return { cls: "wait", icon: "fa-clock", text: t("watchlist.s_pending", "Not checked yet") };
  }

  function card(row) {
    const s = state(row);
    const title = row.title || row.series_url;
    const initial = esc((title.trim()[0] || "?").toUpperCase());
    const poster = row.poster_url
      ? `<img loading="lazy" alt="" src="${esc(row.poster_url)}" referrerpolicy="no-referrer" onerror="this.remove()" />`
      : "";
    const checked = row.checked_at
      ? t("watchlist.checked_at", "checked {when}", { when: when(row.checked_at) })
      : "";
    return `<article class="wl-card" role="listitem">
      <a class="wl-poster" href="${esc(row.series_url)}" target="_blank" rel="noopener noreferrer" title="${esc(title)}">
        <span class="wl-initial" aria-hidden="true">${initial}</span>${poster}
      </a>
      <div class="wl-body">
        <a class="wl-name" href="${esc(row.series_url)}" target="_blank" rel="noopener noreferrer">${esc(title)}</a>
        <span class="wl-state wl-${s.cls}" title="${esc(row.last_error || "")}"><i class="fa-solid ${s.icon}" aria-hidden="true"></i>${esc(s.text)}</span>
        <span class="wl-meta">${esc(checked)}</span>
        <button type="button" class="btn btn-ghost btn-xs wl-remove" data-remove="${esc(row.id)}" data-title="${esc(title)}">
          <i class="fa-solid fa-star-half-stroke" aria-hidden="true"></i> ${esc(t("watchlist.remove", "Remove"))}</button>
      </div>
    </article>`;
  }

  async function load() {
    let data;
    try {
      data = await apiFetch("/api/watchlist");
    } catch (error) {
      grid.innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
      return;
    }
    const rows = data.entries || [];
    count.textContent = rows.length ? `(${rows.length})` : "";
    last.textContent = data.last_run ? t("watchlist.last_run", "Last check {when}", { when: when(data.last_run) }) : "";
    checkBtn.disabled = Boolean(data.running);
    clearTimeout(pollTimer);
    if (data.running) pollTimer = setTimeout(load, 4000); // follow a running check
    if (!rows.length) {
      grid.innerHTML = `<div class="empty-state wl-empty"><i class="fa-regular fa-star" aria-hidden="true"></i>
        <p>${esc(t("watchlist.empty", "Nothing on the watch list yet."))}</p></div>`;
      return;
    }
    // waiting ones first, those already out after
    rows.sort((a, b) => (a.found_at ? 1 : 0) - (b.found_at ? 1 : 0) ||
      String(a.title).localeCompare(String(b.title), undefined, { sensitivity: "base" }));
    grid.innerHTML = rows.map(card).join("");
  }

  grid.addEventListener("click", async (event) => {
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

/* Better versions: films below HD, subtitled episodes whose dub is out. */
(function () {
  const list = document.getElementById("upList");
  if (!list) return;
  const count = document.getElementById("upCount");
  const last = document.getElementById("upLast");
  const checkBtn = document.getElementById("upCheck");
  const clearBtn = document.getElementById("upClear");
  let pollTimer = null;

  function when(value) {
    if (!value) return "";
    const d = new Date(String(value).replace(" ", "T") + "Z");
    if (isNaN(d.getTime())) return value;
    return d.toLocaleString(window.UI_LANGUAGE || undefined, {
      day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"
    });
  }

  const STATES = {
    watching: ["wait", "fa-hourglass-half", "upgrades.s_watching", "Waiting for a better copy"],
    available: ["ok", "fa-circle-up", "upgrades.s_available", "Better copy is out"],
    queued: ["run", "fa-arrows-rotate", "upgrades.s_queued", "Being swapped"],
    done: ["ok", "fa-circle-check", "upgrades.s_done", "Swapped"],
    failed: ["bad", "fa-circle-exclamation", "upgrades.s_failed", "Swap failed, old file kept"],
    dismissed: ["muted", "fa-eye-slash", "upgrades.s_dismissed", "Not watched"]
  };

  function fileName(path) {
    return String(path || "").split("/").pop();
  }

  function row(entry) {
    const [cls, icon, key, fallback] = STATES[entry.status] || STATES.watching;
    const film = entry.kind === "quality";
    const kindText = film ? t("upgrades.k_film", "Film") : t("upgrades.k_dub", "Dub");
    const from = entry.label || "?";
    const to = entry.new_label || (film ? "HD" : "German Dub");
    const change = `${esc(from)} <i class="fa-solid fa-arrow-right" aria-hidden="true"></i> ${esc(to)}`;
    const actions = [];
    if (entry.status === "available" || entry.status === "failed") {
      actions.push(`<button type="button" class="btn btn-primary btn-xs" data-swap="${esc(entry.id)}">
        <i class="fa-solid fa-right-left" aria-hidden="true"></i> ${esc(t("upgrades.swap", "Swap now"))}</button>`);
    }
    if (entry.status === "watching" || entry.status === "available" || entry.status === "failed") {
      actions.push(`<button type="button" class="btn btn-ghost btn-xs" data-dismiss="${esc(entry.id)}">
        ${esc(t("upgrades.dismiss", "Ignore"))}</button>`);
    }
    const checked = entry.checked_at ? t("watchlist.checked_at", "checked {when}", { when: when(entry.checked_at) }) : "";
    return `<article class="up-row" role="listitem">
      <span class="up-kind up-kind-${film ? "film" : "dub"}"><i class="fa-solid ${film ? "fa-film" : "fa-microphone"}" aria-hidden="true"></i> ${esc(kindText)}</span>
      <div class="up-main">
        <span class="up-name" title="${esc(entry.path)}">${esc(entry.title || fileName(entry.path))}</span>
        <span class="up-file">${esc(film ? "" : fileName(entry.path))}</span>
      </div>
      <span class="up-change">${change}</span>
      <span class="wl-state wl-${cls}" title="${esc(entry.last_error || "")}"><i class="fa-solid ${icon}" aria-hidden="true"></i>${esc(t(key, fallback))}</span>
      <span class="wl-meta">${esc(checked)}</span>
      <span class="up-actions">${actions.join("")}</span>
    </article>`;
  }

  async function load() {
    let data;
    try {
      data = await apiFetch("/api/upgrades");
    } catch (error) {
      list.innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
      return;
    }
    const rows = data.entries || [];
    const open = rows.filter((r) => ["watching", "available", "queued"].includes(r.status));
    count.textContent = open.length ? `(${open.length})` : "";
    last.textContent = data.last_run ? t("watchlist.last_run", "Last check {when}", { when: when(data.last_run) }) : "";
    checkBtn.disabled = Boolean(data.running);
    clearBtn.hidden = !rows.some((r) => ["done", "failed", "dismissed"].includes(r.status));
    clearTimeout(pollTimer);
    if (data.running || rows.some((r) => r.status === "queued")) pollTimer = setTimeout(load, 5000);
    if (!rows.length) {
      list.innerHTML = `<div class="empty-state wl-empty"><i class="fa-solid fa-arrow-up-right-dots" aria-hidden="true"></i>
        <p>${esc(t("upgrades.empty", "Nothing to watch: every film is in HD and no subtitled episode waits for its dub."))}</p></div>`;
      return;
    }
    const order = { available: 0, queued: 1, failed: 2, watching: 3, done: 4, dismissed: 5 };
    rows.sort((a, b) => (order[a.status] ?? 9) - (order[b.status] ?? 9) ||
      String(a.title).localeCompare(String(b.title), undefined, { sensitivity: "base" }));
    list.innerHTML = rows.map(row).join("");
  }

  list.addEventListener("click", async (event) => {
    const swap = event.target.closest("[data-swap]");
    const dismiss = event.target.closest("[data-dismiss]");
    const btn = swap || dismiss;
    if (!btn) return;
    btn.disabled = true;
    try {
      if (swap) {
        await apiSend(`/api/upgrades/${swap.dataset.swap}/swap`, "POST", {});
        showToast(t("upgrades.swap_started", "Queued; the old file stays until the new one plays"));
      } else {
        await apiSend(`/api/upgrades/${dismiss.dataset.dismiss}/dismiss`, "POST", {});
      }
    } catch (error) {
      showToast(error.message);
    }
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

  clearBtn.addEventListener("click", async () => {
    try {
      await apiSend("/api/upgrades/finished", "DELETE");
    } catch (error) {
      showToast(error.message);
    }
    load();
  });

  load();
})();
