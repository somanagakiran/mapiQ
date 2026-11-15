/* Quantum Maps Pro — frontend
 * Talks to backend/app.py:  POST /api/solve -> poll /api/jobs/<id>
 */
(() => {
  "use strict";

  // ------------------------------------------------------------------ config
  const params = new URLSearchParams(location.search);
  const store = {
    get(k, d = null) { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
  };
  const defaultApi = location.protocol.startsWith("http") && !location.hostname.endsWith("github.io")
    ? location.origin : "http://localhost:5000";
  let API = (params.get("api") || store.get("qmp_api") || defaultApi).replace(/\/$/, "");

  const OSRM_PROFILE = { driving: "routed-car", cycling: "routed-bike", walking: "routed-foot" };
  const MAX_STOPS = 30;

  const PRESETS = {
    hyd: { name: "Hyderabad landmarks (6 stops · 5 qubits)", stops: [
      ["Charminar", 17.3616, 78.4747], ["Salar Jung Museum", 17.3713, 78.4804], ["Golconda Fort", 17.3833, 78.4011],
      ["Birla Mandir", 17.4062, 78.4691], ["Hussain Sagar", 17.4239, 78.4738], ["HITEC City", 17.4435, 78.3772]] },
    blr: { name: "Bengaluru deliveries (8 stops · 10 qubits)", stops: [
      ["Warehouse · MG Road", 12.9756, 77.6066], ["Indiranagar", 12.9719, 77.6412], ["Koramangala", 12.9352, 77.6245],
      ["Jayanagar", 12.9250, 77.5938], ["Malleshwaram", 13.0031, 77.5643], ["Hebbal", 13.0358, 77.5970],
      ["Whitefield", 12.9698, 77.7500], ["Electronic City", 12.8452, 77.6602]] },
    nyc: { name: "New York sightseeing (6 stops)", stops: [
      ["Times Square", 40.7580, -73.9855], ["Central Park", 40.7812, -73.9665], ["Empire State Building", 40.7484, -73.9857],
      ["Grand Central", 40.7527, -73.9772], ["Brooklyn Bridge", 40.7061, -73.9969], ["Battery Park", 40.7033, -74.0170]] },
    big: { name: "Hyderabad 14-stop fleet run (hybrid)", stops: [
      ["Depot · Abids", 17.3894, 78.4767], ["Ameerpet", 17.4375, 78.4482], ["Banjara Hills", 17.4156, 78.4347],
      ["Jubilee Hills", 17.4326, 78.4071], ["Madhapur", 17.4483, 78.3915], ["Gachibowli", 17.4401, 78.3489],
      ["Kondapur", 17.4616, 78.3639], ["Kukatpally", 17.4948, 78.3996], ["Begumpet", 17.4448, 78.4664],
      ["Secunderabad", 17.4399, 78.4983], ["Tarnaka", 17.4278, 78.5394], ["Uppal", 17.4058, 78.5591],
      ["Dilsukhnagar", 17.3688, 78.5247], ["Mehdipatnam", 17.3959, 78.4312]] },
  };

  // ------------------------------------------------------------------ helpers
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => [...document.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (x, d = 2) => (x === null || x === undefined || Number.isNaN(x)) ? "–" : Number(x).toFixed(d);
  const pct = (x, d = 1) => (x === null || x === undefined) ? "–" : (x * 100).toFixed(d) + "%";
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  let toastTimer;
  function toast(msg, ms = 3200) {
    const t = $("#toast"); t.textContent = msg; t.classList.add("show");
    clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("show"), ms);
  }
  function haversine(a, b) {
    const R = 6371.0088, r = Math.PI / 180;
    const dp = (b.lat - a.lat) * r, dl = (b.lng - a.lng) * r;
    const h = Math.sin(dp / 2) ** 2 + Math.cos(a.lat * r) * Math.cos(b.lat * r) * Math.sin(dl / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(h)));
  }
  async function fetchJSON(url, opts = {}, timeout = 15000) {
    const ctl = new AbortController(); const id = setTimeout(() => ctl.abort(), timeout);
    try {
      const r = await fetch(url, { ...opts, signal: ctl.signal });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
      return j;
    } finally { clearTimeout(id); }
  }

  // ------------------------------------------------------------------ state
  const state = {
    stops: [], markers: [], routeLine: null, health: null, result: null,
    charts: {}, polling: false, navTimer: null, vehicle: null, routeCoords: [],
    watchId: null, meMarker: null,
  };

  // ------------------------------------------------------------------ theme
  function applyTheme(t) {
    if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
    setTiles(); redrawCharts();
  }
  const isDark = () => {
    const t = document.documentElement.dataset.theme;
    return t ? t === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  };
  $("#themeBtn").onclick = () => { const t = isDark() ? "light" : "dark"; store.set("qmp_theme", t); applyTheme(t); };

  // ------------------------------------------------------------------ map
  const map = L.map("map", { zoomControl: true }).setView([17.405, 78.47], 12);
  let tiles;
  function setTiles() {
    // Standard OpenStreetMap tiles: no API key needed. Dark mode inverts them via CSS.
    if (!tiles) {
      tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      }).addTo(map);
    }
    document.getElementById("map").classList.toggle("map-dark", isDark());
  }
  applyTheme(store.get("qmp_theme"));
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (!document.documentElement.dataset.theme) applyTheme(null); });

  function pinIcon(label, color) {
    return L.divIcon({ className: "", iconSize: [28, 28], iconAnchor: [14, 28],
      html: `<div class="marker-pin" style="background:${color}"><span>${esc(label)}</span></div>` });
  }
  map.on("click", (e) => addStop({ lat: e.latlng.lat, lng: e.latlng.lng, name: null }, true));

  // ------------------------------------------------------------------ stops
  function roleColor(i, n) {
    const rt = $("#roundTrip").checked;
    if (i === 0) return css("--good");
    if (!rt && i === n - 1) return css("--bad");
    return css("--accent-2");
  }
  async function reverseName(s) {
    try {
      const j = await fetchJSON(`https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=17&lat=${s.lat}&lon=${s.lng}`, {}, 8000);
      const a = j.address || {};
      s.name = j.name || a.road || a.neighbourhood || a.suburb || (j.display_name || "").split(",")[0] || s.name;
    } catch { /* keep coordinate name */ }
    renderStops();
  }
  function addStop(s, reverse = false) {
    if (state.stops.length >= MAX_STOPS) { toast(`Maximum ${MAX_STOPS} stops`); return; }
    s.name = s.name || `${s.lat.toFixed(4)}, ${s.lng.toFixed(4)}`;
    state.stops.push(s);
    clearRoute();
    renderStops();
    if (reverse) reverseName(s);
  }
  function removeStop(i) { state.stops.splice(i, 1); clearRoute(); renderStops(); }
  function moveStop(i, d) {
    const j = i + d; if (j < 0 || j >= state.stops.length) return;
    [state.stops[i], state.stops[j]] = [state.stops[j], state.stops[i]]; clearRoute(); renderStops();
  }
  function renderStops() {
    const n = state.stops.length, rt = $("#roundTrip").checked;
    state.markers.forEach((m) => map.removeLayer(m));
    state.markers = state.stops.map((s, i) => {
      const m = L.marker([s.lat, s.lng], { draggable: true, icon: pinIcon(i === 0 ? "S" : (!rt && i === n - 1 ? "E" : i), roleColor(i, n)) })
        .addTo(map).bindTooltip(esc(s.name));
      m.on("dragend", (e) => { const p = e.target.getLatLng(); s.lat = p.lat; s.lng = p.lng; clearRoute(); reverseName(s); });
      return m;
    });
    $("#stopList").innerHTML = state.stops.map((s, i) => {
      const role = i === 0 ? "start" : (!rt && i === n - 1 ? "end" : "");
      return `<li class="${role}"><span class="num">${i === 0 ? "S" : (role === "end" ? "E" : i)}</span>
        <span class="nm" title="${esc(s.name)}">${esc(s.name)}</span>${role ? `<span class="role">${role}</span>` : ""}
        <button data-up="${i}" title="Move up" aria-label="Move up">↑</button><button data-down="${i}" title="Move down" aria-label="Move down">↓</button>
        <button data-del="${i}" title="Remove" aria-label="Remove">✕</button></li>`;
    }).join("");
    $("#stopCount").textContent = `${n} / ${MAX_STOPS}`;
    const free = Math.max(0, n - (rt ? 1 : 2));
    const ok = n >= (rt ? 3 : 2);
    $("#solveBtn").disabled = !ok || state.polling;
    $("#solveHint").textContent = ok ? hintFor(free) : (rt ? "Round trip needs at least 3 stops" : "Add at least 2 stops");
  }
  function hintFor(free) {
    if (free < 2) return "Only one possible order — nothing to optimise quantumly";
    const fact = [1, 1, 2, 6, 24, 120, 720, 5040][free];
    if (free <= 7) return `${free} stops to order · ${fact.toLocaleString()} routes · ${Math.ceil(Math.log2(fact))} qubits (compact)`;
    return `${free} stops to order · hybrid Q-LNS with ≤ 7-qubit circuits`;
  }
  $("#stopList").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.del) removeStop(+b.dataset.del);
    if (b.dataset.up) moveStop(+b.dataset.up, -1);
    if (b.dataset.down) moveStop(+b.dataset.down, 1);
  };
  $("#roundTrip").onchange = () => { clearRoute(); renderStops(); };
  $("#clearBtn").onclick = () => { state.stops = []; clearRoute(); renderStops(); resetLab(); };

  for (const [k, p] of Object.entries(PRESETS)) $("#presetSelect").insertAdjacentHTML("beforeend", `<option value="${k}">${esc(p.name)}</option>`);
  $("#presetSelect").onchange = (e) => {
    const p = PRESETS[e.target.value]; if (!p) return;
    state.stops = p.stops.map(([name, lat, lng]) => ({ name, lat, lng }));
    clearRoute(); renderStops(); resetLab();
    map.fitBounds(L.latLngBounds(state.stops.map((s) => [s.lat, s.lng])), { padding: [40, 40] });
    e.target.value = "";
  };

  // search (Nominatim)
  let searchTimer;
  $("#searchInput").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    const q = e.target.value.trim();
    if (q.length < 3) { $("#searchResults").classList.remove("open"); return; }
    searchTimer = setTimeout(async () => {
      try {
        const c = map.getCenter();
        const res = await fetchJSON(`https://nominatim.openstreetmap.org/search?format=jsonv2&limit=6&q=${encodeURIComponent(q)}&viewbox=${c.lng - 1},${c.lat + 1},${c.lng + 1},${c.lat - 1}`, {}, 8000);
        $("#searchResults").innerHTML = res.length ? res.map((r, i) => `<button data-i="${i}"><b>${esc(r.name || r.display_name.split(",")[0])}</b><small>${esc(r.display_name)}</small></button>`).join("")
          : `<button disabled>No results</button>`;
        $("#searchResults").classList.add("open");
        $("#searchResults").onclick = (ev) => {
          const b = ev.target.closest("button[data-i]"); if (!b) return;
          const r = res[+b.dataset.i];
          addStop({ lat: +r.lat, lng: +r.lon, name: r.name || r.display_name.split(",")[0] });
          map.setView([+r.lat, +r.lon], Math.max(map.getZoom(), 13));
          $("#searchResults").classList.remove("open"); $("#searchInput").value = "";
        };
      } catch { toast("Search unavailable"); }
    }, 350);
  });
  document.addEventListener("click", (e) => { if (!e.target.closest(".search")) $("#searchResults").classList.remove("open"); });

  // my location
  $("#locateBtn").onclick = () => {
    if (!navigator.geolocation) return toast("Geolocation not supported");
    navigator.geolocation.getCurrentPosition((p) => {
      const s = { lat: p.coords.latitude, lng: p.coords.longitude, name: "My location" };
      state.stops.unshift(s); clearRoute(); renderStops(); map.setView([s.lat, s.lng], 14);
    }, (err) => toast("Location error: " + err.message), { enableHighAccuracy: true, timeout: 10000 });
  };

  // nearby (Overpass)
  $$("[data-nearby]").forEach((b) => b.onclick = async () => {
    const tag = b.dataset.nearby, c = map.getCenter();
    toast(`Searching nearby ${tag.replace("_", " ")}…`);
    const q = `[out:json][timeout:15];node["amenity"="${tag}"](around:2500,${c.lat},${c.lng});out 6;`;
    try {
      const j = await fetchJSON("https://overpass-api.de/api/interpreter", { method: "POST", body: q }, 20000);
      const els = (j.elements || []).slice(0, 4);
      if (!els.length) return toast("Nothing found nearby — zoom/pan the map first");
      els.forEach((el) => addStop({ lat: el.lat, lng: el.lon, name: el.tags?.name || tag.replace("_", " ") }));
      toast(`Added ${els.length} ${tag.replace("_", " ")} stops`);
    } catch { toast("Overpass API unavailable"); }
  });

  // ------------------------------------------------------------------ backend
  async function checkHealth() {
    const pill = $("#backendPill");
    try {
      const h = await fetchJSON(`${API}/api/health`, {}, 6000);
      state.health = h;
      pill.className = "pill pill-ok";
      pill.textContent = `Qiskit ${h.qiskit} · online`;
      pill.title = `Aer ${h.qiskit_aer} · runtime ${h.qiskit_ibm_runtime || "not installed"}`;
      const devSel = $("#device");
      for (const opt of devSel.options) {
        const d = h.devices[opt.value];
        opt.disabled = !d?.available;
        if (opt.value === "ibm" && !d?.available) opt.textContent = "Real IBM Quantum hardware (set QISKIT_IBM_TOKEN)";
      }
      $("#fakeBackend").innerHTML = (h.devices.noisy.backends || []).map((b) => `<option>${esc(b)}</option>`).join("");
      $("#offlineBanner").hidden = true;
    } catch {
      state.health = null;
      pill.className = "pill pill-bad"; pill.textContent = "backend offline";
      pill.title = `Could not reach ${API}. Start it with: python backend/app.py`;
    }
  }
  $("#device").onchange = () => { $("#fakeField").hidden = $("#device").value !== "noisy"; };

  // settings
  $("#settingsBtn").onclick = () => { $("#apiInput").value = API; $("#settingsDlg").showModal(); };
  $("#saveSettings").onclick = () => {
    const v = $("#apiInput").value.trim().replace(/\/$/, "");
    if (v) { API = v; store.set("qmp_api", v); checkHealth(); }
  };

  // ------------------------------------------------------------------ distances
  async function roadMatrix(stops, transport) {
    const coords = stops.map((s) => `${s.lng.toFixed(6)},${s.lat.toFixed(6)}`).join(";");
    const url = `https://routing.openstreetmap.de/${OSRM_PROFILE[transport]}/table/v1/driving/${coords}?annotations=distance`;
    const j = await fetchJSON(url, {}, 15000);
    if (j.code !== "Ok" || !j.distances) throw new Error("OSRM table failed");
    const n = stops.length;
    const D = j.distances.map((row) => row.map((m) => (m === null ? NaN : m / 1000)));
    // symmetrise (average both directions) so 2-opt and the QUBO see one cost per edge
    for (let i = 0; i < n; i++) for (let k = i + 1; k < n; k++) {
      let v = (D[i][k] + D[k][i]) / 2;
      if (!Number.isFinite(v)) v = haversine(stops[i], stops[k]) * 1.3;
      D[i][k] = D[k][i] = v;
    }
    for (let i = 0; i < n; i++) D[i][i] = 0;
    return D;
  }
  async function roadGeometry(points, transport) {
    const coords = points.map((s) => `${s.lng.toFixed(6)},${s.lat.toFixed(6)}`).join(";");
    const url = `https://routing.openstreetmap.de/${OSRM_PROFILE[transport]}/route/v1/driving/${coords}?overview=full&geometries=geojson`;
    const j = await fetchJSON(url, {}, 15000);
    const g = j?.routes?.[0]?.geometry?.coordinates;
    if (!g) throw new Error("no geometry");
    return g.map(([lng, lat]) => [lat, lng]);
  }

  // ------------------------------------------------------------------ solve
  function request(D) {
    const transport = document.querySelector('input[name="transport"]:checked').value;
    const body = {
      locations: state.stops.map((s) => ({ lat: s.lat, lng: s.lng, name: s.name })),
      round_trip: $("#roundTrip").checked, transport, traffic: $("#traffic").checked,
      solver: $("#solver").value, device: $("#device").value,
      qaoa: {
        encoding: $("#encoding").value, reps: +$("#reps").value, shots: +$("#shots").value,
        objective: $("#objective").value, cvar_alpha: +$("#alpha").value,
        restarts: +$("#restarts").value, maxiter: +$("#maxiter").value,
      },
      hybrid: { window: 4, classical_moves: $("#hybridClassical").checked },
    };
    if ($("#device").value === "noisy") body.backend_name = $("#fakeBackend").value;
    if (D) { body.distance_matrix = D; body.distance_source = `OSRM road network (${transport})`; }
    return body;
  }

  function showProgress(stage, detail = "") {
    $("#progress").hidden = false; $("#progStage").textContent = stage; $("#progDetail").textContent = detail;
  }
  const hideProgress = () => { $("#progress").hidden = true; };

  const STAGES = {
    queued: "Queued", baselines: "Running classical baselines", connecting: "Connecting to device",
    encoding: "Encoding route into qubits", optimising: "Training QAOA angles", compiling: "Transpiling circuit",
    executing: "Executing on quantum device", hybrid: "Hybrid Q-LNS sweep", queued_on_hardware: "Queued on IBM Quantum",
  };

  async function solve() {
    if (state.polling) return;
    stopNav();
    const transport = document.querySelector('input[name="transport"]:checked').value;
    state.polling = true; renderStops();
    resetLab(true);
    try {
      let D = null;
      if ($("#roadDist").checked) {
        showProgress("Fetching road distances", "OSRM table service");
        try { D = await roadMatrix(state.stops, transport); }
        catch { toast("Road distances unavailable — using great-circle estimate"); }
      }
      if (!state.health) await checkHealth();
      if (!state.health) { await offlineSolve(D); return; }

      showProgress("Submitting job");
      const { job_id } = await fetchJSON(`${API}/api/solve`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(request(D)),
      });
      const t0 = performance.now();
      for (;;) {
        await sleep(400);
        const j = await fetchJSON(`${API}/api/jobs/${job_id}`, {}, 10000);
        const p = j.progress || {};
        const secs = ((performance.now() - t0) / 1000).toFixed(0);
        let detail = `${secs}s`;
        if (p.evaluations) detail += ` · ${p.evaluations} circuit evaluations · best ⟨E⟩ ${fmt(p.best_energy, 3)}`;
        if (p.qubits) detail += ` · ${p.qubits} qubits`;
        if (p.stage === "hybrid") detail += ` · sweep ${p.sweep} (blocks of ${p.block_size}) · window ${p.windows_done} · ${fmt(p.current_cost_km)} km`;
        if (p.ibm_job_id) detail += ` · job ${p.ibm_job_id}`;
        if (p.device) detail += ` · ${p.device}`;
        showProgress(STAGES[p.stage] || p.stage || "Working…", detail);
        if (p.history) liveConvergence(p.history);
        if (j.status === "done") { await render(j.result); break; }
        if (j.status === "error") throw new Error(j.error);
      }
    } catch (e) {
      toast("Solve failed: " + e.message, 6000);
    } finally {
      state.polling = false; hideProgress(); renderStops();
    }
  }
  $("#solveBtn").onclick = solve;

  // Fallback when no backend: honest classical result, computed here.
  async function offlineSolve(D) {
    const n = state.stops.length, rt = $("#roundTrip").checked;
    if (!D) D = state.stops.map((a) => state.stops.map((b) => haversine(a, b) * 1.3));
    const end = rt ? 0 : n - 1;
    const free = [...Array(n).keys()].filter((i) => i !== 0 && i !== end);
    let route = [0], rem = new Set(free);
    while (rem.size) { const c = route.at(-1); const nx = [...rem].reduce((a, b) => (D[c][b] < D[c][a] ? b : a)); route.push(nx); rem.delete(nx); }
    route.push(end);
    const cost = (r) => r.slice(1).reduce((s, v, i) => s + D[r[i]][v], 0);
    for (let improved = true; improved;) {
      improved = false;
      for (let i = 1; i < route.length - 2; i++) for (let k = i + 1; k < route.length - 1; k++) {
        const d = D[route[i - 1]][route[k]] + D[route[i]][route[k + 1]] - D[route[i - 1]][route[i]] - D[route[k]][route[k + 1]];
        if (d < -1e-12) { route.splice(i, k - i + 1, ...route.slice(i, k + 1).reverse()); improved = true; }
      }
    }
    const km = cost(route);
    $("#offlineBanner").hidden = false;
    await render({
      offline: true, solver: "classical (browser)",
      problem: { stops: n, free_stops: free.length, round_trip: rt, distance_source: "browser" },
      locations: state.stops, solution: { route, cost_km: km, minutes: km / 40 * 60, names: route.map((i) => state.stops[i].name) },
      quantum: null, benchmark: {}, comparison: {},
    });
  }

  // ------------------------------------------------------------------ render
  async function render(res) {
    state.result = res;
    const sol = res.solution, q = res.quantum;
    const transport = document.querySelector('input[name="transport"]:checked').value;
    // markers in visiting order
    const order = sol.route;
    const pts = order.map((i) => res.locations[i]);
    state.markers.forEach((m) => map.removeLayer(m));
    const seen = new Set();
    state.markers = order.filter((i) => !seen.has(i) && seen.add(i)).map((i, pos) => {
      const s = res.locations[i];
      const label = pos === 0 ? "S" : String(pos);
      const color = pos === 0 ? css("--good") : (!res.problem.round_trip && i === order.at(-1) ? css("--bad") : css("--accent"));
      return L.marker([s.lat, s.lng], { icon: pinIcon(label, color) }).addTo(map).bindTooltip(`${pos}. ${esc(s.name)}`);
    });
    // geometry
    if (state.routeLine) map.removeLayer(state.routeLine);
    let coords = pts.map((s) => [s.lat, s.lng]), dashed = true;
    try { coords = await roadGeometry(pts, transport); dashed = false; } catch { /* straight lines */ }
    state.routeCoords = coords;
    state.routeLine = L.polyline(coords, { color: css("--accent"), weight: 5, opacity: .9, dashArray: dashed ? "8 8" : null }).addTo(map);
    map.fitBounds(state.routeLine.getBounds(), { padding: [50, 50] });

    // route card
    $("#routeCard").hidden = false;
    $("#rcKm").textContent = fmt(sol.cost_km, 2);
    $("#rcMin").textContent = fmt(sol.minutes, 0);
    const badge = $("#rcBadge");
    if (res.offline) { badge.textContent = "classical (offline)"; badge.className = "badge warn"; }
    else if (sol.is_optimal) { badge.textContent = "✓ proven optimal"; badge.className = "badge good"; }
    else if (sol.optimal_cost_km) { badge.textContent = `+${fmt((sol.cost_km / sol.optimal_cost_km - 1) * 100, 1)}% vs optimum`; badge.className = "badge warn"; }
    else { badge.textContent = res.solver; badge.className = "badge"; }
    $("#rcSub").textContent = `${solverLabel(res)} · ${res.problem.distance_source || ""}`;

    renderOverview(res);
    renderConvergence(q);
    renderMeasurements(q);
    renderCircuit(q);
    renderBench(res);
  }

  function solverLabel(res) {
    const q = res.quantum;
    if (!q) return res.solver === "classical" ? "Exact classical (Held-Karp)" : res.solver;
    if (q.solver === "qaoa") return `QAOA p=${q.config.reps} · ${q.num_qubits} qubits · ${q.device?.name}`;
    return `Hybrid Q-LNS · ${q.qaoa_calls} QAOA circuits ≤ ${q.max_qubits_per_circuit} qubits · ${q.device?.name}`;
  }

  function kpi(label, value, sub = "", cls = "") {
    return `<div class="kpi ${cls}"><div class="l">${esc(label)}</div><div class="v">${value}</div><div class="s">${sub}</div></div>`;
  }

  function renderOverview(res) {
    $("#overviewEmpty").hidden = true;
    const k = $("#kpis"); k.hidden = false;
    const sol = res.solution, q = res.quantum, notes = [];
    let html = kpi("Distance", `${fmt(sol.cost_km)} km`, `${fmt(sol.minutes, 0)} min`) +
      kpi("Optimality", sol.is_optimal ? "Optimal" : (sol.optimal_cost_km ? `+${fmt((sol.cost_km / sol.optimal_cost_km - 1) * 100, 1)}%` : "n/a"),
        sol.optimal_cost_km ? `exact = ${fmt(sol.optimal_cost_km)} km` : "too large for exact", sol.is_optimal ? "good" : "warn") +
      kpi("Search space", (res.problem.valid_routes ?? 0).toLocaleString(), `${res.problem.free_stops} stops to order`);
    if (q?.solver === "qaoa") {
      const amp = q.amplification;
      html += kpi("Qubits", q.num_qubits, `${q.encoding.name} encoding · p=${q.config.reps}`) +
        kpi("P(optimal) · ideal", pct(q.ideal.optimal_probability), `random: ${pct(q.baseline.optimal_probability)}`) +
        kpi("Amplification", amp ? `${fmt(amp, 1)}×` : "–", `measured vs random · ideal ${fmt(q.ideal_amplification, 1)}×`, amp > 1.5 ? "good" : amp >= 1 ? "warn" : "bad") +
        kpi("Optimal shots", pct(q.optimal_rate), `${q.device.shots} shots on ${esc(q.device.name)}`) +
        kpi("Valid shots", pct(q.feasible_rate), q.encoding.name === "compact" ? "every state is a route" : "permutation constraints") +
        kpi("Execution check", q.execution_check.consistent ? "Pass" : "Noise", `z = ${fmt(q.execution_check.z_score, 1)}`, q.execution_check.consistent ? "good" : "warn") +
        kpi("2-qubit gates", q.circuit.compiled.two_qubit_gates, `depth ${q.circuit.compiled.depth} compiled`);
      notes.push(`QAOA sampled the optimal route in <b>${pct(q.optimal_rate)}</b> of shots, against <b>${pct(q.baseline.optimal_probability)}</b> for a random valid route.`);
      if (!q.execution_check.consistent) notes.push(`<span class="warn-t">The measured energy differs from the ideal state by ${fmt(q.execution_check.z_score, 1)}σ. This is device noise / decoherence on ${esc(q.device.name)}, as expected on today's hardware.</span>`);
      if (q.route_source === "marginal_decoding") notes.push("The route was recovered by marginal (Hungarian) decoding over all shots.");
      if (q.device.job_id) notes.push(`IBM Quantum job id: <code>${esc(q.device.job_id)}</code>`);
    } else if (q?.solver === "hybrid") {
      html += kpi("QAOA circuits", q.qaoa_calls, `≤ ${q.max_qubits_per_circuit} qubits each`) +
        kpi("Quantum gain", `${fmt(q.gain.quantum_km)} km`, "saved by QAOA moves", q.gain.quantum_km > 0 ? "good" : "") +
        kpi("Classical gain", `${fmt(q.gain.classical_km)} km`, q.classical_moves ? "saved by 2-opt" : "2-opt disabled") +
        kpi("Window success", pct(q.qaoa_window_success_rate, 0), "QAOA found window optimum") +
        kpi("vs greedy", `−${fmt(q.improvement_pct, 1)}%`, `from ${fmt(q.initial_route_cost_km)} km`);
      notes.push(`Hybrid Q-LNS cut the greedy route by <b>${fmt(q.improvement_pct, 1)}%</b>. QAOA block re-orderings saved <b>${fmt(q.gain.quantum_km)} km</b>${q.classical_moves ? ` and 2-opt saved ${fmt(q.gain.classical_km)} km` : ""}.`);
    }
    const two = res.comparison?.["2opt"];
    if (two && q) notes.push(`For comparison, classical 2-opt finds ${fmt(two.cost_km)} km in ${fmt(two.runtime_ms, 1)} ms. At these sizes classical methods are faster, which is expected.`);
    if (res.offline) notes.push("The backend is offline, so the browser ran a nearest-neighbour + 2-opt heuristic. No quantum computation was performed.");
    k.innerHTML = html;
    $("#overviewNotes").innerHTML = notes.map((n) => `<div class="note">${n}</div>`).join("") +
      `<div class="row gap-s"><button class="btn ghost sm" id="dlJson">⬇ Download full report (JSON)</button></div>`;
    $("#dlJson").onclick = () => download("quantum-route-report.json", JSON.stringify(res, null, 2), "application/json");
  }

  // ------------------------------------------------------------------ charts
  function chartDefaults() {
    Chart.defaults.color = css("--muted");
    Chart.defaults.borderColor = css("--chart-grid");
    Chart.defaults.font.family = "Inter, system-ui, sans-serif";
  }
  function makeChart(id, cfg) {
    chartDefaults();
    if (state.charts[id]) state.charts[id].destroy();
    state.charts[id] = new Chart(document.getElementById(id), cfg);
    return state.charts[id];
  }
  function redrawCharts() {
    if (!window.Chart || !state.result) return;
    const q = state.result.quantum;
    renderConvergence(q); renderMeasurements(q); renderBench(state.result);
  }
  function convCfg(hist) {
    let best = Infinity;
    const bestArr = hist.map((v) => (best = Math.min(best, v)));
    return {
      type: "line",
      data: { labels: hist.map((_, i) => i + 1), datasets: [
        { label: "objective per evaluation", data: hist, borderColor: css("--accent-2"), borderWidth: 1, pointRadius: 0, tension: 0 },
        { label: "best so far", data: bestArr, borderColor: css("--accent"), borderWidth: 2.5, pointRadius: 0 },
      ] },
      options: { animation: false, maintainAspectRatio: false, interaction: { mode: "index", intersect: false },
        scales: { x: { title: { display: true, text: "circuit evaluation" }, ticks: { maxTicksLimit: 10 } },
                  y: { title: { display: true, text: "CVaR / ⟨H⟩ (normalised)" } } } },
    };
  }
  let liveThrottle = 0;
  function liveConvergence(hist) {
    if (performance.now() - liveThrottle < 500 || !hist.length) return;
    liveThrottle = performance.now();
    makeChart("convChart", convCfg(hist));
  }
  function renderConvergence(q) {
    if (!q || q.solver !== "qaoa") { $("#convNote").textContent = q ? "Hybrid runs train many small circuits. See the Benchmark tab for the cost trace." : ""; return; }
    makeChart("convChart", convCfg(q.convergence));
    $("#convNote").innerHTML = `${q.convergence.length} evaluations over ${q.restarts.length} COBYLA starts (first start = linear-ramp schedule). ` +
      `Optimal angles γ = [${q.parameters.gammas.map((x) => fmt(x, 3)).join(", ")}], β = [${q.parameters.betas.map((x) => fmt(x, 3)).join(", ")}].`;
  }
  function renderMeasurements(q) {
    if (!q || q.solver !== "qaoa") { $("#measTable").innerHTML = q ? `<p class="muted">Per-window results are in the Benchmark tab.</p>` : ""; return; }
    const names = state.result.locations.map((l) => l.name);
    const tr = q.top_routes;
    makeChart("measChart", {
      type: "bar",
      data: { labels: tr.map((r, i) => `#${i + 1} · ${fmt(r.cost_km, 1)} km`), datasets: [{
        label: "measured probability", data: tr.map((r) => r.probability),
        backgroundColor: tr.map((r) => r.optimal ? css("--good") : css("--accent")), borderRadius: 4 }, {
        type: "line", label: "any one route, picked at random", data: tr.map(() => 1 / state.result.problem.valid_routes),
        borderColor: css("--warn"), borderDash: [6, 4], pointRadius: 0, borderWidth: 2 }] },
      options: { animation: false, maintainAspectRatio: false,
        plugins: { tooltip: { callbacks: { afterLabel: (c) => c.datasetIndex ? "" : tr[c.dataIndex].route.map((i) => names[i]).join(" → ") } } },
        scales: { y: { ticks: { callback: (v) => (v * 100).toFixed(0) + "%" } } } },
    });
    $("#measTable").innerHTML = `<div class="tbl-wrap"><table class="data"><thead><tr><th>Bitstring (q${q.num_qubits - 1}…q0)</th><th>P</th><th>Route</th><th>km</th></tr></thead><tbody>` +
      q.top_measurements.slice(0, 10).map((m) => `<tr class="${m.optimal ? "hl" : ""}"><td class="mono">${m.bitstring}</td><td>${pct(m.probability)}</td>
        <td>${m.route ? esc(m.route.map((i) => names[i]).join(" → ")) : '<span class="muted">invalid</span>'}</td><td>${fmt(m.cost_km)}</td></tr>`).join("") +
      `</tbody></table></div>`;
  }
  function renderCircuit(q) {
    if (!q || q.solver !== "qaoa") { $("#circuitStats").innerHTML = ""; $("#circuitDiagram").textContent = q ? "Hybrid mode builds a fresh small circuit per window." : "Run QAOA to see the circuit."; return; }
    const L_ = q.circuit.logical, C = q.circuit.compiled;
    $("#circuitStats").innerHTML = kpi("Qubits", q.num_qubits, `${C.active_qubits} active after layout`) +
      kpi("Logical depth", L_.depth, `${L_.two_qubit_gates} two-qubit gates`) +
      kpi("Compiled depth", C.depth, `${C.two_qubit_gates} two-qubit gates`) +
      kpi("Target", esc(q.device.name), q.device.processor_qubits ? `${q.device.processor_qubits}-qubit processor` : "rz · sx · x · cx basis") +
      kpi("Gate scaling", q.encoding.name, esc(q.encoding.gate_scaling));
    $("#circuitDiagram").textContent = q.circuit.diagram ? `One QAOA layer (high-level gates):\n\n${q.circuit.diagram}` : "Diagram too large to display.";
    const has = !!q.circuit.qasm3;
    $("#qasmBtn").disabled = $("#copyQasmBtn").disabled = !has;
    $("#qasmBtn").onclick = () => download("qaoa_route.qasm", q.circuit.qasm3, "text/plain");
    $("#copyQasmBtn").onclick = () => navigator.clipboard.writeText(q.circuit.qasm3).then(() => toast("OpenQASM copied"));
  }
  function renderBench(res) {
    const rows = [];
    const label = { greedy: "Greedy nearest-neighbour", "2opt": "Greedy + 2-opt", exact: "Exact (Held-Karp DP)" };
    for (const [k, b] of Object.entries(res.benchmark || {})) rows.push({ name: label[k] || k, km: b.cost_km, ms: b.runtime_ms });
    if (res.quantum) rows.push({ name: res.quantum.solver === "qaoa" ? `QAOA (${res.quantum.device.name})` : `Hybrid Q-LNS (${res.quantum.device.name})`, km: res.solution.cost_km, ms: res.quantum.timing_ms.total, q: true });
    const opt = res.solution.optimal_cost_km;
    $("#benchTable").innerHTML = rows.length ? `<div class="tbl-wrap"><table class="data"><thead><tr><th>Method</th><th>Route km</th><th>Gap to optimum</th><th>Runtime</th></tr></thead><tbody>` +
      rows.map((r) => `<tr class="${r.q ? "hl" : ""}"><td>${r.q ? "⚛ " : ""}${esc(r.name)}</td><td>${fmt(r.km)}</td><td>${opt ? (r.km <= opt + 1e-9 ? "optimal" : "+" + fmt((r.km / opt - 1) * 100, 1) + "%") : "–"}</td><td>${r.ms >= 1000 ? fmt(r.ms / 1000, 1) + " s" : fmt(r.ms, 1) + " ms"}</td></tr>`).join("") +
      `</tbody></table></div><p class="muted xs">Quantum runtime includes the variational training loop on a classical simulator and circuit execution.</p>` : "";
    const q = res.quantum;
    if (q?.solver === "hybrid") {
      $("#traceBox").hidden = false;
      const colors = { greedy: css("--muted"), "2-opt": css("--warn"), QAOA: css("--good") };
      makeChart("traceChart", {
        type: "line",
        data: { labels: q.trace.map((_, i) => i), datasets: [{ label: "route km", data: q.trace.map((t) => t.cost_km), stepped: true,
          borderColor: css("--accent"), pointBackgroundColor: q.trace.map((t) => colors[t.by]), pointRadius: 5 }] },
        options: { animation: false, maintainAspectRatio: false, plugins: { tooltip: { callbacks: { afterLabel: (c) => "move: " + q.trace[c.dataIndex].by } } },
          scales: { x: { title: { display: true, text: "accepted move" } }, y: { title: { display: true, text: "km" } } } },
      });
      $("#windowTable").innerHTML = `<div class="tbl-wrap"><table class="data"><thead><tr><th>Sweep</th><th>Block</th><th>Qubits</th><th>Before</th><th>QAOA</th><th>Window optimum</th><th>P(opt)</th><th></th></tr></thead><tbody>` +
        q.windows.map((w) => `<tr class="${w.accepted ? "hl" : ""}"><td>${w.sweep}</td><td>${w.block_size}</td><td>${w.qubits}</td><td>${fmt(w.before_km)}</td><td>${fmt(w.after_km)}</td><td>${fmt(w.window_optimum_km)}</td><td>${pct(w.optimal_rate, 0)}</td><td>${w.accepted ? "✓ improved" : (w.qaoa_found_optimum ? "already optimal" : "")}</td></tr>`).join("") +
        `</tbody></table></div>`;
    } else { $("#traceBox").hidden = true; $("#windowTable").innerHTML = ""; }
  }

  // landscape heatmap
  $("#landscapeBtn").onclick = async () => {
    if (state.stops.length < 3) return toast("Add at least 3 stops");
    if (!state.health) return toast("Landscape needs the backend");
    $("#landscapeBtn").disabled = true; $("#landscapeBtn").textContent = "Scanning…";
    try {
      const body = request(null); body.resolution = 48;
      const j = await fetchJSON(`${API}/api/landscape`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }, 60000);
      drawHeat(j);
    } catch (e) { toast("Landscape failed: " + e.message); }
    finally { $("#landscapeBtn").disabled = false; $("#landscapeBtn").textContent = "Scan landscape"; }
  };
  function drawHeat(j) {
    const cv = $("#heatmap"), ctx = cv.getContext("2d");
    const W = cv.width, H = cv.height, pad = { l: 44, b: 34, t: 10, r: 12 };
    const vals = j.values, ny = vals.length, nx = vals[0].length;
    const flat = vals.flat(), lo = Math.min(...flat), hi = Math.max(...flat);
    ctx.fillStyle = css("--surface"); ctx.fillRect(0, 0, W, H);
    const cw = (W - pad.l - pad.r) / nx, ch = (H - pad.t - pad.b) / ny;
    for (let i = 0; i < ny; i++) for (let k = 0; k < nx; k++) {
      const t = (vals[i][k] - lo) / (hi - lo || 1);
      // dark violet (good) -> cyan -> pale (bad)
      const r = Math.round(30 + 200 * t), g = Math.round(20 + 210 * t ** 0.8), b = Math.round(90 + 150 * (1 - Math.abs(t - .4)));
      ctx.fillStyle = `rgb(${r},${g},${b})`;
      ctx.fillRect(pad.l + k * cw, H - pad.b - (i + 1) * ch, cw + 0.5, ch + 0.5);
    }
    const gx = (g) => pad.l + (g / j.gammas.at(-1)) * (W - pad.l - pad.r);
    const by = (b) => H - pad.b - (b / j.betas.at(-1)) * (H - pad.t - pad.b);
    ctx.strokeStyle = "#fff"; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(gx(j.min.gamma), by(j.min.beta), 6, 0, 7); ctx.stroke();
    ctx.fillStyle = css("--muted"); ctx.font = "12px Inter, sans-serif";
    ctx.fillText("γ →", W - pad.r - 26, H - 10); ctx.fillText("0", pad.l, H - 18);
    ctx.fillText(j.gammas.at(-1).toFixed(2), W - pad.r - 30, H - 18);
    ctx.save(); ctx.translate(14, H / 2); ctx.rotate(-Math.PI / 2); ctx.fillText("β →", 0, 0); ctx.restore();
    ctx.fillText(j.betas.at(-1).toFixed(2), 4, pad.t + 10);
    ctx.fillText(`min ⟨H⟩ = ${j.min.value.toFixed(3)} at γ=${j.min.gamma.toFixed(2)}, β=${j.min.beta.toFixed(2)} · ${j.encoding.num_qubits} qubits`, pad.l + 4, pad.t + 14);
  }

  // ------------------------------------------------------------------ tabs
  $$(".tab").forEach((t) => t.onclick = () => {
    $$(".tab").forEach((x) => x.classList.toggle("active", x === t));
    $$(".pane").forEach((p) => p.classList.toggle("active", p.id === "pane-" + t.dataset.tab));
    Object.values(state.charts).forEach((c) => c.resize());
  });

  function resetLab(keepEmpty = false) {
    $("#kpis").hidden = true; $("#overviewNotes").innerHTML = ""; $("#overviewEmpty").hidden = keepEmpty;
    Object.values(state.charts).forEach((c) => c.destroy()); state.charts = {};
    ["#measTable", "#benchTable", "#windowTable", "#circuitStats"].forEach((s) => ($(s).innerHTML = ""));
    $("#circuitDiagram").textContent = "Run QAOA to see the circuit."; $("#convNote").textContent = "";
    $("#traceBox").hidden = true;
  }
  function clearRoute() {
    stopNav();
    if (state.routeLine) { map.removeLayer(state.routeLine); state.routeLine = null; }
    $("#routeCard").hidden = true; state.result = null;
  }

  // ------------------------------------------------------------------ navigation sim + tracking
  function stopNav() {
    if (state.navTimer) cancelAnimationFrame(state.navTimer);
    state.navTimer = null;
    if (state.vehicle) { map.removeLayer(state.vehicle); state.vehicle = null; }
    $("#navBtn").textContent = "▶ Simulate drive";
  }
  $("#navBtn").onclick = () => {
    if (state.navTimer) return stopNav();
    const c = state.routeCoords; if (c.length < 2) return;
    const seg = [0]; for (let i = 1; i < c.length; i++) seg.push(seg[i - 1] + haversine({ lat: c[i - 1][0], lng: c[i - 1][1] }, { lat: c[i][0], lng: c[i][1] }));
    const total = seg.at(-1), dur = Math.min(30000, 6000 + total * 400);
    const icon = { driving: "🚗", cycling: "🚲", walking: "🚶" }[document.querySelector('input[name="transport"]:checked').value];
    state.vehicle = L.marker(c[0], { icon: L.divIcon({ className: "vehicle", html: icon, iconSize: [24, 24], iconAnchor: [12, 12] }) }).addTo(map);
    $("#navBtn").textContent = "■ Stop";
    const t0 = performance.now();
    const step = (now) => {
      const d = Math.min(1, (now - t0) / dur) * total;
      let i = seg.findIndex((s) => s >= d); if (i <= 0) i = 1;
      const f = (d - seg[i - 1]) / ((seg[i] - seg[i - 1]) || 1);
      state.vehicle.setLatLng([c[i - 1][0] + (c[i][0] - c[i - 1][0]) * f, c[i - 1][1] + (c[i][1] - c[i - 1][1]) * f]);
      if (d < total) state.navTimer = requestAnimationFrame(step); else { state.navTimer = null; $("#navBtn").textContent = "↻ Replay"; }
    };
    state.navTimer = requestAnimationFrame(step);
  };
  $("#trackBtn").onclick = () => {
    if (state.watchId !== null) {
      navigator.geolocation.clearWatch(state.watchId); state.watchId = null;
      if (state.meMarker) { map.removeLayer(state.meMarker); state.meMarker = null; }
      $("#trackBtn").textContent = "⌖ Live tracking"; return;
    }
    if (!navigator.geolocation) return toast("Geolocation not supported");
    state.watchId = navigator.geolocation.watchPosition((p) => {
      const ll = [p.coords.latitude, p.coords.longitude];
      if (!state.meMarker) { state.meMarker = L.marker(ll, { icon: L.divIcon({ className: "", html: '<div class="me-dot"></div>', iconSize: [16, 16], iconAnchor: [8, 8] }) }).addTo(map); map.panTo(ll); }
      else state.meMarker.setLatLng(ll);
    }, (e) => toast("Tracking error: " + e.message), { enableHighAccuracy: true });
    $("#trackBtn").textContent = "⌖ Stop tracking";
  };
  $("#shareBtn").onclick = () => {
    const r = state.result; if (!r) return;
    const pts = r.solution.route.map((i) => r.locations[i]);
    const ll = (s) => `${s.lat.toFixed(6)},${s.lng.toFixed(6)}`;
    const mode = { driving: "driving", cycling: "bicycling", walking: "walking" }[document.querySelector('input[name="transport"]:checked').value];
    const url = `https://www.google.com/maps/dir/?api=1&travelmode=${mode}&origin=${ll(pts[0])}&destination=${ll(pts.at(-1))}` +
      (pts.length > 2 ? `&waypoints=${pts.slice(1, -1).slice(0, 9).map(ll).join("|")}` : "");
    window.open(url, "_blank", "noopener");
  };
  function download(name, text, type) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type })); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  // ------------------------------------------------------------------ boot
  renderStops();
  checkHealth();
  setInterval(() => { if (!state.polling) checkHealth(); }, 30000);
})();
