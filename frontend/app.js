/* Wipilo Maps v4.1 — frontend
 * API: POST /api/route | /api/place -> poll /api/jobs/<id>; /api/chips/<name>; /api/ledger
 */
(() => {
  "use strict";

  // ================================================================ helpers
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (x, d = 2) => (x === null || x === undefined || !Number.isFinite(+x)) ? "–" : (+x).toFixed(d);
  const pct = (x, d = 1) => (x === null || x === undefined) ? "–" : (100 * x).toFixed(d) + "%";
  const cssv = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const store = {
    get(k, d = null) { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
  };
  let toastT;
  const toast = (m, ms = 3500) => { const t = $("#toast"); t.textContent = m; t.classList.add("show"); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("show"), ms); };
  const hav = (a, b) => {
    const R = 6371.0088, r = Math.PI / 180, dp = (b.lat - a.lat) * r, dl = (b.lng - a.lng) * r;
    const h = Math.sin(dp / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dl / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
  };
  async function getJSON(url, opts = {}, timeout = 20000) {
    const ctl = new AbortController(); const id = setTimeout(() => ctl.abort(), timeout);
    try {
      const r = await fetch(url, { ...opts, signal: ctl.signal });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
      return j;
    } finally { clearTimeout(id); }
  }
  const post = (path, body, timeout) => getJSON(API + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, timeout);
  const download = (name, text, type) => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1500); };

  const params = new URLSearchParams(location.search);
  const defApi = location.protocol.startsWith("http") && !location.hostname.endsWith("github.io") ? location.origin : "http://localhost:5000";
  let API = (params.get("api") || store.get("qmp_api") || defApi).replace(/\/$/, "");
  const OSRM = { driving: "routed-car", cycling: "routed-bike", walking: "routed-foot" };
  const MAX_STOPS = 30, MAX_SITES = 12, MAX_DEMAND = 80;

  // ================================================================ state
  const S = {
    mode: "route", view: "map", health: null, busy: false, result: null,
    stops: [], stopMarkers: [],
    sites: [], demand: [], siteMarkers: [], placeSource: "",
    routeCoords: [], anim: null, charts: {}, physical: {}, chip: null, chipMetric: "readout_error",
  };

  // ================================================================ presets
  const ROUTES = {
    hyd: { name: "Hyderabad landmarks · 6 stops", stops: [["Charminar", 17.3616, 78.4747], ["Salar Jung Museum", 17.3713, 78.4804], ["Golconda Fort", 17.3833, 78.4011], ["Birla Mandir", 17.4062, 78.4691], ["Hussain Sagar", 17.4239, 78.4738], ["HITEC City", 17.4435, 78.3772]] },
    vja: { name: "Vijayawada → Amaravati · 7 stops", stops: [["Vijayawada Railway Station", 16.5176, 80.6178], ["Kanaka Durga Temple", 16.5157, 80.6062], ["Prakasam Barrage", 16.5063, 80.6046], ["Undavalli Caves", 16.4964, 80.5807], ["Mangalagiri", 16.4307, 80.5525], ["Amaravati Stupa", 16.5752, 80.3581], ["Tadepalli", 16.4800, 80.6000]] },
    blr: { name: "Bengaluru deliveries · 8 stops", stops: [["Depot · MG Road", 12.9756, 77.6066], ["Indiranagar", 12.9719, 77.6412], ["Koramangala", 12.9352, 77.6245], ["Jayanagar", 12.925, 77.5938], ["Malleshwaram", 13.0031, 77.5643], ["Hebbal", 13.0358, 77.597], ["Whitefield", 12.9698, 77.75], ["Electronic City", 12.8452, 77.6602]] },
    big: { name: "Hyderabad fleet run · 14 stops (hybrid)", stops: [["Depot · Abids", 17.3894, 78.4767], ["Ameerpet", 17.4375, 78.4482], ["Banjara Hills", 17.4156, 78.4347], ["Jubilee Hills", 17.4326, 78.4071], ["Madhapur", 17.4483, 78.3915], ["Gachibowli", 17.4401, 78.3489], ["Kondapur", 17.4616, 78.3639], ["Kukatpally", 17.4948, 78.3996], ["Begumpet", 17.4448, 78.4664], ["Secunderabad", 17.4399, 78.4983], ["Tarnaka", 17.4278, 78.5394], ["Uppal", 17.4058, 78.5591], ["Dilsukhnagar", 17.3688, 78.5247], ["Mehdipatnam", 17.3959, 78.4312]] },
    nyc: { name: "New York · 6 stops", stops: [["Times Square", 40.758, -73.9855], ["Central Park", 40.7812, -73.9665], ["Empire State Building", 40.7484, -73.9857], ["Grand Central", 40.7527, -73.9772], ["Brooklyn Bridge", 40.7061, -73.9969], ["Battery Park", 40.7033, -74.017]] },
  };
  const CITIES = {  // snap: a saved OpenStreetMap snapshot exists in data/ (instant, works when Overpass is busy)
    vja: { name: "Vijayawada · Amaravati · Guntur (saved)", c: [80.55, 16.46], z: 10.6, snap: true },
    hyd: { name: "Hyderabad (saved)", c: [78.47, 17.41], z: 11.4, snap: true },
    blr: { name: "Bengaluru", c: [77.60, 12.97], z: 11.6 },
    che: { name: "Chennai", c: [80.24, 13.06], z: 11.6 },
    del: { name: "New Delhi", c: [77.21, 28.61], z: 11.6 },
    lon: { name: "London", c: [-0.12, 51.51], z: 11.6 },
  };

  // ================================================================ theme + map
  const dark = () => { const t = document.documentElement.dataset.theme; return t ? t === "dark" : matchMedia("(prefers-color-scheme: dark)").matches; };
  const savedTheme = store.get("qmp_theme"); if (savedTheme) document.documentElement.dataset.theme = savedTheme;
  // OpenFreeMap vector styles (OpenStreetMap data, no API key)
  let mapStyle = store.get("qmp_style") || (dark() ? "dark" : "liberty");
  const styleUrl = (k = mapStyle) => `https://tiles.openfreemap.org/styles/${k}`;
  const darkMap = () => mapStyle === "dark";
  function setMapStyle(k, remember = true) {
    if (k === mapStyle) return;
    mapStyle = k; if (remember) store.set("qmp_style", k);
    $("#mapStyle").value = k;
    // diff:false -> full reload, so "style.load" fires and our layers are re-added
    map.setStyle(styleUrl(), { diff: false });
  }

  const map = new maplibregl.Map({
    container: "map", style: styleUrl(), center: [78.47, 17.405], zoom: 11.5, pitch: 45, bearing: -12,
    attributionControl: { compact: true }, maxPitch: 70,
  });
  map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "bottom-right");

  function addLayers() {
    const before = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
    if (map.getSource("openmaptiles") && !map.getLayer("qmp-3d")) {
      map.addLayer({ id: "qmp-3d", type: "fill-extrusion", source: "openmaptiles", "source-layer": "building", minzoom: 13.5,
        paint: { "fill-extrusion-color": darkMap() ? "#1b2438" : "#dfe3ea", "fill-extrusion-opacity": darkMap() ? 0.85 : 0.7,
          "fill-extrusion-height": ["coalesce", ["get", "render_height"], 8], "fill-extrusion-base": ["coalesce", ["get", "render_min_height"], 0] } }, before);
    }
    const empty = { type: "FeatureCollection", features: [] };
    for (const id of ["route", "ghosts", "links", "demand", "drive-done", "drive-ahead"]) if (!map.getSource(id)) map.addSource(id, { type: "geojson", data: empty });
    const accent = darkMap() ? "#5ea2ff" : "#1f6feb";
    map.addLayer({ id: "ghosts", type: "line", source: "ghosts", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#a78bfa", "line-width": 3, "line-opacity": ["get", "o"], "line-offset": ["get", "off"] } });
    map.addLayer({ id: "links", type: "line", source: "links", paint: { "line-color": cssv("--muted"), "line-width": 1, "line-opacity": 0.45, "line-dasharray": [2, 2] } });
    map.addLayer({ id: "route-glow", type: "line", source: "route", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": accent, "line-width": 12, "line-opacity": 0.18, "line-blur": 6 } });
    map.addLayer({ id: "route-line", type: "line", source: "route", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": accent, "line-width": 4 } });
    map.addLayer({ id: "demand", type: "circle", source: "demand", paint: {
      "circle-radius": ["interpolate", ["linear"], ["get", "w"], 0, 3, 1, 13],
      "circle-color": ["match", ["get", "state"], "covered", cssv("--good"), "uncovered", cssv("--bad"), cssv("--faint")],
      "circle-opacity": 0.55, "circle-stroke-width": 1, "circle-stroke-color": cssv("--panel-solid") } });
    // drive mode: travelled part grey, road ahead bright with glow
    map.addLayer({ id: "drive-done", type: "line", source: "drive-done", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#6b7280", "line-width": 7, "line-opacity": 0.7 } });
    map.addLayer({ id: "drive-glow", type: "line", source: "drive-ahead", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#3b82f6", "line-width": 22, "line-opacity": 0.25, "line-blur": 8 } });
    map.addLayer({ id: "drive-ahead", type: "line", source: "drive-ahead", layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": "#4f9dff", "line-width": 9 } });
    redrawMapData();
    if (D.active) D.paintRoute(true);
  }
  map.on("style.load", addLayers);
  map.on("click", (e) => {
    if (S.view !== "map" || D.active) return;
    if (S.mode === "route") addStop({ lat: e.lngLat.lat, lng: e.lngLat.lng }, true);
    else addSite({ lat: e.lngLat.lat, lng: e.lngLat.lng, name: "Custom site" });
  });
  const demandPopup = new maplibregl.Popup({ closeButton: false, offset: 8 });
  map.on("mousemove", "demand", (e) => {
    const p = e.features[0].properties;
    demandPopup.setLngLat(e.lngLat).setHTML(`<b>${esc(p.name)}</b><br>weight ${esc(p.weight)}${p.minutes ? `<br>${esc(p.minutes)} min to nearest station` : ""}`).addTo(map);
  });
  map.on("mouseleave", "demand", () => demandPopup.remove());

  function setTheme(t) {
    document.documentElement.dataset.theme = t; store.set("qmp_theme", t);
    if (t === "dark" && mapStyle !== "dark") setMapStyle("dark");
    if (t === "light" && mapStyle === "dark") setMapStyle("liberty");
    Object.values(S.charts).forEach((c) => c.destroy()); S.charts = {};
    if (S.result) renderConsole(S.result);
    if (S.view === "chip" && S.chip) drawChip();
  }
  $("#themeBtn").onclick = () => setTheme(dark() ? "light" : "dark");
  $("#mapStyle").value = mapStyle;
  $("#mapStyle").onchange = (e) => setMapStyle(e.target.value);

  // ---------------------------------------------------------------- collapsible panels
  function setPanel(side, open) {
    $(`#${side}Panel`).classList.toggle("collapsed", !open);
    $(`#open${side === "left" ? "Left" : "Right"}`).hidden = open;
    document.body.classList.toggle(`${side}-closed`, !open);
    store.set(`qmp_${side}`, open ? "1" : "0");
  }
  $("#closeLeft").onclick = () => setPanel("left", false);
  $("#closeRight").onclick = () => setPanel("right", false);
  $("#openLeft").onclick = () => setPanel("left", true);
  $("#openRight").onclick = () => setPanel("right", true);
  if (store.get("qmp_left") === "0") setPanel("left", false);
  if (store.get("qmp_right") === "0") setPanel("right", false);
  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, select, textarea") || D.active) return;
    if (e.key === "[") setPanel("left", $("#leftPanel").classList.contains("collapsed"));
    if (e.key === "]") setPanel("right", $("#rightPanel").classList.contains("collapsed"));
  });
  $("#tiltBtn").onclick = () => map.easeTo({ pitch: map.getPitch() > 10 ? 0 : 50, bearing: map.getPitch() > 10 ? 0 : -12, duration: 700 });

  function setSource(id, features) { const s = map.getSource(id); if (s) s.setData({ type: "FeatureCollection", features }); }
  const line = (coords, props = {}) => ({ type: "Feature", properties: props, geometry: { type: "LineString", coordinates: coords } });
  const point = (c, props = {}) => ({ type: "Feature", properties: props, geometry: { type: "Point", coordinates: c } });

  function redrawMapData() {
    if (!map.getSource("route")) return;
    const r = S.result;
    if (S.mode === "route" && r?.kind === "route" && S.routeCoords.length) setSource("route", [line(S.routeCoords)]);
    else setSource("route", []);
    // dashed = straight lines (road geometry unavailable), solid = real roads
    map.setPaintProperty("route-line", "line-dasharray", S.routeStraight ? [1.5, 1.5] : [1, 0]);
    if (S.mode === "place") {
      const maxW = Math.max(1, ...S.demand.map((d) => d.weight));
      const asg = r?.kind === "place" ? r.solution.assignment : null;
      setSource("demand", S.demand.map((d, i) => point([d.lng, d.lat], {
        name: d.name, weight: d.weight, w: Math.sqrt(d.weight / maxW),
        state: asg ? (asg[i].covered ? "covered" : "uncovered") : "pending", minutes: asg ? asg[i].minutes.toFixed(1) : "" })));
      setSource("links", asg ? asg.map((a, i) => line([[S.demand[i].lng, S.demand[i].lat], [S.sites[a.site].lng, S.sites[a.site].lat]])) : []);
    } else { setSource("demand", []); setSource("links", []); }
  }

  // ================================================================ modes + views
  function setMode(m) {
    S.mode = m;
    $$(".seg [data-mode]").forEach((b) => b.classList.toggle("on", b.dataset.mode === m));
    $$("[data-for]").forEach((el) => { el.hidden = el.dataset.for !== m; });
    S.stopMarkers.forEach((mk) => mk.getElement().style.display = m === "route" ? "" : "none");
    $("#ghostBtn").hidden = $("#driveBtn").hidden = m !== "route";
    S.siteMarkers.forEach((mk) => mk.getElement().style.display = m === "place" ? "" : "none");
    stopAnim(); S.result = null; resetConsole(); redrawMapData(); updateRunState();
  }
  $$(".seg [data-mode]").forEach((b) => b.onclick = () => setMode(b.dataset.mode));

  function setView(v) {
    S.view = v;
    $$(".views button").forEach((b) => b.classList.toggle("on", b.dataset.view === v));
    $$(".view").forEach((el) => { el.hidden = el.id !== `view-${v}`; });
    if (v === "chip") { const f = (S.health?.devices.fake || []).find((n) => n.toLowerCase().replace("fake", "fake_") === S.lastDevice); if (f) $("#chipSelect").value = f; openChip(); }
    else stopReplay();
    if (v === "ledger") loadLedger();
  }
  $$(".views button").forEach((b) => b.onclick = () => setView(b.dataset.view));

  // ================================================================ route stops
  function mk(cls, label) { const el = document.createElement("div"); el.className = `mk ${cls}`; el.textContent = label; return el; }
  function stopLabel(i) { const n = S.stops.length, rt = $("#roundTrip").checked; return i === 0 ? ["s", "S"] : (!rt && i === n - 1 ? ["e", "E"] : ["", String(i)]); }
  async function reverse(s) {
    try {
      const j = await getJSON(`https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=17&lat=${s.lat}&lon=${s.lng}`, {}, 8000);
      s.name = j.name || j.address?.road || j.address?.suburb || (j.display_name || "").split(",")[0] || s.name;
    } catch { /* keep coordinates */ }
    renderStops();
  }
  function addStop(s, rev = false) {
    if (S.stops.length >= MAX_STOPS) return toast(`Up to ${MAX_STOPS} stops`);
    s.name = s.name || `${s.lat.toFixed(4)}, ${s.lng.toFixed(4)}`;
    S.stops.push(s); invalidate(); renderStops(); if (rev) reverse(s);
  }
  function renderStops() {
    S.stopMarkers.forEach((m) => m.remove());
    const rt = $("#roundTrip").checked, n = S.stops.length;
    const order = S.result?.kind === "route" ? S.result.solution.route : null;
    S.stopMarkers = S.stops.map((s, i) => {
      let [cls, label] = stopLabel(i);
      if (order) { const pos = order.indexOf(i); if (i !== 0 && !(cls === "e")) label = String(pos); }
      const m = new maplibregl.Marker({ element: mk(cls, label), draggable: !S.busy }).setLngLat([s.lng, s.lat]).addTo(map);
      m.getElement().title = s.name;
      m.on("dragend", () => { const p = m.getLngLat(); s.lat = p.lat; s.lng = p.lng; invalidate(); reverse(s); });
      if (S.mode !== "route") m.getElement().style.display = "none";
      return m;
    });
    $("#stopList").innerHTML = S.stops.map((s, i) => {
      const [cls, label] = stopLabel(i);
      return `<li><span class="tag ${cls}">${label}</span><span class="nm" title="${esc(s.name)}">${esc(s.name)}</span>
        <button data-up="${i}" title="Move up"><svg class="i"><use href="#i-up"/></svg></button>
        <button data-down="${i}" title="Move down"><svg class="i"><use href="#i-down"/></svg></button>
        <button data-del="${i}" title="Remove"><svg class="i"><use href="#i-x"/></svg></button></li>`;
    }).join("");
    $("#stopCount").textContent = `${n} / ${MAX_STOPS}`;
    updateRunState();
  }
  $("#stopList").onclick = (e) => {
    const b = e.target.closest("button"); if (!b || S.busy) return;
    const i = +(b.dataset.up ?? b.dataset.down ?? b.dataset.del);
    if (b.dataset.del !== undefined) S.stops.splice(i, 1);
    else { const j = i + (b.dataset.up !== undefined ? -1 : 1); if (j < 0 || j >= S.stops.length) return; [S.stops[i], S.stops[j]] = [S.stops[j], S.stops[i]]; }
    invalidate(); renderStops();
  };
  $("#roundTrip").onchange = () => { invalidate(); renderStops(); };
  $("#clearStops").onclick = () => { if (S.busy) return; S.stops = []; invalidate(); renderStops(); };
  for (const [k, p] of Object.entries(ROUTES)) $("#routePreset").insertAdjacentHTML("beforeend", `<option value="${k}">${esc(p.name)}</option>`);
  $("#routePreset").onchange = (e) => {
    const p = ROUTES[e.target.value]; e.target.value = ""; if (!p || S.busy) return;
    S.stops = p.stops.map(([name, lat, lng]) => ({ name, lat, lng })); invalidate(); renderStops(); fitTo(S.stops);
  };
  $("#locateBtn").onclick = () => navigator.geolocation?.getCurrentPosition(
    (p) => { S.stops.unshift({ lat: p.coords.latitude, lng: p.coords.longitude, name: "My location" }); invalidate(); renderStops(); map.flyTo({ center: [p.coords.longitude, p.coords.latitude], zoom: 13 }); },
    (e) => toast("Location unavailable: " + e.message), { enableHighAccuracy: true, timeout: 10000 });
  function fitTo(pts) {
    if (!pts.length) return;
    const b = new maplibregl.LngLatBounds(); pts.forEach((p) => b.extend([p.lng, p.lat]));
    const wide = innerWidth > 860;
    const L = $("#leftPanel").classList.contains("collapsed") ? 50 : 400, R = $("#rightPanel").classList.contains("collapsed") ? 50 : 460;
    map.fitBounds(b, { padding: wide ? { top: 80, bottom: 70, left: L, right: R } : 40, maxZoom: 14, duration: 900 });
  }

  // search
  let searchT;
  $("#search").addEventListener("input", (e) => {
    clearTimeout(searchT); const q = e.target.value.trim(); const list = $("#searchList");
    if (q.length < 3) { list.hidden = true; return; }
    searchT = setTimeout(async () => {
      try {
        const c = map.getCenter();
        const res = await getJSON(`https://nominatim.openstreetmap.org/search?format=jsonv2&limit=6&q=${encodeURIComponent(q)}&viewbox=${c.lng - 1},${c.lat + 1},${c.lng + 1},${c.lat - 1}`, {}, 8000);
        list.innerHTML = res.length ? res.map((r, i) => `<button data-i="${i}"><b>${esc(r.name || r.display_name.split(",")[0])}</b><small>${esc(r.display_name)}</small></button>`).join("") : `<button disabled>No results</button>`;
        list.hidden = false;
        list.onclick = (ev) => {
          const b = ev.target.closest("[data-i]"); if (!b) return; const r = res[+b.dataset.i];
          const p = { lat: +r.lat, lng: +r.lon, name: r.name || r.display_name.split(",")[0] };
          if (S.mode === "route") addStop(p); else addSite(p);
          map.flyTo({ center: [p.lng, p.lat], zoom: Math.max(map.getZoom(), 13) });
          list.hidden = true; $("#search").value = "";
        };
      } catch { toast("Place search unavailable"); }
    }, 350);
  });
  document.addEventListener("click", (e) => { if (!e.target.closest(".search")) $("#searchList").hidden = true; });

  // ================================================================ coverage data
  function addSite(p) {
    if (S.sites.length >= MAX_SITES) return toast(`Up to ${MAX_SITES} candidate sites (one qubit each)`);
    S.sites.push({ lat: p.lat, lng: p.lng, name: p.name || "Site" }); invalidate(); renderSites();
  }
  function renderSites() {
    S.siteMarkers.forEach((m) => m.remove());
    const open = S.result?.kind === "place" ? new Set(S.result.solution.sites) : new Set();
    S.siteMarkers = S.sites.map((s, i) => {
      const el = mk(`site${open.has(i) ? " open" : ""}`, String(i + 1)); el.title = s.name;
      const m = new maplibregl.Marker({ element: el }).setLngLat([s.lng, s.lat]).addTo(map);
      if (S.mode !== "place") el.style.display = "none";
      return m;
    });
    $("#siteList").innerHTML = S.sites.map((s, i) => `<li><span class="tag${open.has(i) ? " e" : ""}">${i + 1}</span><span class="nm" title="${esc(s.name)}">${esc(s.name)}</span><button data-rm="${i}" title="Remove"><svg class="i"><use href="#i-x"/></svg></button></li>`).join("");
    $("#siteCount").textContent = `${S.sites.length} / ${MAX_SITES}`;
    $("#demandCount").textContent = String(S.demand.length);
    redrawMapData(); updateRunState();
  }
  $("#siteList").onclick = (e) => { const b = e.target.closest("[data-rm]"); if (!b || S.busy) return; S.sites.splice(+b.dataset.rm, 1); invalidate(); renderSites(); };
  for (const [k, c] of Object.entries(CITIES)) $("#placePreset").insertAdjacentHTML("beforeend", `<option value="${k}">${esc(c.name)}</option>`);
  $("#placePreset").onchange = (e) => {
    const key = e.target.value, c = CITIES[key]; if (!c) return;
    if (c.snap) { loadOsm(key); return; }
    map.flyTo({ center: c.c, zoom: c.z, pitch: 30, duration: 1400 });
    map.once("moveend", () => loadOsm());
  };

  function farthestSample(items, n) {
    if (items.length <= n) return items;
    const out = [items[0]], rest = items.slice(1);
    while (out.length < n) {
      let bi = 0, bd = -1;
      rest.forEach((it, i) => { const d = Math.min(...out.map((o) => hav(o, it))); if (d > bd) { bd = d; bi = i; } });
      out.push(rest.splice(bi, 1)[0]);
    }
    return out;
  }
  // Public Overpass servers are often busy: one combined query, mirrors as fallback.
  const OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter"];
  async function overpassLive(bb) {
    const q = `[out:json][timeout:60];nwr["amenity"~"^(hospital|clinic|fire_station)$"](${bb});out center qt 200;node["place"~"^(suburb|neighbourhood|quarter|village|town|hamlet)$"](${bb});out qt 600;`;
    let lastErr;
    for (const [i, url] of OVERPASS.entries()) {
      $("#loadOsm").lastChild.textContent = `Querying OpenStreetMap${i ? ` (mirror ${i})` : ""}… up to a minute`;
      try {
        const j = await getJSON(url, { method: "POST", body: "data=" + encodeURIComponent(q), headers: { "Content-Type": "application/x-www-form-urlencoded" } }, 70000);
        const el = j.elements || [];
        return {
          facilities: el.filter((e) => e.tags?.amenity).map((e) => ({ lat: e.lat ?? e.center?.lat, lng: e.lon ?? e.center?.lon, name: e.tags.name || e.tags.amenity.replace("_", " ") })),
          places: el.filter((e) => e.tags?.place).map((e) => ({ lat: e.lat, lng: e.lon, name: e.tags.name || e.tags.place, population: e.tags.population })),
          label: "live OpenStreetMap query",
        };
      } catch (e) { lastErr = e; }
    }
    throw new Error(`all Overpass servers are busy (${lastErr?.message}). Try again in a minute, or pick a city with a saved snapshot`);
  }
  async function loadOsm(snapshotKey = null) {
    if (S.busy) return;
    $("#loadOsm").disabled = true;
    try {
      let data;
      if (snapshotKey) {
        const snap = await getJSON(`data/coverage-${snapshotKey}.json`, {}, 15000);
        data = { facilities: snap.facilities, places: snap.places, label: `OpenStreetMap snapshot retrieved ${snap.retrieved} (ODbL)` };
      } else {
        const b = map.getBounds();
        data = await overpassLive(`${b.getSouth()},${b.getWest()},${b.getNorth()},${b.getEast()}`);
      }
      // OSM sometimes tags veterinary clinics as amenity=hospital; they are not ambulance bases.
      const NOT_HUMAN = /\b(animal|veterinary|vet|pet|cattle|livestock)\b/i;
      const sites = data.facilities.filter((s) => Number.isFinite(s.lat) && !NOT_HUMAN.test(s.name))
        .map((s) => ({ ...s, named: !/^(hospital|clinic|fire station)$/.test(s.name) }));
      let dem = data.places.map((p) => ({ lat: p.lat, lng: p.lng, name: p.name, pop: parseInt(String(p.population || "").replace(/[^0-9]/g, ""), 10) }));
      if (sites.length < 4 || dem.length < 5) throw new Error(`only ${sites.length} facilities and ${dem.length} places here. Zoom out or try another area`);
      sites.sort((a, b2) => (b2.named - a.named));
      S.sites = farthestSample(sites, MAX_SITES).map(({ lat, lng, name }) => ({ lat, lng, name }));
      dem = farthestSample(dem, MAX_DEMAND);
      const tagged = dem.filter((d) => Number.isFinite(d.pop) && d.pop > 0);
      let note;
      if (tagged.length >= dem.length * 0.5) {
        const med = tagged.map((d) => d.pop).sort((a, b2) => a - b2)[Math.floor(tagged.length / 2)];
        dem.forEach((d) => { d.weight = Number.isFinite(d.pop) && d.pop > 0 ? d.pop : med; });
        note = `${tagged.length}/${dem.length} places carry an OSM population tag; the rest use the median (${med.toLocaleString()}).`;
      } else {
        dem.forEach((d) => { d.weight = 1; });
        note = `Only ${tagged.length}/${dem.length} places carry an OSM population tag, so all places are weighted equally.`;
      }
      S.demand = dem.map(({ lat, lng, name, weight }) => ({ lat, lng, name, weight }));
      S.placeSource = `${data.label}. ${note}`;
      $("#placeHint").innerHTML = `Loaded <b>${S.sites.length} facilities</b> (of ${sites.length}) and <b>${S.demand.length} places</b> (of ${data.places.length}, spatially sampled) from the ${esc(data.label)}. ${esc(note)}`;
      $("#k").max = Math.min(6, S.sites.length - 1);
      invalidate(); renderSites();
      if (snapshotKey) fitTo([...S.sites, ...S.demand]);
    } catch (e) { toast("OpenStreetMap: " + e.message, 7000); }
    finally { $("#loadOsm").disabled = false; $("#loadOsm").lastChild.textContent = "Load real data for this map view"; }
  }
  $("#loadOsm").onclick = () => loadOsm();

  // ================================================================ backend
  async function health() {
    try {
      const h = await getJSON(`${API}/api/health`, {}, 6000);
      S.health = h;
      $("#statusDot").className = "dot ok";
      $("#statusText").textContent = `qroute ${h.qroute} · qiskit ${h.qiskit}`;
      $("#ver").textContent = `v${h.version}`;
      const sel = $("#device"), cur = sel.value;
      sel.innerHTML = `<option value="aer">Ideal simulator · Qiskit Aer</option>` +
        h.devices.fake.map((f) => `<option value="fake:${f}">${f.replace("Fake", "IBM ")} · noise model</option>`).join("") +
        (h.devices.ibm ? `<option value="ibm">Real IBM Quantum processor · least busy</option>` : `<option value="ibm" disabled>Real IBM Quantum processor · server not configured</option>`);
      if ([...sel.options].some((o) => o.value === cur && !o.disabled)) sel.value = cur;
      $("#chipSelect").innerHTML = h.devices.fake.map((f) => `<option>${f}</option>`).join("");
    } catch {
      S.health = null; $("#statusDot").className = "dot bad"; $("#statusText").textContent = "backend offline";
    }
    updateRunState();
  }
  $("#settingsBtn").onclick = () => { $("#apiUrl").value = API; $("#settings").showModal(); };
  $("#saveApi").onclick = () => { const v = $("#apiUrl").value.trim().replace(/\/$/, ""); if (v) { API = v; store.set("qmp_api", v); health(); } };

  function invalidate() { if (S.result) { S.result = null; resetConsole(); } stopAnim(); S.routeCoords = []; redrawMapData(); }

  function updateRunState() {
    let ok = false, hint = "";
    const fact = (k) => [1, 1, 2, 6, 24, 120, 720, 5040, 40320][k];
    if (S.mode === "route") {
      const rt = $("#roundTrip").checked, n = S.stops.length, k = Math.max(0, n - (rt ? 1 : 2));
      ok = n >= (rt ? 3 : 2);
      hint = !ok ? (rt ? "A round trip needs at least 3 stops." : "Add at least 2 stops.")
        : k < 2 ? "Only one possible order. Nothing to optimise."
        : k <= 7 ? `<b>${k}</b> stops to order · <b>${fact(k).toLocaleString()}</b> routes · <b>${Math.ceil(Math.log2(fact(k)))}</b> qubits (compact encoding)`
        : `<b>${k}</b> stops to order: hybrid Q-LNS, circuits of at most 7 qubits`;
    } else {
      const n = S.sites.length, k = +$("#k").value;
      ok = n >= 3 && S.demand.length > 0 && k >= 1 && k < n;
      const comb = (a, b) => { let r = 1; for (let i = 1; i <= b; i++) r = r * (a - b + i) / i; return Math.round(r); };
      hint = !ok ? "Load real data (or click the map to add candidate sites)." : `Choose <b>${k}</b> of <b>${n}</b> sites · <b>${comb(n, k).toLocaleString()}</b> plans · <b>${n}</b> qubits, every shot a valid plan`;
    }
    if (!S.health) hint += `<br><span style="color:var(--bad)">Backend offline. Start it with <code>python backend/app.py</code>.</span>`;
    $("#sizeHint").innerHTML = hint;
    $("#runBtn").disabled = !ok || S.busy || !S.health;
    $("#runBtn").textContent = S.busy ? "Running…" : S.mode === "route" ? "Optimise route" : "Place stations";
  }
  $("#k").oninput = () => { invalidate(); renderSites(); };
  $("#radius").oninput = () => { invalidate(); };

  // ---------------------------------------------------------------- OSRM
  const tp = () => $('input[name="tp"]:checked').value;
  const coordStr = (pts) => pts.map((p) => `${p.lng.toFixed(6)},${p.lat.toFixed(6)}`).join(";");
  async function osrmDistances(pts) {
    const j = await getJSON(`https://routing.openstreetmap.de/${OSRM[tp()]}/table/v1/driving/${coordStr(pts)}?annotations=distance`, {}, 20000);
    if (j.code !== "Ok") throw new Error("OSRM");
    const n = pts.length, D = j.distances.map((r) => r.map((m) => (m === null ? NaN : m / 1000)));
    for (let i = 0; i < n; i++) for (let k = i + 1; k < n; k++) {
      let v = (D[i][k] + D[k][i]) / 2; if (!Number.isFinite(v)) v = hav(pts[i], pts[k]) * 1.3; D[i][k] = D[k][i] = v;
    }
    for (let i = 0; i < n; i++) D[i][i] = 0;
    return D;
  }
  async function osrmMinutes(demand, sites) {
    const pts = [...demand, ...sites], D = demand.length;
    const src = demand.map((_, i) => i).join(";"), dst = sites.map((_, i) => D + i).join(";");
    const j = await getJSON(`https://routing.openstreetmap.de/${OSRM[tp()]}/table/v1/driving/${coordStr(pts)}?sources=${src}&destinations=${dst}&annotations=duration`, {}, 30000);
    if (j.code !== "Ok") throw new Error("OSRM");
    return j.durations.map((row, d) => row.map((s, i) => (s === null ? hav(demand[d], sites[i]) * 1.3 / 30 * 60 : s / 60)));
  }
  async function osrmGeometry(pts) {
    const j = await getJSON(`https://routing.openstreetmap.de/${OSRM[tp()]}/route/v1/driving/${coordStr(pts)}?overview=full&geometries=geojson`, {}, 20000);
    const g = j?.routes?.[0]?.geometry?.coordinates; if (!g) throw new Error("no geometry"); return g;
  }

  // ---------------------------------------------------------------- run
  const STEP = { baselines: "encode", encoded: "train", training: "train", transpiling: "compile", executing: "execute", queued: "execute", qlns: "train" };
  const ORDER = ["encode", "train", "compile", "execute", "verify"];
  function pipe(active, failed = false) {
    const ai = ORDER.indexOf(active);
    $$(".step").forEach((el) => {
      const i = ORDER.indexOf(el.dataset.step);
      el.className = "step" + (active === "all" || i < ai ? " done" : i === ai ? (failed ? " fail" : " active") : "");
    });
  }
  const note = (t) => { $("#pipeNote").textContent = t; };

  async function run() {
    if (S.busy) return;
    S.busy = true; stopAnim(); S.result = null; resetConsole(); updateRunState();
    renderStops(); pipe("encode"); note("preparing request");
    try {
      const qaoa = { reps: +$("#reps").value, shots: +$("#shots").value, restarts: +$("#restarts").value,
        objective: $("#objective").value, cvar_alpha: +$("#alpha").value, encoding: $("#encoding").value };
      let path, body;
      if (S.mode === "route") {
        body = { stops: S.stops, round_trip: $("#roundTrip").checked, transport: tp(), solver: $("#solver").value,
          device: $("#device").value, qaoa, qlns: { classical_moves: $("#qlnsClassical").checked } };
        if ($("#roads").checked) {
          note("fetching road-network distances (OSRM)");
          try { body.distance_matrix = await osrmDistances(S.stops); body.distance_source = `OSRM road network (${tp()}), averaged both directions`; }
          catch { toast("Road distances unavailable. Using great-circle estimates."); }
        }
        path = "/api/route";
      } else {
        body = { sites: S.sites, demand: S.demand, k: +$("#k").value, radius_min: +$("#radius").value, transport: tp(),
          device: $("#device").value, solver: "qaoa", qaoa: { ...qaoa, encoding: "auto" } };
        if ($("#placeRoads").checked) {
          note("fetching road-network travel times (OSRM)");
          try { body.travel_minutes = await osrmMinutes(S.demand, S.sites); body.travel_source = `OSRM road network (${tp()}) travel times`; }
          catch { toast("Travel times unavailable. Using distance-based estimates."); }
        }
        path = "/api/place";
      }
      const { job_id } = await post(path, body);
      const t0 = performance.now(); let lastHist = 0;
      for (;;) {
        await sleep(350);
        const j = await getJSON(`${API}/api/jobs/${job_id}`, {}, 15000);
        const p = j.progress || {}, secs = ((performance.now() - t0) / 1000).toFixed(1);
        if (STEP[p.stage]) pipe(STEP[p.stage]);
        let t = `${secs}s · ${p.stage || "queued"}`;
        if (p.qubits) t += ` · ${p.qubits} qubits`;
        if (p.evaluations) t += ` · ${p.evaluations} evaluations · best ${fmt(p.best, 4)}`;
        if (p.backend) t += ` · ${p.backend}`;
        if (p.job_id) t += ` · IBM job ${p.job_id}`;
        if (p.stage === "qlns") t += ` · sweep ${p.sweep}, blocks of ${p.block}, ${fmt(p.cost)} km`;
        note(t);
        if (p.history && p.history.length !== lastHist && performance.now() - (S._lastChart || 0) > 600) {
          lastHist = p.history.length; S._lastChart = performance.now(); trainChart(p.history, true);
        }
        if (j.status === "done") { pipe("all"); note(`done in ${secs}s · recorded in ledger as ${j.result.ledger?.id}`); await show(j.result); break; }
        if (j.status === "error") throw new Error(j.error);
      }
    } catch (e) {
      pipe($$(".step.active")[0]?.dataset.step || "encode", true); note("failed: " + e.message); toast(e.message, 7000);
    } finally { S.busy = false; updateRunState(); renderStops(); }
  }
  $("#runBtn").onclick = run;

  async function show(r) {
    S.result = r;
    const q = r.quantum;
    if (q?.physical_qubits?.length && q.backend) S.physical[q.backend] = q.physical_qubits;
    if (q?.replay && q.backend) { S.replays[q.backend] = { ...q.replay, measured: q.optimal_rate, ideal: q.ideal_optimal_probability }; S.lastDevice = q.backend; }
    if (r.kind === "route") {
      const pts = r.solution.route.map((i) => r.stops[i]);
      S.routeStraight = false;
      try { S.routeCoords = await osrmGeometry(pts); } catch { S.routeCoords = pts.map((p) => [p.lng, p.lat]); S.routeStraight = true; }
      renderStops(); fitTo(pts); $("#driveBtn").disabled = false;
      S.showGhosts = false; $("#ghostBtn").classList.remove("on"); $("#ghostBtn").disabled = true; loadGhosts(r);
    } else { renderSites(); fitTo([...r.sites, ...r.demand]); }
    redrawMapData(); renderConsole(r);
  }

  // ================================================================ console
  $$(".tabs button").forEach((b) => b.onclick = () => {
    $$(".tabs button").forEach((x) => x.classList.toggle("on", x === b));
    $$(".pane").forEach((p) => p.classList.toggle("on", p.id === "p-" + b.dataset.tab));
    Object.values(S.charts).forEach((c) => c.resize());
  });
  function resetConsole() {
    $("#resultEmpty").hidden = false; $("#resultBody").hidden = true;
    Object.values(S.charts).forEach((c) => c.destroy()); S.charts = {};
    $("#trainNote").textContent = ""; $("#shotTable").innerHTML = "";
    $("#circuitBody").innerHTML = "Run QAOA to see the circuit."; $("#circuitBody").className = "empty";
    $("#compareBody").innerHTML = "Run something to compare against classical solvers."; $("#compareBody").className = "empty";
    $("#driveBtn").disabled = true; pipe("none"); note("idle");
    S.ghostFeatures = []; S.showGhosts = false; $("#ghostBtn").disabled = true; $("#ghostBtn").classList.remove("on"); setSource("ghosts", []);
    if (S.mode === "place") renderSites();
  }
  const kpi = (k, v, s = "", cls = "") => `<div class="kpi ${cls}"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${s}</div></div>`;

  function renderConsole(r) {
    $("#resultEmpty").hidden = true; $("#resultBody").hidden = false;
    const q = r.quantum, sol = r.solution;
    let h = "";
    if (r.kind === "route") {
      const gap = sol.optimal_km ? (sol.km / sol.optimal_km - 1) * 100 : null;
      h += `<div class="hero"><div><span class="v">${fmt(sol.km)}</span><span class="u">km</span></div><div><span class="v">${fmt(sol.minutes, 0)}</span><span class="u">min</span></div>
        <span class="verdict ${sol.is_optimal ? "good" : "warn"}">${sol.is_optimal ? "proven optimal" : gap !== null ? `+${fmt(gap, 1)}% vs optimum` : "best found"}</span></div>`;
    } else {
      h += `<div class="hero"><div><span class="v">${pct(sol.coverage, 1)}</span><span class="u">covered</span></div><div><span class="v">${fmt(sol.mean_minutes, 1)}</span><span class="u">min avg</span></div>
        <span class="verdict ${sol.is_optimal ? "good" : "warn"}">${sol.is_optimal ? "proven optimal" : "suboptimal"}</span></div>`;
    }
    h += `<div class="kpis">`;
    if (q?.type === "qaoa") {
      const c = q.circuit_stats.compiled;
      h += kpi("Qubits", q.encoding.num_qubits, `${q.encoding.name} encoding`) +
        kpi("Search space", (q.encoding.valid_solutions || 0).toLocaleString(), r.kind === "route" ? "valid routes" : "valid plans") +
        kpi("Optimal shots", pct(q.optimal_rate), `of ${q.shots.toLocaleString()} measured`) +
        kpi("Random guess", pct(q.random_optimal_probability), "one valid answer at random") +
        kpi("Amplification", `${fmt(q.amplification, 1)}×`, `ideal state ${fmt(q.ideal_amplification, 1)}×`, q.amplification > 1.5 ? "good" : q.amplification >= 1 ? "warn" : "bad") +
        kpi("Valid shots", pct(q.valid_rate, 0), "decode to a feasible answer") +
        kpi("2-qubit gates", c.two_qubit_gates, `depth ${c.depth} on ${esc(q.backend)}`) +
        kpi("Execution check", q.execution_check.consistent ? "pass" : "noise", `z = ${fmt(q.execution_check.z_score, 1)}`, q.execution_check.consistent ? "good" : "warn");
    } else if (q?.type === "qlns") {
      h += kpi("QAOA circuits", q.qaoa_calls, `≤ ${q.max_qubits} qubits each`) +
        kpi("Window success", pct(q.window_success_rate, 0), "QAOA hit the window optimum") +
        kpi("Saved by QAOA", `${fmt(q.quantum_gain)} km`, "block re-ordering moves", q.quantum_gain > 0 ? "good" : "") +
        kpi("Saved by 2-opt", `${fmt(q.classical_gain)} km`, "classical moves") +
        kpi("Start (greedy)", `${fmt(q.initial_cost)} km`, "nearest neighbour") +
        kpi("Improvement", `${fmt((1 - q.cost / q.initial_cost) * 100, 1)}%`, "vs greedy start");
    } else {
      h += kpi("Solver", "classical", r.kind === "route" ? "Held-Karp / 2-opt" : "exhaustive search");
    }
    h += `</div>`;
    if (q?.type === "qaoa") {
      h += `<div class="note">The optimum appeared in <b>${pct(q.optimal_rate)}</b> of shots, against <b>${pct(q.random_optimal_probability)}</b> for a random guess (<b>${fmt(q.amplification, 1)}×</b>).</div>`;
      if (!q.execution_check.consistent) h += `<div class="note warn">Measured energy differs from the ideal state by <b>${fmt(q.execution_check.z_score, 1)}σ</b>. That is device noise on ${esc(q.backend)}, which is expected on current hardware.</div>`;
      if (q.job_id) h += `<div class="note">IBM Quantum job <code>${esc(q.job_id)}</code> on <b>${esc(q.backend)}</b>.</div>`;
    }
    const base = r.baselines;
    if (r.kind === "route" && base?.["2opt"] && q) h += `<div class="note">Classical 2-opt finds ${fmt(base["2opt"].cost)} km in ${fmt(base["2opt"].runtime_ms, 1)} ms. Classical methods are faster at this size.</div>`;
    if (r.kind === "place" && base?.greedy && q) h += `<div class="note">Greedy coverage gives ${pct(base.greedy.coverage)}${base.exact ? `; exhaustive search ${pct(base.exact.coverage)}` : ""}. At this size greedy is usually optimal too.</div>`;
    h += `<div class="hint">${esc(r.distance_source || r.travel_source || "")}${S.mode === "place" && S.placeSource ? " · " + esc(S.placeSource) : ""}</div>`;
    h += `<div class="row" style="margin-top:10px"><button class="btn sm" id="dlJson"><svg class="i"><use href="#i-dl"/></svg>Report (JSON)</button>${q?.backend && q.backend !== "aer_simulator" ? `<button class="btn sm ghost" id="seeChip"><svg class="i"><use href="#i-chip"/></svg>See qubits on chip</button>` : ""}</div>`;
    $("#resultBody").innerHTML = h;
    $("#dlJson").onclick = () => download(`wipilo-${r.kind}-${r.ledger?.id || "run"}.json`, JSON.stringify(r, null, 2), "application/json");
    if ($("#seeChip")) $("#seeChip").onclick = () => { const f = (S.health?.devices.fake || []).find((n) => n.toLowerCase().replace("fake", "fake_") === q.backend); if (f) $("#chipSelect").value = f; setView("chip"); };

    // training
    if (q?.type === "qaoa") {
      trainChart(q.history, false);
      $("#trainNote").innerHTML = `${q.history.length} circuit evaluations · CVaR objective · multi-start COBYLA. Trained angles: γ = [${q.parameters.gammas.map((x) => fmt(x, 3)).join(", ")}], β = [${q.parameters.betas.map((x) => fmt(x, 3)).join(", ")}].`;
      shotsChart(r); circuitPane(q);
    } else if (q?.type === "qlns") {
      traceChart(q); $("#trainNote").textContent = "Route length after each accepted move (green = QAOA, amber = 2-opt).";
      $("#shotTable").innerHTML = windowsTable(q); $("#circuitBody").textContent = "Q-LNS builds a fresh small circuit for each window.";
    }
    comparePane(r);
  }

  function chartBase() { Chart.defaults.color = cssv("--muted"); Chart.defaults.borderColor = cssv("--line"); Chart.defaults.font.family = "Inter, sans-serif"; Chart.defaults.font.size = 11; }
  function chart(id, cfg) { chartBase(); S.charts[id]?.destroy(); S.charts[id] = new Chart($("#" + id), cfg); return S.charts[id]; }
  function trainChart(hist, live) {
    let best = Infinity; const bestA = hist.map((v) => (best = Math.min(best, v)));
    chart("cTrain", { type: "line", data: { labels: hist.map((_, i) => i + 1), datasets: [
      { label: "objective", data: hist, borderColor: cssv("--faint"), borderWidth: 1, pointRadius: 0 },
      { label: "best so far", data: bestA, borderColor: cssv("--accent"), borderWidth: 2.2, pointRadius: 0 }] },
      options: { animation: false, maintainAspectRatio: false, plugins: { legend: { labels: { boxWidth: 10 } }, title: { display: live, text: "training live…" } },
        scales: { x: { title: { display: true, text: "evaluation" }, ticks: { maxTicksLimit: 8 } }, y: { title: { display: true, text: "CVaR (normalised)" } } } } });
  }
  function traceChart(q) {
    const col = { greedy: cssv("--faint"), "2-opt": cssv("--warn"), QAOA: cssv("--good") };
    chart("cTrain", { type: "line", data: { labels: q.trace.map((_, i) => i), datasets: [{ label: "route km", data: q.trace.map((t) => t.cost), stepped: true,
      borderColor: cssv("--accent"), pointBackgroundColor: q.trace.map((t) => col[t.by]), pointRadius: 5 }] },
      options: { animation: false, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { title: { display: true, text: "accepted move" } }, y: { title: { display: true, text: "km" } } } } });
  }
  function solName(r, s) { return r.kind === "route" ? s.map((i) => r.stops[i].name).join(" → ") : s.map((i) => r.sites[i].name).join(", "); }
  function shotsChart(r) {
    const q = r.quantum, top = q.top_solutions.slice(0, 10);
    chart("cShots", { type: "bar", data: { labels: top.map((_, i) => `#${i + 1}`), datasets: [
      { label: "measured", data: top.map((t) => t.probability), backgroundColor: top.map((t) => t.optimal ? cssv("--good") : cssv("--accent")), borderRadius: 3 },
      { type: "line", label: "random guess (one answer)", data: top.map(() => 1 / (q.encoding.valid_solutions || 1)), borderColor: cssv("--warn"), borderDash: [5, 4], pointRadius: 0, borderWidth: 1.5 }] },
      options: { animation: false, maintainAspectRatio: false, plugins: { legend: { labels: { boxWidth: 10 } }, tooltip: { callbacks: { afterLabel: (c) => c.datasetIndex ? "" : solName(r, top[c.dataIndex].solution) } } },
        scales: { y: { ticks: { callback: (v) => (v * 100).toFixed(0) + "%" } } } } });
    const unit = r.kind === "route" ? "km" : "covered";
    $("#shotTable").innerHTML = `<table class="t"><thead><tr><th>#</th><th>Answer</th><th>Shots</th><th>${unit}</th></tr></thead><tbody>` +
      top.map((t, i) => `<tr class="${t.optimal ? "hl" : ""}"><td class="n">${i + 1}</td><td>${esc(solName(r, t.solution))}</td><td class="n">${pct(t.probability)}</td><td class="n">${r.kind === "route" ? fmt(t.objective) : pct(-t.objective / r.solution.total_weight)}</td></tr>`).join("") + "</tbody></table>";
  }
  function windowsTable(q) {
    return `<table class="t"><thead><tr><th>Sweep</th><th>Block</th><th>Qubits</th><th>Before</th><th>QAOA</th><th>Optimum</th><th></th></tr></thead><tbody>` +
      q.windows.slice(0, 80).map((w) => `<tr class="${w.accepted ? "hl" : ""}"><td class="n">${w.sweep}</td><td class="n">${w.block}</td><td class="n">${w.qubits}</td><td class="n">${fmt(w.before)}</td><td class="n">${fmt(w.after)}</td><td class="n">${fmt(w.window_optimum)}</td><td>${w.accepted ? "improved" : w.qaoa_found_optimum ? "optimal" : ""}</td></tr>`).join("") + "</tbody></table>";
  }
  function circuitPane(q) {
    const L = q.circuit_stats.logical, C = q.circuit_stats.compiled, el = $("#circuitBody");
    el.className = "";
    el.innerHTML = `<div class="kpis">${kpi("Logical depth", L.depth, `${L.two_qubit_gates} two-qubit gates`)}${kpi("Compiled depth", C.depth, `${C.two_qubit_gates} two-qubit gates`)}${kpi("Cost layer", C.cost_gate, "cheaper exact form")}${kpi("Target", esc(q.backend), q.physical_qubits?.length ? `qubits ${q.physical_qubits.join(", ")}` : "rz · sx · x · cx")}</div>
      <div class="row"><button class="btn sm" id="qasmDl" ${q.qasm3 ? "" : "disabled"}><svg class="i"><use href="#i-dl"/></svg>OpenQASM 3</button><button class="btn sm ghost" id="qasmCp" ${q.qasm3 ? "" : "disabled"}>Copy</button></div>
      <pre class="diagram">${esc(q.diagram || "")}</pre>`;
    $("#qasmDl").onclick = () => download("qaoa.qasm", q.qasm3, "text/plain");
    $("#qasmCp").onclick = () => navigator.clipboard.writeText(q.qasm3).then(() => toast("Copied OpenQASM 3"));
  }
  function comparePane(r) {
    const el = $("#compareBody"); el.className = "";
    const rows = []; const b = r.baselines || {};
    if (r.kind === "route") {
      const opt = r.solution.optimal_km;
      const names = { greedy: "Greedy nearest neighbour", "2opt": "Greedy + 2-opt", exact: "Exact (Held-Karp)" };
      for (const [k, v] of Object.entries(b)) rows.push([names[k] || k, v.cost, v.runtime_ms]);
      if (r.quantum) rows.push([r.quantum.type === "qaoa" ? `QAOA · ${r.quantum.backend}` : "Q-LNS hybrid", r.solution.km, r.quantum.timing_ms?.total, true]);
      el.innerHTML = `<table class="t"><thead><tr><th>Method</th><th>km</th><th>vs optimum</th><th>time</th></tr></thead><tbody>` + rows.map(([n, v, ms, hl]) =>
        `<tr class="${hl ? "hl" : ""}"><td>${esc(n)}</td><td class="n">${fmt(v)}</td><td class="n">${opt ? (v <= opt + 1e-9 ? "optimal" : "+" + fmt((v / opt - 1) * 100, 1) + "%") : "–"}</td><td class="n">${ms >= 1000 ? fmt(ms / 1000, 1) + " s" : fmt(ms, 1) + " ms"}</td></tr>`).join("") + "</tbody></table>";
    } else {
      const names = { greedy: "Greedy max-coverage", exact: "Exhaustive search" };
      for (const [k, v] of Object.entries(b)) rows.push([names[k] || k, v.coverage, v.runtime_ms]);
      if (r.quantum) rows.push([`QAOA · ${r.quantum.backend}`, r.solution.coverage, r.quantum.timing_ms?.total, true]);
      el.innerHTML = `<table class="t"><thead><tr><th>Method</th><th>coverage</th><th>time</th></tr></thead><tbody>` + rows.map(([n, v, ms, hl]) =>
        `<tr class="${hl ? "hl" : ""}"><td>${esc(n)}</td><td class="n">${pct(v)}</td><td class="n">${ms >= 1000 ? fmt(ms / 1000, 1) + " s" : fmt(ms, 1) + " ms"}</td></tr>`).join("") + "</tbody></table>";
    }
    el.insertAdjacentHTML("beforeend", `<p class="hint" style="margin-top:10px">Quantum time includes training on a classical simulator and circuit execution.</p>`);
  }

  // landscape
  $("#scanBtn").onclick = async () => {
    if (!S.health) return toast("Needs the backend");
    let body;
    if (S.mode === "route") { if (S.stops.length < 4) return toast("Add at least 4 stops"); body = { kind: "route", stops: S.stops, round_trip: $("#roundTrip").checked, transport: tp() }; }
    else { if (S.sites.length < 3) return toast("Load coverage data first"); body = { kind: "place", sites: S.sites, demand: S.demand, k: +$("#k").value, radius_min: +$("#radius").value, transport: tp() }; }
    body.resolution = 48; $("#scanBtn").disabled = true; $("#scanBtn").textContent = "Scanning…";
    try { drawHeat(await post("/api/landscape", body, 90000)); } catch (e) { toast("Landscape: " + e.message); }
    finally { $("#scanBtn").disabled = false; $("#scanBtn").textContent = "Scan landscape"; }
  };
  function drawHeat(j) {
    const cv = $("#heat"); cv.hidden = false; const ctx = cv.getContext("2d"), W = cv.width, H = cv.height, P = { l: 34, b: 26, t: 8, r: 8 };
    const v = j.values, ny = v.length, nx = v[0].length, flat = v.flat(), lo = Math.min(...flat), hi = Math.max(...flat);
    ctx.fillStyle = cssv("--panel-solid"); ctx.fillRect(0, 0, W, H);
    const cw = (W - P.l - P.r) / nx, ch = (H - P.t - P.b) / ny;
    for (let i = 0; i < ny; i++) for (let k = 0; k < nx; k++) {
      const t = (v[i][k] - lo) / (hi - lo || 1);
      ctx.fillStyle = `hsl(${215 - 30 * t}, ${70 - 20 * t}%, ${12 + 70 * t}%)`;
      ctx.fillRect(P.l + k * cw, H - P.b - (i + 1) * ch, cw + .6, ch + .6);
    }
    const x = P.l + (j.min.gamma / j.gammas.at(-1)) * (W - P.l - P.r), y = H - P.b - (j.min.beta / j.betas.at(-1)) * (H - P.t - P.b);
    ctx.strokeStyle = cssv("--good"); ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(x, y, 6, 0, 7); ctx.stroke();
    ctx.fillStyle = cssv("--muted"); ctx.font = "10px JetBrains Mono, monospace";
    ctx.fillText("γ →", W - 30, H - 8); ctx.fillText("0", P.l, H - 10);
    ctx.save(); ctx.translate(12, H / 2); ctx.rotate(-Math.PI / 2); ctx.fillText("β →", 0, 0); ctx.restore();
    $("#heatNote").textContent = `${j.qubits} qubits · minimum ⟨H⟩ = ${j.min.value.toFixed(3)} at γ = ${j.min.gamma.toFixed(3)}, β = ${j.min.beta.toFixed(3)} (circled).`;
  }

  // ================================================================ quantum alternatives
  // The other routes QAOA measured, drawn faintly: opacity ~ how often each was sampled.
  async function loadGhosts(r) {
    S.ghostFeatures = [];
    const q = r.quantum; if (q?.type !== "qaoa") return;
    const alts = q.top_solutions.filter((t) => t.solution.join() !== r.solution.route.join()).slice(0, 4);
    const pmax = Math.max(...q.top_solutions.map((t) => t.probability));
    for (const [i, t] of alts.entries()) {
      const pts = t.solution.map((k) => r.stops[k]);
      let coords; try { coords = await osrmGeometry(pts); } catch { coords = pts.map((p) => [p.lng, p.lat]); }
      if (S.result !== r) return;   // user moved on
      S.ghostFeatures.push(line(coords, { o: 0.25 + 0.6 * t.probability / pmax, off: (i + 1) * 3, p: t.probability }));
    }
    $("#ghostBtn").disabled = !S.ghostFeatures.length;
  }
  $("#ghostBtn").onclick = () => {
    S.showGhosts = !S.showGhosts; $("#ghostBtn").classList.toggle("on", S.showGhosts);
    setSource("ghosts", S.showGhosts ? S.ghostFeatures : []);
    if (S.showGhosts) toast("Purple: other routes the quantum computer measured. Brighter = sampled more often.", 5000);
  };

  // ================================================================ drive mode
  const D = { active: false };
  const CAR_SVG = `<svg viewBox="-20 -24 40 48" aria-hidden="true"><defs>
    <linearGradient id="cb" x1="0" x2="1"><stop offset="0" stop-color="#b9c2d3"/><stop offset=".5" stop-color="#ffffff"/><stop offset="1" stop-color="#b9c2d3"/></linearGradient>
    <linearGradient id="beam" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#fffbe0" stop-opacity=".55"/><stop offset="1" stop-color="#fffbe0" stop-opacity="0"/></linearGradient></defs>
    <path d="M-8 -19 L-24 -78 L24 -78 L8 -19 Z" fill="url(#beam)"/>
    <rect x="-9.5" y="-20" width="19" height="40" rx="7.5" fill="url(#cb)"/>
    <path d="M-7.2 -9 Q0 -13 7.2 -9 L6.2 -3 L-6.2 -3 Z" fill="#111827"/>
    <rect x="-6.2" y="-3" width="12.4" height="11" rx="2" fill="#e8ecf3"/>
    <path d="M-6.2 9 L6.2 9 L7 13.5 Q0 16 -7 13.5 Z" fill="#111827"/>
    <rect x="-8" y="-19.5" width="4" height="2" rx="1" fill="#fef9c3"/><rect x="4" y="-19.5" width="4" height="2" rx="1" fill="#fef9c3"/>
    <rect x="-8.5" y="17.6" width="5" height="1.8" rx=".9" fill="#ef4444"/><rect x="3.5" y="17.6" width="5" height="1.8" rx=".9" fill="#ef4444"/></svg>`;
  const ARROWS = {
    straight: "M12 20V5M6 11l6-6 6 6", left: "M18 20v-6a5 5 0 0 0-5-5H5M9 5 5 9l4 4", right: "M6 20v-6a5 5 0 0 1 5-5h8M15 5l4 4-4 4",
    "slight left": "M16 20V12L8 6M8 12V6h6", "slight right": "M8 20V12l8-6M16 12V6h-6", "sharp left": "M17 20V8L7 16M7 9v7h7", "sharp right": "M7 20V8l10 8M17 9v7h-7",
    uturn: "M8 20V9a4 4 0 0 1 8 0v6M12 12l4 4 4-4", roundabout: "M12 20v-6M12 4a5 5 0 1 1-5 5M7 4v5h5", arrive: "M6 21V4M6 4h11l-3 4 3 4H6",
  };
  function maneuverText(st) {
    const m = st.modifier || "", road = st.name ? ` onto ${st.name}` : "";
    if (m === "uturn" && st.type !== "arrive") return `Make a U-turn${st.name ? ` on ${st.name}` : ""}`;
    switch (st.type) {
      case "depart": return `Head out${st.name ? ` on ${st.name}` : ""}`;
      case "arrive": return `Arrive at ${st.stopName}`;
      case "roundabout": case "rotary": return `Take the roundabout${road}`;
      case "merge": return `Merge${road}`;
      case "on ramp": return `Take the ramp${road}`;
      case "off ramp": return `Take the exit${road}`;
      case "fork": return `Keep ${m.includes("left") ? "left" : "right"}${road}`;
      case "end of road": return `At the end of the road turn ${m}${road}`;
      case "continue": case "new name": return m && m !== "straight" ? `Continue ${m}${road}` : `Continue${road || " straight"}`;
      default: return m ? `Turn ${m}${road}` : `Continue${road}`;
    }
  }
  const iconFor = (st) => {
    const k = st.type === "arrive" ? "arrive" : (st.type === "roundabout" || st.type === "rotary") ? "roundabout" : (st.modifier || "straight");
    return `<svg viewBox="0 0 24 24"><path d="${ARROWS[k] || ARROWS.straight}"/></svg>`;
  };
  const bearing = (a, b) => {
    const r = Math.PI / 180, y = Math.sin((b[0] - a[0]) * r) * Math.cos(b[1] * r);
    const x = Math.cos(a[1] * r) * Math.sin(b[1] * r) - Math.sin(a[1] * r) * Math.cos(b[1] * r) * Math.cos((b[0] - a[0]) * r);
    return (Math.atan2(y, x) / r + 360) % 360;
  };
  const mdist = (a, b) => hav({ lat: a[1], lng: a[0] }, { lat: b[1], lng: b[0] }) * 1000;

  async function buildDrive(stops) {
    const j = await getJSON(`https://routing.openstreetmap.de/${OSRM[tp()]}/route/v1/driving/${coordStr(stops)}?overview=false&steps=true&geometries=geojson`, {}, 25000);
    if (j.code !== "Ok") throw new Error("no road route");
    const P = [], steps = [], stopsAt = [];
    let d = 0, t = 0;
    j.routes[0].legs.forEach((leg, li) => {
      for (const s of leg.steps) {
        const c = s.geometry.coordinates;
        const st = { type: s.maneuver.type, modifier: s.maneuver.modifier, name: s.name || s.ref || "", d0: d, t0: t,
          kmh: s.duration > 0 ? s.distance / s.duration * 3.6 : 0, stopName: stops[li + 1].name };
        const segs = []; let L = 0;
        for (let i = 1; i < c.length; i++) { const x = mdist(c[i - 1], c[i]); segs.push(x); L += x; }
        if (!P.length) P.push({ c: c[0], d, t });
        let acc = 0;
        for (let i = 1; i < c.length; i++) {
          acc += segs[i - 1];
          P.push({ c: c[i], d: d + acc, t: t + (L > 0 ? acc / L : 1) * s.duration });
        }
        d += L; t += s.duration;
        st.d1 = d; st.t1 = t; steps.push(st);
      }
      stopsAt.push({ d, t, name: stops[li + 1].name, idx: li + 1 });
    });
    return { P, steps, stopsAt, total: { d, t }, stops };
  }
  function posAt(P, t) {
    let lo = 0, hi = P.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (P[m].t <= t) lo = m; else hi = m; }
    const a = P[lo], b = P[hi], f = b.t > a.t ? (t - a.t) / (b.t - a.t) : 0;
    return { i: lo, c: [a.c[0] + (b.c[0] - a.c[0]) * f, a.c[1] + (b.c[1] - a.c[1]) * f], d: a.d + (b.d - a.d) * f };
  }
  function pointAhead(P, i, d, meters) {
    for (let k = i + 1; k < P.length; k++) if (P[k].d >= d + meters) return P[k].c;
    return P.at(-1).c;
  }
  D.paintRoute = (force) => {
    if (!D.data || !D.pos) return;
    const now = performance.now(); if (!force && now - (D.lastPaint || 0) < 120) return; D.lastPaint = now;
    const P = D.data.P, i = D.pos.i;
    setSource("drive-done", [line([...P.slice(0, i + 1).map((p) => p.c), D.pos.c])]);
    setSource("drive-ahead", [line([D.pos.c, ...P.slice(i + 1).map((p) => p.c)])]);
  };
  function hud() {
    const { data, simT, pos } = D, k = data.steps.findIndex((s) => simT < s.t1), cur = data.steps[Math.max(0, k)];
    const next = data.steps[Math.min(data.steps.length - 1, Math.max(0, k) + 1)];
    const toNext = Math.max(0, next.d0 - pos.d);
    $("#dIcon").innerHTML = iconFor(next);
    $("#dDist").textContent = toNext >= 1000 ? `${(toNext / 1000).toFixed(1)} km` : `${Math.round(toNext / 10) * 10} m`;
    $("#dRoad").textContent = maneuverText(next);
    const stopped = D.paused || (D.arrivedUntil && performance.now() < D.arrivedUntil) || D.done;
    const target = stopped ? 0 : (cur.d1 - cur.d0 < 40 ? (D.speedShown || cur.kmh) : cur.kmh);
    D.speedShown = (D.speedShown ?? target) + (target - (D.speedShown ?? target)) * 0.25;
    $("#dSpeed").textContent = Math.round(D.speedShown);
    const remT = data.total.t - simT, remD = data.total.d - pos.d;
    $("#dEta").textContent = new Date(Date.now() + remT * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    $("#dRemMin").textContent = Math.ceil(remT / 60); $("#dRemKm").textContent = (remD / 1000).toFixed(1);
    $("#dFill").style.width = `${100 * pos.d / data.total.d}%`;
    const ns = data.stopsAt.find((s) => s.d > pos.d + 1);
    $$(".dprog .tick").forEach((el, i) => el.classList.toggle("done", data.stopsAt[i].d <= pos.d + 1));
    if (!D.arrivedUntil || performance.now() > D.arrivedUntil) {
      const el = $("#dNext"); el.classList.remove("arrived");
      el.innerHTML = ns ? `<small>Next stop ${ns.idx} of ${data.stopsAt.length}</small>${esc(ns.name)}` : `<small>Destination</small>${esc(data.stopsAt.at(-1).name)}`;
    }
    $("#dLabel").textContent = `Stop ${data.stopsAt.filter((s) => s.d <= pos.d + 1).length} of ${data.stopsAt.length} · road speed ${Math.round(D.speedShown || 0)} km/h (OSRM estimate) · ${data.stops.map((s) => s.name).join(" → ")}`;
  }
  function frame(now) {
    if (!D.active) return;
    const dt = Math.min(0.1, (now - (D.last || now)) / 1000); D.last = now;
    if (!D.paused && (!D.arrivedUntil || now > D.arrivedUntil)) {
      const before = D.simT;
      D.simT = Math.min(D.data.total.t, D.simT + dt * D.rate);
      const hit = D.data.stopsAt.find((s) => before < s.t && D.simT >= s.t);
      if (hit) {
        D.simT = hit.t; D.arrivedUntil = now + 1600;
        const el = $("#dNext"); el.classList.add("arrived");
        el.innerHTML = `<small>Arrived · stop ${hit.idx} of ${D.data.stopsAt.length}</small>${esc(hit.name)}`;
      }
    }
    D.pos = posAt(D.data.P, D.simT);
    const target = bearing(D.pos.c, pointAhead(D.data.P, D.pos.i, D.pos.d, 35));
    let diff = ((target - D.heading + 540) % 360) - 180;
    D.heading = (D.heading + diff * Math.min(1, dt * 4) + 360) % 360;
    D.car.setLngLat(D.pos.c).setRotation(D.heading);
    if (D.follow) map.jumpTo({ center: D.pos.c, bearing: D.heading, pitch: 64, zoom: 17.2, padding: { top: Math.round(innerHeight * 0.42), bottom: 0, left: 0, right: 0 } });
    D.paintRoute(false);
    if (now - (D.lastHud || 0) > 120) { D.lastHud = now; hud(); }
    if (D.simT >= D.data.total.t && !D.done) { D.done = true; toast(`Route complete · ${(D.data.total.d / 1000).toFixed(1)} km`); }
    D.raf = requestAnimationFrame(frame);
  }
  async function enterDrive() {
    const r = S.result; if (r?.kind !== "route") return;
    $("#driveBtn").disabled = true; $("#driveBtn").lastChild.textContent = "Loading roads…";
    try {
      const stops = r.solution.route.map((i) => r.stops[i]);
      D.data = await buildDrive(stops);
    } catch (e) { toast("Could not load turn-by-turn directions: " + e.message); return; }
    finally { $("#driveBtn").disabled = false; $("#driveBtn").lastChild.textContent = "Drive"; }
    Object.assign(D, { speedShown: undefined, active: true, simT: 0, rate: 30, paused: false, follow: true, done: false, last: 0, arrivedUntil: 0,
      heading: bearing(D.data.P[0].c, D.data.P[Math.min(5, D.data.P.length - 1)].c), prevStyle: mapStyle });
    const el = document.createElement("div"); el.className = "car"; el.innerHTML = CAR_SVG;
    D.car = new maplibregl.Marker({ element: el, rotationAlignment: "map", pitchAlignment: "map" }).setLngLat(D.data.P[0].c).addTo(map);
    $("#dTrack").querySelectorAll(".tick").forEach((t) => t.remove());
    D.data.stopsAt.forEach((s) => $("#dTrack").insertAdjacentHTML("beforeend", `<span class="tick" style="left:${100 * s.d / D.data.total.d}%" title="${esc(s.name)}"></span>`));
    $$("#dRate button").forEach((b) => b.classList.toggle("on", +b.dataset.rate === 30));
    $("#dPlay").innerHTML = `<svg class="i"><use href="#i-pause"/></svg>`;
    document.body.classList.add("driving"); $("#drive").hidden = false;
    setSource("route", []); setSource("ghosts", []);
    if (mapStyle !== "dark") setMapStyle("dark", false);
    D.pos = posAt(D.data.P, 0); D.paintRoute(true);
    map.jumpTo({ center: D.pos.c, bearing: D.heading, pitch: 64, zoom: 17.2, padding: { top: Math.round(innerHeight * 0.42), bottom: 0, left: 0, right: 0 } });
    D.raf = requestAnimationFrame(frame);
  }
  function exitDrive() {
    if (!D.active) return;
    D.active = false; cancelAnimationFrame(D.raf); D.car?.remove();
    setSource("drive-done", []); setSource("drive-ahead", []);
    document.body.classList.remove("driving"); $("#drive").hidden = true;
    map.setPadding({ top: 0, bottom: 0, left: 0, right: 0 });
    if (D.prevStyle && D.prevStyle !== mapStyle) setMapStyle(D.prevStyle, false);
    redrawMapData(); if (S.showGhosts) setSource("ghosts", S.ghostFeatures);
    if (S.result?.kind === "route") fitTo(S.result.solution.route.map((i) => S.result.stops[i]));
  }
  function stopAnim() { exitDrive(); }
  $("#driveBtn").onclick = enterDrive;
  $("#dExit").onclick = exitDrive;
  $("#dPlay").onclick = () => { D.paused = !D.paused; $("#dPlay").innerHTML = `<svg class="i"><use href="#i-${D.paused ? "play" : "pause"}"/></svg>`; };
  $$("#dRate button").forEach((b) => b.onclick = () => { D.rate = +b.dataset.rate; $$("#dRate button").forEach((x) => x.classList.toggle("on", x === b)); });
  $("#dCam").onclick = () => {
    D.follow = !D.follow;
    if (!D.follow) { const bb = new maplibregl.LngLatBounds(); D.data.P.forEach((p) => bb.extend(p.c)); map.fitBounds(bb, { padding: { top: 120, bottom: 200, left: 60, right: 60 }, pitch: 40, bearing: 0, duration: 900 }); }
  };
  document.addEventListener("keydown", (e) => { if (D.active && e.key === "Escape") exitDrive(); if (D.active && e.key === " ") { e.preventDefault(); $("#dPlay").click(); } });

  // ================================================================ processor view
  S.replays = {};
  const R = { layer: 0, playing: false, raf: 0 };
  async function openChip() {
    const name = $("#chipSelect").value; if (!name || !S.health) { $("#chipStats").textContent = "Backend offline."; return; }
    try { S.chip = await getJSON(`${API}/api/chips/${name}`, {}, 30000); R.layer = 0; stopReplay(); drawChip(); } catch (e) { toast("Processor data: " + e.message); }
  }
  $("#chipSelect").onchange = openChip;
  $$("#chipMetric button").forEach((b) => b.onclick = () => { $$("#chipMetric button").forEach((x) => x.classList.toggle("on", x === b)); S.chipMetric = b.dataset.metric; drawChip(); });
  $("#rFocus").onchange = () => drawChip();
  function ramp(t) { return `hsl(${150 - 150 * t}, 72%, 50%)`; } // green (good) -> red (bad)
  const ekey = (a, b) => (a < b ? `${a}-${b}` : `${b}-${a}`);

  function drawChip() {
    const c = S.chip; if (!c) return;
    const m = S.chipMetric, vals = c.qubits.map((q) => q[m]).filter((v) => v !== null && v !== undefined);
    const lo = Math.min(...vals), hi = Math.max(...vals), worseHigh = m === "readout_error";
    const norm = (v) => { if (v === null || v === undefined) return 0.5; const t = (v - lo) / (hi - lo || 1); return worseHigh ? t : 1 - t; };
    const rep = S.replays[c.name];
    const used = new Set(rep ? rep.layers.flat().flatMap(([, qs]) => qs) : (S.physical[c.name] || []));
    const pos = Object.fromEntries(c.qubits.map((q) => [q.id, q]));
    const ev = c.edges.map((e) => e.error).filter((x) => x !== null), elo = Math.min(...ev), ehi = Math.max(...ev);
    const W = Math.max(...c.qubits.map((q) => q.x)) + 1, H = Math.max(...c.qubits.map((q) => q.y)) + 1;
    let g = `<defs><pattern id="sub" width="1" height="1" patternUnits="userSpaceOnUse"><path d="M1 0H0V1" fill="none" stroke="#ffffff" stroke-opacity=".05" stroke-width=".02"/></pattern></defs>`;
    g += `<rect x="-1" y="-1" width="${W + 1}" height="${H + 1}" rx=".6" fill="url(#sub)" stroke="#2a3550" stroke-width=".04"/>`;
    for (const e of c.edges) {
      const a = pos[e.a], b = pos[e.b], t = e.error === null ? .5 : Math.min(1, (e.error - elo) / ((ehi - elo) || 1) * 2);
      const mine = used.has(e.a) && used.has(e.b);
      g += `<line class="edge" data-e="${ekey(e.a, e.b)}" x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="${ramp(t)}" stroke-width="${mine ? .2 : .13}" stroke-opacity="${used.size && !mine ? .35 : .8}"><title>${c.two_qubit_gate} ${e.a}–${e.b}: error ${e.error !== null ? (e.error * 100).toFixed(2) + "%" : "n/a"}</title></line>`;
    }
    for (const q of c.qubits) {
      const dim = used.size && !used.has(q.id) ? ' opacity=".55"' : "";
      g += `<g${dim}><rect class="q${used.has(q.id) ? " used" : ""}" data-q="${q.id}" x="${q.x - .34}" y="${q.y - .34}" width=".68" height=".68" rx=".14" fill="${ramp(norm(q[m]))}"/><text x="${q.x}" y="${q.y}">${q.id}</text></g>`;
    }
    const svg = $("#chipSvg"); svg.innerHTML = g;
    if ($("#rFocus").checked && used.size) {
      const us = [...used].map((i) => pos[i]);
      const x0 = Math.min(...us.map((q) => q.x)), x1 = Math.max(...us.map((q) => q.x)), y0 = Math.min(...us.map((q) => q.y)), y1 = Math.max(...us.map((q) => q.y));
      svg.setAttribute("viewBox", `${x0 - 2.5} ${y0 - 2.5} ${x1 - x0 + 5} ${y1 - y0 + 5}`);
    } else svg.setAttribute("viewBox", `-1.2 -1.2 ${W + 1.4} ${H + 1.4}`);
    const unit = m === "readout_error" ? (v) => (v * 100).toFixed(2) + "%" : (v) => v.toFixed(0) + " µs";
    $("#legLo").textContent = `best ${worseHigh ? unit(lo) : unit(hi)}`; $("#legHi").textContent = `worst ${worseHigh ? unit(hi) : unit(lo)}`;
    $("#legRamp").style.background = `linear-gradient(90deg, ${ramp(0)}, ${ramp(.5)}, ${ramp(1)})`;
    $("#chipTitle").textContent = `${c.name} · ${c.num_qubits} qubits`;
    $("#chipLead").innerHTML = `${c.fake ? "Real calibration snapshot of this IBM processor, shipped with <code>qiskit-ibm-runtime</code>" : "Latest IBM calibration"}${c.calibrated ? `, taken <b>${esc(c.calibrated.slice(0, 10))}</b>` : ""}. Native gates <code>${esc(c.basis_gates.join(", "))}</code>. ` +
      (rep ? "Press play to replay <b>your compiled circuit</b> gate by gate on the qubits it actually used." : "Run a route or coverage plan on this processor's noise model to replay your circuit on it.");
    $("#replayBar").hidden = !rep;
    if (rep) { $("#rScrub").max = rep.layers.length - 1; $("#rScrub").value = R.layer; }
    chipStats();
    svg.onmousemove = (e) => {
      const t = e.target.closest("rect.q"), tip = $("#tip");
      if (!t) { tip.hidden = true; return; }
      const q = pos[+t.dataset.q];
      tip.innerHTML = `qubit ${q.id}${used.has(q.id) ? " · used by your circuit" : ""}<br>T1 ${fmt(q.t1_us, 0)} µs · T2 ${fmt(q.t2_us, 0)} µs<br>readout error ${pct(q.readout_error, 2)}`;
      tip.hidden = false; tip.style.left = e.clientX + 14 + "px"; tip.style.top = e.clientY + 14 + "px";
    };
    svg.onmouseleave = () => { $("#tip").hidden = true; };
    if (rep) showLayer(R.layer);
  }

  function chipStats() {
    const c = S.chip, rep = S.replays[c.name], st = (k, v) => `<div class="stat"><span>${k}</span><span>${v}</span></div>`;
    let h = `<div class="label" style="margin-bottom:6px">Processor medians</div>` +
      st(`${c.two_qubit_gate.toUpperCase()} gate error`, pct(c.median.two_qubit_error, 2)) + st("Readout error", pct(c.median.readout_error, 2)) +
      st("T1 coherence", fmt(c.median.t1_us, 0) + " µs") + st("Couplers", c.edges.length);
    if (rep) {
      const gc = rep.gate_counts, two = gc[c.two_qubit_gate] || 0;
      const one = Object.entries(gc).filter(([k]) => !["measure", c.two_qubit_gate].includes(k)).reduce((a, [, v]) => a + v, 0);
      h += `<div class="label" style="margin:16px 0 6px">Your circuit on this chip</div>` +
        st("Layers (depth)", rep.layers.length) + st("Two-qubit gates", two) + st("Single-qubit gates", one) +
        `<div class="label" style="margin:16px 0 4px">Estimated success probability</div><div class="esp">${pct(rep.esp, 0)}</div>` +
        `<p class="hint">Product of (1 − error) over every gate and measurement, from the calibration. The measured optimal rate went from <b>${pct(rep.ideal)}</b> (ideal) to <b>${pct(rep.measured)}</b>, a factor of <b>${fmt(rep.measured / rep.ideal, 2)}</b>, close to this estimate.</p>` +
        `<div class="label" style="margin:14px 0 4px">Current layer</div><div class="gatefeed" id="gateFeed"></div>`;
    } else {
      h += `<p class="hint" style="margin-top:12px">Colours show calibration quality. The compiler places circuits on well-calibrated qubits. Run something on this processor's noise model, then come back to replay it here.</p>`;
    }
    $("#chipStats").innerHTML = h;
  }

  function showLayer(L) {
    const c = S.chip, rep = S.replays[c?.name]; if (!rep) return;
    R.layer = Math.max(0, Math.min(rep.layers.length - 1, L));
    $$("#chipSvg .hot1, #chipSvg .hotm").forEach((el) => el.classList.remove("hot1", "hotm"));
    $$("#chipSvg .hot2").forEach((el) => el.classList.remove("hot2"));
    const feed = [];
    for (const [name, qs] of rep.layers[R.layer]) {
      if (qs.length === 2) $(`#chipSvg [data-e="${ekey(qs[0], qs[1])}"]`)?.classList.add("hot2");
      for (const q of qs) $(`#chipSvg rect[data-q="${q}"]`)?.classList.add(name === "measure" ? "hotm" : "hot1");
      feed.push(`${name.padEnd(7)} ${qs.map((q) => "q" + q).join(" – ")}`);
    }
    $("#rLayer").textContent = `${R.layer + 1} / ${rep.layers.length}`; $("#rScrub").value = R.layer;
    const gf = $("#gateFeed"); if (gf) { gf.style.whiteSpace = "pre"; gf.textContent = feed.join("\n"); }
  }
  function stopReplay() { R.playing = false; cancelAnimationFrame(R.raf); $("#rPlay").innerHTML = `<svg class="i"><use href="#i-play"/></svg>`; }
  $("#rPlay").onclick = () => {
    const rep = S.replays[S.chip?.name]; if (!rep) return;
    if (R.playing) return stopReplay();
    if (R.layer >= rep.layers.length - 1) R.layer = 0;
    R.playing = true; $("#rPlay").innerHTML = `<svg class="i"><use href="#i-pause"/></svg>`;
    let acc = 0, last = performance.now();
    const tick = (now) => {
      if (!R.playing) return;
      acc += (now - last) / 1000 * 40; last = now;   // 40 layers per second
      if (acc >= 1) { showLayer(R.layer + Math.floor(acc)); acc %= 1; }
      if (R.layer >= rep.layers.length - 1) return stopReplay();
      R.raf = requestAnimationFrame(tick);
    };
    R.raf = requestAnimationFrame(tick);
  };
  $("#rScrub").oninput = (e) => { stopReplay(); showLayer(+e.target.value); };

  // ================================================================ ledger
  let ledgerRows = [];
  async function loadLedger() {
    try { ledgerRows = (await getJSON(`${API}/api/ledger`, {}, 10000)).runs; renderLedger(); }
    catch { $("#ledgerBody").textContent = "Backend offline."; }
  }
  function renderLedger() {
    const rows = $("#hwOnly").checked ? ledgerRows.filter((r) => r.device_kind === "ibm") : ledgerRows;
    $("#ledgerBody").innerHTML = rows.length ? `<table class="t"><thead><tr><th>Time (UTC)</th><th>Problem</th><th>Backend</th><th>Qubits</th><th>Result</th><th>Optimal shots</th><th>Amplif.</th><th>2q gates</th><th>Check</th><th>IBM job</th></tr></thead><tbody>` +
      rows.map((r) => `<tr class="${r.device_kind === "ibm" ? "hl" : ""}"><td class="n">${esc(r.time.replace("T", " ").slice(0, 19))}</td><td>${esc(r.kind)} · ${esc(r.size)} · ${esc(r.mode)}</td><td>${esc(r.backend)}</td><td class="n">${r.qubits ?? "–"}</td>
        <td class="n">${r.unit === "km" ? fmt(r.value) + " km" : pct(r.value)}${r.optimal ? " ✓" : ""}</td><td class="n">${r.optimal_rate !== undefined ? pct(r.optimal_rate) : "–"}</td><td class="n">${r.amplification !== undefined ? fmt(r.amplification, 1) + "×" : "–"}</td>
        <td class="n">${r.two_qubit_gates ?? "–"}</td><td>${r.execution_check === undefined ? "–" : r.execution_check ? "pass" : "noise"}</td><td class="n">${esc(r.ibm_job_id || "–")}</td></tr>`).join("") + "</tbody></table>"
      : `<p class="muted">No runs yet${$("#hwOnly").checked ? " on real hardware" : ""}.</p>`;
  }
  $("#hwOnly").onchange = renderLedger;
  $("#ledgerCsv").onclick = () => {
    const cols = ["time", "kind", "size", "mode", "device_kind", "backend", "qubits", "value", "unit", "optimal", "optimal_rate", "amplification", "two_qubit_gates", "execution_check", "ibm_job_id", "qroute"];
    download("wipilo-ledger.csv", [cols.join(","), ...ledgerRows.map((r) => cols.map((c) => JSON.stringify(r[c] ?? "")).join(","))].join("\n"), "text/csv");
  };

  window.__wipilo = { map, S, D };   // for automated UI checks
  // ================================================================ boot
  setMode("route");
  S.stops = ROUTES.hyd.stops.map(([name, lat, lng]) => ({ name, lat, lng })); renderStops();
  map.once("load", () => fitTo(S.stops));
  health(); setInterval(() => { if (!S.busy) health(); }, 30000);
})();
