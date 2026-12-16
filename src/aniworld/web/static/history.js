// Homelab: download history and statistics page.
(function () {
  "use strict";
  const el = (id) => document.getElementById(id);
  const PAGE = 50;
  let offset = 0;
  let items = [];
  let searchTimer = null;

  const STATUS_CLASS = {
    ok: "status-completed",
    present: "status-cancelled",
    retry: "status-queued",
    failed: "status-failed"
  };

  function statusLabel(status) {
    return t("history.status." + status, status);
  }

  function when(iso) {
    if (!iso) return "";
    const d = new Date(iso.replace(" ", "T") + "Z");
    if (isNaN(d)) return iso;
    return d.toLocaleString(document.documentElement.lang || undefined, {
      day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"
    });
  }

  function duration(seconds) {
    if (!seconds) return "";
    const s = Math.round(seconds);
    return s >= 60 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")} min` : `${s} s`;
  }

  function renderStats(data) {
    const weekly = data.weekly || [];
    const week = data.this_week || { episodes: 0, bytes: 0 };
    el("statWeek").textContent = week.episodes
      ? t("history.n_episodes", "{n} episodes", { n: week.episodes }) + " · " + formatSize(week.bytes)
      : "0";
    const total = data.total || {};
    el("statTotal").textContent =
      t("history.n_episodes", "{n} episodes", { n: total.episodes || 0 }) + " · " + formatSize(total.bytes || 0);
    el("statFailed").textContent = String(total.failed_30d || 0);
    const hevc = data.hevc;
    el("statHevc").textContent = hevc
      ? `${(hevc.saved_mb / 1024).toFixed(1)} GB · ${t("history.n_files", "{n} files", { n: hevc.files })}`
      : "-";

    const max = Math.max(1, ...weekly.map((w) => w.bytes || 0));
    el("histWeekly").innerHTML = weekly.length
      ? weekly
        .map((w) => {
          const pct = Math.max(2, Math.round((100 * (w.bytes || 0)) / max));
          const day = new Date(w.first_day + "T00:00:00").toLocaleDateString(
            document.documentElement.lang || undefined, { day: "2-digit", month: "2-digit" });
          return `<div class="hist-bar-row">
            <span class="hist-bar-label">${esc(day)}</span>
            <span class="hist-bar"><span style="width:${pct}%"></span></span>
            <span class="hist-bar-value">${w.episodes} · ${formatSize(w.bytes)}</span>
          </div>`;
        })
        .join("")
      : `<div class="empty-state">${t("history.empty_stats", "No downloads recorded yet.")}</div>`;

    const hosters = data.hosters || [];
    el("histHosters").innerHTML = hosters.length
      ? `<table class="hist-table"><thead><tr>
          <th>${t("history.hoster", "Hoster")}</th>
          <th>${t("history.ok", "Loaded")}</th>
          <th>${t("history.failed", "Failed tries")}</th>
          <th>${t("history.rate", "Success")}</th>
          <th>${t("history.speed", "Avg. speed")}</th>
        </tr></thead><tbody>${hosters
          .map((h) => `<tr>
            <td>${esc(h.hoster)}</td><td>${h.ok || 0}</td><td>${h.failed || 0}</td>
            <td>${h.rate == null ? "-" : h.rate + " %"}</td>
            <td>${h.mbit == null ? "-" : h.mbit + " Mbit/s"}</td></tr>`)
          .join("")}</tbody></table>`
      : `<div class="empty-state">${t("history.empty_stats", "No downloads recorded yet.")}</div>`;
  }

  function renderList(total) {
    el("histList").innerHTML = items.length
      ? items
        .map((r) => {
          const bits = [r.language, r.hoster, r.size ? formatSize(r.size) : "", duration(r.seconds)]
            .filter(Boolean)
            .map(esc)
            .join(" · ");
          const err = r.error ? `<div class="hist-error">${esc(r.error)}</div>` : "";
          return `<div class="sync-row hist-row">
            <div class="sync-row-main">
              <span class="sync-row-title">${esc(r.title)} <strong>${esc(r.label)}</strong></span>
              <span class="sync-row-detail">${esc(when(r.finished_at))}${bits ? " · " + bits : ""}</span>
              ${err}
            </div>
            <span class="status-pill ${STATUS_CLASS[r.status] || "status-queued"}">${esc(statusLabel(r.status))}</span>
          </div>`;
        })
        .join("")
      : `<div class="empty-state">${t("history.empty", "Nothing here yet. New downloads show up as they finish.")}</div>`;
    el("histMore").hidden = items.length >= total;
  }

  async function loadList(reset) {
    if (reset) {
      offset = 0;
      items = [];
    }
    const params = new URLSearchParams({
      limit: PAGE,
      offset,
      search: el("histSearch").value.trim(),
      status: el("histStatus").value
    });
    try {
      const data = await apiFetch("/api/history?" + params);
      items = items.concat(data.items || []);
      offset = items.length;
      renderList(data.total || 0);
    } catch (error) {
      el("histList").innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    }
  }

  async function loadStats() {
    try {
      renderStats(await apiFetch("/api/history/stats?weeks=8"));
    } catch (error) {
      el("histWeekly").innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    }
  }

  el("histSearch").addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => loadList(true), 300);
  });
  el("histStatus").addEventListener("change", () => loadList(true));
  el("histMore").addEventListener("click", () => loadList(false));

  loadStats();
  loadList(true);
})();
