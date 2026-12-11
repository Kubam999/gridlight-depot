/* GridLight Depot, motyw strony: ciemny (czarny, domyślny) albo jasny (biały).
 *
 * Ładuje się w <head> bez defer, żeby ustawić <html data-theme> przed pierwszym malowaniem
 * (bez mignięcia złego motywu). Kolejność wyboru:
 *   1. wybór z przycisku zapisany w localStorage,
 *   2. FOLLOW_SYSTEM = true: ustawienie systemu (prefers-color-scheme),
 *   3. ciemny.
 * Kolory obu motywów są w style.css (:root i :root[data-theme="light"]).
 */
"use strict";

(() => {
  const KEY = "gridlight-theme";
  const FOLLOW_SYSTEM = false;   // true: bez zapisanego wyboru strona idzie za ustawieniem systemu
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

  apply(preferred());

  document.addEventListener("DOMContentLoaded", () => {
    apply(root.dataset.theme);
    const button = document.querySelector("[data-theme-toggle]");
    if (!button) return;
    button.addEventListener("click", () => {
      const next = root.dataset.theme === "light" ? "dark" : "light";
      root.classList.add("theme-switching");
      apply(next);
      try { localStorage.setItem(KEY, next); } catch { /* tryb prywatny: wybór działa do odświeżenia */ }
      setTimeout(() => root.classList.remove("theme-switching"), 300);
    });
  });

  // bez zapisanego wyboru strona idzie za zmianą ustawienia systemu (tylko gdy FOLLOW_SYSTEM)
  systemLight.addEventListener("change", () => {
    if (FOLLOW_SYSTEM && !stored()) apply(preferred());
  });
})();
