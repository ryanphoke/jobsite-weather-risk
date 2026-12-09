"use strict";

const LEVEL_LABEL = { warning: "Warning", watch: "Watch", none: "Clear", unavailable: "No forecast" };
const LEVEL_COLOR = { warning: "#d32f2f", watch: "#f29100", none: "#2e9d55", unavailable: "#9aa5b1" };
const LEVEL_RANK = { none: 0, unavailable: 0, watch: 1, warning: 2 };
const SOURCE_LABEL = {
  ndfd: "NDFD 2.5 km grid (GRIB2)",
  "ndfd+api": "NDFD 2.5 km grid (GRIB2); rain after day 3 from the NWS API",
  "nws-api": "NWS forecast API",
};

// Links can preselect a day, open a site, and turn on an overlay:
//   /?day=2026-12-13&site=4&zoom=13&popup=0&overlay=peak-gust-7day
const params = new URLSearchParams(location.search);
const state = { report: null, day: params.get("day") || "week", markers: new Map(), fitted: false, overlays: [] };
let siteToOpen = Number(params.get("site")) || null;

const map = L.map("map", { zoomControl: true }).setView([39.5, -98.35], 4);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  className: "basemap",
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors | Weather: <a href="https://www.weather.gov/">NWS</a>, <a href="https://www.nssl.noaa.gov/projects/mrms/">NOAA MRMS</a> | Flood zones: FEMA',
}).addTo(map);

map.createPane("rasters").style.zIndex = 350; // above the basemap, below vectors
const footprintLayer = L.layerGroup().addTo(map);
const alertLayer = L.geoJSON(null, { style: alertStyle, onEachFeature: bindAlertPopup }).addTo(map);
const floodLayer = L.geoJSON(null, { style: floodStyle, onEachFeature: bindFloodPopup });
const markerLayer = L.layerGroup().addTo(map);
const rasterLayers = new Map();
const layerControl = L.control.layers(null, null, { collapsed: false, position: "topright" }).addTo(map);
layerControl.addOverlay(alertLayer, "NWS alerts");
layerControl.addOverlay(footprintLayer, "Site outlines");
layerControl.addOverlay(floodLayer, "FEMA flood zones");

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function dayLabel(iso, long = false) {
  const d = new Date(iso + "T12:00:00");
  return d.toLocaleDateString(undefined, long ? { weekday: "long", month: "short", day: "numeric" } : { weekday: "short", month: "numeric", day: "numeric" });
}

function when(iso) {
  return new Date(iso).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric" });
}

function siteDay(site) {
  return site.days.find((d) => d.date === state.day);
}

function levelFor(site) {
  if (site.error) return "unavailable";
  if (state.day === "week") return site.level;
  const d = siteDay(site);
  return d ? d.level : "none";
}

function hitsFor(site) {
  if (state.day === "week") return site.days.flatMap((d) => d.hits.map((h) => ({ ...h, date: d.date })));
  const d = siteDay(site);
  return d ? d.hits.map((h) => ({ ...h, date: d.date })) : [];
}

function fmt(v, unit, digits = 0) {
  return v === null || v === undefined ? "–" : `${Number(v).toFixed(digits)}${unit}`;
}

// ---- Popups ------------------------------------------------------------------

