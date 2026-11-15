/* MapiQ — frontend (vanilla JS + MapLibre GL)
 * Directions and stop-order optimisation with QAOA (backend: /api/route, /api/place).
 */
(() => {
  "use strict";

  // ================================================================ helpers
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (x, d = 2) => (x === null || x === undefined || !Number.isFinite(+x)) ? "–" : (+x).toFixed(d);
  const pct = (x, d = 1) => (x === null || x === undefined) ? "–" : (100 * x).toFixed(d) + "%";
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const store = { get(k, d = null) { try { return localStorage.getItem(k) ?? d; } catch { return d; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } } };
  let toastT;
  const toast = (m, ms = 3800) => { const t = $("#toast"); t.textContent = m; t.classList.add("show"); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("show"), ms); };
  const hav = (a, b) => {
    const R = 6371.0088, r = Math.PI / 180, dp = (b.lat - a.lat) * r, dl = (b.lng - a.lng) * r;
    const h = Math.sin(dp / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dl / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
  };
  const dur = (s) => { const m = Math.round(s / 60); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };
  const dist = (m) => m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(m < 10000 ? 1 : 0)} km`;
  async function getJSON(url, opts = {}, timeout = 20000) {
    const ctl = new AbortController(); const id = setTimeout(() => ctl.abort(), timeout);
    try {
      const r = await fetch(url, { ...opts, signal: ctl.signal });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
      return j;
    } finally { clearTimeout(id); }
  }
  const params = new URLSearchParams(location.search);
  const defApi = location.protocol.startsWith("http") && !location.hostname.endsWith("github.io") ? location.origin : "http://localhost:5000";
  let API = (params.get("api") || store.get("mapiq_api") || defApi).replace(/\/$/, "");
  const post = (path, body, timeout) => getJSON(API + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, timeout);
  const download = (name, text, type) => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1500); };
  let chartLib;
  const loadChart = () => chartLib || (chartLib = new Promise((res, rej) => {
    if (window.Chart) return res();
    const s = document.createElement("script"); s.src = "https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"; s.onload = res; s.onerror = rej; document.head.appendChild(s);
  }));

  const OSRM = { driving: "routed-car", cycling: "routed-bike", walking: "routed-foot" };
  const OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter", "https://overpass.kumi.systems/api/interpreter"];

  // ================================================================ state
  const S = {
    health: null, tp: "driving", tab: "dirs", base: "map", three: false,
    wps: [{ kind: "from" }, { kind: "to" }], wpMarkers: [], me: null, meMarker: null,
    routes: [], sel: 0, ordered: null, qres: null, lastBody: null, ghosts: [], showGhosts: false,
    poiMarkers: [], pcPlace: null, pcMarker: null,
    sites: [], demand: [], siteMarkers: [], placeRes: null, areaLabel: "",
    charts: {}, physical: {}, replays: {}, lastDevice: null,
  };

  // ================================================================ map
  // Pre-rendered street tiles load far faster than vector maps (no client-side drawing).
  const STREETS = {
    version: 8,
    sources: { st: { type: "raster", tileSize: 256, maxzoom: 16, attribution: "Tiles © Esri: Esri, HERE, Garmin, © OpenStreetMap contributors",
      tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}"] } },
    layers: [{ id: "st", type: "raster", source: "st" }],
  };
  const SATELLITE = {
    version: 8, glyphs: "https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf",
    sources: {
      sat: { type: "raster", tileSize: 256, maxzoom: 19, attribution: "Imagery © Esri, Maxar, Earthstar Geographics",
        tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"] },
      lbl: { type: "raster", tileSize: 256, maxzoom: 19, tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}"] },
    },
    layers: [{ id: "sat", type: "raster", source: "sat" }, { id: "lbl", type: "raster", source: "lbl" }],
  };
  const map = new maplibregl.Map({
    container: "map", style: STREETS, center: [78.4867, 17.385], zoom: 11, pitch: 0,
    attributionControl: { compact: true }, maxPitch: 70, fadeDuration: 0,
  });
  const setStyle = (style) => map.setStyle(style, { diff: false });   // full reload re-fires "style.load"

  function addLayers() {
    const empty = { type: "FeatureCollection", features: [] };
    for (const id of ["alts", "route", "ghosts", "links", "demand", "drive-done", "drive-ahead"]) if (!map.getSource(id)) map.addSource(id, { type: "geojson", data: empty });
    const before = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
    if (S.three) add3D();
    map.addLayer({ id: "alts", type: "line", source: "alts", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#9aa8bf", "line-width": 6 } }, before);
    map.addLayer({ id: "ghosts", type: "line", source: "ghosts", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#00a693", "line-width": 4, "line-opacity": ["get", "o"], "line-offset": ["get", "off"] } });
    map.addLayer({ id: "route-casing", type: "line", source: "route", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#0b3fb5", "line-width": 9 } });
    map.addLayer({ id: "route", type: "line", source: "route", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#2f7bff", "line-width": 6 } });
    map.addLayer({ id: "links", type: "line", source: "links", paint: { "line-color": "#5d6474", "line-width": 1, "line-opacity": 0.5, "line-dasharray": [2, 2] } });
    map.addLayer({ id: "demand", type: "circle", source: "demand", paint: {
      "circle-radius": ["interpolate", ["linear"], ["get", "w"], 0, 4, 1, 13],
      "circle-color": ["match", ["get", "state"], "covered", "#0c9b6a", "uncovered", "#d93a4a", "#8a93a6"],
      "circle-opacity": 0.6, "circle-stroke-width": 1, "circle-stroke-color": "#fff" } });
    map.addLayer({ id: "drive-done", type: "line", source: "drive-done", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#8a93a6", "line-width": 8, "line-opacity": 0.7 } });
    map.addLayer({ id: "drive-glow", type: "line", source: "drive-ahead", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#2f7bff", "line-width": 22, "line-opacity": 0.25, "line-blur": 8 } });
    map.addLayer({ id: "drive-ahead", type: "line", source: "drive-ahead", layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": "#4f9dff", "line-width": 10 } });
    paintRoutes(); paintCoverage();
    if (S.showGhosts) setSrc("ghosts", S.ghosts);
    if (D.active) D.paintRoute(true);
  }
  function add3D() {
    if (map.getLayer("b3d")) return;
    if (!map.getSource("omt")) map.addSource("omt", { type: "vector", url: "https://tiles.openfreemap.org/planet" });
    const before = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
    map.addLayer({ id: "b3d", type: "fill-extrusion", source: "omt", "source-layer": "building", minzoom: 14,
      paint: { "fill-extrusion-color": D.active ? "#2a3347" : "#dcdfe5", "fill-extrusion-opacity": 0.8,
        "fill-extrusion-height": ["coalesce", ["get", "render_height"], 8], "fill-extrusion-base": ["coalesce", ["get", "render_min_height"], 0] } }, before);
  }
  map.on("style.load", addLayers);
  map.on("click", "alts", (e) => { S.sel = e.features[0].properties.i; paintRoutes(); renderRouteCard(); });
  map.on("mouseenter", "alts", () => { map.getCanvas().style.cursor = "pointer"; });
  map.on("mouseleave", "alts", () => { map.getCanvas().style.cursor = ""; });
  map.on("rotate", () => { $("#compassIcon").style.transform = `rotate(${-map.getBearing()}deg)`; });

  function pin(cls, label, title = "") {
    const el = document.createElement("div"); el.title = title;
    el.innerHTML = `<div class="mk ${cls}"><span>${esc(label)}</span></div>`;
    return el;
  }
  const setSrc = (id, feats) => { const s = map.getSource(id); if (s) s.setData({ type: "FeatureCollection", features: feats }); };
  const line = (c, p = {}) => ({ type: "Feature", properties: p, geometry: { type: "LineString", coordinates: c } });
  const point = (c, p = {}) => ({ type: "Feature", properties: p, geometry: { type: "Point", coordinates: c } });

  // controls
  $("#cIn").onclick = () => map.zoomIn(); $("#cOut").onclick = () => map.zoomOut();
  $("#cNorth").onclick = () => map.easeTo({ bearing: 0, pitch: S.three ? 50 : 0 });
  $("#c3d").onclick = () => {
    S.three = !S.three; $("#c3d").classList.toggle("on", S.three);
    if (S.three) { add3D(); map.easeTo({ pitch: 55, zoom: Math.max(map.getZoom(), 15), duration: 900 }); }
    else { if (map.getLayer("b3d")) map.removeLayer("b3d"); map.easeTo({ pitch: 0, duration: 600 }); }
  };
  $$(".basemap button").forEach((b) => b.onclick = () => {
    if (S.base === b.dataset.base) return;
    S.base = b.dataset.base; $$(".basemap button").forEach((x) => x.classList.toggle("on", x === b));
    setStyle(S.base === "sat" ? SATELLITE : STREETS);
  });
  function setSide(open) { document.body.classList.toggle("side-closed", !open); store.set("mapiq_side", open ? "1" : "0"); }
  $("#sideToggle").onclick = $("#sideHandle").onclick = () => setSide(document.body.classList.contains("side-closed"));
  if (store.get("mapiq_side") === "0") setSide(false);
  function fit(points) {
    if (!points.length) return;
    const b = new maplibregl.LngLatBounds(); points.forEach((p) => b.extend([p.lng ?? p[0], p.lat ?? p[1]]));
    const wide = innerWidth > 820, open = !document.body.classList.contains("side-closed");
    const drawer = $("#drawer").classList.contains("open") ? 450 : 70;
    map.fitBounds(b, { padding: wide ? { top: 70, bottom: 60, left: (open ? 410 : 60) + (innerWidth > 820 ? 78 : 0), right: drawer } : { top: 40, bottom: innerHeight * 0.55, left: 30, right: 30 }, maxZoom: 15, duration: 800 });
  }

  // ================================================================ my location
  function showMe(p, fly) {
    S.me = { lat: p.coords.latitude, lng: p.coords.longitude, name: "Your location" };
    if (!S.meMarker) { const el = document.createElement("div"); el.className = "me"; S.meMarker = new maplibregl.Marker({ element: el }).setLngLat([S.me.lng, S.me.lat]).addTo(map); }
    else S.meMarker.setLngLat([S.me.lng, S.me.lat]);
    if (fly) map.flyTo({ center: [S.me.lng, S.me.lat], zoom: 14, duration: 1200 });
  }
  function locate(fly = true, setFrom = false) {
    if (!navigator.geolocation) return toast("Your browser can't share location.");
    navigator.geolocation.getCurrentPosition((p) => {
      showMe(p, fly);
      const f = S.wps[0];
      if (setFrom || !f.lat) { Object.assign(f, { ...S.me, auto: true }); renderWps(); }
    }, () => { if (fly) toast("Location is off. Allow location access, or search for a starting point."); }, { enableHighAccuracy: true, timeout: 9000, maximumAge: 60000 });
  }
  $("#cLocate").onclick = () => locate(true, false);

  // ================================================================ geocoding
  async function geocode(q, limit = 6) {
    const c = map.getCenter();
    return getJSON(`https://nominatim.openstreetmap.org/search?format=jsonv2&addressdetails=0&limit=${limit}&q=${encodeURIComponent(q)}&viewbox=${c.lng - 1.5},${c.lat + 1.5},${c.lng + 1.5},${c.lat - 1.5}`, {}, 9000);
  }
  async function reverse(lat, lng) {
    try {
      const j = await getJSON(`https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=18&lat=${lat}&lon=${lng}`, {}, 8000);
      const a = j.address || {};
      return { name: j.name || [a.house_number, a.road].filter(Boolean).join(" ") || a.neighbourhood || a.suburb || (j.display_name || "").split(",")[0], addr: j.display_name || "" };
    } catch { return { name: `${lat.toFixed(5)}, ${lng.toFixed(5)}`, addr: "" }; }
  }
  const ampText = (a, what) => a >= 1.05 ? `the best ${what} ${fmt(a, 1)}× more often than random guessing` : `the best ${what} about as often as random guessing (noise on this chip)`;
  const short = (r) => r.name || r.display_name.split(",")[0];
  function attachSuggest(input, box, onPick) {
    let t, items = [], act = -1;
    const close = () => { box.hidden = true; act = -1; };
    input.addEventListener("input", () => {
      clearTimeout(t); const q = input.value.trim();
      if (q.length < 3) return close();
      t = setTimeout(async () => {
        try { items = await geocode(q); } catch { items = []; }
        box.innerHTML = items.length ? items.map((r, i) => `<button data-i="${i}"><svg class="i"><use href="#i-search"/></svg><span><b>${esc(short(r))}</b><small>${esc(r.display_name)}</small></span></button>`).join("")
          : `<button disabled><span><b>No places found</b><small>Try a different spelling or add the city name</small></span></button>`;
        box.hidden = false; act = -1;
      }, 300);
    });
    input.addEventListener("keydown", (e) => {
      if (box.hidden) return;
      const btns = $$("button[data-i]", box);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); act = (act + (e.key === "ArrowDown" ? 1 : -1) + btns.length) % btns.length; btns.forEach((b, i) => b.classList.toggle("act", i === act)); }
      if (e.key === "Enter" && items.length) { e.preventDefault(); pick(items[Math.max(0, act)]); }
      if (e.key === "Escape") close();
    });
    box.addEventListener("mousedown", (e) => { const b = e.target.closest("[data-i]"); if (b) { e.preventDefault(); pick(items[+b.dataset.i]); } });
    input.addEventListener("blur", () => setTimeout(close, 150));
    function pick(r) { close(); onPick({ lat: +r.lat, lng: +r.lon, name: short(r), addr: r.display_name }); }
  }

  // ---------------------------------------------------------------- omnibox + place card
  attachSuggest($("#q"), $("#qList"), (p) => { $("#q").value = p.name; showPlace(p, true); });
  function showPlace(p, fly) {
    S.pcPlace = p;
    $("#pcName").textContent = p.name; $("#pcAddr").textContent = p.addr || `${p.lat.toFixed(5)}, ${p.lng.toFixed(5)}`;
    $("#pc").hidden = false;
    S.pcMarker?.remove();
    S.pcMarker = new maplibregl.Marker({ element: pin("to", "●", p.name), anchor: "bottom" }).setLngLat([p.lng, p.lat]).addTo(map);
    if (fly) map.flyTo({ center: [p.lng, p.lat], zoom: Math.max(map.getZoom(), 15), duration: 1000 });
  }
  function closePlace() { $("#pc").hidden = true; S.pcMarker?.remove(); S.pcMarker = null; }
  $("#pcClose").onclick = closePlace;
  $("#pcDir").onclick = () => { setWp("to", S.pcPlace); closePlace(); tab("dirs"); if (S.wps[0].lat) directions(); else $(".wp.from input")?.focus(); };
  $("#pcStop").onclick = () => { addStop(S.pcPlace); closePlace(); tab("dirs"); };
  $("#pcFrom").onclick = () => { setWp("from", S.pcPlace); closePlace(); tab("dirs"); };

  // map click: small menu like a maps app
  const clickPopup = new maplibregl.Popup({ closeButton: false, offset: 10, maxWidth: "260px" });
  map.on("click", async (e) => {
    if (D.active || e.defaultPrevented) return;
    if (map.queryRenderedFeatures(e.point, { layers: ["alts", "demand"].filter((l) => map.getLayer(l)) }).length) return;
    const { lat, lng } = e.lngLat;
    if (S.tab === "cover") {
      clickPopup.setLngLat(e.lngLat).setHTML(`<button class="btn sm" id="ppSite">Add candidate site here</button>`).addTo(map);
      $("#ppSite").onclick = () => { clickPopup.remove(); addSite({ lat, lng, name: "Custom site" }); };
      return;
    }
    clickPopup.setLngLat(e.lngLat).setHTML(`<b id="ppName">…</b><div class="row gap wrap" style="margin-top:8px">
      <button class="btn sm primary" id="ppTo">Directions to here</button><button class="btn sm" id="ppStop">Add stop</button><button class="btn sm" id="ppFrom">Start here</button></div>`).addTo(map);
    const here = { lat, lng, name: `${lat.toFixed(5)}, ${lng.toFixed(5)}` };
    $("#ppTo").onclick = () => { clickPopup.remove(); setWp("to", here); fillName(here); if (S.wps[0].lat) directions(); };
    $("#ppStop").onclick = () => { clickPopup.remove(); addStop(here); fillName(here); };
    $("#ppFrom").onclick = () => { clickPopup.remove(); setWp("from", here); fillName(here); };
    const r = await reverse(lat, lng); here.name = r.name; here.addr = r.addr;
    const el = $("#ppName"); if (el) el.textContent = r.name;
  });
  async function fillName(wp) { if (/^-?\d+\.\d+, -?\d+\.\d+$/.test(wp.name)) { const r = await reverse(wp.lat, wp.lng); wp.name = r.name; renderWps(); } }

  // ================================================================ waypoints
  const fromWp = () => S.wps[0], toWp = () => S.wps.at(-1), stopsWp = () => S.wps.slice(1, -1);
  function setWp(kind, p) {
    const w = kind === "from" ? fromWp() : toWp();
    Object.assign(w, { lat: p.lat, lng: p.lng, name: p.name, addr: p.addr, auto: false });
    invalidate(); renderWps();
  }
  function addStop(p = null) {
    if (S.wps.length >= 27) return toast("Up to 25 stops.");
    S.wps.splice(S.wps.length - 1, 0, p ? { kind: "stop", lat: p.lat, lng: p.lng, name: p.name } : { kind: "stop" });
    invalidate(); renderWps();
    if (!p) setTimeout(() => $$(".wp.stop input").at(-1)?.focus(), 50);
  }
  $("#addStop").onclick = () => addStop();
  $("#roundTrip").onchange = () => { invalidate(); renderWps(); };
  function renderWps() {
    const rt = $("#roundTrip").checked, box = $("#wps");
    box.innerHTML = S.wps.map((w, i) => {
      if (rt && w.kind === "to") return "";
      const ph = w.kind === "from" ? "Choose starting point" : w.kind === "to" ? "Choose destination" : "Add a stop";
      const inner = w.kind === "from" ? `<button class="inbtn" data-me title="Use your location"><svg class="i"><use href="#i-locate"/></svg></button>` : "";
      const act = w.kind === "stop"
        ? `<button class="side-act" data-rm="${i}" title="Remove stop"><svg class="i"><use href="#i-x"/></svg></button>`
        : w.kind === "to" ? `<button class="side-act" data-swap title="Swap start and destination"><svg class="i"><use href="#i-swap"/></svg></button>` : `<span style="width:28px"></span>`;
      return `<div class="wp ${w.kind}" data-i="${i}"><span class="dot"></span><div class="inp"><input value="${esc(w.name || "")}" placeholder="${ph}" aria-label="${ph}">${inner}<div class="suggest" hidden></div></div>${act}</div>`;
    }).join("");
    $$(".wp", box).forEach((row) => {
      const w = S.wps[+row.dataset.i], input = $("input", row);
      attachSuggest(input, $(".suggest", row), (p) => { Object.assign(w, { ...p, auto: false }); invalidate(); renderWps(); maybeAuto(); });
      input.addEventListener("change", () => { if (input.value.trim() !== (w.name || "")) { w.name = input.value.trim(); delete w.lat; delete w.lng; invalidate(); drawWpMarkers(); } });
    });
    $("[data-me]", box)?.addEventListener("click", () => { if (S.me) { Object.assign(fromWp(), { ...S.me, auto: true }); invalidate(); renderWps(); } else locate(true, true); });
    $$("[data-rm]", box).forEach((b) => b.onclick = () => { S.wps.splice(+b.dataset.rm, 1); invalidate(); renderWps(); });
    $("[data-swap]", box)?.addEventListener("click", () => { const a = fromWp(), b = toWp(); [a.lat, b.lat] = [b.lat, a.lat]; [a.lng, b.lng] = [b.lng, a.lng]; [a.name, b.name] = [b.name, a.name]; invalidate(); renderWps(); });
    drawWpMarkers();
    const k = stopsWp().filter((w) => w.lat).length;
    $("#orderNote").innerHTML = k >= 2 ? `<b>${k} stops</b>: MapiQ will find the best order to visit them using quantum optimisation.` : "";
  }
  function maybeAuto() { const f = fromWp(), t = toWp(); if (f.lat && (t.lat || $("#roundTrip").checked) && !S.routes.length && stopsWp().length === 0) directions(); }
  function drawWpMarkers() {
    S.wpMarkers.forEach((m) => m.remove());
    const rt = $("#roundTrip").checked;
    const ordered = S.ordered;   // after optimisation, number stops by visiting order
    S.wpMarkers = S.wps.filter((w) => w.lat && !(rt && w.kind === "to") && !(w.kind === "from" && w.auto && S.meMarker)).map((w) => {
      let label = w.kind === "from" ? "A" : w.kind === "to" ? "B" : String(stopsWp().indexOf(w) + 1);
      if (ordered && w.kind === "stop") label = String(ordered.findIndex((o) => o.ref === w));
      const m = new maplibregl.Marker({ element: pin(w.kind, label, w.name || ""), anchor: "bottom", draggable: true }).setLngLat([w.lng, w.lat]).addTo(map);
      m.on("dragend", async () => { const p = m.getLngLat(); Object.assign(w, { lat: p.lat, lng: p.lng, auto: false }); const r = await reverse(p.lat, p.lng); w.name = r.name; invalidate(); renderWps(); });
      return m;
    });
  }

  // ================================================================ travel mode, tabs
  $$(".modes button").forEach((b) => b.onclick = () => { S.tp = b.dataset.tp; $$(".modes button").forEach((x) => x.classList.toggle("on", x === b)); if (S.routes.length) directions(); });
  function tab(t) {
    S.tab = t; $$(".side-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t)); railOn(t);
    $("#tab-dirs").hidden = t !== "dirs"; $("#tab-cover").hidden = t !== "cover";
    if (document.body.classList.contains("side-closed")) setSide(true);
    paintRoutes(); paintCoverage();
    S.wpMarkers.forEach((m) => m.getElement().style.display = t === "dirs" ? "" : "none");
    S.siteMarkers.forEach((m) => m.getElement().style.display = t === "cover" ? "" : "none");
    S.poiMarkers.forEach((m) => m.getElement().style.display = t === "dirs" ? "" : "none");
  }
  $$(".side-tabs button").forEach((b) => b.onclick = () => tab(b.dataset.tab));

  // ================================================================ backend status
  let healthFails = 0, devicesLoaded = false;
  const chipLabel = (id) => (S.health?.devices.chips || []).find((c) => c.id === id)?.label || (id === "aer_simulator" ? "Quantum simulator" : id);
  async function health() {
    if (S.busy) return;                      // the server is busy with our own job: don't misreport it
    try {
      const h = await getJSON(`${API}/api/health`, {}, 15000);
      S.health = h; healthFails = 0;
      $("#engine").className = "engine ok"; $("#engine span").textContent = "Quantum engine on";
      $("#engine").title = `qroute ${h.qroute} · Qiskit ${h.qiskit} · Aer ${h.qiskit_aer}`;
      if (devicesLoaded) return;
      devicesLoaded = true;
      const sel = $("#device"), cur = store.get("mapiq_device", sel.value);
      sel.innerHTML = `<option value="aer">Quantum simulator (ideal, no noise)</option>` +
        `<optgroup label="Real IBM chips: layout and measured errors">` +
        h.devices.chips.map((c) => `<option value="chip:${c.id}">${c.label} · ${c.qubits} qubits</option>`).join("") + `</optgroup>` +
        `<option value="ibm"${h.devices.ibm ? "" : " disabled"}>Live IBM Quantum computer${h.devices.ibm ? "" : " (connect your IBM account on the server)"}</option>`;
      if ([...sel.options].some((o) => o.value === cur && !o.disabled)) sel.value = cur;
      $("#chipSelect").innerHTML = h.devices.chips.map((c) => `<option value="${c.id}">${c.label} · ${c.qubits} qubits · calibrated ${c.calibrated}</option>`).join("");
    } catch {
      if (++healthFails < 2 && S.health) return;   // one slow answer is not "offline"
      S.health = null; $("#engine").className = "engine bad"; $("#engine span").textContent = "Quantum engine offline";
    }
  }
  $("#device").onchange = (e) => store.set("mapiq_device", e.target.value);
  $("#settingsBtn").onclick = () => { $("#menu").hidden = true; $("#apiUrl").value = API; $("#settings").showModal(); };
  $("#saveApi").onclick = () => { const v = $("#apiUrl").value.trim().replace(/\/$/, ""); if (v) { API = v; store.set("mapiq_api", v); health(); } };
  $("#menuBtn").onclick = (e) => { e.stopPropagation(); $("#menu").hidden = !$("#menu").hidden; };
  document.addEventListener("click", (e) => { if (!e.target.closest("#menu, #menuBtn")) $("#menu").hidden = true; });

  // ================================================================ OSRM
  const cs = (pts) => pts.map((p) => `${p.lng.toFixed(6)},${p.lat.toFixed(6)}`).join(";");
  async function osrmTable(pts) {
    const j = await getJSON(`https://routing.openstreetmap.de/${OSRM[S.tp]}/table/v1/driving/${cs(pts)}?annotations=distance`, {}, 20000);
    if (j.code !== "Ok") throw new Error("routing service");
    const n = pts.length, D = j.distances.map((r) => r.map((m) => (m === null ? NaN : m / 1000)));
    for (let i = 0; i < n; i++) for (let k = i + 1; k < n; k++) { let v = (D[i][k] + D[k][i]) / 2; if (!Number.isFinite(v)) v = hav(pts[i], pts[k]) * 1.3; D[i][k] = D[k][i] = v; }
    for (let i = 0; i < n; i++) D[i][i] = 0;
    return D;
  }
  async function osrmRoute(pts, alternatives) {
    const j = await getJSON(`https://routing.openstreetmap.de/${OSRM[S.tp]}/route/v1/driving/${cs(pts)}?overview=full&geometries=geojson&steps=true${alternatives ? "&alternatives=2" : ""}`, {}, 25000);
    if (j.code !== "Ok" || !j.routes?.length) throw new Error(j.message || "No route found between these places");
    return j.routes;
  }
  async function overpass(q) {
    let err;
    for (const url of OVERPASS) {
      try { return await getJSON(url, { method: "POST", body: "data=" + encodeURIComponent(q), headers: { "Content-Type": "application/x-www-form-urlencoded" } }, 35000); }
      catch (e) { err = e; }
    }
    throw new Error("OpenStreetMap servers are busy right now (" + err?.message + ")");
  }

  // ================================================================ directions
  function invalidate() {
    if (D.active) exitDrive();
    S.routes = []; S.ordered = null; S.qres = null; S.ghosts = []; S.showGhosts = false;
    setSrc("route", []); setSrc("alts", []); setSrc("ghosts", []);
    $("#routeCard").hidden = true;
  }
  function paintRoutes() {
    if (!map.getSource("route")) return;
    if (S.tab !== "dirs" || !S.routes.length) { setSrc("route", []); setSrc("alts", []); return; }
    setSrc("alts", S.routes.map((r, i) => line(r.geometry.coordinates, { i })).filter((_, i) => i !== S.sel));
    setSrc("route", [line(S.routes[S.sel].geometry.coordinates)]);
  }
  const PSTEP = { baselines: "encode", encoded: "train", training: "train", transpiling: "compile", executing: "execute", queued: "execute", qlns: "train" };
  const ORDER = ["encode", "train", "compile", "execute", "verify"];
  function stepUI(active, fail = false) {
    const ai = ORDER.indexOf(active);
    $$("#psteps i").forEach((el) => { const i = ORDER.indexOf(el.dataset.s); el.className = active === "all" || i < ai ? "done" : i === ai ? "act" : ""; });
    $$("#pipe div").forEach((el) => { const i = ORDER.indexOf(el.dataset.step); el.className = active === "all" || i < ai ? "done" : i === ai ? (fail ? "fail" : "act") : ""; });
  }
  const qaoaParams = () => ({ reps: +$("#reps").value, shots: +$("#shots").value, restarts: +$("#restarts").value });
  async function runJob(path, body, title) {
    S.busy = true;
    $("#prog").hidden = false; $("#progTitle").textContent = title; $("#progSub").textContent = "starting…"; stepUI("encode");
    const { job_id } = await post(path, body);
    const t0 = performance.now(); let lastLen = 0;
    try {
      for (;;) {
        await sleep(350);
        const j = await getJSON(`${API}/api/jobs/${job_id}`, {}, 15000);
        const p = j.progress || {};
        if (PSTEP[p.stage]) stepUI(PSTEP[p.stage]);
        const devName = ($("#device").selectedOptions[0]?.textContent || "").replace(/ \(.*\)/, "");
        const what = { baselines: "Preparing", encoded: `Encoded into ${p.qubits} qubits`, training: "Training the quantum circuit", transpiling: "Compiling for " + devName,
          executing: "Running on " + devName, queued: "Waiting in the IBM Quantum queue", qlns: `Improving the order, pass ${p.sweep || 1}` }[p.stage] || "Working";
        $("#progSub").textContent = `${what} · ${((performance.now() - t0) / 1000).toFixed(0)} s${p.evaluations ? ` · ${p.evaluations} circuit runs` : ""}`;
        if (p.history && p.history.length !== lastLen && $("#drawer").classList.contains("open")) { lastLen = p.history.length; liveTrain(p.history); }
        if (j.status === "done") { stepUI("all"); return j.result; }
        if (j.status === "error") throw new Error(j.error);
      }
    } finally { $("#prog").hidden = true; S.busy = false; }
  }
  $("#prog").onclick = () => openDrawer();

  async function resolveWp(w) {
    if (w.lat || !w.name) return;
    const r = await geocode(w.name, 1);
    if (!r.length) throw new Error(`Couldn't find "${w.name}"`);
    Object.assign(w, { lat: +r[0].lat, lng: +r[0].lon, name: short(r[0]) });
  }
  async function directions() {
    const rt = $("#roundTrip").checked;
    const btn = $("#goBtn"); btn.disabled = true;
    try {
      for (const w of S.wps) if (!(rt && w.kind === "to")) await resolveWp(w);
      const stops = stopsWp().filter((w) => w.lat);
      const pts = [fromWp(), ...stops, ...(rt ? [] : [toWp()])];
      if (!fromWp().lat) { toast("Choose a starting point."); return; }
      if (!rt && !toWp().lat) { toast("Choose a destination."); return; }
      if (rt && stops.length < 1) { toast("Add at least one stop for a round trip."); return; }
      invalidate(); renderWps();
      let order = pts.map((p) => ({ ...p, ref: p }));
      const middle = stops.length;
      const solver = $("#solver").value;
      if (middle >= 2) {
        if (!S.health) toast("Quantum engine offline: visiting stops in the order you entered.");
        else {
          let D;
          try { D = await osrmTable(pts); } catch { D = null; }
          const body = { stops: pts.map((p) => ({ lat: p.lat, lng: p.lng, name: p.name || "Stop" })), round_trip: rt, transport: S.tp,
            solver, device: $("#device").value, qaoa: qaoaParams(), qlns: { classical_moves: true } };
          if (D) { body.distance_matrix = D; body.distance_source = "OpenStreetMap road distances (OSRM)"; }
          S.lastBody = body;
          const res = await runJob("/api/route", body, `Finding the best order for ${middle} stops`);
          S.qres = res;
          order = res.solution.route.map((i) => ({ ...pts[i], ref: pts[i] }));
          if (res.quantum?.physical_qubits?.length && res.quantum.backend) S.physical[res.quantum.backend] = res.quantum.physical_qubits;
          if (res.quantum?.replay && res.quantum.backend) { S.replays[res.quantum.backend] = { ...res.quantum.replay, measured: res.quantum.optimal_rate, ideal: res.quantum.ideal_optimal_probability }; S.lastDevice = res.quantum.backend; }
          renderDrawer(res);
        }
      }
      if (rt) order.push({ ...order[0], ref: order[0] });
      S.ordered = order;
      S.routes = await osrmRoute(order, order.length === 2); S.sel = 0;
      paintRoutes(); drawWpMarkers(); renderRouteCard(); loadGhosts();
      fit(S.routes[0].geometry.coordinates);
    } catch (e) { toast(e.message, 6000); }
    finally { btn.disabled = false; }
  }
  $("#goBtn").onclick = directions;
  $("#clearBtn").onclick = () => { S.wps = [{ kind: "from", ...(S.me ? { ...S.me, auto: true } : {}) }, { kind: "to" }]; $("#roundTrip").checked = false; invalidate(); renderWps(); closePlace(); };

  const ARROWS = {
    straight: "M12 20V5M6 11l6-6 6 6", left: "M18 20v-6a5 5 0 0 0-5-5H5M9 5 5 9l4 4", right: "M6 20v-6a5 5 0 0 1 5-5h8M15 5l4 4-4 4",
    "slight left": "M16 20V12L8 6M8 12V6h6", "slight right": "M8 20V12l8-6M16 12V6h-6", "sharp left": "M17 20V8L7 16M7 9v7h7", "sharp right": "M7 20V8l10 8M17 9v7h-7",
    uturn: "M8 20V9a4 4 0 0 1 8 0v6M12 12l4 4 4-4", roundabout: "M12 20v-6M12 4a5 5 0 1 1-5 5M7 4v5h5", arrive: "M6 21V4M6 4h11l-3 4 3 4H6", depart: "M12 20V5M6 11l6-6 6 6",
  };
  const arrowKey = (st) => st.type === "arrive" ? "arrive" : (st.type === "roundabout" || st.type === "rotary") ? "roundabout" : st.type === "depart" ? "depart" : (st.modifier || "straight");
  const arrowSvg = (st) => `<svg viewBox="0 0 24 24"><path d="${ARROWS[arrowKey(st)] || ARROWS.straight}"/></svg>`;
  function instruction(st, stopName) {
    const m = st.modifier || "", road = st.name ? ` onto ${st.name}` : "";
    if (st.type === "depart") return `Head ${m.includes("left") ? "left" : m.includes("right") ? "right" : "out"}${st.name ? ` on ${st.name}` : ""}`;
    if (st.type === "arrive") return `Arrive at ${stopName || "your stop"}`;
    if (m === "uturn") return `Make a U-turn${st.name ? ` on ${st.name}` : ""}`;
    switch (st.type) {
      case "roundabout": case "rotary": return `At the roundabout, take exit ${st.exit || ""}${road}`.replace("exit  ", "the exit ");
      case "merge": return `Merge${road}`;
      case "on ramp": return `Take the ramp${road}`;
      case "off ramp": return `Take the exit${road}`;
      case "fork": return `Keep ${m.includes("left") ? "left" : "right"}${road}`;
      case "end of road": return `At the end of the road, turn ${m}${road}`;
      case "continue": case "new name": return m && m !== "straight" ? `Continue ${m}${road}` : `Continue${st.name ? ` on ${st.name}` : " straight"}`;
      default: return m ? `Turn ${m}${road}` : `Continue${road}`;
    }
  }
  function renderRouteCard() {
    const r = S.routes[S.sel]; if (!r) return;
    const o = S.ordered;
    $("#rTime").textContent = dur(r.duration); $("#rDist").textContent = dist(r.distance);
    const roads = {}; r.legs.flatMap((l) => l.steps).forEach((s) => { if (s.name) roads[s.name] = (roads[s.name] || 0) + s.distance; });
    const via = Object.entries(roads).sort((a, b) => b[1] - a[1]).slice(0, 2).map(([n]) => n);
    $("#rVia").textContent = via.length ? `via ${via.join(" and ")}` : "";
    let t = 0, d = 0;
    $("#rLegs").innerHTML = `<li><span class="n from">A</span><span class="nm">${esc(o[0].name || "Start")}</span><span class="t">start</span></li>` + r.legs.map((leg, i) => {
      t += leg.duration; d += leg.distance;
      const last = i === r.legs.length - 1, p = o[i + 1];
      const cls = last ? "to" : "", lab = last ? ($("#roundTrip").checked ? "A" : "B") : String(i + 1);
      return `<li><span class="n ${cls}">${lab}</span><span class="nm">${esc(p.name || "Stop")}</span><span class="t">${dur(t)} · ${dist(d)}</span></li>`;
    }).join("");
    let k = 0;
    $("#rSteps").innerHTML = r.legs.flatMap((leg, li) => leg.steps.map((s) => ({ st: { type: s.maneuver.type, modifier: s.maneuver.modifier, name: s.name, exit: s.maneuver.exit }, d: s.distance, stop: o[li + 1].name })))
      .filter((x) => !(x.st.type === "arrive" && x === undefined)).map((x) => `<li>${arrowSvg(x.st)}<span>${esc(instruction(x.st, x.stop))}</span><span class="d">${x.d > 0 ? dist(x.d) : ""}</span></li>`).join("");
    const q = S.qres?.quantum, badge = $("#rQ");
    if (S.qres) {
      const sol = S.qres.solution, warn = !sol.is_optimal;
      badge.className = "qbadge" + (warn ? " warn" : ""); badge.hidden = false;
      badge.innerHTML = `<svg class="i"><use href="#i-atom"/></svg><span>` + (q?.type === "qaoa"
        ? `<b>Stop order optimised with quantum computing.</b> QAOA on ${q.encoding.num_qubits} qubits measured ${ampText(q.amplification, "of " + q.encoding.valid_solutions.toLocaleString() + " possible orders")}${sol.is_optimal ? ", and an exact check confirms it is the best order." : ". It is within " + fmt((sol.km / sol.optimal_km - 1) * 100, 1) + "% of the best order."}`
        : q?.type === "qlns" ? `<b>Stop order optimised with a hybrid quantum method.</b> ${q.qaoa_calls} small quantum circuits re-ordered groups of stops${sol.is_optimal ? "; an exact check confirms the order is the best." : "."}`
        : `<b>Stop order optimised</b> with an exact classical solver.`) + `</span>`;
      $("#altBtn").hidden = !(q?.type === "qaoa");
    } else { badge.hidden = true; $("#altBtn").hidden = true; }
    $("#qDetailsBtn").hidden = !S.qres;
    $("#routeCard").hidden = false;
  }
  $("#startBtn").onclick = () => enterDrive();
  $("#qDetailsBtn").onclick = $("#pDetailsBtn").onclick = () => openDrawer();
  $("#shareBtn").onclick = async () => {
    const o = S.ordered; if (!o) return;
    const ll = (p) => `${p.lat.toFixed(6)},${p.lng.toFixed(6)}`, mode = { driving: "driving", cycling: "bicycling", walking: "walking" }[S.tp];
    const url = `https://www.google.com/maps/dir/?api=1&travelmode=${mode}&origin=${ll(o[0])}&destination=${ll(o.at(-1))}` + (o.length > 2 ? `&waypoints=${o.slice(1, -1).slice(0, 9).map(ll).join("|")}` : "");
    try { await navigator.clipboard.writeText(url); toast("Link copied. It opens this route in any maps app."); } catch { window.open(url, "_blank", "noopener"); }
  };

  // other orders the quantum computer measured (opacity ~ how often)
  async function loadGhosts() {
    S.ghosts = [];
    const r = S.qres, q = r?.quantum; if (q?.type !== "qaoa") return;
    const pts = S.lastBody.stops, chosen = r.solution.route.join();
    const pmax = Math.max(...q.top_solutions.map((t) => t.probability));
    for (const [i, t] of q.top_solutions.filter((t) => t.solution.join() !== chosen).slice(0, 4).entries()) {
      let c; try { c = (await osrmRoute(t.solution.map((k) => pts[k]), false))[0].geometry.coordinates; } catch { c = t.solution.map((k) => [pts[k].lng, pts[k].lat]); }
      if (S.qres !== r) return;
      S.ghosts.push(line(c, { o: 0.25 + 0.6 * t.probability / pmax, off: (i + 1) * 3 }));
    }
  }
  $("#altBtn").onclick = () => {
    S.showGhosts = !S.showGhosts; setSrc("ghosts", S.showGhosts ? S.ghosts : []);
    $("#altBtn").textContent = S.showGhosts ? "Hide other measured orders" : "Other measured orders";
    if (S.showGhosts) toast("Teal lines: other stop orders the quantum computer measured. Brighter means measured more often.", 5500);
  };

  // ================================================================ nearby
  const CATS = {
    fuel: ['nwr["amenity"="fuel"]', "Fuel"], hospital: ['nwr["amenity"~"^(hospital|clinic)$"]', "Hospitals"],
    hotel: ['nwr["tourism"~"^(hotel|guest_house|motel)$"]', "Hotels"], restaurant: ['nwr["amenity"~"^(restaurant|cafe|fast_food)$"]', "Food"],
    atm: ['nwr["amenity"~"^(atm|bank)$"]', "ATMs"], police: ['nwr["amenity"="police"]', "Police"],
  };
  $$(".cats button").forEach((b) => b.onclick = async () => {
    const on = b.classList.contains("on");
    $$(".cats button").forEach((x) => x.classList.remove("on")); S.poiMarkers.forEach((m) => m.remove()); S.poiMarkers = []; $("#places").innerHTML = "";
    if (on) return;
    b.classList.add("on");
    const [sel, label] = CATS[b.dataset.cat], c = S.me && hav(S.me, map.getCenter()) < 15 ? S.me : { lat: map.getCenter().lat, lng: map.getCenter().lng };
    $("#places").innerHTML = `<li class="muted">Searching ${label.toLowerCase()} nearby…</li>`;
    try {
      const j = await overpass(`[out:json][timeout:25];${sel}(around:3500,${c.lat},${c.lng});out center 40;`);
      const items = (j.elements || []).map((e) => ({ lat: e.lat ?? e.center?.lat, lng: e.lon ?? e.center?.lon, name: e.tags?.name || label.replace(/s$/, ""), addr: [e.tags?.["addr:street"], e.tags?.["addr:city"]].filter(Boolean).join(", ") }))
        .filter((p) => Number.isFinite(p.lat)).map((p) => ({ ...p, km: hav(c, p) })).sort((a, b2) => a.km - b2.km).slice(0, 15);
      if (!b.classList.contains("on")) return;
      if (!items.length) { $("#places").innerHTML = `<li class="muted">Nothing found within 3.5 km. Move the map and try again.</li>`; return; }
      $("#places").innerHTML = items.map((p, i) => `<li data-i="${i}"><span class="tag" style="background:var(--brand)">${i + 1}</span><span class="pi"><b>${esc(p.name)}</b><small>${p.km.toFixed(1)} km${p.addr ? " · " + esc(p.addr) : ""}</small></span></li>`).join("");
      S.poiMarkers = items.map((p, i) => { const el = pin("poi", String(i + 1), p.name); el.onclick = (ev) => { ev.stopPropagation(); showPlace(p, false); }; return new maplibregl.Marker({ element: el, anchor: "bottom" }).setLngLat([p.lng, p.lat]).addTo(map); });
      $("#places").onclick = (e) => { const li = e.target.closest("[data-i]"); if (li) showPlace(items[+li.dataset.i], true); };
      fit([c, ...items]);
    } catch (e) { $("#places").innerHTML = `<li class="muted">${esc(e.message)}</li>`; }
  });

  // ================================================================ emergency coverage
  const NOT_HUMAN = /\b(animal|veterinary|vet|pet|cattle|livestock)\b/i;
  function spread(items, n) {   // farthest-point sampling: an even spatial spread
    if (items.length <= n) return items;
    const out = [items[0]], rest = items.slice(1);
    while (out.length < n) {
      let bi = 0, bd = -1;
      rest.forEach((it, i) => { const d = Math.min(...out.map((o) => hav(o, it))); if (d > bd) { bd = d; bi = i; } });
      out.push(rest.splice(bi, 1)[0]);
    }
    return out;
  }
  $("#area").onchange = (e) => { if (e.target.value) loadArea(e.target.value); };
  async function loadArea(key) {
    $("#placeBtn").disabled = true;
    $("#areaNote").textContent = key === "view" ? "Asking OpenStreetMap for hospitals, clinics and places in this map view. This can take up to a minute." : "Loading…";
    try {
      let fac, places, label;
      if (key === "view") {
        const b = map.getBounds(), bb = `${b.getSouth()},${b.getWest()},${b.getNorth()},${b.getEast()}`;
        const j = await overpass(`[out:json][timeout:60];nwr["amenity"~"^(hospital|clinic|fire_station)$"](${bb});out center qt 200;node["place"~"^(suburb|neighbourhood|quarter|village|town|hamlet)$"](${bb});out qt 600;`);
        const el = j.elements || [];
        fac = el.filter((e) => e.tags?.amenity).map((e) => ({ lat: e.lat ?? e.center?.lat, lng: e.lon ?? e.center?.lon, name: e.tags.name || e.tags.amenity.replace("_", " ") }));
        places = el.filter((e) => e.tags?.place).map((e) => ({ lat: e.lat, lng: e.lon, name: e.tags.name || e.tags.place, population: e.tags.population }));
        label = "live OpenStreetMap data";
      } else {
        const snap = await getJSON(`data/coverage-${key}.json`, {}, 15000);
        fac = snap.facilities; places = snap.places; label = `OpenStreetMap data (saved ${snap.retrieved})`;
      }
      const sites = fac.filter((s) => Number.isFinite(s.lat) && !NOT_HUMAN.test(s.name))
        .sort((a, b) => (/^(hospital|clinic|fire station)$/.test(a.name) ? 1 : 0) - (/^(hospital|clinic|fire station)$/.test(b.name) ? 1 : 0));
      if (sites.length < 4 || places.length < 5) throw new Error(`Only ${sites.length} hospitals and ${places.length} places here. Zoom out or choose another area.`);
      S.sites = spread(sites, 12).map(({ lat, lng, name }) => ({ lat, lng, name }));
      const dem = spread(places, 80).map((p) => ({ lat: p.lat, lng: p.lng, name: p.name, pop: parseInt(String(p.population || "").replace(/[^0-9]/g, ""), 10) }));
      const tagged = dem.filter((d) => d.pop > 0);
      let wnote;
      if (tagged.length >= dem.length / 2) {
        const med = tagged.map((d) => d.pop).sort((a, b) => a - b)[Math.floor(tagged.length / 2)];
        dem.forEach((d) => { d.weight = d.pop > 0 ? d.pop : med; }); wnote = "Places are weighted by population.";
      } else { dem.forEach((d) => { d.weight = 1; }); wnote = `Most places have no population data in OpenStreetMap (${tagged.length} of ${dem.length} do), so every place counts equally.`; }
      S.demand = dem.map(({ lat, lng, name, weight }) => ({ lat, lng, name, weight }));
      S.areaLabel = label;
      $("#areaNote").textContent = `${S.sites.length} hospitals and clinics, ${S.demand.length} neighbourhoods and villages, from ${label}. ${wnote}`;
      $("#k").max = Math.min(6, S.sites.length - 1);
      invalidatePlace(); renderSites(); fit([...S.sites, ...S.demand]);
    } catch (e) { $("#areaNote").textContent = e.message; }
  }
  function addSite(p) {
    if (S.sites.length >= 12) return toast("Up to 12 candidate sites (one qubit each).");
    S.sites.push(p); invalidatePlace(); renderSites();
  }
  function invalidatePlace() { S.placeRes = null; $("#placeCard").hidden = true; paintCoverage(); }
  function renderSites() {
    S.siteMarkers.forEach((m) => m.remove());
    const open = new Set(S.placeRes?.solution.sites || []);
    S.siteMarkers = S.sites.map((s, i) => {
      const el = pin(`site${open.has(i) ? " open" : ""}`, String(i + 1), s.name);
      const m = new maplibregl.Marker({ element: el }).setLngLat([s.lng, s.lat]).addTo(map);
      if (S.tab !== "cover") el.style.display = "none";
      return m;
    });
    $("#siteHead").hidden = !S.sites.length;
    $("#siteList").innerHTML = S.sites.map((s, i) => `<li><span class="tag${open.has(i) ? " open" : ""}">${i + 1}</span><span class="pi"><b>${esc(s.name)}</b><small>${open.has(i) ? "Chosen station" : "Candidate site"}</small></span><button class="iconbtn plain" data-rm="${i}" title="Remove"><svg class="i"><use href="#i-x"/></svg></button></li>`).join("");
    $$("#siteList [data-rm]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); S.sites.splice(+b.dataset.rm, 1); invalidatePlace(); renderSites(); });
    const k = +$("#k").value;
    $("#placeBtn").disabled = !(S.sites.length >= 3 && S.demand.length && k >= 1 && k < S.sites.length);
  }
  function paintCoverage() {
    if (!map.getSource("demand")) return;
    if (S.tab !== "cover") { setSrc("demand", []); setSrc("links", []); return; }
    const maxW = Math.max(1, ...S.demand.map((d) => d.weight)), a = S.placeRes?.solution.assignment;
    setSrc("demand", S.demand.map((d, i) => point([d.lng, d.lat], { name: d.name, weight: d.weight, w: Math.sqrt(d.weight / maxW), state: a ? (a[i].covered ? "covered" : "uncovered") : "pending", minutes: a ? a[i].minutes.toFixed(1) : "" })));
    setSrc("links", a ? a.map((x, i) => line([[S.demand[i].lng, S.demand[i].lat], [S.sites[x.site].lng, S.sites[x.site].lat]])) : []);
  }
  const demandPopup = new maplibregl.Popup({ closeButton: false, offset: 8 });
  map.on("mousemove", "demand", (e) => { const p = e.features[0].properties; demandPopup.setLngLat(e.lngLat).setHTML(`<b>${esc(p.name)}</b>${p.minutes ? `<br>${esc(p.minutes)} min to the nearest station` : ""}`).addTo(map); });
  map.on("mouseleave", "demand", () => demandPopup.remove());
  $("#k").oninput = $("#radius").oninput = () => { invalidatePlace(); renderSites(); };
  $("#placeBtn").onclick = async () => {
    const k = +$("#k").value, body = { sites: S.sites, demand: S.demand, k, radius_min: +$("#radius").value, transport: "driving",
      device: $("#device").value, solver: "qaoa", qaoa: { ...qaoaParams(), encoding: "auto" } };
    $("#placeBtn").disabled = true;
    try {
      try {
        const pts = [...S.demand, ...S.sites], n = S.demand.length;
        const j = await getJSON(`https://routing.openstreetmap.de/routed-car/table/v1/driving/${cs(pts)}?sources=${S.demand.map((_, i) => i).join(";")}&destinations=${S.sites.map((_, i) => n + i).join(";")}&annotations=duration`, {}, 30000);
        if (j.code === "Ok") { body.travel_minutes = j.durations.map((row, d) => row.map((s, i) => (s === null ? hav(S.demand[d], S.sites[i]) * 1.3 / 30 * 60 : s / 60))); body.travel_source = "OpenStreetMap road travel times (OSRM)"; }
      } catch { toast("Road travel times unavailable; using distance estimates."); }
      S.lastBody = { kind: "place", ...body };
      const res = await runJob("/api/place", body, `Choosing the best ${k} of ${S.sites.length} stations`);
      S.placeRes = res;
      const q = res.quantum;
      if (q?.physical_qubits?.length && q.backend) S.physical[q.backend] = q.physical_qubits;
      if (q?.replay && q.backend) { S.replays[q.backend] = { ...q.replay, measured: q.optimal_rate, ideal: q.ideal_optimal_probability }; S.lastDevice = q.backend; }
      renderSites(); paintCoverage(); renderPlaceCard(); renderDrawer(res);
    } catch (e) { toast(e.message, 6000); }
    finally { $("#placeBtn").disabled = false; }
  };
  function renderPlaceCard() {
    const r = S.placeRes, sol = r.solution, q = r.quantum;
    $("#pCov").textContent = pct(sol.coverage, 0);
    $("#pSub").textContent = `of places reached within ${r.radius_min} min · ${fmt(sol.mean_minutes, 1)} min average`;
    const covered = (site) => sol.assignment.filter((a) => a.site === site && a.covered).length;
    $("#pList").innerHTML = sol.sites.map((s) => `<li><span class="n to">${s + 1}</span><span class="nm">${esc(S.sites[s].name)}</span><span class="t">${covered(s)} places in time</span></li>`).join("");
    const b = $("#pQ"); b.hidden = !q; b.className = "qbadge" + (sol.is_optimal ? "" : " warn");
    if (q) b.innerHTML = `<svg class="i"><use href="#i-atom"/></svg><span><b>Chosen with quantum computing.</b> ${q.encoding.num_qubits} qubits, one per site. Out of ${q.encoding.valid_solutions.toLocaleString()} possible plans, it measured ${ampText(q.amplification, "plan")}${sol.is_optimal ? ", and an exact check confirms it is the best plan." : "."}</span>`;
    $("#placeCard").hidden = false;
  }
  // ================================================================ quantum details drawer
  function openDrawer() { $("#drawer").classList.add("open"); if (S.drawerRes) renderDrawer(S.drawerRes); else renderEmptyDrawer(); }
  function renderEmptyDrawer() {
    const h = S.health, dev = $("#device").selectedOptions[0]?.textContent.split(" · ")[0] || "–";
    $("#d-overview").innerHTML = `<p class="explain"><b>No quantum run yet.</b> Add 2 or more stops under Directions and press <b>Get directions</b>, or run an emergency coverage plan. Or start a quick test right now:</p>
      <button class="btn primary sm" id="qTest"><svg class="i"><use href="#i-atom"/></svg>Run a quantum test near me</button>
      <div class="kpis">${kpi("Quantum engine", h ? "Online" : "Offline", h ? `qroute ${h.qroute} · Qiskit ${h.qiskit}` : "start backend/app.py", h ? "good" : "bad")}
      ${kpi("Real IBM chips", h ? h.devices.chips.length : "–", "with calibration data")}${kpi("Runs on", esc(dev), "change in Quantum settings")}
      ${kpi("Live IBM hardware", h?.devices.ibm ? "Connected" : "Not connected", "needs an IBM Quantum account")}</div>`;
    $("#qTest").onclick = quantumTest;
  }
  async function quantumTest() {
    if (!S.health) return toast("The quantum engine is offline.");
    const c = S.me || { lat: map.getCenter().lat, lng: map.getCenter().lng };
    const pts = [{ lat: c.lat, lng: c.lng, name: S.me ? "Your location" : "Map centre" }];
    [[25, 1.3], [105, 1.9], [190, 1.5], [270, 2.1], [330, 2.6]].forEach(([deg, km], i) => {
      const r = deg * Math.PI / 180;
      pts.push({ lat: c.lat + (km / 111.32) * Math.cos(r), lng: c.lng + (km / (111.32 * Math.cos(c.lat * Math.PI / 180))) * Math.sin(r), name: `Test point ${i + 1}` });
    });
    const body = { stops: pts, round_trip: false, transport: S.tp, solver: "qaoa", device: $("#device").value, qaoa: qaoaParams() };
    S.lastBody = body;
    $("#qTest").disabled = true;
    try { const res = await runJob("/api/route", body, "Quantum test: best order for 4 test points"); renderDrawer(res); }
    catch (e) { toast(e.message, 6000); renderEmptyDrawer(); }
  }
  $("#drawerClose").onclick = () => { $("#drawer").classList.remove("open"); railOn(S.tab); };
  $$(".dtabs button").forEach((b) => b.onclick = () => {
    $$(".dtabs button").forEach((x) => x.classList.toggle("on", x === b));
    $$(".dpane").forEach((p) => p.classList.toggle("on", p.id === "d-" + b.dataset.dt));
    Object.values(S.charts).forEach((c) => c.resize());
  });
  const kpi = (k, v, s = "", cls = "") => `<div class="kpi ${cls}"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${s}</div></div>`;
  function chart(id, cfg) { S.charts[id]?.destroy(); Chart.defaults.font.family = "Inter, sans-serif"; Chart.defaults.font.size = 11; S.charts[id] = new Chart($("#" + id), cfg); }
  async function liveTrain(hist) { await loadChart(); trainChart(hist); }
  function trainChart(hist) {
    let best = Infinity; const bestA = hist.map((v) => (best = Math.min(best, v)));
    chart("cTrain", { type: "line", data: { labels: hist.map((_, i) => i + 1), datasets: [
      { label: "each circuit run", data: hist, borderColor: "#c3c9d4", borderWidth: 1, pointRadius: 0 },
      { label: "best so far", data: bestA, borderColor: "#00a693", borderWidth: 2.4, pointRadius: 0 }] },
      options: { animation: false, maintainAspectRatio: false, plugins: { legend: { labels: { boxWidth: 10 } } },
        scales: { x: { title: { display: true, text: "circuit run" }, ticks: { maxTicksLimit: 8 } }, y: { title: { display: true, text: "cost (lower is better)" } } } } });
  }
  const solName = (r, s) => r.kind === "route" ? s.map((i) => r.stops[i].name).join(" → ") : s.map((i) => r.sites[i].name).join(", ");
  async function renderDrawer(r) {
    S.drawerRes = r;
    try { localStorage.setItem("mapiq_last", JSON.stringify(r)); } catch { /* too big or private mode */ }
    const q = r.quantum, sol = r.solution, ov = $("#d-overview");
    stepUI("all");
    if (!q) { ov.innerHTML = `<p class="explain">This run used the exact classical solver only, so there is no quantum circuit to show.</p>`; return; }
    if (q.type === "qlns") {
      ov.innerHTML = `<p class="explain">For ${r.free_stops} stops a single circuit would need too many qubits, so MapiQ used a <b>hybrid method</b>: it repeatedly takes a few stops and lets a small quantum circuit (up to ${q.max_qubits} qubits) find their best order.</p>
        <div class="kpis">${kpi("Quantum circuits run", q.qaoa_calls, `${q.max_qubits} qubits at most`)}${kpi("Saved by quantum moves", `${fmt(q.quantum_gain)} km`, "", q.quantum_gain > 0 ? "good" : "")}
        ${kpi("Saved by classical moves", `${fmt(q.classical_gain)} km`)}${kpi("Windows solved exactly", pct(q.window_success_rate, 0), "QAOA found the best local order")}</div>`;
      $("#circuitBody").textContent = "The hybrid method builds a new small circuit for each group of stops.";
      compare(r); return;
    }
    const c = q.circuit_stats.compiled, noisy = !q.execution_check.consistent;
    ov.innerHTML = `<p class="explain">There are <b>${q.encoding.valid_solutions.toLocaleString()}</b> possible ${r.kind === "route" ? "stop orders" : "plans"}. MapiQ encoded them into <b>${q.encoding.num_qubits} qubits</b>, trained a QAOA circuit, and measured it <b>${q.shots.toLocaleString()} times</b> on <b>${esc(q.backend === "aer_simulator" ? "the quantum simulator" : (q.backend_label || chipLabel(q.backend)) + (q.job_id ? "" : " (simulated with this real chip's measured noise)"))}</b>.</p>
      <div class="kpis">${kpi("Best answer measured", pct(q.optimal_rate), `of ${q.shots.toLocaleString()} shots`)}${kpi("Random guess", pct(q.random_optimal_probability), "chance of picking it blindly")}
      ${kpi("Better than random", `${fmt(q.amplification, 1)}×`, `ideal circuit: ${fmt(q.ideal_amplification, 1)}×`, q.amplification > 1.5 ? "good" : q.amplification >= 1 ? "warn" : "bad")}
      ${kpi("Exact check", sol.is_optimal ? "Best" : "Close", sol.is_optimal ? "matches the exact solver" : "not the exact best", sol.is_optimal ? "good" : "warn")}
      ${kpi("Valid answers", pct(q.valid_rate, 0), "of all shots")}${kpi("Two-qubit gates", c.two_qubit_gates, `depth ${c.depth}`)}</div>
      ${noisy ? `<p class="explain warn">The measured results differ from the ideal circuit by <b>${fmt(q.execution_check.z_score, 1)} standard errors</b>. That is hardware noise, normal for today's quantum processors.</p>` : `<p class="explain">The measured results match the ideal circuit (statistical check passed, z = ${fmt(q.execution_check.z_score, 1)}).</p>`}
      ${q.backend !== "aer_simulator" ? `<button class="btn sm" id="toChip"><svg class="i"><use href="#i-chip"/></svg>Watch it run on ${esc(q.backend_label || "the chip")}</button>` : ""}
      <p class="tiny">${esc(r.distance_source || r.travel_source || "")} · qroute ${esc(r.versions?.qroute || "")}</p>`;
    $("#toChip")?.addEventListener("click", () => { $("#chipSelect").value = q.backend; openView("chip"); });
    $("#trainNote").textContent = `${q.history.length} circuit runs while training (multi-start COBYLA, CVaR objective). Final angles γ = [${q.parameters.gammas.map((x) => fmt(x, 3)).join(", ")}], β = [${q.parameters.betas.map((x) => fmt(x, 3)).join(", ")}].`;
    const L = q.circuit_stats.logical;
    $("#circuitBody").className = ""; $("#circuitBody").innerHTML = `<div class="kpis">${kpi("Qubits", q.encoding.num_qubits, q.encoding.name + " encoding")}${kpi("Two-qubit gates", c.two_qubit_gates, `${L.two_qubit_gates} before compiling`)}${kpi("Depth", c.depth, "after compiling")}${kpi("Physical qubits", q.physical_qubits?.length ? q.physical_qubits.join(", ") : "–", q.physical_qubits?.length ? "on the processor" : "simulator")}</div>
      <div class="row gap"><button class="btn sm" id="qasmDl" ${q.qasm3 ? "" : "disabled"}><svg class="i"><use href="#i-dl"/></svg>OpenQASM 3</button><button class="btn sm" id="jsonDl"><svg class="i"><use href="#i-dl"/></svg>Full report</button></div>
      <pre class="diagram">${esc(q.diagram || "")}</pre>`;
    $("#qasmDl").onclick = () => download("mapiq-circuit.qasm", q.qasm3, "text/plain");
    $("#jsonDl").onclick = () => download(`mapiq-${r.kind}-${r.ledger?.id || "run"}.json`, JSON.stringify(r, null, 2), "application/json");
    compare(r);
    if (!$("#drawer").classList.contains("open")) return;
    await loadChart();
    trainChart(q.history);
    const top = q.top_solutions.slice(0, 10);
    chart("cShots", { type: "bar", data: { labels: top.map((_, i) => `#${i + 1}`), datasets: [
      { label: "measured", data: top.map((t) => t.probability), backgroundColor: top.map((t) => t.optimal ? "#0c9b6a" : "#2f7bff"), borderRadius: 3 },
      { type: "line", label: "random guess", data: top.map(() => 1 / (q.encoding.valid_solutions || 1)), borderColor: "#c47a0a", borderDash: [5, 4], pointRadius: 0, borderWidth: 1.5 }] },
      options: { animation: false, maintainAspectRatio: false, plugins: { legend: { labels: { boxWidth: 10 } }, tooltip: { callbacks: { afterLabel: (cx) => cx.datasetIndex ? "" : solName(r, top[cx.dataIndex].solution) } } },
        scales: { y: { ticks: { callback: (v) => (v * 100).toFixed(0) + "%" } } } } });
    $("#shotTable").innerHTML = `<table class="t"><thead><tr><th>#</th><th>${r.kind === "route" ? "Stop order" : "Stations"}</th><th>Shots</th></tr></thead><tbody>` +
      top.map((t, i) => `<tr class="${t.optimal ? "hl" : ""}"><td class="n">${i + 1}</td><td>${esc(solName(r, t.solution))}</td><td class="n">${pct(t.probability)}</td></tr>`).join("") + "</tbody></table><p class='tiny'>Green: the best answer, confirmed by the exact solver.</p>";
  }
  function compare(r) {
    const b = r.baselines || {}, rows = [];
    if (r.kind === "route") {
      const names = { greedy: "Nearest-stop-first (greedy)", "2opt": "Greedy + 2-opt", exact: "Exact solver (Held-Karp)" };
      for (const [k, v] of Object.entries(b)) rows.push([names[k] || k, `${fmt(v.cost)} km`, v.runtime_ms]);
      if (r.quantum) rows.push([r.quantum.type === "qaoa" ? "QAOA (quantum)" : "Hybrid (quantum + classical)", `${fmt(r.solution.km)} km`, r.quantum.timing_ms?.total, true]);
    } else {
      const names = { greedy: "Greedy", exact: "Exact search" };
      for (const [k, v] of Object.entries(b)) rows.push([names[k] || k, pct(v.coverage), v.runtime_ms]);
      if (r.quantum) rows.push(["QAOA (quantum)", pct(r.solution.coverage), r.quantum.timing_ms?.total, true]);
    }
    $("#compareBody").className = "";
    $("#compareBody").innerHTML = `<table class="t"><thead><tr><th>Method</th><th>Result</th><th>Time</th></tr></thead><tbody>` + rows.map(([n, v, ms, hl]) =>
      `<tr class="${hl ? "hl" : ""}"><td>${esc(n)}</td><td class="n">${v}</td><td class="n">${ms >= 1000 ? fmt(ms / 1000, 1) + " s" : fmt(ms, 1) + " ms"}</td></tr>`).join("") +
      `</tbody></table><p class="tiny">Classical methods are faster at this size. The quantum time includes training on a simulator.</p>`;
  }
  $("#scanBtn").onclick = async () => {
    const lb = S.lastBody; if (!lb || !S.health) return toast("Run directions with 2+ stops, or a coverage plan, first.");
    const body = lb.kind === "place" ? { ...lb, resolution: 44 } : { kind: "route", stops: lb.stops, round_trip: lb.round_trip, transport: lb.transport, distance_matrix: lb.distance_matrix, resolution: 44 };
    $("#scanBtn").disabled = true; $("#scanBtn").textContent = "Scanning…";
    try {
      const j = await post("/api/landscape", body, 90000);
      const cv = $("#heat"); cv.hidden = false; const ctx = cv.getContext("2d"), W = cv.width, H = cv.height, P = { l: 30, b: 22, t: 6, r: 6 };
      const v = j.values, ny = v.length, nx = v[0].length, flat = v.flat(), lo = Math.min(...flat), hi = Math.max(...flat);
      ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, W, H);
      const cw = (W - P.l - P.r) / nx, ch = (H - P.t - P.b) / ny;
      for (let i = 0; i < ny; i++) for (let k = 0; k < nx; k++) { const t = (v[i][k] - lo) / (hi - lo || 1); ctx.fillStyle = `hsl(${175 + 40 * t}, ${70 - 30 * t}%, ${18 + 70 * t}%)`; ctx.fillRect(P.l + k * cw, H - P.b - (i + 1) * ch, cw + .6, ch + .6); }
      const x = P.l + (j.min.gamma / j.gammas.at(-1)) * (W - P.l - P.r), y = H - P.b - (j.min.beta / j.betas.at(-1)) * (H - P.t - P.b);
      ctx.strokeStyle = "#ff5a5f"; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(x, y, 6, 0, 7); ctx.stroke();
      ctx.fillStyle = "#5d6474"; ctx.font = "11px Inter, sans-serif"; ctx.fillText("γ →", W - 28, H - 6); ctx.save(); ctx.translate(11, H / 2); ctx.rotate(-Math.PI / 2); ctx.fillText("β →", 0, 0); ctx.restore();
      $("#heatNote").textContent = `${j.qubits} qubits · lowest point at γ = ${j.min.gamma.toFixed(3)}, β = ${j.min.beta.toFixed(3)} (circled).`;
    } catch (e) { toast("Landscape: " + e.message); }
    finally { $("#scanBtn").disabled = false; $("#scanBtn").textContent = "Scan landscape"; }
  };
  // ================================================================ navigation
  // Two modes:
  //  * Live GPS   - follows your real position (watchPosition), snaps it to the
  //                 route, re-routes automatically when you leave it.
  //  * Simulation - a car driven with simple physics: accelerates, brakes before
  //                 turns, stops at every stop. Real time by default (1x).
  const D = { active: false };
  const CAR_SVG = `<svg viewBox="-20 -24 40 48" aria-hidden="true"><defs>
    <linearGradient id="cb" x1="0" x2="1"><stop offset="0" stop-color="#1446c8"/><stop offset=".5" stop-color="#2f7bff"/><stop offset="1" stop-color="#1446c8"/></linearGradient>
    <linearGradient id="beam" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#fffbe0" stop-opacity=".6"/><stop offset="1" stop-color="#fffbe0" stop-opacity="0"/></linearGradient></defs>
    <path d="M-8 -19 L-24 -78 L24 -78 L8 -19 Z" fill="url(#beam)"/>
    <rect x="-9.5" y="-20" width="19" height="40" rx="7.5" fill="url(#cb)" stroke="#fff" stroke-width="1.2"/>
    <path d="M-7.2 -9 Q0 -13 7.2 -9 L6.2 -3 L-6.2 -3 Z" fill="#0b1630"/>
    <rect x="-6.2" y="-3" width="12.4" height="11" rx="2" fill="#5b95ff"/>
    <path d="M-6.2 9 L6.2 9 L7 13.5 Q0 16 -7 13.5 Z" fill="#0b1630"/>
    <rect x="-8" y="-19.5" width="4" height="2" rx="1" fill="#fef9c3"/><rect x="4" y="-19.5" width="4" height="2" rx="1" fill="#fef9c3"/>
    <rect x="-8.5" y="17.6" width="5" height="1.8" rx=".9" fill="#ef4444"/><rect x="3.5" y="17.6" width="5" height="1.8" rx=".9" fill="#ef4444"/></svg>`;
  const bearing = (a, b) => {
    const r = Math.PI / 180, y = Math.sin((b[0] - a[0]) * r) * Math.cos(b[1] * r);
    const x = Math.cos(a[1] * r) * Math.sin(b[1] * r) - Math.sin(a[1] * r) * Math.cos(b[1] * r) * Math.cos((b[0] - a[0]) * r);
    return (Math.atan2(y, x) / r + 360) % 360;
  };
  const mdist = (a, b) => hav({ lat: a[1], lng: a[0] }, { lat: b[1], lng: b[0] }) * 1000;
  const TURNS = new Set(["left", "right", "sharp left", "sharp right", "uturn"]);

  function buildDrive(route, stops) {
    const P = [], steps = [], stopsAt = []; let d = 0, t = 0;
    route.legs.forEach((leg, li) => {
      for (const s of leg.steps) {
        const c = s.geometry.coordinates;
        const st = { type: s.maneuver.type, modifier: s.maneuver.modifier, name: s.name || s.ref || "", exit: s.maneuver.exit, d0: d, t0: t,
          kmh: s.duration > 0 ? Math.min(110, s.distance / s.duration * 3.6) : 0, stopName: stops[li + 1].name };
        const segs = []; let L = 0;
        for (let i = 1; i < c.length; i++) { const x = mdist(c[i - 1], c[i]); segs.push(x); L += x; }
        if (!P.length) P.push({ c: c[0], d, t });
        let acc = 0;
        for (let i = 1; i < c.length; i++) { acc += segs[i - 1]; P.push({ c: c[i], d: d + acc, t: t + (L > 0 ? acc / L : 1) * s.duration }); }
        d += L; t += s.duration; st.d1 = d; st.t1 = t; steps.push(st);
      }
      stopsAt.push({ d, t, name: stops[li + 1].name, idx: li + 1 });
    });
    return { P, steps, stopsAt, total: { d, t }, stops };
  }
  function atDist(P, d) {   // position, index and route time at distance d along the route
    let lo = 0, hi = P.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (P[m].d <= d) lo = m; else hi = m; }
    const a = P[lo], b = P[hi], f = b.d > a.d ? Math.min(1, Math.max(0, (d - a.d) / (b.d - a.d))) : 0;
    return { i: lo, c: [a.c[0] + (b.c[0] - a.c[0]) * f, a.c[1] + (b.c[1] - a.c[1]) * f], d, t: a.t + (b.t - a.t) * f };
  }
  const ahead = (P, i, d, m) => { for (let k = i + 1; k < P.length; k++) if (P[k].d >= d + m) return P[k].c; return P.at(-1).c; };
  const stepAt = (d) => D.data.steps.find((s) => d < s.d1) || D.data.steps.at(-1);
  const nextStep = (d) => D.data.steps.find((s) => s.d0 > d + 1) || D.data.steps.at(-1);

  D.paintRoute = (force) => {
    if (!D.data || !D.pos) return;
    const now = performance.now(); if (!force && now - (D.lastPaint || 0) < 120) return; D.lastPaint = now;
    const P = D.data.P, i = D.pos.i;
    setSrc("drive-done", [line([...P.slice(0, i + 1).map((p) => p.c), D.pos.c])]);
    setSrc("drive-ahead", [line([D.pos.c, ...P.slice(i + 1).map((p) => p.c)])]);
  };

  // ---------------------------------------------------------------- simulation physics
  function targetSpeed(d) {
    const cur = stepAt(d), nx = nextStep(d), toNext = nx.d0 - d;
    let v = (cur.kmh || 30) / 3.6;                                   // road speed from OSRM (m/s)
    if (TURNS.has(nx.modifier) || nx.type === "roundabout" || nx.type === "rotary") {
      const turnV = (nx.modifier === "uturn" ? 8 : nx.modifier?.startsWith("sharp") ? 14 : 20) / 3.6;
      if (toNext < 90) v = Math.min(v, turnV + (toNext / 90) * (v - turnV));   // brake into the turn
    }
    const stop = D.data.stopsAt.find((s) => s.d > d + 0.5);
    if (stop && stop.d - d < 140) v = Math.min(v, Math.max(1.2, (stop.d - d) * 0.12)); // ease into the stop
    return v;
  }
  function simulate(now, dt) {
    if (D.paused || D.done || (D.arrivedUntil && now < D.arrivedUntil)) { D.v = 0; return; }
    const sdt = dt * D.rate;
    const vt = targetSpeed(D.dist);
    D.v += Math.max(-3.5 * sdt, Math.min(2.2 * sdt, vt - D.v));      // ~2.2 m/s² accel, 3.5 m/s² brake
    const before = D.dist;
    D.dist = Math.min(D.data.total.d, D.dist + Math.max(0, D.v) * sdt);
    const hit = D.data.stopsAt.find((s) => before < s.d && D.dist >= s.d - 0.5);
    if (hit) arrived(hit, now);
  }
  function arrived(hit, now) {
    D.dist = hit.d; D.v = 0; D.arrivedUntil = now + 2500;
    const el = $("#dNext"); el.classList.add("arrived");
    el.innerHTML = `<small>Arrived · stop ${hit.idx} of ${D.data.stopsAt.length}</small>${esc(hit.name)}`;
    if (hit.idx === D.data.stopsAt.length) { D.done = true; toast(`You have arrived · ${(D.data.total.d / 1000).toFixed(1)} km`); }
  }

  // ---------------------------------------------------------------- live GPS
  function snap(lnglat) {   // nearest point on the route near our last position
    const P = D.data.P, from = Math.max(0, (D.pos?.i ?? 0) - 30), to = Math.min(P.length - 1, (D.pos?.i ?? 0) + 600);
    let best = { e: Infinity };
    for (let k = from; k < to; k++) {
      const a = P[k].c, b = P[k + 1].c, kx = Math.cos(a[1] * Math.PI / 180);
      const ax = (b[0] - a[0]) * kx, ay = b[1] - a[1], px = (lnglat[0] - a[0]) * kx, py = lnglat[1] - a[1];
      const f = Math.max(0, Math.min(1, (px * ax + py * ay) / (ax * ax + ay * ay || 1)));
      const c = [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f], e = mdist(c, lnglat);
      if (e < best.e) best = { e, d: P[k].d + (P[k + 1].d - P[k].d) * f };
    }
    return best;
  }
  function onGps(p) {
    if (!D.active || !D.live) return;
    const ll = [p.coords.longitude, p.coords.latitude];
    showMe(p, false);
    const s = snap(ll);
    D.gpsSpeed = Number.isFinite(p.coords.speed) && p.coords.speed !== null ? p.coords.speed : null;
    D.gpsAcc = p.coords.accuracy;
    if (s.e > Math.max(60, (p.coords.accuracy || 0) * 1.5)) {
      D.offRoute = (D.offRoute || 0) + 1;
      if (D.offRoute >= 2 && !D.rerouting) reroute(ll);
      return;
    }
    D.offRoute = 0;
    const before = D.dist; D.dist = Math.max(D.dist, s.d);         // never jump backwards on noise
    const hit = D.data.stopsAt.find((st) => before < st.d && D.dist >= st.d - 25);
    if (hit) arrived(hit, performance.now());
  }
  async function reroute(ll) {
    D.rerouting = true; toast("Off route · finding a new route…", 3000);
    try {
      const passed = D.data.stopsAt.filter((s) => s.d <= D.dist).length;
      const remaining = D.data.stops.slice(passed + 1);
      const start = { lat: ll[1], lng: ll[0], name: "Your location" };
      const r = (await osrmRoute([start, ...remaining], false))[0];
      D.data = buildDrive(r, [start, ...remaining]); D.dist = 0; D.pos = atDist(D.data.P, 0);
      drawTicks(); D.paintRoute(true); toast("New route ready", 2500);
    } catch (e) { toast("Re-routing failed: " + e.message, 4000); }
    finally { D.rerouting = false; }
  }

  // ---------------------------------------------------------------- frame loop + HUD
  function frame(now) {
    if (!D.active) return;
    const dt = Math.min(0.1, (now - (D.last || now)) / 1000); D.last = now;
    if (!D.live) simulate(now, dt);
    D.shown = D.shown === undefined ? D.dist : D.shown + (D.dist - D.shown) * Math.min(1, dt * (D.live ? 3 : 30));
    D.pos = atDist(D.data.P, D.shown);
    const target = bearing(D.pos.c, ahead(D.data.P, D.pos.i, D.pos.d, 35));
    const diff = ((target - D.heading + 540) % 360) - 180;
    D.heading = (D.heading + diff * Math.min(1, dt * 4) + 360) % 360;
    D.car.setLngLat(D.pos.c).setRotation(D.heading);
    if (D.follow) map.jumpTo({ center: D.pos.c, bearing: D.heading, pitch: 64, zoom: 17.2, padding: { top: Math.round(innerHeight * 0.42), bottom: 0, left: 0, right: 0 } });
    D.paintRoute(false);
    if (now - (D.lastHud || 0) > 150) { D.lastHud = now; hud(now); }
    D.raf = requestAnimationFrame(frame);
  }
  function hud(now) {
    const { data, pos } = D, nx = nextStep(pos.d);
    $("#dIcon").innerHTML = arrowSvg(nx);
    $("#dDist").textContent = dist(Math.max(0, nx.d0 - pos.d));
    $("#dRoad").textContent = instruction(nx, nx.stopName);
    const kmh = D.live ? (D.gpsSpeed !== null && D.gpsSpeed !== undefined ? D.gpsSpeed * 3.6 : 0) : D.v * 3.6;
    $("#dSpeed").textContent = Math.round(Math.max(0, kmh));
    const remT = Math.max(0, data.total.t - pos.t), remD = Math.max(0, data.total.d - pos.d);
    $("#dEta").textContent = new Date(Date.now() + remT * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    $("#dRemMin").textContent = Math.ceil(remT / 60); $("#dRemKm").textContent = (remD / 1000).toFixed(1);
    $("#dFill").style.width = `${100 * pos.d / data.total.d}%`;
    $$("#dTrack .tick").forEach((el, i) => el.classList.toggle("done", data.stopsAt[i]?.d <= pos.d + 1));
    if (!D.arrivedUntil || now > D.arrivedUntil) {
      const ns = data.stopsAt.find((s) => s.d > pos.d + 1), el = $("#dNext");
      if (!D.done) { el.classList.remove("arrived"); el.innerHTML = ns ? `<small>Next stop · ${ns.idx} of ${data.stopsAt.length}</small>${esc(ns.name)}` : ""; }
    }
    $("#dLabel").textContent = D.live
      ? `Live GPS · accuracy ${D.gpsAcc ? Math.round(D.gpsAcc) + " m" : "waiting for GPS…"} · ${data.stops.map((s) => s.name).join(" → ")}`
      : `Simulated drive at ${D.rate}× · road speeds from OpenStreetMap · ${data.stops.map((s) => s.name).join(" → ")}`;
  }
  function drawTicks() {
    $$("#dTrack .tick").forEach((t) => t.remove());
    D.data.stopsAt.forEach((s) => $("#dTrack").insertAdjacentHTML("beforeend", `<span class="tick" style="left:${100 * s.d / D.data.total.d}%" title="${esc(s.name)}"></span>`));
  }
  function setLive(on) {
    D.live = on && !!navigator.geolocation;
    $("#dMode").textContent = D.live ? "Live GPS" : "Simulate";
    $("#dMode").classList.toggle("live", D.live);
    $("#dRate").style.display = D.live ? "none" : "";
    if (D.live && !D.watch) D.watch = navigator.geolocation.watchPosition(onGps, () => { toast("GPS unavailable, switching to simulation."); setLive(false); }, { enableHighAccuracy: true, maximumAge: 1000, timeout: 15000 });
    if (!D.live && D.watch) { navigator.geolocation.clearWatch(D.watch); D.watch = null; }
  }
  async function enterDrive() {
    const r = S.routes[S.sel]; if (!r) return;
    $("#navLoad").hidden = false;
    const t0 = performance.now();
    D.data = buildDrive(r, S.ordered);
    add3D();
    await sleep(Math.max(0, 1000 - (performance.now() - t0)));   // short start animation
    $("#navLoad").hidden = true;
    const nearStart = S.me && hav(S.me, { lat: D.data.P[0].c[1], lng: D.data.P[0].c[0] }) < 0.3;
    Object.assign(D, { active: true, dist: 0, shown: undefined, v: 0, rate: 1, paused: false, follow: true, done: false, last: 0, arrivedUntil: 0, offRoute: 0,
      heading: bearing(D.data.P[0].c, D.data.P[Math.min(5, D.data.P.length - 1)].c) });
    const el = document.createElement("div"); el.className = "car"; el.innerHTML = CAR_SVG;
    D.car = new maplibregl.Marker({ element: el, rotationAlignment: "map", pitchAlignment: "map" }).setLngLat(D.data.P[0].c).addTo(map);
    drawTicks();
    $$("#dRate button").forEach((b) => b.classList.toggle("on", +b.dataset.rate === 1));
    $("#dPlay").innerHTML = `<svg class="i"><use href="#i-pause"/></svg>`;
    document.body.classList.add("navigating"); $("#nav").hidden = false; $("#drawer").classList.remove("open");
    setSrc("route", []); setSrc("alts", []); setSrc("ghosts", []);
    setLive(nearStart);
    D.pos = atDist(D.data.P, 0); D.paintRoute(true);
    D.raf = requestAnimationFrame(frame);
  }
  function exitDrive() {
    if (!D.active) return;
    D.active = false; cancelAnimationFrame(D.raf); D.car?.remove(); setLive(false);
    setSrc("drive-done", []); setSrc("drive-ahead", []);
    if (!S.three && map.getLayer("b3d")) map.removeLayer("b3d");
    document.body.classList.remove("navigating"); $("#nav").hidden = true;
    map.setPadding({ top: 0, bottom: 0, left: 0, right: 0 }); map.jumpTo({ pitch: S.three ? 55 : 0, bearing: 0 });
    paintRoutes(); if (S.showGhosts) setSrc("ghosts", S.ghosts);
    if (S.routes[S.sel]) fit(S.routes[S.sel].geometry.coordinates);
  }
  $("#dExit").onclick = exitDrive;
  $("#dPlay").onclick = () => { D.paused = !D.paused; $("#dPlay").innerHTML = `<svg class="i"><use href="#i-${D.paused ? "play" : "pause"}"/></svg>`; };
  $$("#dRate button").forEach((b) => b.onclick = () => { D.rate = +b.dataset.rate; $$("#dRate button").forEach((x) => x.classList.toggle("on", x === b)); });
  $("#dMode").onclick = () => setLive(!D.live);
  $("#dCam").onclick = () => {
    D.follow = !D.follow;
    if (!D.follow) { const bb = new maplibregl.LngLatBounds(); D.data.P.forEach((p) => bb.extend(p.c)); map.setPadding({ top: 0, bottom: 0, left: 0, right: 0 }); map.fitBounds(bb, { padding: { top: 120, bottom: 160, left: 60, right: 60 }, pitch: 40, bearing: 0, duration: 900 }); }
  };
  document.addEventListener("keydown", (e) => {
    if (!D.active) return;
    if (e.key === "Escape") exitDrive();
    if (e.key === " " && !e.target.closest("input")) { e.preventDefault(); $("#dPlay").click(); }
  });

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
    $("#chipTitle").textContent = `${c.label} · ${c.num_qubits} qubits`;
    $("#chipLead").innerHTML = `${c.live ? "Live calibration of this IBM processor" : `Real layout and measured error rates of <b>${esc(c.label)}</b> (${esc(c.name)})`}${c.calibrated ? `, calibrated <b>${esc(c.calibrated.slice(0, 10))}</b>` : ""}. ${c.live ? "" : "Runs here are simulated with this chip's own noise; connect an IBM Quantum account to run on the live chip. "} Native gates <code>${esc(c.basis_gates.join(", "))}</code>. ` +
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

  // ================================================================ run history
  let ledgerRows = [];
  async function loadLedger() {
    try { ledgerRows = (await getJSON(`${API}/api/ledger`, {}, 10000)).runs; renderLedger(); }
    catch { $("#ledgerBody").textContent = "The quantum engine is offline."; }
  }
  function renderLedger() {
    const rows = $("#hwOnly").checked ? ledgerRows.filter((r) => r.device_kind === "ibm") : ledgerRows;
    $("#ledgerBody").innerHTML = rows.length ? `<table class="t"><thead><tr><th>Time (UTC)</th><th>Task</th><th>Ran on</th><th>Qubits</th><th>Result</th><th>Best answer measured</th><th>vs random</th><th>2-qubit gates</th><th>Noise check</th><th>IBM job</th></tr></thead><tbody>` +
      rows.map((r) => `<tr class="${r.device_kind === "ibm" ? "hl" : ""}"><td class="n">${esc(r.time.replace("T", " ").slice(0, 19))}</td><td>${r.kind === "route" ? "Stop order" : "Coverage"} · ${esc(r.size)}</td><td>${esc(chipLabel(String(r.backend)))}${r.device_kind === "chip" ? ' <small class="muted">(chip noise)</small>' : ""}</td><td class="n">${r.qubits ?? "–"}</td>
        <td class="n">${r.unit === "km" ? fmt(r.value) + " km" : pct(r.value)}${r.optimal ? " ✓" : ""}</td><td class="n">${r.optimal_rate !== undefined ? pct(r.optimal_rate) : "–"}</td><td class="n">${r.amplification !== undefined ? fmt(r.amplification, 1) + "×" : "–"}</td>
        <td class="n">${r.two_qubit_gates ?? "–"}</td><td>${r.execution_check === undefined ? "–" : r.execution_check ? "passed" : "noise"}</td><td class="n">${esc(r.ibm_job_id || "–")}</td></tr>`).join("") + "</tbody></table>"
      : `<p class="muted">No runs yet${$("#hwOnly").checked ? " on real hardware" : ""}.</p>`;
  }
  $("#hwOnly").onchange = renderLedger;
  $("#ledgerCsv").onclick = () => {
    const cols = ["time", "kind", "size", "mode", "device_kind", "backend", "qubits", "value", "unit", "optimal", "optimal_rate", "amplification", "two_qubit_gates", "execution_check", "ibm_job_id", "qroute"];
    download("mapiq-run-history.csv", [cols.join(","), ...ledgerRows.map((r) => cols.map((c) => JSON.stringify(r[c] ?? "")).join(","))].join("\n"), "text/csv");
  };

  // ================================================================ views
  function railOn(k) { $$(".rail button").forEach((b) => b.classList.toggle("on", b.dataset.rail === k)); }
  function closeViews() { $$(".view").forEach((el) => { el.hidden = true; }); stopReplay(); }
  function openView(v) { $("#menu").hidden = true; $$(".view").forEach((el) => { el.hidden = el.id !== `view-${v}`; }); railOn(v); if (v === "chip") openChip(); if (v === "ledger") loadLedger(); }
  $$(".rail button").forEach((b) => b.onclick = () => {
    const k = b.dataset.rail;
    if (k === "dirs" || k === "cover") { closeViews(); tab(k); return; }
    if (k === "quantum") { closeViews(); openDrawer(); railOn(k); return; }
    openView(k);
  });
  $$("[data-view]").forEach((b) => b.onclick = () => openView(b.dataset.view));
  $$("[data-close]").forEach((b) => b.onclick = () => { closeViews(); railOn(S.tab); });

  // ================================================================ boot
  try { const last = JSON.parse(localStorage.getItem("mapiq_last") || "null"); if (last?.quantum) { S.drawerRes = last; S.lastBody = null; } } catch { /* ignore */ }
  window.__mapiq = { map, S, D };
  renderWps();
  health(); setInterval(() => { if (!$("#prog").hidden) return; health(); }, 30000);
  locate(true, true);
})();
