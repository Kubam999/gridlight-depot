/* GridLight Depot, strona projektu.
 *
 * Treść jest w index.html, wygląd w style.css. Ten plik robi trzy rzeczy:
 *   1. wczytuje dane z ../data/ i wstawia liczby w elementy z atrybutem data-value,
 *   2. rysuje wykresy przebiegu doby (elementy .chart-group),
 *   3. osadza stronę 3D, jeśli plik z atrybutu data-src istnieje.
 * Nie ma tu żadnych liczb zajezdni ani logiki podziału mocy: wszystko przychodzi z plików danych.
 * Opis atrybutów: site/README.md.
 */
"use strict";

const FILES = {
  params: "../data/params.json",
  planFile: "../data/plan_referencyjny.json",
  expected: "../data/expected_results.json",
};
const DEMO_DIR = "../data/demo/";
const SVG_NS = "http://www.w3.org/2000/svg";

// ---------------------------------------------------------------- dane

async function loadJson(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
  return response.json();
}

/* Źródła, od których zaczynają się ścieżki w data-value:
 *   params    data/params.json
 *   plan      data/plan_referencyjny.json, klucz plan (zajezdnia referencyjna)
 *   survey    data/plan_referencyjny.json, klucz przebieg_z_ankiet (lista wariantów)
 *   demo      data/demo/<nazwa>.json dla każdej nazwy z params.scenariusze_demo
 *   expected  data/expected_results.json
 */
async function loadData() {
  const [params, planFile, expected] = await Promise.all(
    [FILES.params, FILES.planFile, FILES.expected].map(loadJson));
  const names = Object.keys(params.scenariusze_demo).filter((name) => !name.startsWith("_"));
  const demos = await Promise.all(names.map((name) => loadJson(`${DEMO_DIR}${name}.json`)));
  return {
    params,
    plan: planFile.plan,
    survey: planFile.przebieg_z_ankiet,
    expected,
    demo: Object.fromEntries(names.map((name, i) => [name, demos[i]])),
  };
}

/* Wartość pod ścieżką "zrodlo.klucz.klucz.0"; undefined, gdy ścieżki nie ma. */
function lookup(data, path) {
  let node = data;
  for (const key of path.split(".")) {
    if (node === null || typeof node !== "object" || !Object.prototype.hasOwnProperty.call(node, key)) {
      return undefined;
    }
    node = node[key];
  }
  return node;
}

// ---------------------------------------------------------------- liczby w tekście

function clockText(hours) {
  const minutes = Math.round(hours * 60) % (24 * 60);
  return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
}

function numberText(value, digits) {
  const options = digits === undefined
    ? { maximumFractionDigits: 2 }
    : { minimumFractionDigits: digits, maximumFractionDigits: digits };
  return value.toLocaleString("en-US", options);
}

/* Tekst dla wartości z danych; undefined, gdy wartości nie da się pokazać.
 * data-format: clock (godziny → GG:MM), minutes (godziny → minuty), percent (ułamek → procenty).
 * data-digits: stała liczba miejsc po przecinku. data-true / data-false: tekst dla wartości logicznej. */
function valueText(value, el) {
  if (typeof value === "boolean") return value ? el.dataset.true : el.dataset.false;
  if (typeof value === "string") return value;
  if (typeof value !== "number" || !Number.isFinite(value)) return undefined;
  const { format } = el.dataset;
  if (format === "clock") return clockText(value);
  const scaled = format === "minutes" ? value * 60 : format === "percent" ? value * 100 : value;
  return numberText(scaled, el.dataset.digits === undefined ? undefined : Number(el.dataset.digits));
}

/* Wstawia liczby. Zwraca listę ścieżek, których nie udało się wypełnić.
 * null w danych (np. kwota bez stawki) pokazujemy tekstem z data-empty elementu albo jego przodka. */
function fillValues(data) {
  const missing = [];
  for (const el of document.querySelectorAll("[data-value]")) {
    const path = el.dataset.value;
    const value = lookup(data, path);
    const holder = el.closest("[data-empty]");
    if (value === null && holder) {
      el.textContent = holder.dataset.empty;
      el.classList.add("is-pending");
      continue;
    }
    const text = value === undefined || value === null ? undefined : valueText(value, el);
    if (text === undefined) {
      missing.push(path);
      el.textContent = "?";
      el.classList.add("is-missing");
      continue;
    }
    el.textContent = text;
    // zaczep dla stylu: wiersz tabeli, w którym ścieżka nie domyka zadania (np. „All buses finish the day: no”)
    if (value === false) {
      el.classList.add("is-false");
      el.closest("tr")?.classList.add("fails-task");
    }
  }
  // data-if-null: element widoczny tylko wtedy, gdy wartość pod ścieżką to null
  for (const el of document.querySelectorAll("[data-if-null]")) {
    const value = lookup(data, el.dataset.ifNull);
    if (value === undefined) missing.push(el.dataset.ifNull);
    el.hidden = value !== null;
  }
  return missing;
}