function popupHtml(site) {
  let html = `<div class="popup"><h3>${esc(site.name)}</h3>`;
  if (site.address) html += `<div class="where">${esc(site.address)}</div>`;
  if (site.tags?.length) html += `<div class="tags">${site.tags.map((t) => `<span class="pill tag">${esc(t)}</span>`).join(" ")}</div>`;
  if (site.notes) html += `<div class="notes">${esc(site.notes)}</div>`;
  if (site.error) return html + `<p>No forecast available: ${esc(site.error)}</p></div>`;
  if (site.stale) html += `<p class="stale">NWS is not responding; showing the last forecast we have.</p>`;

  const facts = [];
  if (site.alerts.length)
    facts.push(`<b>Active NWS alerts:</b> ${site.alerts.map((a) => `<span class="pill ${a.severity === "Severe" || a.severity === "Extreme" ? "warning" : "watch"}">${esc(a.event)}</span>`).join(" ")}`);
  const rain = site.observed_rain;
  if (rain && rain["72h"]) {
    facts.push(`<b>Rain already fallen</b> (radar, wettest spot on site): ${fmt(rain["24h"]?.max_in, '"', 2)} past 24 h · ${fmt(rain["72h"].max_in, '"', 2)} past 72 h`);
  }
  if (site.flood) {
    const part = site.footprint ? "part of this site is in the " : "";
    facts.push(site.flood.zone
      ? `<b>FEMA flood zone:</b> ${esc(site.flood.zone)}${site.flood.sfha ? ` (${part}100-year floodplain: rain watches become warnings here)` : ""}`
      : `<b>FEMA flood zone:</b> not mapped here`);
  }
  if (site.footprint) facts.push(`<b>Outline:</b> forecast checked across every grid cell the site touches`);
  if (facts.length) html += `<ul class="facts">${facts.map((f) => `<li>${f}</li>`).join("")}</ul>`;

  html += `<table><tr><th>Day</th><th>Rain</th><th>Gust</th><th>Hi/Lo</th><th>Issues</th></tr>`;
  for (const d of site.days) {
    const f = d.forecast;
    const issues = d.hits.map((h) => `<div class="hit ${h.severity}">${esc(h.message)}</div>`).join("") || "–";
    html += `<tr class="${d.date === state.day ? "sel" : ""}">
      <td><span class="dot ${d.level}"></span> ${esc(dayLabel(d.date))}</td>
      <td>${fmt(f.precip_in, '"', 2)}</td>
      <td>${fmt(f.gust_mph, "")}</td>
      <td>${fmt(f.temp_max_f, "°")}/${fmt(f.temp_min_f, "°")}</td>
      <td>${issues}</td></tr>`;
  }
  html += "</table>";
  html += windowsHtml(site.id);
  if (site.forecast_source) html += `<div class="source">Forecast: ${esc(SOURCE_LABEL[site.forecast_source] || site.forecast_source)}</div>`;
  return html + "</div>";
}

// Dry work windows: fetched when a popup opens, cached for 10 minutes.
const WINDOW_HOURS = 6;
const windowCache = new Map(); // site id -> {at, data} or {at, error}

function hourLabel(iso) {
  // Site-local wall time straight from the ISO string, whatever the browser's time zone.
  const h = Number(iso.slice(11, 13));
  return h === 0 ? "12a" : h < 12 ? `${h}a` : h === 12 ? "12p" : `${h - 12}p`;
}

function windowsHtml(siteId) {
  const cached = windowCache.get(siteId);
  const head = `<b>Dry ${WINDOW_HOURS}-hour work windows</b>`;
  if (!cached) return `<div class="windows" data-site="${siteId}">${head}: checking…</div>`;
  if (cached.error) return `<div class="windows">${head}: not available (${esc(cached.error)})</div>`;
  const c = cached.data.criteria;
  const rows = cached.data.days.map((d) => {
    const label = esc(dayLabel(d.date));
    if (!d.windows.length) return `<li class="none"><b>${label}</b> none: ${esc(d.blocked_by.join(", "))}</li>`;
    const spans = d.windows.map((w) => `${hourLabel(w.start)}–${hourLabel(w.end)}`).join(", ");
    return `<li><b>${label}</b> ${spans}</li>`;
  });
  return `<div class="windows">${head} <span class="crit">(${c.start_hour}:00–${c.end_hour}:00, rain chance ≤ ${c.max_rain_chance_pct}%, gusts ≤ ${c.max_gust_mph} mph)</span>
    <ul>${rows.join("")}</ul></div>`;
}

