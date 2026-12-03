const SVG_NS = "http://www.w3.org/2000/svg";
const DEFAULT_POINT = { lat: -37.91482, lon: 144.75089, label: "Point Cook" };
const ACTION_KEY = "pollenlocal_action_v1";
const COLORS = { low: "#34d399", moderate: "#fbbf24", high: "#fb923c", "very high": "#f87171" };
const DRIVER_COLORS = ["#38bdf8", "#fbbf24", "#fb923c", "#a78bfa", "#34d399"];
const $ = (id) => document.getElementById(id);
const state = { point: { ...DEFAULT_POINT }, estimate: null, traps: null };

const mk = (ns, tag, attrs = {}, text = "") => {
  const n = ns ? document.createElementNS(ns, tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
  if (text) n.textContent = text;
  return n;
};
const el = (tag, attrs, text) => mk(null, tag, attrs, text);
const svgEl = (tag, attrs, text) => mk(SVG_NS, tag, attrs, text);
const addRow = (tbody, cells) => {
  const tr = el("tr");
  for (const [text, cls] of cells) tr.appendChild(el("td", cls ? { class: cls } : {}, text));
  tbody.appendChild(tr);
};
const levelColor = (lvl) => COLORS[lvl] || "#98abc0";
const levelClass = (lvl) => `chip-${String(lvl || "low").replace(/\s+/g, "-")}`;
const verdictClass = (v) => (v === "good" ? "chip-low" : v === "fair" ? "chip-warn" : "chip-high");
const fmtUtc = (iso) => iso.replace("T", " ").replace("Z", " UTC");
const dayKey = (offset = 0) => {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

function loadAction() {
  try {
    const r = JSON.parse(localStorage.getItem(ACTION_KEY) || "{}");
    return { xp: Number.isFinite(r.xp) ? r.xp : 0, streak: Number.isFinite(r.streak) ? r.streak : 0, lastDone: typeof r.lastDone === "string" ? r.lastDone : "", lastSkipped: typeof r.lastSkipped === "string" ? r.lastSkipped : "" };
  } catch { return { xp: 0, streak: 0, lastDone: "", lastSkipped: "" }; }
}
const saveAction = (data) => { try { localStorage.setItem(ACTION_KEY, JSON.stringify(data)); } catch { /* ignore */ } };

function actionSuggestion(est) {
  if (!est) return "Waiting for live index to suggest an exposure step.";
  const outdoor = est.plan && Array.isArray(est.plan.items)
    ? est.plan.items.find((item) => item && item.key === "outdoor" && item.detail)
    : null;
  if (outdoor) return outdoor.detail;
  const hrs = (est.hours || []).slice(0, 24);
  const calm = hrs.reduce((a, b) => (b.index < a.index ? b : a), hrs[0] || null);
  const win = calm ? calm.time.slice(11, 16) : "early morning";
  if (est.index < 3.0) return "Low exposure now. Outdoor time is favourable; recheck if wind rises later.";
  if (est.index < 6.0) return `Moderate exposure. Plan longer outdoor tasks near ${win} (lowest 24h index).`;
  if (est.index < 8.0) return `High exposure. Keep windows closed during peak hours; aim for ${win} outside.`;
  return `Very high exposure. Limit outdoor time during peaks; wait for ${win} or rain washout.`;
}

function renderActionCard() {
  const act = loadAction(), today = dayKey(0), doneBtn = $("done-btn"), isDone = act.lastDone === today;
  $("action-stats").textContent = `${act.xp} XP · ${act.streak}d streak`;
  $("action-copy").textContent = actionSuggestion(state.estimate);
  doneBtn.disabled = isDone || !state.estimate;
  doneBtn.textContent = isDone ? "Done today" : "Mark done";
  $("action-status").textContent = isDone
    ? "Logged today (+10 XP). Skip stays visible and changes nothing."
    : (act.lastSkipped === today ? "Skipped for now. XP and streak unchanged." : "Press Mark done after completing this step to log +10 XP.");
}

function arcPath(cx, cy, r, a0, a1) {
  const rad = (d) => (d * Math.PI) / 180;
  const x0 = cx + r * Math.cos(rad(a0)), y0 = cy + r * Math.sin(rad(a0));
  const x1 = cx + r * Math.cos(rad(a1)), y1 = cy + r * Math.sin(rad(a1));
  return `M ${x0.toFixed(1)} ${y0.toFixed(1)} A ${r} ${r} 0 ${Math.abs(a1 - a0) > 180 ? 1 : 0} 1 ${x1.toFixed(1)} ${y1.toFixed(1)}`;
}

function renderDial(est) {
  const slot = $("dial-svg");
  slot.replaceChildren();
  const toA = (v) => 180 + (Math.max(0, Math.min(10, v)) / 10) * 180;
  const col = levelColor(est.level), b0 = toA(est.band[0]), b1 = Math.max(b0 + 1.5, toA(est.band[1]));
  const svg = svgEl("svg", { viewBox: "0 0 220 132", role: "img", "aria-label": "Local grass pollen index dial" });
  svg.append(
    svgEl("title", {}, `Local index ${est.index.toFixed(1)} of 10 (${est.level}), band ${est.band[0]} to ${est.band[1]}`),
    svgEl("path", { d: arcPath(110, 110, 84, 180, 360), fill: "none", stroke: "#233042", "stroke-width": 16, "stroke-linecap": "round" }),
    svgEl("path", { d: arcPath(110, 110, 84, b0, b1), fill: "none", stroke: col, "stroke-width": 16, opacity: "0.35" }),
  );
  const va = toA(est.index), vr = (va * Math.PI) / 180;
  if (est.index > 0.05) svg.appendChild(svgEl("path", { d: arcPath(110, 110, 84, 180, va), fill: "none", stroke: col, "stroke-width": 6, "stroke-linecap": "round" }));
  svg.appendChild(svgEl("circle", { cx: (110 + 84 * Math.cos(vr)).toFixed(1), cy: (110 + 84 * Math.sin(vr)).toFixed(1), r: 7, fill: "#edf3fa", stroke: col, "stroke-width": 3 }));
  for (const t of [0, 3, 6, 8, 10]) {
    const tr = (toA(t) * Math.PI) / 180;
    svg.appendChild(svgEl("text", { x: (110 + 62 * Math.cos(tr)).toFixed(1), y: (114 + 62 * Math.sin(tr)).toFixed(1), fill: "#98abc0", "font-size": 10, "text-anchor": "middle" }, String(t)));
  }
  slot.appendChild(svg);
  $("dial-fallback").textContent = `Index ${est.index.toFixed(1)} out of 10 (${est.level}). Confidence band ${est.band[0].toFixed(1)} to ${est.band[1].toFixed(1)} (${est.confidence} confidence, ${est.anchored ? "trap-anchored" : "uncalibrated"}).`;
}

function renderHours(hours) {
  const slot = $("hours-svg"), tbody = $("hours-tbody");
  slot.replaceChildren(); tbody.replaceChildren();
  if (!hours.length) { $("hours-summary").textContent = "No hourly data"; return; }
  const peak = hours.reduce((a, b) => (b.index > a.index ? b : a), hours[0]);
  $("hours-summary").textContent = `Peak ${peak.index.toFixed(1)} (${peak.level}) at ${peak.time.slice(11, 16)}`;
  const [W, H, pL, pR, pT, pB] = [560, 170, 28, 12, 14, 26];
  const xAt = (i) => pL + (i / Math.max(1, hours.length - 1)) * (W - pL - pR);
  const yAt = (v) => pT + (1 - Math.max(0, Math.min(10, v)) / 10) * (H - pT - pB);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Next 48 hours grass pollen index curve" });
  svg.appendChild(svgEl("title", {}, `48-hour forecast curve peaking at ${peak.index.toFixed(1)} (${peak.level})`));
  for (const val of [3, 6, 8]) {
    const y = yAt(val).toFixed(1);
    svg.append(
      svgEl("line", { x1: pL, y1: y, x2: W - pR, y2: y, stroke: "#243245", "stroke-dasharray": "4 4" }),
      svgEl("text", { x: 4, y: (yAt(val) + 3).toFixed(1), fill: "#8ca1b8", "font-size": 9 }, String(val)),
    );
  }
  const pts = hours.map((h, i) => `${xAt(i).toFixed(1)},${yAt(h.index).toFixed(1)}`).join(" ");
  svg.append(
    svgEl("polygon", { points: `${pL},${H - pB} ${pts} ${xAt(hours.length - 1).toFixed(1)},${H - pB}`, fill: "#38bdf8", opacity: "0.14" }),
    svgEl("polyline", { points: pts, fill: "none", stroke: "#38bdf8", "stroke-width": 2.4, "stroke-linejoin": "round" }),
    svgEl("circle", { cx: xAt(hours.indexOf(peak)).toFixed(1), cy: yAt(peak.index).toFixed(1), r: 4.5, fill: levelColor(peak.level), stroke: "#0a0f15", "stroke-width": 1.5 }),
  );
  for (let i = 0; i < hours.length; i += 12) {
    svg.appendChild(svgEl("text", { x: xAt(i).toFixed(1), y: H - 6, fill: "#8ca1b8", "font-size": 10, "text-anchor": i === 0 ? "start" : "middle" }, hours[i].time.slice(5, 16).replace("T", " ")));
  }
  slot.appendChild(svg);
  for (const h of hours) addRow(tbody, [[h.time.replace("T", " "), "mono"], [h.index.toFixed(2), "mono"], [h.level, ""]]);
}

function renderDays(days) {
  const slot = $("days-svg"), list = $("days-list"), tbody = $("days-tbody");
  slot.replaceChildren(); list.replaceChildren(); tbody.replaceChildren();
  const [W, H, pB, pT] = [420, 124, 22, 16], colW = W / Math.max(1, days.length);
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Seven day grass pollen maxima" });
  svg.appendChild(svgEl("title", {}, "Seven-day maximum grass pollen index bars"));
  days.forEach((d, i) => {
    const barH = Math.max(4, (Math.min(10, d.max) / 10) * (H - pB - pT));
    const x = i * colW + 8, w = Math.max(16, colW - 16), y = H - pB - barH, cx = (x + w / 2).toFixed(1);
    svg.append(
      svgEl("rect", { x: x.toFixed(1), y: y.toFixed(1), width: w.toFixed(1), height: barH.toFixed(1), rx: 4, fill: levelColor(d.level) }),
      svgEl("text", { x: cx, y: Math.max(11, y - 4).toFixed(1), fill: "#edf3fa", "font-size": 10, "text-anchor": "middle" }, d.max.toFixed(1)),
      svgEl("text", { x: cx, y: H - 6, fill: "#98abc0", "font-size": 10, "text-anchor": "middle" }, d.date.slice(5)),
    );
    const li = el("li", { class: "days-item" });
    li.append(el("span", { class: "mono" }, d.date), el("span", { class: "mono" }, `max ${d.max.toFixed(1)} · mean ${d.mean.toFixed(1)}`), el("span", { class: `chip ${levelClass(d.level)}` }, d.level));
    list.appendChild(li);
    addRow(tbody, [[d.date, "mono"], [d.max.toFixed(2), "mono"], [d.mean.toFixed(2), "mono"], [d.level, ""]]);
  });
  slot.appendChild(svg);
}

function renderDrivers(drivers, grass) {
  const slot = $("drivers-svg"), list = $("drivers-list"), tbody = $("drivers-tbody");
  slot.replaceChildren(); list.replaceChildren(); tbody.replaceChildren();
  const svg = svgEl("svg", { viewBox: "0 0 400 26", role: "img", "aria-label": "Stacked bar of current risk drivers" });
  svg.appendChild(svgEl("title", {}, "Relative driver weights summing to 100 percent"));
  let x = 0;
  drivers.forEach((d, i) => {
    const w = Math.max(4, d.weight * 400), color = DRIVER_COLORS[i % DRIVER_COLORS.length], pct = `${Math.round(d.weight * 100)}%`;
    svg.appendChild(svgEl("rect", { x: x.toFixed(1), y: 2, width: w.toFixed(1), height: 22, fill: color }));
    x += w;
    const li = el("li", { class: "driver-item" }), left = el("span", {}, `${d.label} `), right = el("span", { class: "mono" }, pct);
    left.appendChild(el("span", { class: "muted mono" }, `(${d.value} ${d.unit})`));
    right.style.color = color;
    li.append(left, right);
    list.appendChild(li);
    addRow(tbody, [[d.label, ""], [`${d.value} ${d.unit}`, "mono"], [pct, "mono"]]);
  });
  slot.appendChild(svg);
  $("grass-note").textContent = grass && grass.source === "unavailable"
    ? `Grass cover unavailable (OSM Overpass unreachable). Neutral weight ${grass.weight} applied; confidence band widened.`
    : `Grass cover from ${grass?.source || "unknown"} (factor ${grass?.factor ?? "n/a"}, weight ${grass?.weight ?? "n/a"}).`;
}

function renderTrapAndSources(est, trapsInfo) {
  const count = trapsInfo ? trapsInfo.count : 0;
  $("trap-count-badge").textContent = `Trap store: ${count} station${count === 1 ? "" : "s"}`;
  const slot = $("trap-svg");
  slot.replaceChildren();
  const svg = svgEl("svg", { viewBox: "0 0 160 160", role: "img", "aria-label": "Distance and bearing to nearest pollen trap" });
  svg.append(
    svgEl("circle", { cx: 80, cy: 80, r: 64, fill: "#0a0f15", stroke: "#253346" }),
    svgEl("circle", { cx: 80, cy: 80, r: 34, fill: "none", stroke: "#1f2c3d", "stroke-dasharray": "3 3" }),
    svgEl("text", { x: 80, y: 12, fill: "#98abc0", "font-size": 10, "text-anchor": "middle" }, "N"),
    svgEl("circle", { cx: 80, cy: 80, r: 4, fill: "#38bdf8" }),
  );
  const trap = est.nearestTrap;
  if (trap) {
    const rad = ((trap.bearingDeg - 90) * Math.PI) / 180, r = Math.min(58, Math.max(12, (trap.distanceKm / 25) * 58));
    const tx = (80 + r * Math.cos(rad)).toFixed(1), ty = (80 + r * Math.sin(rad)).toFixed(1);
    svg.append(svgEl("line", { x1: 80, y1: 80, x2: tx, y2: ty, stroke: "#34d399", "stroke-width": 1.8 }), svgEl("circle", { cx: tx, cy: ty, r: 5, fill: "#34d399" }));
    const msg = `Nearest trap: ${trap.name}, ${trap.distanceKm} km ${trap.direction}, ${trap.count} grains/m³, age ${trap.ageDays} d.`;
    $("trap-summary").textContent = msg; $("trap-fallback").textContent = msg;
  } else {
    svg.appendChild(svgEl("text", { x: 80, y: 112, fill: "#98abc0", "font-size": 10, "text-anchor": "middle" }, "No trap reading"));
    const msg = "No trap readings in local store. Estimate is uncalibrated with a wider confidence band.";
    $("trap-summary").textContent = msg; $("trap-fallback").textContent = msg;
  }
  slot.appendChild(svg);
  const list = $("sources-list");
  list.replaceChildren();
  for (const src of est.sources || []) {
    const li = el("li", { class: "source-item" });
    const txt = src.fetchedAt ? (src.stale ? `stale (${Math.round((src.cacheAgeSeconds || 0) / 60)}m cache)` : `live · ${fmtUtc(src.fetchedAt)}`) : "unavailable";
    li.append(el("span", {}, src.name), el("span", { class: `chip ${src.stale || !src.fetchedAt ? "chip-warn" : "chip-low"}` }, txt));
    list.appendChild(li);
  }
}

function formatPlanTime(item) {
  const start = String(item.time || "").slice(11, 16);
  const end = item.endTime ? String(item.endTime).slice(11, 16) : "";
  return end ? `${start}\u2013${end}` : start;
}

function renderPlan(plan) {
  const list = $("plan-list"), note = $("plan-note"), dateEl = $("plan-date");
  list.replaceChildren();
  if (!plan || !Array.isArray(plan.items) || !plan.items.length) {
    dateEl.textContent = "—";
    list.appendChild(el("li", { class: "plan-empty muted" }, "No action plan available."));
    note.textContent = plan && plan.note ? plan.note : "";
    return;
  }
  dateEl.textContent = plan.generatedFor || "—";
  for (const item of plan.items) {
    const li = el("li", { class: "plan-item" });
    const head = el("div", { class: "plan-item-head" });
    head.append(
      el("span", { class: "plan-time mono" }, formatPlanTime(item)),
      el("span", { class: "chip chip-neutral" }, item.source || ""),
    );
    li.append(
      head,
      el("p", { class: "plan-title" }, item.title || ""),
      el("p", { class: "plan-detail" }, item.detail || ""),
    );
    list.appendChild(li);
  }
  note.textContent = plan.note || "";
}

function formatDryingRange(win) {
  const s = String(win.start || ""), e = String(win.end || "");
  if (s.slice(0, 10) && s.slice(0, 10) === e.slice(0, 10)) {
    return `${s.slice(5, 10)} ${s.slice(11, 16)}-${e.slice(11, 16)}`;
  }
  return `${s.slice(5, 16).replace("T", " ")} - ${e.slice(5, 16).replace("T", " ")}`;
}

function renderDrying(drying) {
  const list = $("drying-list"), tbody = $("drying-tbody"), summary = $("drying-summary"), note = $("drying-note");
  list.replaceChildren();
  tbody.replaceChildren();
  if (!drying || !Array.isArray(drying.windows)) {
    summary.textContent = "-";
    note.textContent = "";
    list.appendChild(el("li", { class: "drying-empty muted" }, "No drying window data available."));
    return;
  }
  const wins = drying.windows.slice(0, 3);
  const checked = Number.isFinite(drying.hoursChecked) ? drying.hoursChecked : 0;
  summary.textContent = wins.length ? `Top ${wins.length} of ${checked}h` : `0 windows (${checked}h checked)`;
  note.textContent = drying.note || "";
  if (!wins.length) {
    list.appendChild(el("li", { class: "drying-empty muted" }, "Rain blocks every drying window in the next 48 hours."));
    return;
  }
  for (const w of wins) {
    const range = formatDryingRange(w);
    const li = el("li", { class: "drying-item" });
    const head = el("div", { class: "drying-item-head" });
    const meta = el("div", { class: "drying-item-meta" });
    meta.append(
      el("span", { class: `chip ${verdictClass(w.verdict)}` }, w.verdict || "poor"),
      el("span", { class: "drying-score mono" }, `${w.score}/100`),
    );
    head.append(el("span", { class: "drying-time mono" }, range), meta);
    li.append(head, el("p", { class: "drying-reason" }, w.reason || ""));
    list.appendChild(li);
    addRow(tbody, [
      [range, "mono"],
      [`${w.score}/100`, "mono"],
      [w.verdict || "", ""],
      [Number(w.rainMm ?? 0).toFixed(2), "mono"],
      [Number(w.pollenIndex ?? 0).toFixed(2), "mono"],
      [w.reason || "", ""],
    ]);
  }
}

function renderEstimate(est) {
  state.estimate = est;
  $("hero-error").hidden = true;
  $("hero-body").hidden = false;
  $("point-pill").textContent = `${est.label} (${est.lat.toFixed(3)}, ${est.lon.toFixed(3)})`;
  $("generated-at").textContent = `Updated ${fmtUtc(est.generatedAt)}`;
  $("score-value").textContent = est.index.toFixed(1);
  $("score-value").style.color = levelColor(est.level);
  $("band-text").textContent = `Band ${est.band[0].toFixed(1)} – ${est.band[1].toFixed(1)}`;
  $("level-chip").className = `chip ${levelClass(est.level)}`;
  $("level-chip").textContent = est.level;
  $("confidence-chip").textContent = `${est.confidence} confidence`;
  $("calibration-chip").className = `chip ${est.anchored ? "chip-low" : "chip-warn"}`;
  $("calibration-chip").textContent = est.anchored ? "trap-anchored" : "uncalibrated";
  $("reason-text").textContent = est.reason;
  renderDial(est);
  renderPlan(est.plan);
  renderDrying(est.drying);
  renderHours(est.hours || []);
  renderDays(est.days || []);
  renderDrivers(est.drivers || [], est.grass);
  renderTrapAndSources(est, state.traps);
  renderActionCard();
}

function renderError(message) {
  state.estimate = null;
  $("hero-body").hidden = true;
  $("hero-error").hidden = false;
  $("error-detail").textContent = message;
  $("generated-at").textContent = "Failed";
  renderPlan(null);
  renderDrying(null);
  renderActionCard();
}

async function fetchEstimate(point) {
  state.point = point;
  $("search-feedback").textContent = `Loading ${point.label}…`;
  const qs = new URLSearchParams({ lat: String(point.lat), lon: String(point.lon), label: point.label });
  try {
    const [estRes, trapsRes] = await Promise.all([fetch(`/api/estimate?${qs}`), fetch("/api/traps").catch(() => null)]);
    const body = await estRes.json().catch(() => ({ error: `HTTP ${estRes.status}` }));
    if (trapsRes && trapsRes.ok) state.traps = await trapsRes.json().catch(() => null);
    if (!estRes.ok) { renderError(body.error || `Upstream error (HTTP ${estRes.status}).`); $("search-feedback").textContent = ""; return; }
    renderEstimate(body);
    $("search-feedback").textContent = "";
  } catch (err) {
    renderError(`Network error: ${err instanceof Error ? err.message : String(err)}`);
    $("search-feedback").textContent = "";
  }
}

function parseCoords(raw) {
  const m = raw.trim().match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/);
  if (!m) return null;
  const lat = Number(m[1]), lon = Number(m[2]);
  return (lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180) ? { lat, lon, label: `${lat.toFixed(4)}, ${lon.toFixed(4)}` } : null;
}

async function handleSearch(ev) {
  ev.preventDefault();
  const q = $("suburb-input").value.trim(), list = $("geo-results");
  list.hidden = true; list.replaceChildren();
  if (!q) return;
  const direct = parseCoords(q);
  if (direct) { await fetchEstimate(direct); return; }
  $("search-feedback").textContent = `Searching Australia for "${q}"…`;
  try {
    const data = await (await fetch(`/api/geocode?${new URLSearchParams({ q })}`)).json();
    if (data.source === "unavailable") {
      $("search-feedback").textContent = "Geocoding unavailable. Enter latitude, longitude directly (for example: -37.9148, 144.7509).";
      return;
    }
    const items = data.results || [];
    if (!items.length) { $("search-feedback").textContent = `No Australian suburb found for "${q}". Try another name or lat, lon.`; return; }
    if (items.length === 1) {
      const r = items[0];
      await fetchEstimate({ lat: r.lat, lon: r.lon, label: r.state ? `${r.name}, ${r.state}` : r.name });
      return;
    }
    $("search-feedback").textContent = "Select a matching location:";
    for (const r of items) {
      const label = r.state ? `${r.name}, ${r.state}` : r.name, btn = el("button", { type: "button" }), li = el("li");
      btn.append(el("span", {}, label), el("span", { class: "geo-coords" }, `${r.lat.toFixed(3)}, ${r.lon.toFixed(3)}`));
      btn.addEventListener("click", () => { list.hidden = true; fetchEstimate({ lat: r.lat, lon: r.lon, label }); });
      li.appendChild(btn); list.appendChild(li);
    }
    list.hidden = false;
  } catch (err) {
    $("search-feedback").textContent = `Search failed: ${err instanceof Error ? err.message : String(err)}`;
  }
}

$("search-form").addEventListener("submit", handleSearch);
$("retry-btn").addEventListener("click", () => fetchEstimate(state.point));
$("done-btn").addEventListener("click", () => {
  const act = loadAction(), today = dayKey(0);
  if (act.lastDone === today) return;
  act.xp += 10; act.streak = act.lastDone === dayKey(-1) ? act.streak + 1 : 1; act.lastDone = today;
  saveAction(act); renderActionCard();
});
$("skip-btn").addEventListener("click", () => {
  const act = loadAction(); act.lastSkipped = dayKey(0);
  saveAction(act); renderActionCard();
});

const params = new URLSearchParams(window.location.search);
const pLat = Number(params.get("lat")), pLon = Number(params.get("lon"));
if (params.has("lat") && params.has("lon") && Number.isFinite(pLat) && Number.isFinite(pLon)) {
  state.point = { lat: pLat, lon: pLon, label: params.get("label") || `${pLat.toFixed(4)}, ${pLon.toFixed(4)}` };
}
renderActionCard();
fetchEstimate(state.point);
