/* The release calendar: what comes out when on aniworld.to and s.to. */
(function () {
  const list = document.getElementById("calList");
  const days = document.getElementById("calDays");
  const note = document.getElementById("calNote");
  const lang = document.getElementById("calLang");
  const site = document.getElementById("calSite");
  const scopes = [...document.querySelectorAll("[data-scope]")];
  const KEY = "calendarView";
  const SITE_NAMES = { aniworld: "AniWorld", sto: "SerienStream" };
  const FLAGS = {
    "German Dub": ["de"],
    "German Sub": ["jp", "de"],
    "English Dub": ["gb"],
    "English Sub": ["jp", "gb"]
  };

  let data = { items: [], failed: [], today: "" };
  let view = { scope: "", lang: "", site: "", day: "" };
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || "{}");
    ["scope", "lang", "site"].forEach((name) => {
      if (typeof saved[name] === "string") view[name] = saved[name];
    });
  } catch (error) {
    /* a blocked storage only loses the filter */
  }

  function save() {
    try {
      localStorage.setItem(KEY, JSON.stringify({ scope: view.scope, lang: view.lang, site: view.site }));
    } catch (error) {
      /* see above */
    }
  }

  const own = (item) => item.mine || item.watched;
  const at = (day) => new Date(day + "T12:00:00");
  const format = (day, options) => at(day).toLocaleDateString(window.UI_LANGUAGE || undefined, options);

  function dayName(day) {
    const gap = Math.round((at(day) - at(data.today)) / 86400000);
    if (gap === 0) return t("calendar.today", "Today");
    if (gap === 1) return t("calendar.tomorrow", "Tomorrow");
    if (gap === -1) return t("calendar.yesterday", "Yesterday");
    return format(day, { weekday: "long" });
  }

  function languageName(name) {
    return {
      "German Dub": t("calendar.german_dub", "German dub"),
      "German Sub": t("calendar.german_sub", "German subtitles"),
      "English Dub": t("calendar.english_dub", "English dub"),
      "English Sub": t("calendar.english_sub", "English subtitles")
    }[name] || name;
  }

  function matches(item) {
    if (view.site && item.site !== view.site) return false;
    if (view.lang && !item.tracks.some((track) => track.language.startsWith(view.lang))) return false;
    return true;
  }

  function track(entry, item) {
    const name = languageName(entry.language);
    const state = entry.released
      ? t("calendar.out", "out")
      : item.date < data.today
        ? t("calendar.late", "delayed")
        : t("calendar.expected", "expected");
    const flags = (FLAGS[entry.language] || [])
      .map((flag) => `<img src="/static/flags/${flag}.svg" alt="" width="18" height="13" />`)
      .join("");
    const label = `${name}: ${state}${entry.time ? ", " + entry.time : ""}`;
    return `<span class="cal-track${entry.released ? " is-out" : ""}" title="${esc(label)}">${flags}<span class="cal-vh">${esc(label)}</span></span>`;
  }

  function badge(item) {
    if (item.status === "have") return ["ok", "fa-check", t("calendar.have", "In your library")];
    if (item.status === "missing") return ["bad", "fa-download", t("calendar.missing", "Not loaded yet")];
    if (item.status === "coming") return ["wait", "fa-clock", t("calendar.coming", "Coming")];
    if (item.watched) return ["wait", "fa-star", t("calendar.watched", "On your watch list")];
    return null;
  }

  function row(item) {
    const href = item.mine
      ? `/series?folder=${encodeURIComponent(item.folder)}&where=${encodeURIComponent(item.where || "")}`
      : `/?q=${encodeURIComponent(item.title)}&site=${encodeURIComponent(item.site)}`;
    const mark = badge(item);
    const late = item.date < data.today && !item.tracks.some((entry) => entry.released);
    const number = `S${String(item.season).padStart(2, "0")}E${String(item.episode).padStart(2, "0")}`;
    const cover = item.cover ? `<img src="${esc(item.cover)}" alt="" loading="lazy" onerror="this.remove()" />` : "";
    return `<li><a class="cal-row${own(item) ? " is-mine" : ""}" href="${esc(href)}">
      <span class="cal-time">${esc(item.time || "")}</span>
      <span class="cal-cover">${cover}</span>
      <span class="cal-main">
        <span class="cal-name">${esc(item.title)}</span>
        <span class="cal-meta">${item.time ? `<span class="cal-clock">${esc(item.time)} · </span>` : ""}${number} · ${esc(SITE_NAMES[item.site] || item.site)}${late ? ` · <em>${esc(t("calendar.late", "delayed"))}</em>` : ""}</span>
        ${mark ? `<span class="cal-badge cal-${mark[0]}"><i class="fa-solid ${mark[1]}" aria-hidden="true"></i>${esc(mark[2])}</span>` : ""}
      </span>
      <span class="cal-tracks">${item.tracks.map((entry) => track(entry, item)).join("")}</span>
    </a></li>`;
  }

  function render(jump) {
    const found = data.items.filter(matches);
    const mine = found.filter(own);
    document.getElementById("calMine").textContent = mine.length;
    document.getElementById("calAll").textContent = found.length;
    scopes.forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.scope === view.scope)));
    const shown = view.scope === "mine" ? mine : found;

    const byDay = {};
    data.items.forEach((item) => (byDay[item.date] = []));
    if (data.today) byDay[data.today] = byDay[data.today] || [];
    shown.forEach((item) => byDay[item.date].push(item));
    const all = Object.keys(byDay).sort();
    if (!all.includes(view.day)) view.day = all.includes(data.today) ? data.today : all[0] || "";

    days.innerHTML = all
      .map((day) => {
        const n = byDay[day].length;
        return `<button type="button" class="cal-day${day === data.today ? " is-today" : ""}${n ? "" : " is-empty"}" data-day="${day}" aria-pressed="${day === view.day}">
          <span>${esc(day === data.today ? t("calendar.today", "Today") : format(day, { weekday: "short" }))}</span>
          <strong>${esc(format(day, { day: "numeric" }))}</strong><small>${n || "–"}</small></button>`;
      })
      .join("");

    note.hidden = !data.failed.length;
    note.textContent = data.failed.length
      ? t("calendar.failed", "{sites} did not answer. The list may be old or incomplete.", {
          sites: data.failed.map((name) => SITE_NAMES[name] || name).join(", ")
        })
      : "";

    // From the chosen day on; a click on an earlier day shows that one too
    const visible = all.filter((day) => day >= view.day && byDay[day].length);
    list.innerHTML = visible.length
      ? visible
          .map(
            (day) => `<section class="cal-group"><h2>${esc(dayName(day))}<small>${esc(
              format(day, { day: "numeric", month: "long" })
            )}</small></h2><ul>${byDay[day].map(row).join("")}</ul></section>`
          )
          .join("")
      : `<div class="empty-state">${esc(
          view.scope === "mine"
            ? t("calendar.none_mine", "Nothing for your series from this day on. Switch to All to see everything.")
            : t("calendar.none", "Nothing listed from this day on.")
        )}</div>`;

    const active = days.querySelector('[aria-pressed="true"]');
    if (jump && active) days.scrollLeft = active.offsetLeft - days.offsetLeft - 8;
  }

  // The server answers at once with what it holds and says when a newer list is on its way
  const REFRESH_MS = [1500, 3000, 6000, 12000];

  async function refresh(attempt) {
    let next;
    try {
      next = await apiFetch("/api/calendar");
    } catch (error) {
      return; // what is on screen stays
    }
    const seen = (answer) => JSON.stringify([answer.today, answer.items, answer.failed]);
    if (seen(next) !== seen(data)) {
      const left = days.scrollLeft;
      const focused = days.contains(document.activeElement);
      data = next;
      render();
      days.scrollLeft = left;
      const active = days.querySelector('[aria-pressed="true"]');
      if (focused && active) active.focus({ preventScroll: true });
    }
    if (next.refreshing) refreshLater(attempt + 1);
  }

  function refreshLater(attempt) {
    if (attempt < REFRESH_MS.length) setTimeout(() => refresh(attempt), REFRESH_MS[attempt]);
  }

  async function load() {
    try {
      data = await apiFetch("/api/calendar");
    } catch (error) {
      list.innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
      return;
    }
    if (view.scope !== "mine" && view.scope !== "all") view.scope = data.items.some(own) ? "mine" : "all";
    lang.value = view.lang;
    site.value = view.site;
    render(true);
    if (data.refreshing) refreshLater(0);
  }

  scopes.forEach((button) =>
    button.addEventListener("click", () => {
      view.scope = button.dataset.scope;
      save();
      render();
    })
  );
  lang.addEventListener("change", () => {
    view.lang = lang.value;
    save();
    render();
  });
  site.addEventListener("change", () => {
    view.site = site.value;
    save();
    render();
  });
  days.addEventListener("click", (event) => {
    const button = event.target.closest("[data-day]");
    if (!button) return;
    view.day = button.dataset.day;
    const left = days.scrollLeft;
    render();
    days.scrollLeft = left;
    days.querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
  });
  // The address for calendar apps; only admins have the button
  const feedBtn = document.getElementById("calFeedBtn");
  if (feedBtn) {
    const get = (id) => document.getElementById(id);
    let path = null;

    const showFeed = () => {
      get("calFeedOn").hidden = !path;
      get("calFeedCreate").hidden = !!path;
      if (!path) return;
      const url = new URL(path, location.href);
      if (view.lang) url.searchParams.set("language", view.lang);
      get("calFeedUrl").value = url.href;
      get("calFeedOpen").href = url.href.replace(/^https?:/, "webcal:");
    };
    const ask = async (method) => {
      try {
        path = (await apiFetch("/api/calendar/feed", { method })).path;
        showFeed();
        return true;
      } catch (error) {
        showToast(error.message);
        return false;
      }
    };

    feedBtn.addEventListener("click", async () => {
      const panel = get("calFeed");
      if (panel.hidden && !(await ask("GET"))) return;
      panel.hidden = !panel.hidden;
      feedBtn.setAttribute("aria-expanded", String(!panel.hidden));
    });
    get("calFeedCreate").addEventListener("click", () => ask("POST"));
    get("calFeedNew").addEventListener("click", async () => {
      if (!confirm(t("calendar.feed_new_ask", "Create a new address? Calendars using the old one stop updating."))) return;
      if (await ask("POST")) showToast(t("calendar.feed_new_done", "New address created"));
    });
    get("calFeedOff").addEventListener("click", async () => {
      if (!confirm(t("calendar.feed_off_ask", "Switch the address off? Calendars using it stop updating."))) return;
      if (await ask("DELETE")) showToast(t("calendar.feed_off_done", "Address switched off"));
    });
    get("calFeedCopy").addEventListener("click", () =>
      copyText(get("calFeedUrl").value).then(
        () => showToast(t("calendar.feed_copied", "Address copied")),
        () => get("calFeedUrl").select()
      )
    );
    lang.addEventListener("change", showFeed);
  }
  load();
})();
