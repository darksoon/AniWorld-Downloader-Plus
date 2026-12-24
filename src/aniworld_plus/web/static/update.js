/* A newer release: a mark next to the version number, a banner once per
   version, and a dialog with what is new and how to update. Admins only. */
(() => {
  const button = document.getElementById("appVersionBadge");
  const banner = document.getElementById("updateBanner");
  if (!button || !banner) return;
  const LATER = "aw-update-later";
  let info = null;

  // Bold, code and links to nothing else: the text is ours, but still escaped
  const inline = (text) =>
    esc(text)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*\s][^*]*)\*/g, "<em>$1</em>")
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");

  function notesHtml(text) {
    let html = "";
    let list = false;
    for (const line of String(text || "").split("\n")) {
      const item = /^\s*[-*] (.*)$/.exec(line);
      if (item && !list) html += "<ul>";
      if (!item && list && line.trim()) html += "</ul>";
      if (item || line.trim()) list = Boolean(item);
      if (item) html += `<li>${inline(item[1])}</li>`;
      else if (line.trim()) html += `<p>${inline(line)}</p>`;
    }
    return html + (list ? "</ul>" : "");
  }

  const el = (id) => document.getElementById(id);
  const day = (iso) =>
    iso ? new Date(`${iso}T12:00:00`).toLocaleDateString(window.UI_LANGUAGE === "de" ? "de-DE" : "en-US") : "";

  function openDialog() {
    if (!info) return;
    el("updateTitle").textContent = info.available
      ? t("update.title", "Version {version} is available", { version: info.latest })
      : t("update.current", "You have the latest version");
    el("updateInstalled").textContent = t("update.installed", "Installed: {version}", { version: info.installed });
    const lang = window.UI_LANGUAGE === "de" ? "de" : "en";
    el("updateNotes").innerHTML = info.releases
      .map(
        (release) => `<section><h3>${esc(release.version)} <small>${esc(day(release.date))}</small></h3>
          ${notesHtml(release.notes[lang])}</section>`
      )
      .join("");
    el("updateHow").hidden = !info.available;
    el("updateCommand").textContent = info.command;
    el("updateLink").href = info.url;
    openModal("updateOverlay");
  }

  function hideBanner() {
    banner.hidden = true;
    try {
      localStorage.setItem(LATER, info.latest);
    } catch (error) {
      // private window: the banner comes back on the next page
    }
  }

  function show(state) {
    info = state;
    if (!state.enabled || !state.latest) return;
    button.disabled = false;
    if (!state.available) return;
    button.classList.add("has-update");
    el("appVersionNew").hidden = false;
    let later = "";
    try {
      later = localStorage.getItem(LATER);
    } catch (error) {
      // same as above
    }
    if (later === state.latest) return;
    el("updateBannerText").textContent = t("update.title", "Version {version} is available", { version: state.latest });
    banner.hidden = false;
  }

  button.addEventListener("click", openDialog);
  el("updateBannerLater").addEventListener("click", hideBanner);
  el("updateBannerOpen").addEventListener("click", () => {
    hideBanner();
    openDialog();
  });

  apiFetch("/api/update").then(show, () => {});
})();
