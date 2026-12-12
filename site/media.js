"use strict";

// Filmy z modelu 3D (video[data-clip]): grają tylko wtedy, gdy są na ekranie.
// Przy prefers-reduced-motion zostaje sam plakat: źródła mają media="(prefers-reduced-motion: no-preference)",
// a ten skrypt dodatkowo zatrzymuje film w przeglądarkach, które tego atrybutu nie znają.
(() => {
  const clips = [...document.querySelectorAll("video[data-clip]")];
  if (!clips.length) return;

  if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
    for (const clip of clips) {
      clip.removeAttribute("autoplay");
      clip.preload = "none";
      clip.pause();
      if (clip.currentTime > 0) clip.load();
    }
    return;
  }

  const play = (clip) => {
    const started = clip.play();
    if (started) started.catch(() => {});
  };

  if (!("IntersectionObserver" in window)) {
    clips.forEach(play);
    return;
  }

  const observer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (entry.isIntersecting) play(entry.target);
      else entry.target.pause();
    }
  }, { threshold: 0.25 });
  for (const clip of clips) observer.observe(clip);
})();
