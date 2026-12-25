/* Requests page: users see their own, admins decide. */
(function () {
  const list = document.getElementById("rqList");
  const count = document.getElementById("rqCount");
  const peopleBox = document.getElementById("rqPeople");
  const quota = document.getElementById("rqQuota");
  const admin = !!window.RQ_ADMIN;
  let status = "pending";
  let paths = null;

  const STATES = {
    pending: ["fa-hourglass-half", "requests.s_pending", "Waiting for approval"],
    approved: ["fa-download", "requests.s_approved", "Approved, loading"],
    available: ["fa-circle-check", "requests.s_available", "Available"],
    declined: ["fa-circle-xmark", "requests.s_declined", "Declined"],
    failed: ["fa-triangle-exclamation", "requests.s_failed", "Download failed"],
    closed: ["fa-box-archive", "requests.s_closed", "Done (queue entry removed)"]
  };

  function when(value) {
    if (!value) return "";
    const d = new Date(String(value).replace(" ", "T") + "Z");
    if (isNaN(d.getTime())) return value;
    return d.toLocaleString(window.UI_LANGUAGE || undefined, {
      day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit"
    });
  }

  function poster(row) {
    const url = window.mfSafeUrl ? window.mfSafeUrl(row.poster || "") : "";
    const initial = esc(((row.title || "?").trim()[0] || "?").toUpperCase());
    return `<div class="rq-poster"><span aria-hidden="true">${initial}</span>${
      url ? `<img loading="lazy" alt="" src="${esc(url)}" referrerpolicy="no-referrer" onerror="this.remove()" />` : ""
    }</div>`;
  }

  function pathSelect(row) {
    if (!paths || !paths.length) return "";
    const current = row.custom_path_id == null ? "" : String(row.custom_path_id);
    const options = [`<option value="">${esc(t("index.default", "Default"))}</option>`]
      .concat(paths.map((p) => `<option value="${esc(p.id)}"${String(p.id) === current ? " selected" : ""}>${esc(p.name)}</option>`))
      .join("");
    return `<select class="form-select" data-path="${esc(row.id)}" aria-label="${esc(t("requests.library", "Library"))}">${options}</select>`;
  }

  function row(r) {
    const s = STATES[r.status] || STATES.pending;
    const safe = window.mfSafeUrl ? window.mfSafeUrl(r.series_url) : "";
    const name = safe
      ? `<a class="rq-name" href="${esc(safe)}" target="_blank" rel="noopener noreferrer">${esc(r.title)}</a>`
      : `<span class="rq-name">${esc(r.title)}</span>`;
    const meta = [
      admin ? `<span><i class="fa-solid fa-user" aria-hidden="true"></i>${esc(r.username || "?")}</span>` : "",
      `<span><i class="fa-solid fa-film" aria-hidden="true"></i>${esc(t("requests.episodes", "{n} episode(s)", { n: r.episodes }))}</span>`,
      `<span><i class="fa-solid fa-language" aria-hidden="true"></i>${esc(r.language || "")}</span>`,
      `<span><i class="fa-regular fa-clock" aria-hidden="true"></i>${esc(when(r.created_at))}</span>`,
      r.decided_by ? `<span><i class="fa-solid fa-user-check" aria-hidden="true"></i>${esc(r.decided_by === "*" ? t("requests.by_itself", "without approval") : r.decided_by)}</span>` : ""
    ].join("");
    let actions = "";
    if (r.status === "pending" && admin) {
      actions = `${pathSelect(r)}
        <button type="button" class="btn btn-primary btn-xs" data-approve="${esc(r.id)}" data-episodes="${esc(r.episodes)}"><i class="fa-solid fa-check" aria-hidden="true"></i> ${esc(t("requests.approve", "Approve"))}</button>
        <button type="button" class="btn btn-ghost btn-xs" data-decline="${esc(r.id)}"><i class="fa-solid fa-xmark" aria-hidden="true"></i> ${esc(t("requests.decline", "Decline"))}</button>`;
    } else if (r.status === "pending") {
      actions = `<button type="button" class="btn btn-ghost btn-xs" data-withdraw="${esc(r.id)}">${esc(t("requests.withdraw", "Withdraw"))}</button>`;
    } else if (admin) {
      actions = `<button type="button" class="btn btn-ghost btn-xs" data-delete="${esc(r.id)}">${esc(t("common.remove", "Remove"))}</button>`;
    }
    return `<article class="rq-row" role="listitem">
      ${poster(r)}
      <div class="rq-main">${name}<div class="rq-meta">${meta}</div>
        ${admin && r.status === "pending" && (r.episode_urls || []).length
          ? `<details class="rq-eps"${r.look ? " open" : ""}><summary>${esc(t("requests.show_episodes", "Show episodes"))}</summary><ul>${r.episode_urls
              .map((u) => `<li>${esc(u)}</li>`)
              .join("")}</ul></details>`
          : ""}
        ${r.reason ? `<div class="rq-reason">${esc(r.reason)}</div>` : ""}</div>
      <div class="rq-side">
        <span class="rq-state rq-s-${esc(r.status)}"><i class="fa-solid ${s[0]}" aria-hidden="true"></i>${esc(t(s[1], s[2]))}</span>
        <div class="rq-actions">${actions}</div>
      </div>
    </article>`;
  }

  async function load() {
    let data;
    try {
      if (admin && paths === null) {
        try {
          paths = (await apiFetch("/api/custom-paths")).paths || [];
        } catch (e) {
          paths = [];
        }
      }
      data = await apiFetch(`/api/requests${status ? `?status=${encodeURIComponent(status)}` : ""}`);
    } catch (error) {
      list.innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
      return;
    }
    const rows = data.requests || [];
    count.textContent = rows.length ? `(${rows.length})` : "";
    quota.textContent = !admin && data.limit
      ? t("requests.quota", "{used} of {limit} requests in the last 7 days", { used: data.used, limit: data.limit })
      : "";
    const people = data.people || [];
    peopleBox.hidden = !people.length;
    peopleBox.innerHTML = `<span>${esc(t("requests.people", "Last 7 days"))}</span>` + people.map((p) =>
      `<span class="rq-person"><b>${esc(p.username || "?")}</b> ${esc(t("requests.person", "{requests} request(s), {episodes} episode(s)", p))}</span>`).join("");
    list.innerHTML = rows.length
      ? rows.map(row).join("")
      : `<div class="empty-state"><i class="fa-solid fa-inbox" aria-hidden="true"></i><p>${esc(
          status === "pending"
            ? t("requests.empty_open", "No open requests.")
            : t("requests.empty", "Nothing here.")
        )}</p></div>`;
    if (window.refreshRequestBadge) window.refreshRequestBadge();
  }

  async function act(button, path, method, body, done) {
    button.disabled = true;
    try {
      await apiSend(path, method, body);
      if (done) showToast(done);
      await load();
    } catch (error) {
      showToast(error.message);
      button.disabled = false;
      if (method === "POST") load(); // it may look different by now
    }
  }

  list.addEventListener("click", (event) => {
    const b = event.target.closest("button");
    if (!b) return;
    if (b.dataset.approve) {
      const select = list.querySelector(`select[data-path="${CSS.escape(b.dataset.approve)}"]`);
      const body = select ? { custom_path_id: select.value === "" ? null : Number(select.value) } : {};
      body.episodes = Number(b.dataset.episodes);
      act(b, `/api/requests/${b.dataset.approve}/approve`, "POST", body, t("requests.approved", "Approved, it is in the queue now"));
    } else if (b.dataset.decline) {
      const reason = window.prompt(t("requests.reason", "Reason for the user (optional):"), "");
      if (reason === null) return;
      act(b, `/api/requests/${b.dataset.decline}/decline`, "POST", { reason }, t("requests.declined", "Declined"));
    } else if (b.dataset.withdraw) {
      if (!window.confirm(t("requests.withdraw_confirm", "Withdraw this request?"))) return;
      act(b, `/api/requests/${b.dataset.withdraw}`, "DELETE", null, t("requests.withdrawn", "Withdrawn"));
    } else if (b.dataset.delete) {
      act(b, `/api/requests/${b.dataset.delete}?any=1`, "DELETE", null, null);
    }
  });

  document.querySelectorAll(".rq-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll(".rq-chip").forEach((c) => {
        c.classList.toggle("is-active", c === chip);
        c.setAttribute("aria-selected", c === chip ? "true" : "false");
      });
      status = chip.dataset.status;
      load();
    });
  });

  load();
  setInterval(() => {
    if (!document.hidden) load();
  }, 30000);
})();
