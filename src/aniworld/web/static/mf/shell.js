/* Seitenleiste, Hell/Dunkel und Queue-Badge der Homelab-Hülle.
 * Verhalten nachgebaut nach MediaForge (https://github.com/PD-Codes/MediaForge,
 * GPL-3.0-or-later). Nur im privaten Homelab-Build. */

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

  window.toggleSidebar = function () {
    var sidebar = document.getElementById("sidebar");
    var open = sidebar.classList.toggle("open");
    document.getElementById("sidebarBackdrop").classList.toggle("visible", open);
    document.getElementById("hamburgerBtn").classList.toggle("open", open);
    setScrollLock(open);
  };

  window.closeSidebar = function () {
    document.getElementById("sidebar").classList.remove("open");
    document.getElementById("sidebarBackdrop").classList.remove("visible");
    document.getElementById("hamburgerBtn").classList.remove("open");
    setScrollLock(false);
  };

  window.addEventListener("resize", function () {
    if (scrollLocked && window.innerWidth > 768) window.closeSidebar();
  });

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

  document.addEventListener("DOMContentLoaded", function () {
    // Aktive Seite markieren
    var page = document.body.dataset.page || "";
    document.querySelectorAll(".sidebar-link[data-page]").forEach(function (link) {
      link.classList.toggle("active", link.dataset.page === page);
    });

    // Das mobile Badge spiegelt das der Seitenleiste
    var badge = document.getElementById("queueBadge");
    var mobile = document.getElementById("mobileQueueBadge");
    if (badge && mobile && window.MutationObserver) {
      var sync = function () {
        mobile.textContent = badge.textContent;
        mobile.hidden = badge.hidden;
      };
      new MutationObserver(sync).observe(badge, {
        attributes: true,
        childList: true,
        characterData: true,
        subtree: true,
      });
      sync();
    }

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
