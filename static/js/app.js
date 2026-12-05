/* TaskCo: dark mode, yon menyu (yig'ish, kengligini o'zgartirish, chap/o'ngga ko'chirish). Sozlamalar brauzerda saqlanadi. */
(function () {
  "use strict";
  const html = document.documentElement;
  const store = {
    get: (k, d) => { try { return localStorage.getItem("taskco." + k) ?? d; } catch (e) { return d; } },
    set: (k, v) => { try { localStorage.setItem("taskco." + k, v); } catch (e) { /* ignore */ } },
  };

  // ---- Dark mode ----
  function setTheme(t) {
    html.setAttribute("data-bs-theme", t);
    store.set("theme", t);
    document.querySelectorAll("[data-theme-icon]").forEach(el => { el.textContent = t === "dark" ? "☀️" : "🌙"; });
  }
  setTheme(html.getAttribute("data-bs-theme") || "light");
  document.querySelectorAll("[data-action=theme]").forEach(btn =>
    btn.addEventListener("click", () => setTheme(html.getAttribute("data-bs-theme") === "dark" ? "light" : "dark")));

  // ---- Yon menyu ----
  const app = document.querySelector(".app");
  const sidebar = document.getElementById("sidebar");
  if (!app || !sidebar) return;

  const MIN = 180, MAX = 420;
  function applyWidth(w) { app.style.setProperty("--sidebar-w", w + "px"); }
  applyWidth(+store.get("sidebarWidth", 240));
  if (store.get("sidebarCollapsed", "0") === "1") app.classList.add("collapsed");
  app.dataset.side = store.get("sidebarSide", "left");

  document.querySelectorAll("[data-action=collapse]").forEach(btn => btn.addEventListener("click", () => {
    app.classList.toggle("collapsed");
    store.set("sidebarCollapsed", app.classList.contains("collapsed") ? "1" : "0");
  }));
  document.querySelectorAll("[data-action=swap-side]").forEach(btn => btn.addEventListener("click", () => {
    app.dataset.side = app.dataset.side === "right" ? "left" : "right";
    store.set("sidebarSide", app.dataset.side);
  }));
  document.querySelectorAll("[data-action=mobile-menu]").forEach(btn =>
    btn.addEventListener("click", () => app.classList.toggle("mobile-open")));
  document.querySelector(".sidebar-backdrop")?.addEventListener("click", () => app.classList.remove("mobile-open"));

  // Kenglikni sichqoncha bilan sudrab o'zgartirish
  const handle = sidebar.querySelector(".sidebar-resizer");
  if (handle) {
    let dragging = false;
    handle.addEventListener("pointerdown", e => {
      if (app.classList.contains("collapsed")) return;
      dragging = true; handle.setPointerCapture(e.pointerId); document.body.classList.add("resizing");
    });
    handle.addEventListener("pointermove", e => {
      if (!dragging) return;
      const rect = sidebar.getBoundingClientRect();
      const w = app.dataset.side === "right" ? rect.right - e.clientX : e.clientX - rect.left;
      const clamped = Math.max(MIN, Math.min(MAX, Math.round(w)));
      applyWidth(clamped); store.set("sidebarWidth", clamped);
    });
    const stop = () => { dragging = false; document.body.classList.remove("resizing"); };
    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);
    handle.addEventListener("dblclick", () => { applyWidth(240); store.set("sidebarWidth", 240); });
  }
})();
