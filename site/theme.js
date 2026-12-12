"use strict";

(() => {
  const KEY = "gridlight-theme";
  const FOLLOW_SYSTEM = false;
  const BAR = { dark: "#050607", light: "#ffffff" };
  const root = document.documentElement;
  const systemLight = matchMedia("(prefers-color-scheme: light)");

  function stored() {
    try { return localStorage.getItem(KEY); } catch { return null; }
  }

  function preferred() {
    const saved = stored();
    if (saved === "dark" || saved === "light") return saved;
    return FOLLOW_SYSTEM && systemLight.matches ? "light" : "dark";
  }

  function apply(theme) {
    root.dataset.theme = theme;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = BAR[theme];
    const button = document.querySelector("[data-theme-toggle]");
    if (button) {
      button.setAttribute("aria-pressed", String(theme === "light"));
      button.setAttribute("aria-label", theme === "light" ? button.dataset.labelDark : button.dataset.labelLight);
    }
  }

  function switchTo(next, button) {
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (still) {
      apply(next);
      return;
    }
    if (!document.startViewTransition) {
      root.classList.add("theme-switching");
      apply(next);
      setTimeout(() => root.classList.remove("theme-switching"), 520);
      return;
    }
    const box = button.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    root.classList.add("theme-revealing");
    const transition = document.startViewTransition(() => apply(next));
    transition.ready.then(() => {
      root.animate(
        { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
        { duration: 650, easing: "cubic-bezier(0.65, 0, 0.35, 1)", pseudoElement: "::view-transition-new(root)" }
      );
    }).catch(() => {});
    transition.finished.finally(() => root.classList.remove("theme-revealing"));
  }

  apply(preferred());

  document.addEventListener("DOMContentLoaded", () => {
    apply(root.dataset.theme);
    const button = document.querySelector("[data-theme-toggle]");
    if (!button) return;
    button.addEventListener("click", () => {
      const next = root.dataset.theme === "light" ? "dark" : "light";
      try { localStorage.setItem(KEY, next); } catch {}
      switchTo(next, button);
    });
  });

  systemLight.addEventListener("change", () => {
    if (FOLLOW_SYSTEM && !stored()) apply(preferred());
  });
})();
