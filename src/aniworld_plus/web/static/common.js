/* Small helpers shared by every page. */

function esc(value) {
  const node = document.createElement("div");
  node.textContent = value == null ? "" : String(value);
  // innerHTML leaves quotes alone; escape them so values are safe in attributes
  return node.innerHTML.replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

// Search results arrive HTML-escaped from the sites, decode before re-escaping
function decodeEntities(value) {
  const node = document.createElement("textarea");
  node.innerHTML = value == null ? "" : String(value);
  return node.value;
}

function showToast(message) {
  const toast = document.getElementById("toast");
  if (!toast) return;
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => toast.classList.remove("show"), 4000);
}

/* options.timeoutMs aborts the request instead of letting it hang forever.
   A poller that never settles is worse than one that fails: the failure can be
   shown and retried, the hang just leaves the page on "Loading..." for good. */
/* The sign-in ran out while the page was open. Pollers keep their old state on
   an error, so without this the page would quietly show old data for good. */
let signedOut = false;
function leaveForLogin() {
  signedOut = true;
  showToast(t("common.signed_out", "You have been signed out. Please sign in again."));
  setTimeout(() => window.location.reload(), 2500);
}

async function apiFetch(url, options) {
  const { timeoutMs, ...init } = options || {};
  let timer = null;
  if (timeoutMs) {
    const controller = new AbortController();
    init.signal = controller.signal;
    timer = setTimeout(() => controller.abort(), timeoutMs);
  }

  let response;
  try {
    response = await fetch(url, init);
  } catch (error) {
    if (error.name === "AbortError") {
      throw new Error(t("common.timed_out", "The server did not answer in time"));
    }
    throw error;
  } finally {
    if (timer) clearTimeout(timer);
  }

  let data = null;
  try {
    data = await response.json();
  } catch (e) {
    data = null;
  }
  if (!response.ok) {
    const message = (data && data.error) || `Request failed (${response.status})`;
    if (response.status === 401 && !signedOut) leaveForLogin();
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return data || {};
}

function apiSend(url, method, body, options) {
  return apiFetch(url, {
    ...options,
    method: method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body)
  });
}

function formatSize(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(value >= 10 || unit === 0 ? 0 : 1)} ${units[unit]}`;
}

/* Disk sizes (free space, used / total): 1024 steps, at least GB, and the
   decimal separator of the interface language ("1,5 TB" in German). One
   formatter so the home strip, the sidebar and the settings say the same. */
function formatBytes(bytes) {
  const number = Number(bytes);
  if (!Number.isFinite(number) || number <= 0) return "0 GB";
  const units = ["GB", "TB", "PB"];
  let value = number / 1024 ** 3;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const digits = value >= 100 ? 0 : 1;
  const locale = window.UI_LANGUAGE === "de" ? "de-DE" : "en-US";
  try {
    return `${value.toLocaleString(locale, {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits
    })} ${units[unit]}`;
  } catch (e) {
    return `${value.toFixed(digits)} ${units[unit]}`;
  }
}

/* ===== Modals ===== */

/* Themes read body[data-modal] to react to a dialog being up, which beats
   every theme writing its own :has(.overlay.open) and breaking when a class
   gets renamed. Kept in one place so it cannot drift from reality. */
function syncModalState() {
  document.body.dataset.modal = document.querySelector(".overlay.open")
    ? "open"
    : "closed";
}

/* Focus moves into a dialog when it opens and back to what had it when the
   dialog closes, however it closes (button, backdrop, Escape, code). */
const MODAL_FOCUSABLE =
  'button:not([disabled]):not([hidden]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function focusIntoModal(overlay) {
  const dialog = overlay.querySelector('[role="dialog"], .modal') || overlay;
  const target = [...dialog.querySelectorAll(MODAL_FOCUSABLE)].find(
    (el) => el.offsetParent !== null
  );
  if (target) {
    target.focus({ preventScroll: true });
  } else {
    if (!dialog.hasAttribute("tabindex")) dialog.setAttribute("tabindex", "-1");
    dialog.focus({ preventScroll: true });
  }
}

let openedModals = 0;

/* The dialog on top: the one opened last */
function topOverlay() {
  return [...document.querySelectorAll(".overlay.open")].sort(
    (a, b) => (b._openedAt || 0) - (a._openedAt || 0)
  )[0];
}

/* Tab stays inside the open dialog, the page behind it is out of reach */
function keepFocusInside(event, overlay) {
  const dialog = overlay.querySelector('[role="dialog"], .modal') || overlay;
  const items = [...dialog.querySelectorAll(MODAL_FOCUSABLE)].filter((el) => el.offsetParent !== null);
  if (!items.length) return;
  const last = items[items.length - 1];
  const active = document.activeElement;
  const outside = !dialog.contains(active);
  if (event.shiftKey && (outside || active === items[0] || active === dialog)) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && (outside || active === last)) {
    event.preventDefault();
    items[0].focus();
  }
}

function openModal(id) {
  const overlay = document.getElementById(id);
  if (overlay) {
    if (!overlay.classList.contains("open")) {
      overlay._returnFocus = document.activeElement;
      openedModals = openedModals + 1;
      overlay._openedAt = openedModals;
    }
    overlay.classList.add("open");
    focusIntoModal(overlay);
  }
  syncModalState();
}

function closeOverlay(overlay, notify) {
  if (!overlay.classList.contains("open")) return;
  overlay.classList.remove("open");
  if (notify) overlay.dispatchEvent(new CustomEvent("modal-closed"));
  const back = overlay._returnFocus;
  overlay._returnFocus = null;
  if (back && document.contains(back) && overlay.contains(document.activeElement)) {
    back.focus({ preventScroll: true });
  } else if (back && document.contains(back) && document.activeElement === document.body) {
    back.focus({ preventScroll: true });
  }
}

function closeModal(id) {
  const overlay = document.getElementById(id);
  if (overlay) closeOverlay(overlay, false);
  syncModalState();
}

document.addEventListener("click", (event) => {
  const overlay = event.target.closest("[data-close-on-backdrop]");
  if (overlay && event.target === overlay) {
    closeOverlay(overlay, true);
    syncModalState();
    return;
  }

  const closeBtn = event.target.closest("[data-close-modal]");
  if (closeBtn) {
    const parent = closeBtn.closest(".overlay");
    if (parent) {
      closeOverlay(parent, true);
      syncModalState();
    }
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" && event.key !== "Tab") return;
  const overlay = topOverlay();
  if (!overlay) return;
  if (event.key === "Tab") {
    keepFocusInside(event, overlay);
    return;
  }
  closeOverlay(overlay, true);
  syncModalState();
});

/* ===== Mobile navigation ===== */
document.addEventListener("DOMContentLoaded", () => {
  const toggle = document.getElementById("navToggle");
  const nav = document.getElementById("mainNav");
  if (!toggle || !nav) return;
  toggle.addEventListener("click", () => {
    const open = nav.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
  });
});

function copyText(text) {
  // The UI runs on plain http in a LAN, where navigator.clipboard is missing
  if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
  return new Promise((resolve, reject) => {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (e) {
      ok = false;
    }
    area.remove();
    ok ? resolve() : reject(new Error("copy failed"));
  });
}