// ---------------------------------------------------------------- wykres doby

function svgNode(name, attributes = {}, text) {
  const node = document.createElementNS(SVG_NS, name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

function clockMinutes(text) {
  const [hours, minutes] = text.split(":").map(Number);
  return hours * 60 + minutes;
}

/* Kroki podzielone na odcinki ciągłe na zegarze (noc, potem przerwa w południe). */
function segments(steps, stepH) {
  const out = [];
  steps.forEach((step, i) => {
    const previous = steps[i - 1];
    const continues = previous
      && (clockMinutes(previous.godzina) + Math.round(stepH * 60)) % (24 * 60) === clockMinutes(step.godzina);
    if (!continues) out.push([]);
    out[out.length - 1].push(step);
  });
  return out;
}

/* Okrągły krok osi: 1, 2 albo 5 razy potęga dziesięciu. */
function niceStep(raw) {
  const power = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map((m) => m * power).find((step) => step >= raw - 1e-9);
}

/* Ścieżka schodkowa między dolną a górną wartością każdego kroku. */
function stepArea(points) {
  const top = points.map((p) => `L${p.x0} ${p.yTop} L${p.x1} ${p.yTop}`).join(" ");
  const bottom = [...points].reverse().map((p) => `L${p.x1} ${p.yBottom} L${p.x0} ${p.yBottom}`).join(" ");
  return `M${points[0].x0} ${points[0].yBottom} ${top} ${bottom} Z`;
}

function stepLine(points) {
  return points.map((p, i) => `${i ? "L" : "M"}${p.x0} ${p.yTop} L${p.x1} ${p.yTop}`).join(" ");
}

let chartCount = 0;

/* Jeden wykres: budynek na dole, ładowarki na nim, linia mocy umownej, część ponad limitem zakreskowana.
 * Rozmiary biorą się z CSS (wysokość i czcionka elementu .chart-plot), kolory z klas w style.css. */
function drawChart(plot, steps, view) {
  const width = plot.clientWidth;
  const height = plot.clientHeight;
  if (!width || !height) return;
  const em = parseFloat(getComputedStyle(plot).fontSize);
  const margin = { top: 2 * em, right: 0.4 * em, bottom: 1.8 * em, left: 2.4 * em };
  const gap = 1.4 * em;                                  // przerwa na osi czasu, gdy autobusy są na kursie
  const parts = segments(steps, view.stepH);
  const stepWidth = (width - margin.left - margin.right - gap * (parts.length - 1)) / steps.length;
  const y = (kw) => margin.top + (1 - kw / view.yMax) * (height - margin.top - margin.bottom);
  const id = `chart-${chartCount += 1}`;

  const svg = svgNode("svg", { viewBox: `0 0 ${width} ${height}`, width, height, "aria-hidden": "true" });
  const defs = svgNode("defs");
  const hatch = svgNode("pattern", { id: `${id}-hatch`, width: 6, height: 6, patternUnits: "userSpaceOnUse",
                                     patternTransform: "rotate(45)" });
  hatch.append(svgNode("rect", { class: "chart-over-fill", width: 6, height: 6 }),
               svgNode("line", { class: "chart-over-line", x1: 0, y1: 0, x2: 0, y2: 6 }));
  defs.append(hatch);
  svg.append(defs);

  // oś Y: siatka i opisy
  for (let kw = 0; kw <= view.yMax + 1e-9; kw += view.yStep) {
    svg.append(svgNode("line", { class: kw === 0 ? "chart-axis" : "chart-grid-line",
                                 x1: margin.left, x2: width - margin.right, y1: y(kw), y2: y(kw) }));
    svg.append(svgNode("text", { class: "chart-tick", x: margin.left - 0.4 * em, y: y(kw), dy: "0.32em",
                                 "text-anchor": "end" }, numberText(kw)));
  }
  svg.append(svgNode("text", { class: "chart-tick", x: 0, y: 1.1 * em }, view.unit));

  // odcinki czasu
  const columns = [];                                     // kroki z położeniem, do podpowiedzi
  const pxPerHour = stepWidth / view.stepH;
  const tickEvery = [1, 2, 3, 4, 6, 12].find((h) => h * pxPerHour >= 3.4 * em) || 12;
  let x = margin.left;
  for (const part of parts) {
    const points = part.map((step, i) => ({
      step,
      x0: x + i * stepWidth,
      x1: x + (i + 1) * stepWidth,
    }));
    const building = points.map((p) => ({ ...p, yBottom: y(0), yTop: y(p.step.budynek_kw) }));
    const chargers = points.map((p) => ({ ...p, yBottom: y(p.step.budynek_kw), yTop: y(p.step.pobor_kw) }));
    svg.append(svgNode("path", { class: "chart-building", d: stepArea(building) }));
    svg.append(svgNode("path", { class: "chart-chargers", d: stepArea(chargers) }));
    svg.append(svgNode("path", { class: "chart-separator", d: stepLine(building) }));
    const over = points.filter((p) => p.step.pobor_kw > view.limit)
      .map((p) => ({ ...p, yBottom: y(view.limit), yTop: y(p.step.pobor_kw) }));
    if (over.length) {
      const runs = [];                                    // sąsiednie kroki ponad limitem jako jeden kształt
      over.forEach((p, i) => {
        if (!i || over[i - 1].x1 !== p.x0) runs.push([]);
        runs[runs.length - 1].push(p);
      });
      for (const run of runs) {
        svg.append(svgNode("path", { class: "chart-over", d: stepArea(run), fill: `url(#${id}-hatch)` }));
      }
    }
    // oś X: godzina początku odcinka i potem co tickEvery godzin
    const startMinutes = clockMinutes(part[0].godzina);
    const partWidth = part.length * stepWidth;
    for (const p of points) {
      const sinceStart = (clockMinutes(p.step.godzina) - startMinutes + 24 * 60) % (24 * 60);
      const offset = p.x0 - x;
      const fits = partWidth - offset >= 1.6 * em || offset === 0;
      if (sinceStart % (tickEvery * 60) === 0 && fits) {
        svg.append(svgNode("line", { class: "chart-axis", x1: p.x0, x2: p.x0, y1: y(0), y2: y(0) + 0.3 * em }));
        svg.append(svgNode("text", { class: "chart-tick", x: p.x0, y: y(0) + 1.3 * em,
                                     "text-anchor": offset === 0 ? "start" : "middle" }, p.step.godzina));
      }
    }
    columns.push(...points);
    x += partWidth + gap;
  }

  // moc umowna: linia i podpis
  svg.append(svgNode("line", { class: "chart-limit", x1: margin.left, x2: width - margin.right,
                               y1: y(view.limit), y2: y(view.limit) }));
  svg.append(svgNode("text", { class: "chart-limit-label", x: width - margin.right, y: y(view.limit) - 0.35 * em,
                               "text-anchor": "end" },
                     `${view.labels.limit} ${numberText(view.limit)} ${view.unit}`));

  const cursor = svgNode("line", { class: "chart-cursor", y1: margin.top, y2: y(0), visibility: "hidden" });
  svg.append(cursor);

  // podpowiedź: wartości kroku pod kursorem albo wybranego strzałkami
  const tip = document.createElement("div");
  tip.className = "chart-tip";
  tip.setAttribute("role", "status");
  tip.hidden = true;
  let current = -1;

  function show(index) {
    current = Math.max(0, Math.min(columns.length - 1, index));
    const column = columns[current];
    const { step } = column;
    const middle = (column.x0 + column.x1) / 2;
    cursor.setAttribute("x1", middle);
    cursor.setAttribute("x2", middle);
    cursor.setAttribute("visibility", "visible");
    const rows = [
      [view.labels.total, step.pobor_kw],
      [view.labels.chargers, step.pobor_kw - step.budynek_kw],
      [view.labels.building, step.budynek_kw],
    ];
    tip.replaceChildren();
    const time = document.createElement("strong");
    time.textContent = step.godzina;
    tip.append(time);
    for (const [label, kw] of rows) {
      const row = document.createElement("span");
      const value = document.createElement("b");
      value.textContent = `${numberText(kw, 1)} ${view.unit}`;
      row.append(value, ` ${label}`);
      tip.append(row);
    }
    tip.hidden = false;
    const left = middle + tip.offsetWidth + em > width ? middle - tip.offsetWidth - 0.5 * em : middle + 0.5 * em;
    tip.style.left = `${Math.max(0, left)}px`;
  }

  function hide() {
    current = -1;
    tip.hidden = true;
    cursor.setAttribute("visibility", "hidden");
  }

  function indexAt(clientX) {
    const px = clientX - plot.getBoundingClientRect().left;
    let best = 0;
    columns.forEach((column, i) => {
      const distance = px < column.x0 ? column.x0 - px : px > column.x1 ? px - column.x1 : 0;
      const bestColumn = columns[best];
      const bestDistance = px < bestColumn.x0 ? bestColumn.x0 - px : px > bestColumn.x1 ? px - bestColumn.x1 : 0;
      if (distance < bestDistance) best = i;
    });
    return best;
  }

  plot.onpointermove = (event) => show(indexAt(event.clientX));
  plot.onpointerleave = hide;
  plot.onfocus = () => show(current < 0 ? 0 : current);
  plot.onblur = hide;
  plot.onkeydown = (event) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!move) return;
    event.preventDefault();
    show(current + move);
  };

  plot.replaceChildren(svg, tip);
}

