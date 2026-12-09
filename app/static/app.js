"use strict";

const LEVEL_LABEL = { warning: "Warning", watch: "Watch", none: "Clear", unavailable: "No forecast" };
const LEVEL_COLOR = { warning: "#d32f2f", watch: "#f29100", none: "#2e9d55", unavailable: "#9aa5b1" };
const LEVEL_RANK = { none: 0, unavailable: 0, watch: 1, warning: 2 };

// Links can preselect a day and open a site: /?day=2026-12-13&site=4
const params = new URLSearchParams(location.search);
const state = { report: null, day: params.get("day") || "week", markers: new Map(), fitted: false };
let siteToOpen = Number(params.get("site")) || null;

const map = L.map("map", { zoomControl: true }).setView([39.5, -98.35], 4);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  className: "basemap",
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors | Forecast: <a href="https://www.weather.gov/">NWS</a>',
}).addTo(map);
const markerLayer = L.layerGroup().addTo(map);

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

function dayLabel(iso, long = false) {
  const d = new Date(iso + "T12:00:00");
  return d.toLocaleDateString(undefined, long ? { weekday: "long", month: "short", day: "numeric" } : { weekday: "short", month: "numeric", day: "numeric" });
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

function popupHtml(site) {
  let html = `<div class="popup"><h3>${esc(site.name)}</h3>`;
  if (site.address) html += `<div class="where">${esc(site.address)}</div>`;
  if (site.notes) html += `<div class="notes">${esc(site.notes)}</div>`;
  if (site.error) return html + `<p>No forecast available: ${esc(site.error)}</p></div>`;
  if (site.stale) html += `<p class="stale">NWS is not responding; showing the last forecast we have.</p>`;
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
  return html + "</table></div>";
}

function renderStats() {
  const s = state.report.summary;
  const stat = (n, label, cls = "") => `<div class="stat ${cls}"><b>${n}</b><span>${label}</span></div>`;
  $("stats").innerHTML =
    stat(s.sites_total, "Sites") + stat(s.warning, "Warning", "warning") + stat(s.watch, "Watch", "watch") + stat(s.clear, "Clear");
  const when = new Date(state.report.generated_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  $("subtitle").textContent =
    s.sites_at_risk === 0
      ? `All ${s.sites_total} sites clear for the next ${state.report.days_ahead} days · checked ${when}`
      : `${s.sites_at_risk} of ${s.sites_total} sites at risk in the next ${state.report.days_ahead} days · checked ${when}`;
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
  state.markers.clear();
  const sites = [...state.report.sites].sort((a, b) => LEVEL_RANK[levelFor(a)] - LEVEL_RANK[levelFor(b)]);
  for (const site of sites) {
    const level = levelFor(site);
    const marker = L.circleMarker([site.latitude, site.longitude], {
      radius: level === "warning" ? 11 : level === "watch" ? 9 : 7,
      color: "#fff",
      weight: 2,
      fillColor: LEVEL_COLOR[level],
      fillOpacity: 0.95,
    })
      .bindTooltip(`${esc(site.name)} · ${LEVEL_LABEL[level]}`)
      .bindPopup(() => popupHtml(site), { maxWidth: 420, minWidth: 320 });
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
          grouped.set(key, [...(grouped.get(key) || []), h.message]);
        }
        reasons = [...grouped].map(([day, msgs]) => `<li>${day ? `<b>${esc(day)}:</b> ` : ""}${esc(msgs.join("; "))}</li>`);
      }
      return `<li class="${level}" data-site="${site.id}">
        <div class="name">${esc(site.name)}</div>
        <div class="where">${esc(site.address || "")} · ${LEVEL_LABEL[level]}</div>
        <ul class="reasons">${reasons.join("")}</ul></li>`;
    })
    .join("");
}

function renderRules() {
  $("rules").innerHTML = state.report.rules
    .map((r) => `<li><span class="dot ${r.severity}"></span> <b>${esc(r.name)}</b>: ${esc(r.metric_label)} ${esc(r.operator)} ${r.threshold}${esc(r.unit === "°F" || r.unit === "%" ? r.unit : " " + r.unit)}
      ${r.description ? `<div class="desc">${esc(r.description)}</div>` : ""}</li>`)
    .join("");
}

function render() {
  renderStats();
  renderTabs();
  renderMarkers();
  renderList();
  renderRules();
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
    if (siteToOpen && state.markers.has(siteToOpen)) state.markers.get(siteToOpen).openPopup();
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
    status.textContent = `Added “${body.name}”.`;
  } catch (err) {
    status.className = "form-status error";
    status.textContent = err.message;
  } finally {
    button.disabled = false;
  }
});

load();