map.on("popupopen", async (e) => {
  const slot = e.popup.getElement()?.querySelector(".windows[data-site]");
  if (!slot) return;
  const id = Number(slot.dataset.site);
  const cached = windowCache.get(id);
  if (cached && Date.now() - cached.at < 10 * 60 * 1000) return;
  try {
    const response = await fetch(`/api/sites/${id}/work-windows?hours=${WINDOW_HOURS}`);
    const body = await response.json();
    windowCache.set(id, response.ok ? { at: Date.now(), data: body } : { at: Date.now(), error: body.detail || `HTTP ${response.status}` });
  } catch (err) {
    windowCache.set(id, { at: Date.now(), error: err.message });
  }
  if (e.popup.isOpen()) e.popup.update(); // re-renders popupHtml, now with the cached windows
});

function alertStyle(feature) {
  const color = LEVEL_COLOR[feature.properties.level] || LEVEL_COLOR.watch;
  return { color, weight: 2, dashArray: "6 4", fillColor: color, fillOpacity: 0.1 };
}

function bindAlertPopup(feature, layer) {
  const p = feature.properties;
  layer.bindPopup(`<div class="popup"><h3>${esc(p.event)}</h3>
    <div class="where">${p.onset ? esc(when(p.onset)) : "Now"} → ${p.ends ? esc(when(p.ends)) : "until further notice"}</div>
    <p>${esc(p.headline || "")}</p>
    <p><b>Your sites affected:</b> ${esc(p.sites.join(", "))}</p>
    <div class="source">Area drawn from ${p.geometry_source === "polygon" ? "the warning polygon" : "NWS forecast zone outlines"}</div></div>`);
}

function floodStyle(feature) {
  return feature.properties.sfha
    ? { color: "#1565c0", weight: 1, fillColor: "#1e88e5", fillOpacity: 0.35 }
    : { color: "#90caf9", weight: 1, fillColor: "#bbdefb", fillOpacity: 0.2 };
}

function bindFloodPopup(feature, layer) {
  const p = feature.properties;
  layer.bindTooltip(`FEMA zone ${esc(p.zone)}${p.sfha ? " · 100-year floodplain" : ""}${p.subtype ? " · " + esc(p.subtype.toLowerCase()) : ""}`);
}

// ---- Rendering -------------------------------------------------------------------