/* Wszystkie wykresy grupy mają tę samą skalę osi Y, żeby dało się je porównać wzrokiem. */
function drawChartGroup(group, data) {
  const source = lookup(data, group.dataset.chartSource);
  const figures = [...group.querySelectorAll("[data-chart-mode]")];
  const runs = figures.map((figure) => source && source.tryby[figure.dataset.chartMode]);
  if (!source || runs.some((run) => !run)) return [group.dataset.chartSource];
  const highest = Math.max(source.limit_kw, ...runs.flatMap((run) => run.kroki.map((step) => step.pobor_kw)));
  const yStep = niceStep(highest / 5);
  const view = {
    limit: source.limit_kw,
    stepH: source.krok_h,
    yStep,
    yMax: Math.ceil(highest / yStep - 1e-9) * yStep,
    unit: group.dataset.unit,
    labels: {
      building: group.dataset.labelBuilding,
      chargers: group.dataset.labelChargers,
      total: group.dataset.labelTotal,
      limit: group.dataset.labelLimit,
    },
  };
  figures.forEach((figure, i) => {
    const plot = figure.querySelector(".chart-plot");
    const caption = figure.querySelector("figcaption");
    if (caption) {
      caption.id = caption.id || `chart-caption-${chartCount += 1}`;
      plot.setAttribute("aria-labelledby", caption.id);
    }
    plot.setAttribute("role", "img");
    plot.tabIndex = 0;
    const draw = () => drawChart(plot, runs[i].kroki, view);
    draw();
    let lastWidth = plot.clientWidth;
    new ResizeObserver(() => {
      if (plot.clientWidth === lastWidth) return;
      lastWidth = plot.clientWidth;
      draw();
    }).observe(plot);
  });
  return [];
}

