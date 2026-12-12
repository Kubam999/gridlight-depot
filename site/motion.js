"use strict";

(() => {
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const DEMO_DIR = "../data/demo/";


  function reveals() {
    if (still || !("IntersectionObserver" in window)) return;
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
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
    document.documentElement.classList.add("fx");
    const pieces = "tbody tr, .facts > div, .modes > div, .findings > li, .limits > *, .stops > li, .steps-list > li, .chart-grid > *";
    for (const block of document.querySelectorAll("main > .band:not(#team) > .rv")) {
      [...block.querySelectorAll(pieces)].forEach((el, k) => {
        el.classList.add("bi");
        el.style.setProperty("--i", Math.min(k, 12));
      });
    }
    for (const svg of document.querySelectorAll(".diagram svg")) {
      [...svg.querySelectorAll(".diagram-box, .diagram-group, .diagram-power, .diagram-signal, .diagram-note")]
        .map((el) => ({ el, y: el.getBBox().y }))
        .sort((a, b) => a.y - b.y)
        .forEach(({ el }, k) => {
          el.style.setProperty("--i", k);
          if (el.matches(".diagram-power")) el.setAttribute("pathLength", "1");
        });
    }
    const bands = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add("seen");
        bands.unobserve(entry.target);
      }
    }, { rootMargin: "0px 0px -15% 0px" });
    for (const band of document.querySelectorAll("main > .band")) bands.observe(band);
  }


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


  const FRAME_MS = 520;
  const AWAY_FRAMES = 9;
  const HOLD_FRAMES = 8;
  const VIEW_W = 1200;
  const BAY_X = 250;
  const COMPACT = "(max-width: 900px)";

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
  const TWEEN_MS = FRAME_MS - 40;

  function roll(el, text) {
    const old = el.textContent;
    if (old === text) return;
    if (!/^\d{1,2}:\d{2}$/.test(text)) {
      el.textContent = text;
      return;
    }
    const sameShape = old.length === text.length;
    el.replaceChildren(...[...text].map((char, i) => {
      const span = document.createElement("span");
      span.textContent = char;
      if (!still && (!sameShape || old[i] !== char)) span.className = "roll";
      return span;
    }));
  }

  function count(el, to, format) {
    const from = el.tweenValue;
    el.tweenValue = to;
    cancelAnimationFrame(el.tweenFrame);
    if (still || from === undefined || from === to) {
      el.textContent = format(to);
      return;
    }
    const start = performance.now();
    const step = (now) => {
      const t = Math.min(1, (now - start) / TWEEN_MS);
      const eased = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2;
      el.textContent = format(from + (to - from) * eased);
      if (t < 1) el.tweenFrame = requestAnimationFrame(step);
    };
    el.tweenFrame = requestAnimationFrame(step);
  }

  function swapText(el, text) {
    if (el.textContent === text) return;
    el.textContent = text;
    if (still) return;
    el.classList.remove("swap");
    void el.offsetWidth;
    el.classList.add("swap");
  }

  function clockMinutes(text) {
    const [hours, minutes] = text.split(":").map(Number);
    return hours * 60 + minutes;
  }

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
      if (previous && !continues) for (let k = 0; k < AWAY_FRAMES; k += 1) frames.push({ step: previous, away: true });
      frames.push({ step });
    });
    for (let k = 0; k < HOLD_FRAMES; k += 1) frames.push({ step: steps[steps.length - 1] });
    return {
      frames,
      buses: steps[0].moc_kw.length,
      need: demo.potrzeba_kwh_na_pojazd,
      limit: demo.limit_kw,
      maxPower: Math.max(...steps.flatMap((step) => step.moc_kw)) || 1,
      base: Math.min(...steps.map((step) => step.budynek_kw)),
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
    let auto = !still;
    let switching = false;
    let onScreen = true;
    let lastWidth = 0;

    function build() {
      const width = svg.clientWidth || VIEW_W;
      const unit = VIEW_W / width;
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
      clearStars();
    }

    function clearStars() {
      const keepOut = [...figure.querySelectorAll(".readout, .scene-ctl")].map((el) => el.getBoundingClientRect());
      for (const star of svg.querySelectorAll(".s-star")) {
        const r = star.getBoundingClientRect();
        const hit = keepOut.some((b) => r.right > b.left - 14 && r.left < b.right + 14 && r.bottom > b.top - 14 && r.top < b.bottom + 14);
        star.style.display = hit ? "none" : "";
      }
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
      roll(clock, away ? texts.textClockAway : step.godzina);
      swapText(event, away ? texts.textAway
        : full ? (safe ? texts.textSafeFull : texts.textFull)
          : fill(safe ? texts.textSafe : workshop ? texts.textWorkshop : texts.textCharging));
      alarm.hidden = away || !step.alarm;
      count(draw, step.pobor_kw, (v) => number(Math.round(v * 10) / 10));
      draw.parentElement.classList.toggle("off", away);
      figure.cableGlow.style.opacity = (0.15 + (away ? 0 : 0.7 * Math.min(1, step.pobor_kw / run.limit))).toFixed(2);

      bays.forEach((bay, k) => {
        const charged = Math.min(1, step.energia_kwh[k] / run.need);
        const share = away ? 0 : step.moc_kw[k] / run.maxPower;
        bay.bus.classList.toggle("away", away);
        bay.fill.style.transform = `scaleX(${Math.max(0.02, charged).toFixed(3)})`;
        if (away) {
          bay.percent.tweenValue = undefined;
          bay.percent.textContent = "";
        } else {
          count(bay.percent, charged * 100, (v) => `${Math.round(v)}%`);
        }
        bay.led.style.opacity = (0.2 + 0.8 * share).toFixed(2);
        bay.glow.style.opacity = (glow * share).toFixed(2);
        bay.cone.style.opacity = share.toFixed(2);
      });
    }

    function sync() {
      const shouldRun = playing && onScreen && !document.hidden && !still;
      if (shouldRun && !timer) {
        timer = setInterval(() => {
          if (switching) return;
          if (auto && index + 1 >= run.frames.length) {
            advance();
            return;
          }
          index = (index + 1) % run.frames.length;
          show(run.frames[index]);
        }, FRAME_MS);
      } else if (!shouldRun && timer) {
        clearInterval(timer);
        timer = null;
      }
    }

    function advance() {
      const current = scenarioButtons.findIndex((button) => button.getAttribute("aria-pressed") === "true");
      const next = scenarioButtons[(current + 1) % scenarioButtons.length];
      switching = true;
      select(next.dataset.sceneScenario)
        .catch((error) => {
          auto = false;
          console.warn(`GridLight site: scenario not loaded (${error.message})`);
        })
        .finally(() => {
          switching = false;
        });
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
      if (auto) {
        for (const button of scenarioButtons) {
          const name = button.dataset.sceneScenario;
          if (!runs.has(name)) runs.set(name, loadRun(name, figure.dataset.sceneMode));
          runs.get(name).catch(() => {});
        }
      }
    } catch (error) {
      console.warn(`GridLight site: hero scene not shown (${error.message})`);
      figure.hidden = true;
      return;
    }

    for (const button of scenarioButtons) {
      button.addEventListener("click", () => {
        auto = false;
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
    new ResizeObserver(() => {
      if (svg.clientWidth === lastWidth) return;
      build();
      show(run.frames[index]);
    }).observe(svg);
    sync();
  }


  reveals();
  navigation();
  for (const figure of document.querySelectorAll("[data-scene]")) scene(figure);
})();
