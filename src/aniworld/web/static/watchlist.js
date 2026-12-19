/* Homelab: the watch list page, series waiting for the German dub. */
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