function renderStats() {
  const s = state.report.summary;
  const stat = (n, label, cls = "") => `<div class="stat ${cls}"><b>${n}</b><span>${label}</span></div>`;
  $("stats").innerHTML =
    stat(s.sites_total, "Sites") + stat(s.warning, "Warning", "warning") + stat(s.watch, "Watch", "watch") +
    stat(s.clear, "Clear") + (s.alerts ? stat(s.alerts, "NWS alerts", "warning") : "");
  const checked = new Date(state.report.generated_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  $("subtitle").textContent =
    s.sites_at_risk === 0
      ? `All ${s.sites_total} sites clear for the next ${state.report.days_ahead} days · checked ${checked}`
      : `${s.sites_at_risk} of ${s.sites_total} sites at risk in the next ${state.report.days_ahead} days · checked ${checked}`;
}

function renderTabs() {
  const tabs = [{ key: "week", label: "Whole week", sites: state.report.summary.sites_at_risk, worst: state.report.summary.warning ? "warning" : "watch" }];
  for (const day of state.report.by_day) {
    const worst = day.sites.some((s) => s.level === "warning") ? "warning" : "watch";
    tabs.push({ key: day.date, label: dayLabel(day.date), sites: day.sites.length, worst });
  }
  $("day-tabs").innerHTML = tabs
    .map((t) => `<button type="button" data-day="${t.key}" aria-pressed="${t.key === state.day}">${esc(t.label)}${
      t.sites ? ` <span class="count ${t.worst}" title="${t.sites} at-risk sites">${t.sites}</span>` : ""}</button>`)
    .join("");
}

function renderMarkers() {
  markerLayer.clearLayers();
  footprintLayer.clearLayers();
  state.markers.clear();
  const sites = [...state.report.sites].sort((a, b) => LEVEL_RANK[levelFor(a)] - LEVEL_RANK[levelFor(b)]);
  for (const site of sites) {
    const level = levelFor(site);
    const color = LEVEL_COLOR[level];
    if (site.footprint) {
      L.geoJSON(site.footprint, { style: { color, weight: 4, opacity: 0.9, fillColor: color, fillOpacity: 0.15 } })
        .bindPopup(() => popupHtml(site), { maxWidth: 460, minWidth: 340 })
        .addTo(footprintLayer);
    }
    const marker = L.circleMarker([site.latitude, site.longitude], {
      radius: level === "warning" ? 11 : level === "watch" ? 9 : 7,
      color: "#fff",
      weight: 2,
      fillColor: color,
      fillOpacity: 0.95,
    })
      .bindTooltip(`${esc(site.name)} · ${LEVEL_LABEL[level]}`)
      .bindPopup(() => popupHtml(site), { maxWidth: 460, minWidth: 340 });
    marker.addTo(markerLayer);
    state.markers.set(site.id, marker);
  }
  if (!state.fitted && state.report.sites.length) {
    map.fitBounds(L.latLngBounds(state.report.sites.map((s) => [s.latitude, s.longitude])), { padding: [40, 40], maxZoom: 11 });
    state.fitted = true;
  }
}

function renderList() {
  const week = state.day === "week";
  $("list-title").textContent = week ? "At-risk sites this week" : `At risk on ${dayLabel(state.day, true)}`;
  const risky = state.report.sites
    .filter((s) => ["warning", "watch"].includes(levelFor(s)) || (week && s.error))
    .sort((a, b) => LEVEL_RANK[levelFor(b)] - LEVEL_RANK[levelFor(a)] || a.name.localeCompare(b.name));

  if (!risky.length) {
    $("site-list").innerHTML = `<li class="empty">No sites at risk ${week ? "this week" : "on this day"}. 👍</li>`;
    return;
  }
  $("site-list").innerHTML = risky
    .map((site) => {
      const level = levelFor(site);
      let reasons;
      if (site.error) reasons = [`<li>${esc(site.error)}</li>`];
      else {
        const grouped = new Map();
        for (const h of hitsFor(site)) {
          const key = week ? dayLabel(h.date) : "";
          // An alert running several days would repeat on every day; list it once.
          const msgs = grouped.get(key) || [];
          if (!msgs.includes(h.message)) msgs.push(h.message);
          grouped.set(key, msgs);
        }
        reasons = [...grouped].map(([day, msgs]) => `<li>${day ? `<b>${esc(day)}:</b> ` : ""}${esc(msgs.join("; "))}</li>`);
      }
      const badges = [
        site.flood?.sfha ? `<span class="pill flood" title="FEMA 100-year floodplain">Flood zone ${esc(site.flood.zone)}</span>` : "",
        site.footprint ? `<span class="pill outline">${site.footprint.type.includes("Line") ? "Linear site" : "Outlined site"}</span>` : "",
        ...(site.tags || []).map((t) => `<span class="pill tag">${esc(t)}</span>`),
      ].join("");
      return `<li class="${level}" data-site="${site.id}">
        <div class="name">${esc(site.name)} ${badges}</div>
        <div class="where">${esc(site.address || "")} · ${LEVEL_LABEL[level]}</div>
        <ul class="reasons">${reasons.join("")}</ul></li>`;
    })
    .join("");
}

function renderRules() {
  $("rules").innerHTML = state.report.rules
    .map((r) => `<li><span class="dot ${r.severity}"></span> <b>${esc(r.name)}</b>: ${esc(r.metric_label)} ${esc(r.operator)} ${r.threshold}${esc(r.unit === "°F" || r.unit === "%" ? r.unit : " " + r.unit)}
      ${r.tags?.length ? `<div class="desc">Only sites tagged ${r.tags.map((t) => `<span class="pill tag">${esc(t)}</span>`).join(" ")}</div>` : ""}
      ${r.description ? `<div class="desc">${esc(r.description)}</div>` : ""}</li>`)
    .join("") + `<li><span class="dot warning"></span> <b>NWS alerts</b>: any active watch, warning, or advisory covering a site
      <div class="desc">Severe/Extreme alerts count as warnings, others as watches.</div></li>`;
}

function render() {
  renderStats();
  renderTabs();
  renderMarkers();
  renderList();
  renderRules();
}

// ---- Raster overlays -----------------------------------------------------------

const legend = L.control({ position: "bottomleft" });
legend.onAdd = () => L.DomUtil.create("div", "legend-box");
legend.addTo(map);

function showLegend(meta) {
  const box = document.querySelector(".legend-box");
  if (!meta) {
    box.style.display = "none";
    return;
  }
  const stops = meta.legend;
  const gradient = stops.map((s, i) => `${s.color} ${Math.round((i / (stops.length - 1)) * 100)}%`).join(", ");
  box.style.display = "block";
  box.innerHTML = `<div class="legend-title">${esc(meta.title)}</div>
    <div class="legend-bar" style="background: linear-gradient(to right, ${gradient})"></div>
    <div class="legend-scale">${stops.map((s) => `<span>${s.value}</span>`).join("")}<span class="unit">${esc(meta.units)}</span></div>
    <div class="legend-meta">${esc(when(meta.valid_from))} → ${esc(when(meta.valid_to))}<br>${esc(meta.source)}
    · <a href="${esc(meta.download)}">GeoTIFF</a></div>`;
}

async function loadOverlays() {
  const response = await fetch("/api/overlays");
  if (!response.ok) return;
  state.overlays = await response.json();
  for (const meta of state.overlays) {
    const [w, s, e, n] = meta.bounds || [-180, -85, 180, 85];
    const layer = L.tileLayer(meta.tiles, {
      pane: "rasters",
      opacity: 0.8,
      maxNativeZoom: meta.max_native_zoom,
      maxZoom: 19,
      bounds: L.latLngBounds([s, w], [n, e]),
    });
    layer.meta = meta;
    rasterLayers.set(meta.name, layer);
    layerControl.addOverlay(layer, `${esc(meta.title)}`);
  }
  const wanted = params.get("overlay");
  if (wanted && rasterLayers.has(wanted)) rasterLayers.get(wanted).addTo(map);
}

// Only one weather raster at a time (they share a color scale space on the map).
map.on("overlayadd", (e) => {
  if (!e.layer.meta) return;
  for (const layer of rasterLayers.values()) if (layer !== e.layer && map.hasLayer(layer)) map.removeLayer(layer);
  showLegend(e.layer.meta);
});
map.on("overlayremove", (e) => {
  if (e.layer.meta && ![...rasterLayers.values()].some((l) => map.hasLayer(l))) showLegend(null);
});

// ---- Loading ------------------------------------------------------------------------

async function loadAlerts() {
  const response = await fetch("/api/alerts");
  if (!response.ok) return;
  alertLayer.clearLayers();
  alertLayer.addData((await response.json()).features.filter((f) => f.geometry));
}

async function loadFloodZones() {
  const response = await fetch("/api/flood-zones");
  if (!response.ok) return;
  floodLayer.clearLayers();
  floodLayer.addData(await response.json());
}

// Flood polygons are only legible zoomed in: show them from street level up.
function syncFloodLayer() {
  const show = map.getZoom() >= 12;
  if (show && !map.hasLayer(floodLayer)) floodLayer.addTo(map);
  if (!show && map.hasLayer(floodLayer)) map.removeLayer(floodLayer);
}
map.on("zoomend", syncFloodLayer);

async function loadStatus() {
  const response = await fetch("/api/gis/status");
  if (!response.ok) return;
  const s = await response.json();
  const rows = [];
  rows.push(`Forecast source: <b>${esc(SOURCE_LABEL[s.forecast_source === "ndfd" ? "ndfd" : "nws-api"])}</b>`);
  const step = (key, label) => {
    const v = s[`last_${key}`];
    if (!v) return;
    rows.push(`${label}: ${v.ok ? "updated " + esc(when(v.at)) : `<span class="error">failed (${esc(v.error || "")})</span>`}`);
  };
  step("ndfd", "NDFD rasters");
  step("mrms", "MRMS radar rain");
  step("alerts", "NWS alerts");
  step("flood", "FEMA flood zones");
  if (!s.gdal_version) rows.push("GIS layers off: GDAL not installed (run with Docker)");
  $("data-status").innerHTML = rows.map((r) => `<li>${r}</li>`).join("");
}

async function load() {
  const overlay = document.createElement("div");
  overlay.className = "loading-overlay";
  overlay.textContent = "Checking the forecast for every site…";
  $("map").appendChild(overlay);
  try {
    const response = await fetch("/api/risks?days=7");
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    state.report = await response.json();
    if (state.day !== "week" && !state.report.dates.includes(state.day)) state.day = "week";
    render();
    if (siteToOpen && state.markers.has(siteToOpen)) {
      const marker = state.markers.get(siteToOpen);
      const zoom = Number(params.get("zoom")) || 13;
      if (params.get("popup") !== "0") {
        // Put the site in the lower part of the map so its (tall) popup fits above it.
        const below = map.project(marker.getLatLng(), zoom).subtract([0, map.getSize().y * 0.3]);
        map.setView(map.unproject(below, zoom), zoom, { animate: false });
        marker.openPopup();
      } else {
        map.setView(marker.getLatLng(), zoom);
      }
    }
    siteToOpen = null;
  } catch (err) {
    $("subtitle").textContent = `Could not load the forecast (${err.message}). Try refreshing.`;
  } finally {
    overlay.remove();
  }
}

$("day-tabs").addEventListener("click", (e) => {
  const button = e.target.closest("button[data-day]");
  if (!button) return;
  state.day = button.dataset.day;
  const url = new URL(location.href);
  if (state.day === "week") url.searchParams.delete("day");
  else url.searchParams.set("day", state.day);
  history.replaceState(null, "", url);
  map.closePopup();
  render();
});

$("site-list").addEventListener("click", (e) => {
  const item = e.target.closest("li[data-site]");
  if (!item) return;
  const marker = state.markers.get(Number(item.dataset.site));
  if (marker) {
    map.flyTo(marker.getLatLng(), Math.max(map.getZoom(), 9), { duration: 0.6 });
    marker.openPopup();
  }
});

$("add-site").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const status = $("form-status");
  const button = form.querySelector("button");
  button.disabled = true;
  status.className = "form-status";
  status.textContent = "Looking up the address…";
  try {
    const response = await fetch("/api/sites", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: form.elements.name.value.trim(), address: form.elements.address.value.trim() }),
    });
    const body = await response.json();
    if (!response.ok) {
      const detail = Array.isArray(body.detail) ? body.detail.map((d) => d.msg).join("; ") : body.detail;
      throw new Error(detail || `HTTP ${response.status}`);
    }
    status.textContent = `Added at ${body.address}. Updating the forecast…`;
    form.reset();
    state.fitted = false;
    await load();
    status.textContent = `Added “${body.name}”. Radar rain and flood zone are added on the next data refresh.`;
  } catch (err) {
    status.className = "form-status error";
    status.textContent = err.message;
  } finally {
    button.disabled = false;
  }
});

async function applyReadOnly() {
  const response = await fetch("/health");
  if (!response.ok) return;
  if (!(await response.json()).read_only) return;
  const form = $("add-site");
  form.replaceWith(Object.assign(document.createElement("p"), {
    className: "hint",
    textContent: "This is a read-only demo, so new sites can't be added here. Run your own copy to add sites, change rules, and send digests.",
  }));
  $("rules-hint").textContent = "Rules are fixed in this demo.";
}

showLegend(null);
applyReadOnly();
load().then(() => Promise.allSettled([loadAlerts(), loadFloodZones().then(syncFloodLayer), loadOverlays(), loadStatus()]));
