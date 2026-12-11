/* GridLight Depot, ruch na stronie projektu.
 *
 * Ten plik robi trzy rzeczy i żadna z nich nie zmienia treści ani liczb (te wstawia app.js):
 *   1. bloki sekcji pojawiają się przy przewijaniu, wykresy rysują się od lewej,
 *   2. nawigacja podświetla sekcję, którą widać,
 *   3. scena w hero odtwarza jeden postój w zajezdni krok po kroku.
 * Scena nie ma własnych liczb: przebieg wczytuje z ../data/demo/<scenariusz>.json (tak jak app.js),
 * a skale (pełna bateria, najjaśniejsza ładowarka, obciążenie bazowe budynku) wylicza z tego przebiegu.
 * Stałe w tym pliku to tylko wymiary rysunku i tempo animacji. Teksty podpisów są w index.html
 * (atrybuty data-text-* i data-label-* elementu .scene). Wygląd: style.css (klasy .rv, .wipe, .s-*).
 * Przy prefers-reduced-motion nic się nie rusza: bloki są widoczne od razu, a scena pokazuje koniec postoju.
 */
"use strict";

(() => {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const DEMO_DIR = "../data/demo/";

  // ---------------------------------------------------------------- pojawianie się przy przewijaniu

  function reveals() {
    if (still || !("IntersectionObserver" in window)) return;
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        // widoczny albo już przewinięty (np. po wejściu na stronę z kotwicą)
        if (!entry.isIntersecting && entry.boundingClientRect.bottom >= 0) continue;
        entry.target.classList.add("in");
        observer.unobserve(entry.target);
      }
    }, { rootMargin: "0px 0px -8% 0px" });
    const mark = (selector, name) => {
      for (const el of document.querySelectorAll(selector)) {
        el.classList.add(name);
        observer.observe(el);
      }
    };
    mark("main > .band > *, .steps", "rv");
    mark(".chart", "wipe");
  }

  // ---------------------------------------------------------------- bieżąca sekcja w nawigacji

  function navigation() {
    if (!("IntersectionObserver" in window)) return;
    const links = [...document.querySelectorAll('.site-header nav a[href^="#"]')];
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        for (const link of links) {
          if (link.getAttribute("href") === `#${entry.target.id}`) link.setAttribute("aria-current", "true");
          else link.removeAttribute("aria-current");
        }
      }
    }, { rootMargin: "-40% 0px -55% 0px" });
    for (const link of links) {
      const section = document.querySelector(link.getAttribute("href"));
      if (section) observer.observe(section);
    }
  }

  // ---------------------------------------------------------------- scena w hero

  const FRAME_MS = 230;          // czas jednego kroku symulacji na ekranie
  const AWAY_FRAMES = 9;         // tyle klatek autobusy są na trasie
  const HOLD_FRAMES = 8;         // tyle klatek stoi ostatni krok, zanim postój zacznie się od nowa
  const VIEW_W = 1200;           // szerokość rysunku w jego jednostkach
  const BAY_X = 250;             // początek stanowisk ładowania
  const COMPACT = "(max-width: 900px)";   // ten sam próg co w style.css: odczyt nad rysunkiem

  const BUS = `
    <rect class="s-bus" width="230" height="92" rx="12"/>
    <rect class="s-win" x="14" y="12" width="34" height="30" rx="4"/>
    <rect class="s-win" x="56" y="12" width="34" height="30" rx="4"/>
    <rect class="s-win" x="98" y="12" width="34" height="30" rx="4"/>
    <rect class="s-win" x="140" y="12" width="34" height="30" rx="4"/>
    <rect class="s-batt" x="14" y="56" width="160" height="12" rx="3"/>
    <rect class="s-door" x="182" y="12" width="36" height="76" rx="3"/>
    <rect class="s-head" x="222" y="66" width="8" height="10" rx="2"/>
    <rect class="s-stripe" y="74" width="230" height="4"/>
    <circle class="s-wheel" cx="46" cy="94" r="16"/><circle class="s-hub" cx="46" cy="94" r="6"/>
    <circle class="s-wheel" cx="186" cy="94" r="16"/><circle class="s-hub" cx="186" cy="94" r="6"/>`;

  const number = (value) => value.toLocaleString("en-US", { maximumFractionDigits: 1 });

  function clockMinutes(text) {
    const [hours, minutes] = text.split(":").map(Number);
    return hours * 60 + minutes;
  }

  /* Przebieg jednego scenariusza i skale, które z niego wynikają. */
  async function loadRun(name, mode) {
    const response = await fetch(`${DEMO_DIR}${name}.json`);
    if (!response.ok) throw new Error(`${name}: HTTP ${response.status}`);
    const demo = await response.json();
    const steps = demo.tryby[mode].kroki;
    const stepMinutes = Math.round(demo.krok_h * 60);
    const frames = [];
    steps.forEach((step, i) => {
      const previous = steps[i - 1];
      const continues = previous
        && (clockMinutes(previous.godzina) + stepMinutes) % (24 * 60) === clockMinutes(step.godzina);
      // przerwa na osi czasu: autobusy wyjeżdżają na trasę z tym, co naładowały do tej pory
      if (previous && !continues) for (let k = 0; k < AWAY_FRAMES; k += 1) frames.push({ step: previous, away: true });
      frames.push({ step });
    });
    for (let k = 0; k < HOLD_FRAMES; k += 1) frames.push({ step: steps[steps.length - 1] });
    return {
      frames,
      buses: steps[0].moc_kw.length,
      need: demo.potrzeba_kwh_na_pojazd,                                  // pełna bateria na rysunku
      limit: demo.limit_kw,
      maxPower: Math.max(...steps.flatMap((step) => step.moc_kw)) || 1,   // najjaśniejsza ładowarka
      base: Math.min(...steps.map((step) => step.budynek_kw)),            // budynek bez warsztatu
    };
  }

  async function scene(figure) {
    const svg = figure.querySelector("svg");
    const part = (name) => figure.querySelector(`[data-scene-${name}]`);
    const clock = part("clock");
    const event = part("event");
    const alarm = part("alarm");
    const draw = part("draw");
    const playButton = part("play");
    const scenarioButtons = [...figure.querySelectorAll("[data-scene-scenario]")];
    const texts = figure.dataset;
    const glow = parseFloat(getComputedStyle(figure).getPropertyValue("--glow")) || 0.5;
    const runs = new Map();
    let run;
    let bays = [];
    let index = 0;
    let timer = null;
    let playing = !still;
    let onScreen = true;
    let lastWidth = 0;

    function build() {
      const width = svg.clientWidth || VIEW_W;
      const unit = VIEW_W / width;                        // jednostki rysunku na piksel ekranu
      const compact = matchMedia(COMPACT).matches;
      const cableY = compact ? Math.round(16 * unit + 12) : 162;
      const groundY = cableY + 214;
      const strip = compact ? Math.max(54, Math.round(13 * unit + 22)) : 54;
      const pitch = (VIEW_W - BAY_X - 20) / run.buses;
      const scale = Math.min(1, (pitch - 36) / 250);
      const roofY = groundY - 178 * scale;

      let stars = "";
      for (let k = 0; k < 40; k += 1) {
        stars += `<circle class="s-star" cx="${(k * 293) % VIEW_W}" cy="${6 + (k * 47) % Math.max(14, cableY - 24)}"
          r="${k % 3 ? 1 : 1.6}" style="animation-delay:${(k % 7) * 0.6}s"/>`;
      }
      const windows = [[18, -106, ""], [60, -106, " s-ws"], [102, -106, ""], [18, -66, " s-ws"], [60, -66, " s-ws"],
                       [102, -66, " s-ws"]]
        .map(([x, y, workshop]) => `<rect class="s-ow${workshop}" x="${x}" y="${y}" width="30" height="22"/>`).join("");
      const buildingLabel = compact
        ? `<text class="s-txt" x="40" y="${groundY + strip / 2}" dominant-baseline="middle">${texts.labelBuilding}</text>`
        : `<text class="s-txt" x="40" y="${groundY - 138}">${texts.labelBuilding}</text>`;

      let stalls = "";
      for (let k = 0; k < run.buses; k += 1) {
        const x = BAY_X + k * pitch;
        stalls += `
          <g transform="translate(${x} ${groundY}) scale(${scale})">
            <path class="s-cone" fill="url(#scene-lamp)" d="M13 -166 L-40 0 H66 Z"/>
            <ellipse class="s-glow" cx="155" cy="-6" rx="150" ry="26"/>
            <rect class="s-post" y="-104" width="26" height="104" rx="4"/>
            <rect class="s-led" x="8" y="-92" width="10" height="40" rx="2"/>
            <g class="s-busg" style="--away:${Math.round((VIEW_W - x) / scale + 60)}px;transition-delay:${k * 0.12}s">
              <g transform="translate(40 -110)">${BUS}
                <rect class="s-fill" x="14" y="56" width="160" height="12" rx="3"/>
              </g>
            </g>
          </g>
          <text class="s-pct" x="${x + 155 * scale}" y="${groundY - 119 * scale}" text-anchor="middle"></text>`;
      }

      svg.setAttribute("viewBox", `0 0 ${VIEW_W} ${groundY + strip}`);
      svg.style.setProperty("--u", unit.toFixed(3));
      svg.innerHTML = `
        <defs>
          <linearGradient id="scene-lamp" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" style="stop-color:var(--amber);stop-opacity:.35"/>
            <stop offset="1" style="stop-color:var(--amber);stop-opacity:0"/>
          </linearGradient>
        </defs>
        ${stars}
        <path class="s-cableglow" d="M0 ${cableY} H${VIEW_W}"/>
        <path class="s-cable" d="M0 ${cableY} H${VIEW_W}"/>
        <path class="s-pulse" d="M${VIEW_W} ${cableY} H0"/>
        <text class="s-txtc" x="${VIEW_W - 24}" y="${cableY - 10}" text-anchor="end">${texts.labelLimit} ${number(run.limit)} ${texts.unit}</text>
        <rect class="s-ground" y="${groundY}" width="${VIEW_W}" height="${strip}"/>
        <g transform="translate(40 ${groundY})">
          <rect class="s-office" y="-128" width="150" height="128" rx="4"/>
          ${windows}
          <rect class="s-panel" x="156" y="-58" width="26" height="40" rx="3"/>
          <circle class="s-meter" cx="169" cy="-44" r="5"/>
        </g>
        ${buildingLabel}
        <rect class="s-roof" x="${BAY_X - 30}" y="${roofY}" width="${run.buses * pitch}" height="${12 * scale}" rx="2"/>
        <rect class="s-pillar" x="${BAY_X - 26}" y="${roofY + 12 * scale}" width="8" height="${166 * scale}"/>
        <rect class="s-pillar" x="${BAY_X - 50 + run.buses * pitch}" y="${roofY + 12 * scale}" width="8" height="${166 * scale}"/>
        ${stalls}`;

      const all = (selector) => [...svg.querySelectorAll(selector)];
      const [fills, percents, leds, glows, cones, buses] = [".s-fill", ".s-pct", ".s-led", ".s-glow", ".s-cone", ".s-busg"]
        .map(all);
      bays = fills.map((fill, k) => ({ fill, percent: percents[k], led: leds[k], glow: glows[k], cone: cones[k],
                                       bus: buses[k] }));
      figure.cableGlow = svg.querySelector(".s-cableglow");
      lastWidth = svg.clientWidth;
    }

    function show(frame) {
      const { step, away = false } = frame;
      const safe = !away && step.stan === "safe";
      const workshop = !away && step.budynek_kw > run.base;
      const full = step.energia_kwh.every((energy) => energy >= run.need - 1e-6);
      const power = away ? 0 : Math.max(...step.moc_kw);
      const fill = (text) => text
        .replace("{kw}", number(power))
        .replace("{building}", number(step.budynek_przyjety_kw ?? step.budynek_kw));

      figure.classList.toggle("safe", safe);
      figure.classList.toggle("workshop", workshop);
      figure.classList.toggle("over", !away && step.pobor_kw > run.limit);
      clock.textContent = away ? texts.textClockAway : step.godzina;
      event.textContent = away ? texts.textAway
        : full ? (safe ? texts.textSafeFull : texts.textFull)
          : fill(safe ? texts.textSafe : workshop ? texts.textWorkshop : texts.textCharging);
      alarm.hidden = away || !step.alarm;
      draw.textContent = number(step.pobor_kw);
      draw.parentElement.classList.toggle("off", away);      // w czasie kursu nie ma danych o poborze
      figure.cableGlow.style.opacity = (0.15 + (away ? 0 : 0.7 * Math.min(1, step.pobor_kw / run.limit))).toFixed(2);

      bays.forEach((bay, k) => {
        const charged = Math.min(1, step.energia_kwh[k] / run.need);
        const share = away ? 0 : step.moc_kw[k] / run.maxPower;
        bay.bus.classList.toggle("away", away);
        bay.fill.style.transform = `scaleX(${Math.max(0.02, charged).toFixed(3)})`;
        bay.percent.textContent = away ? "" : `${Math.round(charged * 100)}%`;
        bay.led.style.opacity = (0.2 + 0.8 * share).toFixed(2);
        bay.glow.style.opacity = (glow * share).toFixed(2);
        bay.cone.style.opacity = share.toFixed(2);
      });
    }

    function sync() {
      const shouldRun = playing && onScreen && !document.hidden && !still;
      if (shouldRun && !timer) {
        timer = setInterval(() => {
          index = (index + 1) % run.frames.length;
          show(run.frames[index]);
        }, FRAME_MS);
      } else if (!shouldRun && timer) {
        clearInterval(timer);
        timer = null;
      }
    }

    async function select(name) {
      if (!runs.has(name)) runs.set(name, loadRun(name, figure.dataset.sceneMode));
      const next = await runs.get(name);
      const rebuild = !run || next.buses !== run.buses;
      run = next;
      for (const button of scenarioButtons) {
        button.setAttribute("aria-pressed", String(button.dataset.sceneScenario === name));
      }
      if (rebuild) build();
      index = still ? run.frames.length - 1 : 0;
      show(run.frames[index]);
    }

    try {
      await select(figure.dataset.sceneSource);
    } catch (error) {
      console.warn(`GridLight site: hero scene not shown (${error.message})`);
      figure.hidden = true;
      return;
    }

    for (const button of scenarioButtons) {
      button.addEventListener("click", () => {
        select(button.dataset.sceneScenario).catch((error) => {
          console.warn(`GridLight site: scenario not loaded (${error.message})`);
        });
      });
    }
    if (playButton) {
      playButton.addEventListener("click", () => {
        playing = !playing;
        playButton.textContent = playing ? texts.labelPause : texts.labelPlay;
        sync();
      });
    }
    document.addEventListener("visibilitychange", sync);
    if ("IntersectionObserver" in window) {
      new IntersectionObserver(([entry]) => {
        onScreen = entry.isIntersecting;
        sync();
      }).observe(figure);
    }
    // napisy i układ sceny zależą od szerokości, więc po zmianie rozmiaru rysujemy ją od nowa
    new ResizeObserver(() => {
      if (svg.clientWidth === lastWidth) return;
      build();
      show(run.frames[index]);
    }).observe(svg);
    sync();
  }

  // ---------------------------------------------------------------- start

  reveals();
  navigation();
  for (const figure of document.querySelectorAll("[data-scene]")) scene(figure);
})();
