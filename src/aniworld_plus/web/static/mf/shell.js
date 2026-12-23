/* Sidebar, light/dark switch and queue badge of the app shell.
 * Verhalten nachgebaut nach MediaForge (https://github.com/PD-Codes/MediaForge,
 * GPL-3.0-or-later). */

(function () {
  var scrollLocked = false;

  function setScrollLock(on) {
    if (on === scrollLocked) return;
    scrollLocked = on;
    if (on) {
      document.body.dataset.scrollY = String(window.scrollY || 0);
      document.body.style.top = -(window.scrollY || 0) + "px";
      document.body.classList.add("mf-scroll-locked");
    } else {
      var y = Number(document.body.dataset.scrollY || 0);
      document.body.classList.remove("mf-scroll-locked");
      document.body.style.top = "";
      window.scrollTo(0, y);
    }
  }

  // On phones the closed drawer is off screen: keep it out of the tab order
  // and away from screen readers, whatever a theme does to its visibility
  var phone = window.matchMedia ? window.matchMedia("(max-width: 768px)") : null;

  function syncSidebarInert() {
    var sidebar = document.getElementById("sidebar");
    if (!sidebar) return;
    var open = sidebar.classList.contains("open");
    var offCanvas = phone ? phone.matches : window.innerWidth <= 768;
    sidebar.inert = offCanvas && !open;
    var hamburger = document.getElementById("hamburgerBtn");
    if (hamburger) hamburger.setAttribute("aria-expanded", open ? "true" : "false");
  }

  window.toggleSidebar = function () {
    var sidebar = document.getElementById("sidebar");
    var open = sidebar.classList.toggle("open");
    document.getElementById("sidebarBackdrop").classList.toggle("visible", open);
    document.getElementById("hamburgerBtn").classList.toggle("open", open);
    setScrollLock(open);
    syncSidebarInert();
    if (open) {
      var candidates = sidebar.querySelectorAll("a[href], button:not([disabled])");
      for (var i = 0; i < candidates.length; i++) {
        if (candidates[i].offsetParent !== null) {
          candidates[i].focus();
          break;
        }
      }
    }
  };

  window.closeSidebar = function () {
    var sidebar = document.getElementById("sidebar");
    var wasOpen = sidebar.classList.contains("open");
    sidebar.classList.remove("open");
    document.getElementById("sidebarBackdrop").classList.remove("visible");
    document.getElementById("hamburgerBtn").classList.remove("open");
    setScrollLock(false);
    syncSidebarInert();
    if (wasOpen && sidebar.contains(document.activeElement)) {
      document.getElementById("hamburgerBtn").focus();
    }
  };

  window.addEventListener("resize", function () {
    if (scrollLocked && window.innerWidth > 768) window.closeSidebar();
    syncSidebarInert();
  });
  document.addEventListener("keydown", function (event) {
    var sidebar = document.getElementById("sidebar");
    if (event.key === "Escape" && sidebar && sidebar.classList.contains("open")) {
      window.closeSidebar();
    }
  });
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", syncSidebarInert);
  } else {
    syncSidebarInert();
  }

  window.toggleSidebarMini = function () {
    var mini = document.documentElement.classList.toggle("sidebar-mini");
    try {
      localStorage.setItem("sidebar-mini", mini ? "true" : "false");
    } catch (e) {}
  };

  window.setTheme = function (theme) {
    document.documentElement.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("aw-theme", theme);
    } catch (e) {}
  };

  window.toggleTheme = function () {
    var current = document.documentElement.getAttribute("data-theme") || "dark";
    window.setTheme(current === "dark" ? "light" : "dark");
  };

  /* Pages that belong under another nav entry: a single series is part of
     the library. */
  var NAV_ALIAS = { series: "library" };

  /* ===== Search in the app bar =====
     The app has one search, the one on the home page. The bar hands the
     query over: on the home page straight into its box, anywhere else by
     opening the home page with ?q=, which runHomeQuery() then picks up. */
  function runOnHome(query) {
    var box = document.getElementById("searchInput");
    var button = document.getElementById("searchBtn");
    if (!box || !button) return false;
    box.value = query;
    button.click();
    return true;
  }

  function setSearchOpen(open) {
    var bar = document.getElementById("appTopbar");
    var opener = document.getElementById("appSearchOpen");
    var input = document.getElementById("appSearchInput");
    if (!bar || !input) return;
    bar.classList.toggle("search-open", open);
    if (opener) opener.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) input.focus();
    else if (opener && document.activeElement === input) opener.focus();
  }

  function focusSearch() {
    var input = document.getElementById("appSearchInput");
    if (!input) return;
    if (input.offsetParent === null) setSearchOpen(true);
    input.focus();
    input.select();
  }

  // Home page opened with ?q=: wait for it to pick its site, then search
  function runHomeQuery() {
    if (!document.getElementById("searchInput")) return;
    var params = new URLSearchParams(window.location.search);
    var query = (params.get("q") || "").trim();
    if (!query) return;
    var site = params.get("site");
    params.delete("q");
    params.delete("site");
    var rest = params.toString();
    history.replaceState(null, "", window.location.pathname + (rest ? "?" + rest : "") + window.location.hash);
    var tries = 0;
    (function attempt() {
      var ready =
        !document.querySelector(".segmented-btn") || document.querySelector(".segmented-btn.active");
      if (ready || tries > 100) {
        var pick = /^[a-z]+$/.test(site || "") && document.querySelector('.segmented-btn[data-site="' + site + '"]');
        if (pick) pick.click();
        runOnHome(query);
        return;
      }
      tries += 1;
      setTimeout(attempt, 50);
    })();
  }

  function initSearch() {
    var form = document.getElementById("appSearch");
    var input = document.getElementById("appSearchInput");
    if (!form || !input) return;
    var placeholder = t("shell.search_placeholder", input.placeholder);
    input.setAttribute("aria-label", placeholder.replace(/[.\u2026]+$/, ""));

    form.addEventListener("submit", function (event) {
      var query = input.value.trim();
      event.preventDefault();
      if (!query) return;
      if (runOnHome(query)) {
        input.value = "";
        input.blur();
        setSearchOpen(false);
        return;
      }
      window.location.href = form.getAttribute("action") + "?q=" + encodeURIComponent(query);
    });

    input.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        input.value = "";
        input.blur();
        setSearchOpen(false);
      }
    });

    // the shortcut hint names the key this keyboard has
    var kbd = document.querySelector(".app-search-kbd");
    if (kbd && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || "")) {
      kbd.textContent = "\u2318 K";
    }

    var opener = document.getElementById("appSearchOpen");
    if (opener) opener.addEventListener("click", function () { setSearchOpen(true); });
    var closer = document.getElementById("appSearchClose");
    if (closer) closer.addEventListener("click", function () { setSearchOpen(false); });

    // Ctrl+K / Cmd+K from anywhere, unless a dialog is open
    document.addEventListener("keydown", function (event) {
      if ((event.ctrlKey || event.metaKey) && !event.altKey && (event.key === "k" || event.key === "K")) {
        if (document.body.dataset.modal === "open") return;
        event.preventDefault();
        focusSearch();
      }
    });
  }

  /* ===== Storage widget at the foot of the sidebar =====
     Used / total of the disk the downloads go to, from /api/storage. Stays
     hidden while that is unknown (no answer yet, disk unreadable). */
  var STORAGE_INTERVAL = 5 * 60 * 1000;

  // common.js loads after this file but before DOMContentLoaded
  function storageSize(bytes) {
    if (typeof window.formatBytes === "function") return window.formatBytes(bytes);
    return (bytes / Math.pow(1024, 3)).toFixed(1) + " GB";
  }

  function initStorage() {
    var box = document.getElementById("sidebarStorage");
    if (!box || typeof window.apiFetch !== "function") return;
    var amount = document.getElementById("sidebarStorageAmount");
    var bar = document.getElementById("sidebarStorageBar");
    var fill = document.getElementById("sidebarStorageFill");
    var pct = document.getElementById("sidebarStoragePct");

    async function refresh() {
      var info = null;
      try {
        var data = await window.apiFetch("/api/storage", { timeoutMs: 8000 });
        info = data && data.storage;
      } catch (e) {
        info = null;
      }
      if (!info || !(info.total_bytes > 0)) {
        box.hidden = true;
        return;
      }
      var percent = Math.max(0, Math.min(100, Number(info.percent) || 0));
      var rounded = Math.round(percent);
      var text = t("shell.storage.amount", "{used} / {total}", {
        used: storageSize(info.used_bytes),
        total: storageSize(info.total_bytes)
      });
      amount.textContent = text;
      pct.textContent = rounded + " %";
      fill.style.width = percent + "%";
      bar.setAttribute("aria-valuenow", String(rounded));
      bar.setAttribute("aria-valuetext", text + ", " + rounded + " %");
      // "low" is the server's ANIWORLD_MIN_FREE_GB check, the same one that
      // refuses downloads; 95 % stays as a fallback for older servers
      var low = typeof info.low === "boolean" ? info.low : percent >= 95;
      box.dataset.level = low ? "bad" : percent >= 90 ? "warn" : "ok";
      box.title = t("shell.storage.free", "{free} free", { free: storageSize(info.free_bytes) });
      box.hidden = false;
    }

    refresh();
    if (typeof window.mfPoll === "function") window.mfPoll(refresh, STORAGE_INTERVAL);
    else setInterval(refresh, STORAGE_INTERVAL);
  }

  /* Every copy of the queue count follows the sidebar badge, which is the
     one queue-badge.js and queue.js write to. */
  function initQueueMirrors() {
    var badge = document.getElementById("queueBadge");
    var mirrors = document.querySelectorAll("[data-queue-mirror]");
    var button = document.getElementById("appQueueBtn");
    if (!badge || !mirrors.length) return;
    var sync = function () {
      var count = badge.hidden ? 0 : Number(badge.textContent) || 0;
      mirrors.forEach(function (node) {
        node.textContent = node.dataset.queueMirror === "paren" ? "(" + count + ")" : String(count);
        node.hidden = count === 0;
      });
      if (button) {
        var label = t("nav.queue", "Queue");
        button.setAttribute(
          "aria-label",
          count ? t("shell.queue_count", "{label}, {n} active", { label: label, n: count }) : label
        );
      }
    };
    if (window.MutationObserver) {
      new MutationObserver(sync).observe(badge, {
        attributes: true,
        childList: true,
        characterData: true,
        subtree: true,
      });
    }
    sync();
  }

  document.addEventListener("DOMContentLoaded", function () {
    // Aktive Seite markieren (Seitenleiste und Tab-Leiste)
    var page = document.body.dataset.page || "";
    page = NAV_ALIAS[page] || page;
    document.querySelectorAll(".sidebar-link[data-page], .app-tab[data-page]").forEach(function (link) {
      var active = link.dataset.page === page;
      link.classList.toggle("active", active);
      if (active) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });

    // aria-labels, which i18n.js does not cover
    document.querySelectorAll("[data-i18n-aria]").forEach(function (node) {
      node.setAttribute("aria-label", t(node.dataset.i18nAria, node.getAttribute("aria-label") || ""));
    });

    initQueueMirrors();
    initSearch();
    runHomeQuery();
    initStorage();

    // Kategorien ein-/ausklappen (Zustand bleibt gespeichert), danach einblenden
    document.querySelectorAll(".sidebar-category").forEach(function (heading, index) {
      var group = heading.nextElementSibling;
      if (!group || !group.classList.contains("sidebar-category-group")) return;
      var key = "aw-sidebar-cat-" + index;
      var collapsed = false;
      try {
        collapsed = localStorage.getItem(key) === "true";
      } catch (e) {}
      heading.classList.toggle("collapsed", collapsed);
      heading.setAttribute("aria-expanded", collapsed ? "false" : "true");
      group.classList.toggle("collapsed", collapsed);
      group.inert = collapsed;
      heading.addEventListener("click", function () {
        var now = group.classList.toggle("collapsed");
        heading.classList.toggle("collapsed", now);
        heading.setAttribute("aria-expanded", now ? "false" : "true");
        group.inert = now;
        try {
          localStorage.setItem(key, now ? "true" : "false");
        } catch (e) {}
      });
    });
    var nav = document.querySelector(".sidebar-nav");
    if (nav) nav.style.opacity = "1";

    // Mobil: Klick auf einen Link schließt die Leiste
    document.querySelectorAll("#sidebar a").forEach(function (link) {
      link.addEventListener("click", function () {
        if (window.innerWidth <= 768) window.closeSidebar();
      });
    });
  });
})();
