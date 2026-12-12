"use strict";

const EXPLORER_ON = true;

(() => {
  const section = document.querySelector("[data-explorer]");
  if (!section) return;
  const link = document.querySelector("[data-explorer-link]");
  if (!EXPLORER_ON) {
    section.remove();
    if (link) link.remove();
    return;
  }

  const AXES = ["pojazdy", "przebieg_km", "moc_przylacza_kw"];
  const texts = section.dataset;
  const $ = (selector) => section.querySelector(selector);
  const fill = (template, values) => template.replace(/\{(\w+)\}/g, (_, key) => values[key]);
  const fmt = (value) => Number.isInteger(value) ? String(value) : String(Math.round(value * 10) / 10);

  let data;
  let season = "srednio";

  function index(name) {
    return Number($(`[data-x-axis="${name}"]`).value);
  }

  function value(name) {
    return data.osie[name][index(name)];
  }

  function bar(name, share) {
    for (const el of section.querySelectorAll(`[data-x-bar="${name}"]`)) {
      if (name === "limit") el.style.left = `${share * 100}%`;
      else el.style.width = `${share * 100}%`;
    }
  }

  function render() {
    for (const name of AXES) {
      const out = $(`[data-x-out="${name}"]`);
      out.textContent = out.dataset.unit ? `${value(name)} ${out.dataset.unit}` : String(value(name));
      $(`[data-x-axis="${name}"]`).setAttribute("aria-valuetext", out.textContent);
    }
    const cell = data.wyniki[index("pojazdy")][index("przebieg_km")][index("moc_przylacza_kw")];
    if (!cell) return;
    const [ready, proc, peak, over] = cell[season];
    const [full, trips, trip] = cell.bez_sterownika;
    const n = value("pojazdy");
    const kw = value("moc_przylacza_kw");
    const values = { ready, n, proc, peak: fmt(peak), over: fmt(over), kw, full: fmt(full), trip: fmt(trip) };

    const readyEl = $("[data-x-ready]");
    readyEl.textContent = fill(n === 1 ? texts.textReadyOne : texts.textReady, values);
    readyEl.classList.toggle("is-short", ready < n);
    $("[data-x-energy]").textContent = proc >= 100 ? texts.textEnergyFull : fill(texts.textEnergyShort, values);
    $("[data-x-peak]").textContent = fill(over > 0 ? texts.textPeakOver : texts.textPeak, values);

    const without = $("[data-x-without]");
    const key = trips ? "textWithoutTrip" : full > kw ? "textWithoutOver" : "textWithoutFits";
    without.textContent = fill(texts[key], values);
    without.classList.toggle("is-bad", full > kw);

    const scale = Math.max(full, peak, kw) * 1.08;
    bar("peak", peak / scale);
    bar("full", full / scale);
    bar("limit", kw / scale);
    $('[data-x-meter-value="peak"]').textContent = `${fmt(peak)} kW`;
    $('[data-x-meter-value="full"]').textContent = `${fmt(full)} kW`;
    $("[data-x-meter]").classList.toggle("full-over", full > kw);
    $("[data-x-meter]").classList.toggle("peak-over", over > 0);
  }

  function reset() {
    for (const name of AXES) {
      const input = $(`[data-x-axis="${name}"]`);
      const i = data.osie[name].indexOf(data.start[name]);
      input.value = String(i < 0 ? 0 : i);
    }
    render();
  }

  function setSeason(next) {
    season = next;
    for (const button of section.querySelectorAll("[data-x-season]")) {
      button.setAttribute("aria-pressed", String(button.dataset.xSeason === season));
    }
    render();
  }

  async function start() {
    try {
      const response = await fetch(section.dataset.source);
      if (!response.ok) throw new Error(`${response.status} ${section.dataset.source}`);
      data = await response.json();
    } catch (error) {
      console.error("Try your depot: no data", error);
      return;
    }
    for (const name of AXES) {
      const input = $(`[data-x-axis="${name}"]`);
      input.min = "0";
      input.max = String(data.osie[name].length - 1);
      input.step = "1";
      input.addEventListener("input", render);
    }
    $("[data-x-meter-label=\"peak\"]").textContent = texts.labelMeterPeak;
    $("[data-x-meter-label=\"full\"]").textContent = texts.labelMeterFull;
    for (const button of section.querySelectorAll("[data-x-season]")) {
      button.addEventListener("click", () => setSeason(button.dataset.xSeason));
    }
    $("[data-x-reset]").addEventListener("click", () => {
      setSeason("srednio");
      reset();
    });
    reset();
    section.hidden = false;
    if (link) link.hidden = false;
  }

  start();
})();