// ---------------------------------------------------------------- strona 3D

/* Ramka z data-src ładuje się tylko wtedy, gdy plik istnieje; inaczej zostaje tekst zastępczy. */
async function embedFrames() {
  for (const holder of document.querySelectorAll("[data-embed]")) {
    const frame = holder.querySelector("iframe[data-src]");
    if (!frame) continue;
    let exists = false;
    try {
      exists = (await fetch(frame.dataset.src, { method: "HEAD" })).ok;
    } catch (error) {
      exists = false;
    }
    if (!exists) continue;
    frame.src = frame.dataset.src;
    frame.hidden = false;
    for (const placeholder of holder.querySelectorAll("[data-embed-missing]")) placeholder.hidden = true;
  }
}

// ---------------------------------------------------------------- start

async function start() {
  const root = document.documentElement;
  let data;
  try {
    data = await loadData();
  } catch (error) {
    console.error(`GridLight site: data not loaded (${error.message})`);
    document.getElementById("data-error").hidden = false;
    root.dataset.state = "error";
    return;
  }
  const missing = fillValues(data);
  for (const group of document.querySelectorAll(".chart-group")) missing.push(...drawChartGroup(group, data));
  if (missing.length) console.error(`GridLight site: no data for ${[...new Set(missing)].join(", ")}`);
  await embedFrames();
  root.dataset.state = missing.length ? "incomplete" : "ready";
}

start();
