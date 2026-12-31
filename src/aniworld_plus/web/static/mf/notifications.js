/* App bar: the notification bell and the account menu.
 *
 * The bell asks /api/notifications at the queue badge's pace (10 s, through
 * mfPoll, so a hidden tab does not ask at all). Which events were read is kept
 * on the server, so the phone and the PC agree: every event comes with a
 * ``read`` flag and clicks are sent to /api/notifications/read. Read events
 * are hidden until "Show read" is pressed.
 *
 * Both dropdowns follow the same rules: the button carries aria-expanded,
 * Escape closes and gives focus back to the button, a click outside closes,
 * and only one of them is open at a time.
 */
(function () {
  "use strict";

  var INTERVAL = 10000; // same as queue-badge.js

  var ICONS = {
    done: "fa-circle-check",
    partial: "fa-triangle-exclamation",
    failed: "fa-circle-xmark",
    captcha: "fa-robot",
    pause: "fa-circle-pause",
    throttle: "fa-circle-pause",
    disk: "fa-database",
    problem: "fa-circle-exclamation",
    library: "fa-list-check",
    library_missing: "fa-list-check",
    login: "fa-key",
    calendar: "fa-calendar-day",
    watch: "fa-star",
    request: "fa-hand"
  };
  var TONES = {
    done: "ok",
    partial: "warn",
    failed: "bad",
    captcha: "accent",
    pause: "muted",
    throttle: "warn",
    disk: "bad",
    problem: "bad",
    login: "warn",
    library: "info",
    library_missing: "info",
    calendar: "ok",
    watch: "ok"
  };

  var escHtml =
    typeof window.esc === "function"
      ? window.esc
      : function (value) {
          return String(value == null ? "" : value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
        };

  /* ===== Shared dropdown behaviour ===== */
  var openPop = null;

  function makePop(button, panel, opts) {
    var pop = { button: button, panel: panel, opts: opts || {} };
    pop.open = function (focusFirst) {
      if (openPop && openPop !== pop) openPop.close(false);
      panel.hidden = false;
      button.setAttribute("aria-expanded", "true");
      openPop = pop;
      if (pop.opts.onOpen) pop.opts.onOpen();
      if (focusFirst !== false) pop.focusFirst();
    };
    pop.close = function (returnFocus) {
      if (panel.hidden) return;
      panel.hidden = true;
      button.setAttribute("aria-expanded", "false");
      if (openPop === pop) openPop = null;
      if (pop.opts.onClose) pop.opts.onClose();
      if (returnFocus) button.focus();
    };
    pop.items = function () {
      return Array.prototype.slice.call(
        panel.querySelectorAll(pop.opts.itemSelector || "a[href], button:not([disabled])")
      ).filter(function (node) {
        return node.offsetParent !== null;
      });
    };
    pop.focusFirst = function () {
      var items = pop.items();
      if (pop.opts.focusPanel || !items.length) panel.focus();
      else items[0].focus();
    };
    button.addEventListener("click", function () {
      if (panel.hidden) pop.open(true);
      else pop.close(false);
    });
    button.addEventListener("keydown", function (event) {
      if ((event.key === "ArrowDown" || event.key === "ArrowUp") && panel.hidden && pop.opts.menu) {
        event.preventDefault();
        pop.open(false);
        var items = pop.items();
        if (items.length) items[event.key === "ArrowUp" ? items.length - 1 : 0].focus();
      }
    });
    panel.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        pop.close(true);
        return;
      }
      if (event.key === "Tab" && pop.opts.menu) {
        // a menu is one tab stop: leaving it closes it
        pop.close(false);
        return;
      }
      if (!pop.opts.menu && !pop.opts.arrows) return;
      var keys = ["ArrowDown", "ArrowUp", "Home", "End"];
      if (keys.indexOf(event.key) < 0) return;
      var items = pop.items();
      if (!items.length) return;
      event.preventDefault();
      var index = items.indexOf(document.activeElement);
      if (event.key === "Home") index = 0;
      else if (event.key === "End") index = items.length - 1;
      else if (event.key === "ArrowDown") index = index < 0 ? 0 : (index + 1) % items.length;
      else index = index <= 0 ? items.length - 1 : index - 1;
      items[index].focus();
    });
    return pop;
  }

  document.addEventListener("mousedown", function (event) {
    if (!openPop) return;
    if (openPop.panel.contains(event.target) || openPop.button.contains(event.target)) return;
    openPop.close(false);
  });
  document.addEventListener("focusin", function (event) {
    if (!openPop) return;
    if (openPop.panel.contains(event.target) || openPop.button.contains(event.target)) return;
    openPop.close(false);
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && openPop) {
      var pop = openPop;
      var inside = pop.panel.contains(document.activeElement) || pop.button === document.activeElement;
      pop.close(inside);
    }
  });

  /* ===== Notifications ===== */

  function relTime(iso, nowMs) {
    if (!iso) return t("shell.notif.ongoing", "Now");
    var then = Date.parse(iso);
    if (isNaN(then)) return "";
    var sec = Math.max(0, Math.round((nowMs - then) / 1000));
    if (sec < 60) return t("shell.notif.just_now", "just now");
    var min = Math.round(sec / 60);
    if (min < 60) return t("shell.notif.min_ago", "{n} min ago", { n: min });
    var hrs = Math.round(min / 60);
    if (hrs < 24) return t("shell.notif.h_ago", "{n} h ago", { n: hrs });
    var days = Math.round(hrs / 24);
    if (days < 7) {
      return days === 1
        ? t("shell.notif.yesterday", "yesterday")
        : t("shell.notif.d_ago", "{n} days ago", { n: days });
    }
    try {
      return new Date(then).toLocaleDateString(window.UI_LANGUAGE || undefined, {
        day: "numeric",
        month: "short"
      });
    } catch (e) {
      return new Date(then).toDateString();
    }
  }

  function clock(iso) {
    if (!iso) return "";
    var date = new Date(iso);
    if (isNaN(date.getTime())) return "";
    return date.toLocaleTimeString(window.UI_LANGUAGE || undefined, { hour: "2-digit", minute: "2-digit" });
  }

  /* Today's events show their clock time, older ones how long ago they were */
  function whenText(iso, nowMs) {
    if (!iso) return t("shell.notif.ongoing", "Now");
    var then = new Date(iso);
    if (isNaN(then.getTime())) return "";
    if (then.toDateString() === new Date(nowMs).toDateString() && nowMs - then.getTime() >= 60000) {
      return clock(iso);
    }
    return relTime(iso, nowMs);
  }

  /* Bold first line of an event: what happened, in a few words */
  function eventTitle(ev) {
    var p = ev.params || {};
    switch (ev.kind) {
      case "done":
        return t("shell.notif.t_done", "Download finished");
      case "partial":
        return t("shell.notif.t_partial", "Download partly failed");
      case "failed":
        return t("shell.notif.t_failed", "Download failed");
      case "captcha":
        if (ev.id.indexOf("parked:") === 0) return t("shell.notif.t_captcha", "Captcha waiting");
        return t("shell.notif.t_captcha_now", "Captcha needed now");
      case "pause":
        return t("shell.notif.t_paused", "Downloads paused");
      case "throttle":
        return t("shell.notif.t_throttle", "Site is throttling");
      case "disk":
        if (ev.id.indexOf("disk:gone:") === 0) return t("shell.notif.t_disk_gone", "Storage unavailable");
        return t("shell.notif.t_disk_low", "Disk space low");
      case "problem":
        if (ev.id === "system:worker") return t("shell.notif.t_worker", "Download worker stopped");
        return t("shell.notif.t_problem", "Problem");
      case "library_missing":
        return p.titles === 1
          ? t("shell.notif.t_library_missing_one", "Library check: 1 title incomplete")
          : t("shell.notif.t_library_missing", "Library check: {n} titles incomplete", { n: p.titles });
      case "library":
        return t("shell.notif.t_library", "Library check complete");
      case "login":
        return t("shell.notif.t_login", "Saved login no longer works");
      case "calendar":
        return t("shell.notif.t_calendar", "German dub announced");
      case "watch":
        return t("shell.notif.t_watch", "Watched series is out");
      case "request":
        return p.declined
          ? t("shell.notif.t_declined", "Request declined")
          : t("shell.notif.t_approved", "Request approved");
      default:
        return t("shell.notif.title", "Notifications");
    }
  }

  /* The server words every event in English; this picks the translated
     wording for the kind (with a singular form where one exists). */
  function eventText(ev) {
    var p = ev.params || {};
    var title = p.title || "";
    switch (ev.kind) {
      case "done":
        return t(p.ok === 1 ? "shell.notif.done_one" : "shell.notif.done", ev.text, { title: title, n: p.ok });
      case "failed":
        return t(p.failed === 1 ? "shell.notif.failed_one" : "shell.notif.failed", ev.text, {
          title: title,
          n: p.failed
        });
      case "partial":
        return t("shell.notif.partial", ev.text, { title: title, ok: p.ok, failed: p.failed });
      case "captcha":
        if (ev.id.indexOf("parked:") === 0) {
          return t(p.n === 1 ? "shell.notif.parked_one" : "shell.notif.parked", ev.text, { title: title, n: p.n });
        }
        return t("shell.notif.captcha_now", ev.text, { title: title });
      case "pause":
        // the title already says it; the body says where to change it
        return t("shell.notif.paused_text", "Resume them in the queue.");
      case "throttle":
        return t("shell.notif.throttle", ev.text, {
          site: p.site || t("shell.notif.a_site", "A site"),
          until: clock(p.until)
        });
      case "disk":
        if (ev.id.indexOf("disk:gone:") === 0) return t("shell.notif.disk_gone", ev.text, { label: p.label });
        return t("shell.notif.disk_low", ev.text, { label: p.label, gb: p.gb });
      case "problem":
        if (ev.id === "system:worker") return t("shell.notif.worker", ev.text);
        return ev.text;
      case "library_missing":
        if (p.missing === 1) {
          return t("shell.notif.library_missing_text_one", "1 episode is missing. Review it and queue it from the library.");
        }
        return t("shell.notif.library_missing_text", "{n} episodes are missing. Review them and queue them from the library.", {
          n: p.missing
        });
      case "library":
        return t("shell.notif.library_ok_text", "All {n} titles are complete.", { n: p.checked });
      case "login":
        return t(
          "shell.notif.login",
          "The saved login for {host} no longer gives hosters. Renew the token ({setting}).",
          { host: p.host, setting: p.setting }
        );
      case "calendar":
        return t("shell.notif.calendar", ev.text, { title: title, season: p.season, episode: p.episode, date: p.date });
      case "watch":
        return t("shell.notif.watch", ev.text, { title: title });
      case "request":
        if (!p.declined) return t("shell.notif.approved", "{title} is being downloaded.", { title: title });
        return p.reason ? title + ": " + p.reason : title;
      default:
        return ev.text;
    }
  }

  /* A finished download or a parked item can come back under the same id
     (retried, parked again). Its time is part of what was "seen", so the
     second round shows as new instead of silently read. */
  function seenKey(ev) {
    return /^(dl|parked):/.test(ev.id) ? ev.id + "@" + (ev.time || "") : ev.id;
  }


  function initBell() {
    var button = document.getElementById("notifBtn");
    var panel = document.getElementById("notifPanel");
    var list = document.getElementById("notifList");
    var badge = document.getElementById("notifBadge");
    var count = document.getElementById("notifCount");
    var readAll = document.getElementById("notifReadAll");
    var showReadBtn = document.getElementById("notifShowRead");
    if (!button || !panel || !list) return;

    var events = [];
    var loaded = false;
    var failed = false;
    var inFlight = false;
    var showRead = false;
    // marked here before the server's next answer says so
    var readNow = {};

    function isRead(ev) {
      return !!ev.read || !!readNow[seenKey(ev)];
    }

    function unread() {
      return events.filter(function (ev) {
        return !isRead(ev);
      });
    }

    function paintBadge() {
      var n = unread().length;
      badge.hidden = n === 0;
      badge.textContent = n > 9 ? "9+" : String(n);
      var label = t("shell.notif.title", "Notifications");
      button.setAttribute(
        "aria-label",
        n ? t("shell.notif.unread_label", "{label}, {n} unread", { label: label, n: n }) : label
      );
      if (readAll) readAll.disabled = n === 0;
      if (count) {
        count.hidden = n === 0;
        count.textContent = t("shell.notif.n_new", "{n} new", { n: n });
      }
      if (showReadBtn) {
        var read = events.length - n;
        showReadBtn.hidden = read === 0;
        showReadBtn.textContent = showRead
          ? t("shell.notif.hide_read", "Hide read")
          : t("shell.notif.show_read", "Show read ({n})", { n: read });
      }
    }

    function paintList() {
      list.setAttribute("aria-busy", loaded ? "false" : "true");
      if (!loaded) {
        list.innerHTML = '<li class="app-notif-empty">' + escHtml(t("common.loading", "Loading...")) + "</li>";
        return;
      }
      if (failed && !events.length) {
        list.innerHTML =
          '<li class="app-notif-empty">' +
          escHtml(t("shell.notif.error", "Notifications could not be loaded")) +
          "</li>";
        return;
      }
      var shown = showRead ? events : unread();
      if (!shown.length) {
        var empty = events.length
          ? t("shell.notif.all_read", "All read. New downloads and problems show up here.")
          : t("shell.notif.empty", "Nothing new. Finished downloads and problems show up here.");
        list.innerHTML =
          '<li class="app-notif-empty"><i class="fa-regular fa-bell-slash" aria-hidden="true"></i>' +
          escHtml(empty) +
          "</li>";
        return;
      }
      var now = Date.now();
      list.innerHTML = shown
        .map(function (ev) {
          var isNew = !isRead(ev);
          var tone = TONES[ev.kind] || "muted";
          var icon = ICONS[ev.kind] || "fa-bell";
          var when = whenText(ev.time, now);
          var whenTitle = ev.time ? new Date(ev.time).toLocaleString(window.UI_LANGUAGE || undefined) : "";
          var inner =
            '<span class="app-notif-icon tone-' + tone + '" aria-hidden="true"><i class="fa-solid ' + icon + '"></i></span>' +
            '<span class="app-notif-body"><span class="app-notif-title">' + escHtml(eventTitle(ev)) + "</span>" +
            '<span class="app-notif-text">' + escHtml(eventText(ev)) + "</span></span>" +
            '<span class="app-notif-meta"><span class="app-notif-time"' +
            (whenTitle ? ' title="' + escHtml(whenTitle) + '"' : "") + ">" + escHtml(when) + "</span>" +
            (isNew
              ? '<span class="app-notif-new"><span class="app-sr">' + escHtml(t("shell.notif.new", "New")) + "</span></span>"
              : "") +
            "</span>";
          var link = ev.link && ev.link.charAt(0) === "/" && ev.link.charAt(1) !== "/" ? ev.link : "";
          var body = link
            ? '<a class="app-notif-item" href="' + escHtml(link) + '" data-id="' + escHtml(seenKey(ev)) + '">' + inner + "</a>"
            : '<div class="app-notif-item" data-id="' + escHtml(seenKey(ev)) + '">' + inner + "</div>";
          var again = ev.again
            ? '<button type="button" class="btn btn-secondary app-notif-again" data-again="' + escHtml(ev.again) + '" data-id="' + escHtml(seenKey(ev)) + '" aria-label="' +
              escHtml(t("shell.notif.retry", "Retry") + ": " + eventTitle(ev)) + '"><i class="fa-solid fa-rotate-right" aria-hidden="true"></i> ' +
              escHtml(t("shell.notif.retry", "Retry")) + "</button>"
            : "";
          return '<li class="' + (isNew ? "is-new" : "is-read") + '">' + body + again + "</li>";
        })
        .join("");
    }

    function send(body) {
      // keepalive: a click on a link leaves the page right away
      try {
        fetch("/api/notifications/read", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          credentials: "same-origin",
          keepalive: true
        }).catch(function () {});
      } catch (e) {}
    }

    function markSeen(keys) {
      var fresh = keys.filter(function (key) {
        return !readNow[key];
      });
      if (!fresh.length) return;
      fresh.forEach(function (key) {
        readNow[key] = true;
      });
      send({ keys: fresh });
    }

    async function refresh() {
      if (document.hidden || inFlight) return;
      inFlight = true;
      try {
        var data = await apiFetch("/api/notifications", { timeoutMs: 8000 });
        events = Array.isArray(data.events) ? data.events : [];
        failed = false;
      } catch (error) {
        failed = true;
      } finally {
        inFlight = false;
        loaded = true;
      }
      paintBadge();
      if (!panel.hidden) paintList();
    }

    makePop(button, panel, {
      focusPanel: true,
      arrows: true,
      itemSelector: ".app-notif-item[href], .app-notif-again:not([disabled]), .app-notif-readall:not([disabled]), .app-notif-showread:not([hidden])",
      onOpen: function () {
        paintList();
      }
    });

    list.addEventListener("click", async function (event) {
      var btn = event.target.closest("[data-again]");
      if (!btn) return;
      btn.disabled = true;
      try {
        await apiSend(btn.dataset.again, "POST", {});
        markSeen([btn.dataset.id]);
        showToast(t("shell.notif.retried", "Back in the queue"));
        panel.focus();
        refresh();
      } catch (error) {
        showToast(error.message);
        btn.disabled = false;
      }
    });

    if (readAll) {
      readAll.addEventListener("click", function () {
        events.forEach(function (ev) {
          readNow[seenKey(ev)] = true;
        });
        send({ all: true });
        showRead = false;
        paintBadge();
        paintList();
        panel.focus();
      });
    }

    if (showReadBtn) {
      showReadBtn.addEventListener("click", function () {
        showRead = !showRead;
        paintBadge();
        paintList();
      });
    }

    // following an event counts as reading it
    list.addEventListener("click", function (event) {
      var item = event.target.closest(".app-notif-item[data-id]");
      if (item) markSeen([item.dataset.id]);
    });

    paintBadge();
    refresh();
    if (typeof window.mfPoll === "function") window.mfPoll(refresh, INTERVAL);
    else setInterval(refresh, INTERVAL);
  }

  /* ===== Account menu ===== */
  function initAccount() {
    var button = document.getElementById("accountBtn");
    var menu = document.getElementById("accountMenu");
    var theme = document.getElementById("accountTheme");
    if (!button || !menu) return;

    var name = button.dataset.accountName;
    if (name) button.setAttribute("aria-label", t("shell.account.label", "Account: {name}", { name: name }));

    var pop = makePop(button, menu, {
      menu: true,
      itemSelector: "[role^='menuitem']",
      onOpen: paintTheme
    });

    function paintTheme() {
      if (!theme) return;
      var dark = (document.documentElement.getAttribute("data-theme") || "dark") === "dark";
      theme.setAttribute("aria-checked", dark ? "true" : "false");
    }

    if (theme) {
      theme.addEventListener("click", function () {
        if (typeof window.toggleTheme === "function") window.toggleTheme();
        paintTheme();
      });
    }

    // the theme button in the sidebar footer keeps working; mirror it
    if (window.MutationObserver) {
      new MutationObserver(paintTheme).observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-theme"]
      });
    }
    paintTheme();

    menu.addEventListener("click", function (event) {
      // e.g. Settings > API from the settings page only changes the hash
      if (event.target.closest("a[role='menuitem']")) pop.close(false);
    });
  }

  function start() {
    initBell();
    initAccount();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
