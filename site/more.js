"use strict";

// Szczegóły schowane w <details class="more">. Otwierają się same, gdy link z nawigacji,
// kafla albo adresu strony prowadzi do środka, i na czas druku.
(() => {
  const targetOf = (hash) => {
    if (!hash || hash.length < 2) return null;
    try {
      return document.getElementById(decodeURIComponent(hash.slice(1)));
    } catch {
      return null;
    }
  };

  const openAround = (target) => {
    let opened = false;
    for (let box = target && target.closest("details"); box; box = box.parentElement && box.parentElement.closest("details")) {
      if (!box.open) opened = true;
      box.open = true;
    }
    return opened;
  };

  // Kliknięcie linku: otwórz przed przewinięciem, wtedy przeglądarka trafia w cel sama.
  document.addEventListener("click", (event) => {
    const link = event.target instanceof Element ? event.target.closest('a[href^="#"]') : null;
    if (link) openAround(targetOf(link.getAttribute("href")));
  });

  const reveal = () => {
    const target = targetOf(location.hash);
    if (openAround(target)) target.scrollIntoView();
  };
  addEventListener("hashchange", reveal);
  reveal();

  let closed = [];
  addEventListener("beforeprint", () => {
    closed = [...document.querySelectorAll("details:not([open])")];
    for (const box of closed) box.open = true;
  });
  addEventListener("afterprint", () => {
    for (const box of closed) box.open = false;
    closed = [];
  });
})();
