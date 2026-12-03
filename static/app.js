/**
 * Synopsis Wi-Fi Presence Monitor - Frontend Application Logic
 * Real-Time Flat Design Telemetry & Interactive Diagnostics
 */

// Application State
const state = {
    mode: "live", // "live" | "replay"
    isPlaying: false,
    speed: 60,
    currentTime: null,
    minTime: null,
    maxTime: null,
    threshold: 0.60,
    minMinutes: 5,
    selectedRoomId: null,
    roomsData: [],
    snapshotData: null,
    currentVisits: [],
    timeseriesData: [],
    searchQuery: "",
    filterStatus: "all", // "all" | "present" | "filtered"
    ws: null,
    chart: null,
    playInterval: null,
    debounceTimer: null,
    lastTimeseriesFetch: 0,
    simRunning: false,
    lastLiveTs: null,
    roomHistory: {}, // { ALL: [{ts, present, seen}], R101: [...], ... }
};

// Room mapping for fast name lookup
const roomNameMap = {
    "R101": "Room 101",
    "R102": "Room 102",
    "R103": "Room 103",
    "CORR": "Corridor",
    "LAB1": "Lab 1",
    "HALL": "Hall"
};

// =============================================================================
// Initialization & Lifecycle
// =============================================================================
document.addEventListener("DOMContentLoaded", async () => {
    initChart();
    initControls();
    initMobileTabs();
    await loadRooms();
    try {
        const stResp = await fetch("/simulate/status");
        if (stResp.ok) {
            const st = await stResp.json();
            if (st && st.running) {
                syncLiveSimButton(true);
            }
        }
    } catch (_) {
        // ignore status check error
    }
    if (!state.simRunning) {
        await fetchTimeseries();
    }
    initWebSocket();
});

async function loadRooms() {
    try {
        const resp = await fetch("/rooms");
        state.roomsData = await resp.json();
        state.roomsData.forEach(r => { roomNameMap[r.room_id] = r.name; });
        renderFloorPlan();
    } catch (e) {
        console.error("Failed to load rooms configuration:", e);
    }
}

// =============================================================================
// WebSocket Live Mode Connection
// =============================================================================
function initWebSocket() {
    if (state.ws) {
        state.ws.onclose = null;
        state.ws.close();
    }
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const params = new URLSearchParams({
        threshold: state.threshold,
        min_minutes: state.minMinutes,
    });
    state.ws = new WebSocket(`${protocol}//${window.location.host}/ws/live?${params}`);

    state.ws.onopen = () => {
        if (state.mode === "live") updateStatusBadge("live", "LIVE");
    };

    state.ws.onmessage = (event) => {
        if (state.mode !== "live") return;
        try {
            const data = JSON.parse(event.data);
            handleSnapshotUpdate(data);
        } catch (e) {
            console.error("Error parsing WebSocket snapshot:", e);
        }
    };

    state.ws.onclose = () => {
        if (state.mode === "live") {
            updateStatusBadge("disconnected", "RECONNECTING");
            setTimeout(initWebSocket, 2000);
        }
    };
}

function updateStatusBadge(type, text) {
    const badge = document.getElementById("status-badge");
    const textEl = document.getElementById("status-text");
    badge.className = `status-badge ${type}`;
    textEl.textContent = text;
}

// =============================================================================
// Snapshot & Data Fetching
// =============================================================================
async function fetchSnapshot(asOfTs = null) {
    const params = new URLSearchParams({
        threshold: state.threshold,
        min_minutes: state.minMinutes,
    });
    if (asOfTs !== null) params.set("at", asOfTs);

    try {
        const resp = await fetch(`/snapshot?${params}`);
        const data = await resp.json();
        handleSnapshotUpdate(data);
    } catch (e) {
        console.error("Failed to fetch snapshot:", e);
    }
}

function syncLiveSimButton(isRunning) {
    state.simRunning = Boolean(isRunning);
    const btn = document.getElementById("btn-simulate-live");
    if (!btn) return;
    btn.textContent = state.simRunning ? "Stop Sim" : "Live Sim";
    btn.classList.toggle("btn-outline-danger", state.simRunning);
    btn.classList.toggle("btn-primary", !state.simRunning);
}

function recordRoomHistory(data) {
    if (!data || !data.as_of_ts || !data.rooms) return;
    const ts = data.as_of_ts;
    if (!state.roomHistory.ALL) state.roomHistory.ALL = [];
    const totalPres = data.rooms.reduce((acc, r) => acc + r.present, 0);
    const totalSeen = data.rooms.reduce((acc, r) => acc + r.seen, 0);

    const pushPoint = (key, present, seen) => {
        if (!state.roomHistory[key]) state.roomHistory[key] = [];
        const arr = state.roomHistory[key];
        if (arr.length > 0 && arr[arr.length - 1].ts === ts) {
            arr[arr.length - 1] = { ts, present, seen };
        } else {
            arr.push({ ts, present, seen });
            if (arr.length > 120) arr.shift();
        }
    };

    pushPoint("ALL", totalPres, totalSeen);
    data.rooms.forEach((r) => pushPoint(r.room_id, r.present, r.seen));
}

function handleSnapshotUpdate(data) {
    state.snapshotData = data;
    state.currentTime = data.as_of_ts;
    state.currentVisits = data.visits || [];

    if ("sim_running" in data) {
        const wasRunning = state.simRunning;
        syncLiveSimButton(data.sim_running);
        if (data.sim_running && !wasRunning && state.mode === "live") {
            state.minTime = null;
            state.maxTime = null;
            state.lastLiveTs = null;
            state.roomHistory = {};
            if (state.chart) {
                state.chart.data.labels = [];
                state.chart.data.datasets[0].data = [];
                state.chart.data.datasets[1].data = [];
                state.chart.data.datasets[2].data = [];
                state.chart.update("none");
            }
        }
    }

    if (data.as_of_ts === null || data.as_of_ts === undefined) {
        state.lastLiveTs = null;
        document.getElementById("time-display").textContent = "--:--:--";
        document.getElementById("scrubber-time-val").textContent = "--:--:--";
        updateFloorPlanOccupancy(data.rooms);
        renderDensityOverlay([], data.rooms);
        updateDetailPanel();
        return;
    }

    if (state.mode === "live" && state.lastLiveTs !== null && data.as_of_ts < state.lastLiveTs) {
        return;
    }
    if (state.mode === "live") {
        state.lastLiveTs = data.as_of_ts;
    }

    updateTimeDisplays(data.as_of_ts);
    updateFloorPlanOccupancy(data.rooms);
    renderDensityOverlay(state.currentVisits, data.rooms);
    updateDetailPanel();

    if (state.mode === "live") {
        recordRoomHistory(data);
        updateLiveChartPoint(data);
    } else if (data.rooms) {
        const curPres = state.selectedRoomId
            ? (data.rooms.find(r => r.room_id === state.selectedRoomId)?.present || 0)
            : data.rooms.reduce((acc, r) => acc + r.present, 0);
        document.getElementById("chart-stat-live").textContent = curPres;
    }
}

async function fetchTimeseries() {
    const params = new URLSearchParams({
        step: state.simRunning ? 15 : 300,
        threshold: state.threshold,
        min_minutes: state.minMinutes,
    });
    if (state.selectedRoomId) params.set("room_id", state.selectedRoomId);

    try {
        const resp = await fetch(`/timeseries?${params}`);
        const data = await resp.json();
        state.timeseriesData = data.series || [];
        renderTimeseriesChart(state.timeseriesData);
        state.lastTimeseriesFetch = Date.now();
    } catch (e) {
        console.error("Failed to fetch timeseries:", e);
    }
}

async function fetchRoomVisits(roomId, asOfTs) {
    const params = new URLSearchParams({
        threshold: state.threshold,
        min_minutes: state.minMinutes,
    });
    if (asOfTs !== null) params.set("at", asOfTs);

    const endpoint = roomId ? `/rooms/${roomId}` : "/rooms/ALL";
    try {
        const resp = await fetch(`${endpoint}?${params}`);
        const data = await resp.json();
        state.currentVisits = data.visits || [];
        renderVisitsTable();
    } catch (e) {
        console.error(`Failed to fetch visits for ${endpoint}:`, e);
    }
}

// =============================================================================
// Floor Plan Rendering & Flat SVG Styling
// =============================================================================
function renderFloorPlan() {
    const svg = document.getElementById("floorplan-svg");
    svg.innerHTML = "";

    state.roomsData.forEach((room) => {
        const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
        g.setAttribute("id", `room-group-${room.room_id}`);

        const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
        rect.setAttribute("id", `room-rect-${room.room_id}`);
        rect.setAttribute("class", "svg-room");
        rect.setAttribute("x", room.x);
        rect.setAttribute("y", room.y);
        rect.setAttribute("width", room.w);
        rect.setAttribute("height", room.h);
        rect.setAttribute("fill", "#dbeafe");
        rect.setAttribute("stroke", "#94a3b8");
        rect.setAttribute("stroke-width", "0.4");
        rect.setAttribute("rx", "1.2");

        rect.addEventListener("click", () => selectRoom(room.room_id));
        rect.addEventListener("mousemove", (e) => showTooltip(e, room));
        rect.addEventListener("mouseleave", hideTooltip);

        const textTitle = document.createElementNS("http://www.w3.org/2000/svg", "text");
        textTitle.setAttribute("class", "svg-room-label");
        textTitle.setAttribute("x", room.x + room.w / 2);
        textTitle.setAttribute("y", room.y + Math.min(room.h * 0.32, 4.8));
        textTitle.textContent = room.name;

        const textCount = document.createElementNS("http://www.w3.org/2000/svg", "text");
        textCount.setAttribute("id", `room-count-${room.room_id}`);
        textCount.setAttribute("class", "svg-room-count font-mono");
        textCount.setAttribute("x", room.x + room.w / 2);
        textCount.setAttribute("y", room.y + room.h / 2 + 1.6);
        textCount.textContent = "0";

        const textSub = document.createElementNS("http://www.w3.org/2000/svg", "text");
        textSub.setAttribute("id", `room-sub-${room.room_id}`);
        textSub.setAttribute("class", "svg-room-sub");
        textSub.setAttribute("x", room.x + room.w / 2);
        textSub.setAttribute("y", room.y + room.h - Math.min(room.h * 0.16, 2.8));
        textSub.textContent = room.capacity > 0 ? `cap ${room.capacity}` : "transit";

        g.appendChild(rect);
        g.appendChild(textTitle);
        g.appendChild(textCount);
        g.appendChild(textSub);
        svg.appendChild(g);
    });

    const dotsLayer = document.createElementNS("http://www.w3.org/2000/svg", "g");
    dotsLayer.setAttribute("id", "density-dots-layer");
    dotsLayer.setAttribute("pointer-events", "none");
    svg.appendChild(dotsLayer);
}

function hashStringUnit(str, seed) {
    let h = seed || 2166136261;
    for (let i = 0; i < str.length; i++) {
        h ^= str.charCodeAt(i);
        h = Math.imul(h, 16777619);
    }
    return ((h >>> 0) % 1000) / 1000;
}

function renderDensityOverlay(visits, rooms) {
    const layer = document.getElementById("density-dots-layer");
    if (layer) {
        layer.innerHTML = "";
        const roomMap = {};
        (state.roomsData || rooms || []).forEach((r) => { roomMap[r.room_id] = r; });

        (visits || []).forEach((v) => {
            const rm = roomMap[v.room_id];
            if (!rm) return;
            const u1 = hashStringUnit(v.device_id || "", 17);
            const u2 = hashStringUnit(v.device_id || "", 53);
            const padX = Math.min(2.5, rm.w * 0.12);
            const padY = Math.min(2.5, rm.h * 0.18);

            const spread = v.present ? 0.68 : 0.92;
            const cx = rm.x + rm.w / 2 + (u1 - 0.5) * (rm.w - padX * 2) * spread;
            const cy = rm.y + rm.h / 2 + (u2 - 0.5) * (rm.h - padY * 2) * spread;

            const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
            dot.setAttribute("cx", cx.toFixed(2));
            dot.setAttribute("cy", cy.toFixed(2));
            dot.setAttribute("r", v.present ? "0.62" : v.active ? "0.52" : "0.45");
            dot.setAttribute("class", v.present ? "density-dot-core" : v.active ? "density-dot-pending" : "density-dot-noise");
            layer.appendChild(dot);
        });
    }

    const scopedVisits = state.selectedRoomId
        ? (visits || []).filter((v) => v.room_id === state.selectedRoomId)
        : (visits || []);

    const coreCount = scopedVisits.filter((v) => v.present).length;
    const pendingCount = scopedVisits.filter((v) => !v.present && v.active).length;
    const noiseCount = scopedVisits.filter((v) => !v.present && !v.active).length;
    const total = coreCount + pendingCount + noiseCount;

    const scopedRooms = state.selectedRoomId
        ? (state.roomsData || []).filter((r) => r.room_id === state.selectedRoomId)
        : (state.roomsData || []);
    const area = scopedRooms.reduce((acc, r) => acc + (r.w * r.h), 0) || 1;
    const densityRate = ((coreCount + pendingCount) / area) * 100;

    const coreEl = document.getElementById("density-core-count");
    const pendEl = document.getElementById("density-pending-count");
    const noiseEl = document.getElementById("density-noise-count");
    const rateEl = document.getElementById("density-rate");
    if (coreEl) coreEl.textContent = coreCount;
    if (pendEl) pendEl.textContent = pendingCount;
    if (noiseEl) noiseEl.textContent = noiseCount;
    if (rateEl) rateEl.textContent = `${densityRate.toFixed(2)} / 100u²`;

    const segCore = document.getElementById("density-seg-core");
    const segPend = document.getElementById("density-seg-pending");
    const segNoise = document.getElementById("density-seg-noise");
    if (segCore && segPend && segNoise) {
        segCore.style.width = total ? `${(coreCount / total) * 100}%` : "0%";
        segPend.style.width = total ? `${(pendingCount / total) * 100}%` : "0%";
        segNoise.style.width = total ? `${(noiseCount / total) * 100}%` : "0%";
    }
}

function updateFloorPlanOccupancy(rooms) {
    if (!rooms) return;
    rooms.forEach((r) => {
        const rect = document.getElementById(`room-rect-${r.room_id}`);
        const countText = document.getElementById(`room-count-${r.room_id}`);
        const subText = document.getElementById(`room-sub-${r.room_id}`);
        if (!rect || !countText) return;

        countText.textContent = r.present;
        if (subText && r.capacity > 0) {
            subText.textContent = `${r.seen} seen / ${r.capacity} cap`;
        }

        const ratio = r.capacity > 0 ? r.present / r.capacity : (r.seen > 0 ? 0.25 : 0);
        rect.setAttribute("fill", getOccupancyColor(ratio));

        if (state.selectedRoomId === r.room_id) {
            rect.classList.add("selected");
        } else {
            rect.classList.remove("selected");
        }
    });
}

function getOccupancyColor(ratio) {
    if (ratio <= 0.0) return "#dbeafe";
    if (ratio < 0.4) return "#bfdbfe";
    if (ratio < 0.75) return "#93c5fd";
    if (ratio < 1.0) return "#fde68a";
    return "#fca5a5";
}

function showTooltip(e, room) {
    const tooltip = document.getElementById("room-tooltip");
    const rData = state.snapshotData?.rooms?.find((r) => r.room_id === room.room_id) || { seen: 0, present: 0 };
    tooltip.innerHTML = `
        <strong>${room.name} (${room.room_id})</strong>
        Present: <span class="font-mono">${rData.present}</span> / ${room.capacity || "N/A"}<br>
        Active Seen: <span class="font-mono">${rData.seen}</span>
    `;
    tooltip.style.display = "block";
    tooltip.style.left = `${e.offsetX + 16}px`;
    tooltip.style.top = `${e.offsetY + 16}px`;
}

function hideTooltip() {
    document.getElementById("room-tooltip").style.display = "none";
}

function selectRoom(roomId) {
    state.selectedRoomId = state.selectedRoomId === roomId ? null : roomId;
    renderFloorPlan();
    if (state.snapshotData) updateFloorPlanOccupancy(state.snapshotData.rooms);
    updateDetailPanel();

    // Immediately populate from live roomHistory if streaming, or fetch cached timeseries
    const scopeKey = state.selectedRoomId || "ALL";
    const localHist = state.roomHistory[scopeKey] || [];
    if (state.mode === "live" && state.simRunning && localHist.length > 0) {
        const meta = state.roomsData.find(r => r.room_id === state.selectedRoomId);
        const cap = meta ? meta.capacity : 0;
        renderTimeseriesChart(localHist.map(p => ({ ...p, capacity: cap })));
    } else {
        if (state.chart) {
            state.chart.data.labels = [];
            state.chart.data.datasets[0].data = [];
            state.chart.data.datasets[1].data = [];
            state.chart.data.datasets[2].data = [];
            state.chart.update("none");
        }
        const peakEl = document.getElementById("chart-stat-peak");
        const liveEl = document.getElementById("chart-stat-live");
        if (peakEl) peakEl.textContent = "0";
        if (liveEl) liveEl.textContent = "0";
        fetchTimeseries();
    }

    if (window.innerWidth <= 767 && state.selectedRoomId !== null) {
        const detailsTabBtn = document.getElementById("tab-btn-details");
        if (detailsTabBtn) detailsTabBtn.click();
    }
}

// =============================================================================
// Detail Panel & Real-Time Visits Table
// =============================================================================
function updateDetailPanel() {
    const titleEl = document.getElementById("detail-room-title");
    const subEl = document.getElementById("detail-room-subtitle");
    const clearBtn = document.getElementById("btn-clear-selection");
    const presEl = document.getElementById("metric-present");
    const seenEl = document.getElementById("metric-seen");
    const capEl = document.getElementById("metric-capacity");
    const capText = document.getElementById("capacity-text");
    const capFill = document.getElementById("capacity-fill");
    const scopeTag = document.getElementById("chart-scope-tag");

    if (!state.snapshotData) return;

    if (state.selectedRoomId) {
        const room = state.snapshotData.rooms.find((r) => r.room_id === state.selectedRoomId);
        const meta = state.roomsData.find((r) => r.room_id === state.selectedRoomId);
        titleEl.textContent = `${meta?.name || state.selectedRoomId} (${state.selectedRoomId})`;
        subEl.textContent = "Selected Room Diagnostics";
        clearBtn.style.display = "inline-block";
        scopeTag.textContent = `${meta?.name || state.selectedRoomId}`;

        const present = room ? room.present : 0;
        const seen = room ? room.seen : 0;
        const capacity = room ? room.capacity : 0;

        presEl.textContent = present;
        seenEl.textContent = seen;
        capEl.textContent = capacity || "N/A";

        const pct = capacity > 0 ? Math.round((present / capacity) * 100) : 0;
        capText.textContent = capacity > 0 ? `${pct}% (${present}/${capacity})` : "Transit Space";
        capFill.style.width = `${Math.min(100, pct)}%`;
        capFill.style.backgroundColor = pct >= 100 ? "var(--color-danger)" : pct >= 75 ? "var(--color-accent)" : "var(--color-primary)";
    } else {
        titleEl.textContent = "Floor Overview (All Rooms)";
        subEl.textContent = "Click a room on the floor plan to inspect telemetry";
        clearBtn.style.display = "none";
        scopeTag.textContent = "Floor Total";

        const totalPres = state.snapshotData.rooms.reduce((acc, r) => acc + r.present, 0);
        const totalSeen = state.snapshotData.rooms.reduce((acc, r) => acc + r.seen, 0);
        const totalCap = state.snapshotData.rooms.reduce((acc, r) => acc + r.capacity, 0);

        presEl.textContent = totalPres;
        seenEl.textContent = totalSeen;
        capEl.textContent = totalCap;

        const pct = totalCap > 0 ? Math.round((totalPres / totalCap) * 100) : 0;
        capText.textContent = `${pct}% (${totalPres}/${totalCap})`;
        capFill.style.width = `${Math.min(100, pct)}%`;
        capFill.style.backgroundColor = pct >= 100 ? "var(--color-danger)" : pct >= 75 ? "var(--color-accent)" : "var(--color-primary)";
    }

    renderVisitsTable();
}

function renderVisitsTable() {
    const tbody = document.getElementById("visits-tbody");
    const countEl = document.getElementById("visits-count");
    tbody.innerHTML = "";

    let rawList = state.currentVisits || [];

    // Filter by selected room if room selected
    if (state.selectedRoomId) {
        rawList = rawList.filter(v => v.room_id === state.selectedRoomId);
    }

    // Live counts for current scope
    const totalCount = rawList.length;
    const presCount = rawList.filter(v => v.present).length;
    const noiseCount = rawList.filter(v => !v.present).length;

    const pillAll = document.querySelector(".pill-btn[data-filter='all']");
    const pillPres = document.querySelector(".pill-btn[data-filter='present']");
    const pillNoise = document.querySelector(".pill-btn[data-filter='filtered']");
    if (pillAll) pillAll.textContent = `All (${totalCount})`;
    if (pillPres) pillPres.textContent = `Present (${presCount})`;
    if (pillNoise) pillNoise.textContent = `Noise (${noiseCount})`;

    let list = rawList;

    // Filter by classification status pill
    if (state.filterStatus === "present") {
        list = list.filter(v => v.present);
    } else if (state.filterStatus === "filtered") {
        list = list.filter(v => !v.present);
    }

    // Filter by search query
    if (state.searchQuery) {
        const q = state.searchQuery.toLowerCase();
        list = list.filter(v => (v.device_id && v.device_id.toLowerCase().includes(q)) || (v.room_id && v.room_id.toLowerCase().includes(q)));
    }

    countEl.textContent = `${list.length} visits`;

    if (list.length === 0) {
        const msg = state.selectedRoomId ? "No active visits in selected space" : "No device visits match current filter";
        tbody.innerHTML = `<tr><td colspan="6" class="table-empty">${msg}</td></tr>`;
        return;
    }

    // Sort by confidence descending
    list.sort((a, b) => b.confidence - a.confidence);

    list.forEach((v) => {
        const tr = document.createElement("tr");

        const wDur = Math.round(v.duration_score * 40);
        const wAp = Math.round(v.ap_score * 25);
        const wRssi = Math.round(v.rssi_score * 20);
        const wCln = Math.round(v.clean_score * 15);

        const roomLabel = roomNameMap[v.room_id] || v.room_id;
        const durMin = Math.max(1, Math.round(v.duration_sec / 60));

        tr.innerHTML = `
            <td><span class="room-badge font-mono">${roomLabel}</span></td>
            <td class="font-mono" title="${v.device_id}"><strong>${v.device_id.slice(0, 8)}</strong>…</td>
            <td class="font-mono">${durMin}m</td>
            <td class="font-mono">${v.rssi_mean.toFixed(0)} dB</td>
            <td>
                <div class="conf-bar-container">
                    <span class="conf-val font-mono">${v.confidence.toFixed(2)}</span>
                    <div class="stacked-bar" title="Dur: ${(v.duration_score * 100).toFixed(0)}% | AP: ${(v.ap_score * 100).toFixed(0)}% | RSSI: ${(v.rssi_score * 100).toFixed(0)}% | Clean: ${(v.clean_score * 100).toFixed(0)}%">
                        <div class="seg seg-dur" style="width: ${wDur}%;"></div>
                        <div class="seg seg-ap" style="width: ${wAp}%;"></div>
                        <div class="seg seg-rssi" style="width: ${wRssi}%;"></div>
                        <div class="seg seg-cln" style="width: ${wCln}%;"></div>
                    </div>
                </div>
            </td>
            <td><span class="${v.present ? "tag-present" : "tag-filtered"}">${v.present ? "CONFIRMED PRESENT" : "FILTERED NOISE"}</span></td>
        `;

        tr.addEventListener("click", () => openDeviceModal(v));
        tbody.appendChild(tr);
    });
}

function openDeviceModal(v) {
    const modal = document.getElementById("device-modal");
    document.getElementById("modal-device-id").textContent = v.device_id;
    document.getElementById("modal-device-room").textContent = `Location: ${roomNameMap[v.room_id] || v.room_id} (${v.room_id})`;

    const statusEl = document.getElementById("modal-stat-status");
    statusEl.className = v.present ? "tag-present font-mono" : "tag-filtered font-mono";
    statusEl.textContent = v.present ? "CONFIRMED PRESENT" : "FILTERED (NOISE/WALK-BY)";

    document.getElementById("modal-stat-conf").textContent = `${v.confidence.toFixed(2)} / 1.00`;
    document.getElementById("modal-stat-duration").textContent = `${Math.round(v.duration_sec / 60)} min (${v.duration_sec}s)`;
    document.getElementById("modal-stat-rssi").textContent = `${v.rssi_mean.toFixed(1)} dB (std: ${v.rssi_std.toFixed(1)})`;

    document.getElementById("modal-score-dur").textContent = `${(v.duration_score * 0.40).toFixed(3)} (${(v.duration_score * 100).toFixed(0)}%)`;
    document.getElementById("modal-bar-dur").style.width = `${Math.round(v.duration_score * 100)}%`;

    document.getElementById("modal-score-ap").textContent = `${(v.ap_score * 0.25).toFixed(3)} (${(v.ap_score * 100).toFixed(0)}%)`;
    document.getElementById("modal-bar-ap").style.width = `${Math.round(v.ap_score * 100)}%`;

    document.getElementById("modal-score-rssi").textContent = `${(v.rssi_score * 0.20).toFixed(3)} (${(v.rssi_score * 100).toFixed(0)}%)`;
    document.getElementById("modal-bar-rssi").style.width = `${Math.round(v.rssi_score * 100)}%`;

    document.getElementById("modal-score-cln").textContent = `${(v.clean_score * 0.15).toFixed(3)} (${(v.clean_score * 100).toFixed(0)}%)`;
    document.getElementById("modal-bar-cln").style.width = `${Math.round(v.clean_score * 100)}%`;

    modal.style.display = "flex";
}

// =============================================================================
// Chart.js Flat Real-Time Configuration
// =============================================================================
function isRealtimeEpoch(epochTs) {
    const nowSec = Date.now() / 1000;
    return Math.abs(nowSec - epochTs) < 86400;
}

function formatChartTime(ts, spanSec = 3600) {
    const d = new Date(ts * 1000);
    if (isRealtimeEpoch(ts)) {
        if (spanSec < 1800) {
            return d.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
        }
        return d.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit" });
    }
    return spanSec < 1800 ? d.toISOString().substr(11, 8) : d.toISOString().substr(11, 5);
}

function initChart() {
    const ctx = document.getElementById("occupancy-chart").getContext("2d");
    state.chart = new Chart(ctx, {
        type: "line",
        data: {
            labels: [],
            datasets: [
                {
                    label: "Confirmed Present",
                    data: [],
                    borderColor: "#3b82f6",
                    backgroundColor: "rgba(59, 130, 246, 0.15)",
                    borderWidth: 2.5,
                    fill: true,
                    tension: 0.2,
                    pointRadius: 2.5,
                    pointHoverRadius: 5,
                    pointHitRadius: 8,
                },
                {
                    label: "Active Seen",
                    data: [],
                    borderColor: "#10b981",
                    borderWidth: 1.8,
                    borderDash: [5, 4],
                    fill: false,
                    tension: 0.2,
                    pointRadius: 2,
                    pointHoverRadius: 5,
                    pointHitRadius: 8,
                },
                {
                    label: "Room Capacity",
                    data: [],
                    borderColor: "#f59e0b",
                    borderWidth: 1.5,
                    borderDash: [3, 3],
                    fill: false,
                    pointRadius: 0,
                    hidden: true,
                },
            ],
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            animation: false,
            interaction: {
                mode: 'index',
                intersect: false,
            },
            plugins: {
                legend: {
                    position: "top",
                    labels: {
                        color: "#111827",
                        boxWidth: 12,
                        font: { family: "Outfit", size: 10, weight: "700" },
                        filter: function (item) {
                            if (item.datasetIndex === 2) {
                                return Boolean(state.selectedRoomId);
                            }
                            return true;
                        }
                    },
                },
                tooltip: {
                    backgroundColor: "#111827",
                    titleFont: { family: "Outfit", size: 11, weight: "700" },
                    bodyFont: { family: "JetBrains Mono", size: 10 },
                    cornerRadius: 4,
                    padding: 8,
                    callbacks: {
                        label: function (context) {
                            return ` ${context.dataset.label}: ${context.parsed.y} devices`;
                        }
                    }
                },
            },
            scales: {
                x: {
                    ticks: {
                        color: "#6b7280",
                        maxTicksLimit: 8,
                        font: { family: "JetBrains Mono", size: 9, weight: "600" },
                    },
                    grid: { color: "#e5e7eb", lineWidth: 1 },
                },
                y: {
                    ticks: {
                        color: "#6b7280",
                        font: { family: "JetBrains Mono", size: 9, weight: "600" },
                        stepSize: 10,
                    },
                    grid: { color: "#e5e7eb", lineWidth: 1 },
                    beginAtZero: true,
                    suggestedMax: 60,
                },
            },
        },
    });
}

function updateLiveChartPoint(data) {
    if (!state.chart || !data.as_of_ts || !data.rooms) return;

    // Use second-level precision so real-time updates advance continuously
    const timeLabel = formatChartTime(data.as_of_ts, 60);

    let curPres = 0;
    let curSeen = 0;
    let curCap = 0;

    if (state.selectedRoomId) {
        const rm = data.rooms.find(r => r.room_id === state.selectedRoomId);
        const meta = state.roomsData.find(r => r.room_id === state.selectedRoomId);
        curPres = rm ? rm.present : 0;
        curSeen = rm ? rm.seen : 0;
        curCap = meta ? meta.capacity : (rm ? rm.capacity : 0);
    } else {
        curPres = data.rooms.reduce((acc, r) => acc + r.present, 0);
        curSeen = data.rooms.reduce((acc, r) => acc + r.seen, 0);
        curCap = data.rooms.reduce((acc, r) => acc + r.capacity, 0);
    }

    document.getElementById("chart-stat-live").textContent = curPres;

    // Update scrubber limits
    if (state.minTime === null) {
        state.minTime = data.as_of_ts;
    }
    if (state.maxTime === null || data.as_of_ts > state.maxTime) {
        state.maxTime = data.as_of_ts;
        setupScrubber(state.minTime, state.maxTime);
    }

    const labels = state.chart.data.labels;

    // If chart has no labels yet, start cleanly with current point
    if (labels.length === 0) {
        labels.push(timeLabel);
        state.chart.data.datasets[0].data.push(curPres);
        state.chart.data.datasets[1].data.push(curSeen);
        if (state.selectedRoomId && curCap > 0) {
            state.chart.data.datasets[2].data.push(curCap);
            state.chart.data.datasets[2].hidden = false;
        } else {
            state.chart.data.datasets[2].data = [];
            state.chart.data.datasets[2].hidden = true;
        }
        document.getElementById("chart-stat-peak").textContent = curPres;
        state.chart.update("none");
        return;
    }

    const lastLabel = labels[labels.length - 1];

    if (lastLabel === timeLabel) {
        state.chart.data.datasets[0].data[labels.length - 1] = curPres;
        state.chart.data.datasets[1].data[labels.length - 1] = curSeen;
        if (state.selectedRoomId && curCap > 0) {
            state.chart.data.datasets[2].hidden = false;
            while (state.chart.data.datasets[2].data.length < labels.length) {
                state.chart.data.datasets[2].data.push(curCap);
            }
            state.chart.data.datasets[2].data[labels.length - 1] = curCap;
        } else {
            state.chart.data.datasets[2].data = [];
            state.chart.data.datasets[2].hidden = true;
        }
    } else {
        labels.push(timeLabel);
        state.chart.data.datasets[0].data.push(curPres);
        state.chart.data.datasets[1].data.push(curSeen);
        if (state.selectedRoomId && curCap > 0) {
            state.chart.data.datasets[2].hidden = false;
            while (state.chart.data.datasets[2].data.length < labels.length - 1) {
                state.chart.data.datasets[2].data.push(curCap);
            }
            state.chart.data.datasets[2].data.push(curCap);
        } else {
            state.chart.data.datasets[2].data = [];
            state.chart.data.datasets[2].hidden = true;
        }

        // Keep a rolling 90-second (1.5 min) live window
        if (labels.length > 90) {
            labels.shift();
            state.chart.data.datasets[0].data.shift();
            state.chart.data.datasets[1].data.shift();
            if (state.chart.data.datasets[2].data.length > 0) {
                state.chart.data.datasets[2].data.shift();
            }
        }
    }

    const maxPres = Math.max(...state.chart.data.datasets[0].data, curPres, 0);
    const maxSeen = Math.max(...state.chart.data.datasets[1].data, curSeen, 0);
    const maxVal = Math.max(maxPres, maxSeen);
    document.getElementById("chart-stat-peak").textContent = maxPres;
    if (state.selectedRoomId && curCap > 0) {
        state.chart.options.scales.y.suggestedMax = Math.max(curCap + 5, maxVal + 5, 20);
    } else {
        state.chart.options.scales.y.suggestedMax = Math.max(Math.ceil(maxVal * 1.15), 20);
    }
    state.chart.update("none");
}

function renderTimeseriesChart(series) {
    if (!state.chart) return;

    if (!series || series.length === 0) {
        state.chart.data.labels = [];
        state.chart.data.datasets[0].data = [];
        state.chart.data.datasets[1].data = [];
        state.chart.data.datasets[2].data = [];
        if (state.selectedRoomId) {
            const meta = state.roomsData.find(r => r.room_id === state.selectedRoomId);
            const cap = meta ? meta.capacity : 0;
            state.chart.options.scales.y.suggestedMax = cap > 0 ? cap + 10 : 50;
        } else {
            state.chart.options.scales.y.suggestedMax = 50;
        }
        document.getElementById("chart-stat-peak").textContent = "0";
        document.getElementById("chart-stat-live").textContent = "0";
        state.chart.update("none");
        return;
    }

    if (state.minTime === null && series.length > 0) {
        state.minTime = series[0].ts;
        state.maxTime = series[series.length - 1].ts;
        setupScrubber(state.minTime, state.maxTime);
    }

    const spanSec = series.length > 1 ? (series[series.length - 1].ts - series[0].ts) : 0;
    const labels = series.map((s) => formatChartTime(s.ts, spanSec));
    const presentData = series.map((s) => s.present);
    const seenData = series.map((s) => s.seen);

    state.chart.data.labels = labels;
    state.chart.data.datasets[0].data = presentData;
    state.chart.data.datasets[1].data = seenData;

    // Room capacity line
    if (state.selectedRoomId) {
        const meta = state.roomsData.find(r => r.room_id === state.selectedRoomId);
        const cap = meta ? meta.capacity : (series[0]?.capacity || 0);
        if (cap > 0) {
            state.chart.data.datasets[2].data = series.map(() => cap);
            state.chart.data.datasets[2].hidden = false;
            const maxPres = Math.max(...presentData, 0);
            state.chart.options.scales.y.suggestedMax = Math.max(cap + 5, maxPres + 5, 20);
        } else {
            state.chart.data.datasets[2].data = [];
            state.chart.data.datasets[2].hidden = true;
            const maxPres = Math.max(...presentData, 0);
            state.chart.options.scales.y.suggestedMax = Math.max(maxPres + 5, 20);
        }
    } else {
        state.chart.data.datasets[2].data = [];
        state.chart.data.datasets[2].hidden = true;
        const maxPres = Math.max(...presentData, 0);
        state.chart.options.scales.y.suggestedMax = Math.max(maxPres * 1.15, 50);
    }

    const peak = Math.max(...presentData, 0);
    const live = presentData[presentData.length - 1] || 0;
    document.getElementById("chart-stat-peak").textContent = peak;
    document.getElementById("chart-stat-live").textContent = live;

    state.chart.update("none");
}


// =============================================================================
// Controls, Scrubber & Debounced Sliders
// =============================================================================
function initControls() {
    // Mode Buttons
    const liveBtn = document.getElementById("mode-live-btn");
    const replayBtn = document.getElementById("mode-replay-btn");

    liveBtn.addEventListener("click", () => setMode("live"));
    replayBtn.addEventListener("click", () => setMode("replay"));

    // Playback
    document.getElementById("btn-play-pause").addEventListener("click", togglePlayPause);
    document.getElementById("select-speed").addEventListener("change", (e) => {
        state.speed = parseFloat(e.target.value);
        if (state.isPlaying) restartPlayLoop();
    });

    // Clear Selection
    document.getElementById("btn-clear-selection").addEventListener("click", () => selectRoom(null));

    // Live Streaming Simulation (Real-Time)
    const btnSimLive = document.getElementById("btn-simulate-live");
    if (btnSimLive) {
        btnSimLive.addEventListener("click", async () => {
            btnSimLive.disabled = true;
            try {
                if (state.simRunning) {
                    await fetch("/simulate/stop", { method: "POST" });
                    syncLiveSimButton(false);
                } else {
                    if (state.mode !== "live") setMode("live");
                    state.minTime = null;
                    state.maxTime = null;
                    state.lastLiveTs = null;
                    state.roomHistory = {};
                    if (state.chart) {
                        state.chart.data.labels = [];
                        state.chart.data.datasets[0].data = [];
                        state.chart.data.datasets[1].data = [];
                        state.chart.data.datasets[2].data = [];
                        state.chart.update("none");
                    }
                    document.getElementById("chart-stat-peak").textContent = "0";
                    document.getElementById("chart-stat-live").textContent = "0";
                    const res = await fetch("/simulate/live?realtime=true", { method: "POST" });
                    if (!res.ok) throw new Error("Live simulation failed to start");
                    syncLiveSimButton(true);
                    initWebSocket();
                    setTimeout(() => {
                        if (state.mode === "live") fetchTimeseries();
                    }, 1200);
                }
            } catch (e) {
                console.error("Live simulation error:", e);
                alert("Live simulation error: " + e.message);
            } finally {
                btnSimLive.disabled = false;
            }
        });
    }

    // Simulate Data (Full Day Batch) & Switch to Replay View
    const btnSimulate = document.getElementById("btn-simulate");
    if (btnSimulate) {
        btnSimulate.addEventListener("click", async () => {
            const originalText = btnSimulate.textContent;
            btnSimulate.disabled = true;
            btnSimulate.textContent = "Loading Day...";
            try {
                const res = await fetch("/simulate", { method: "POST" });
                if (!res.ok) throw new Error("Simulation request failed");
                syncLiveSimButton(false);
                state.minTime = null;
                state.maxTime = null;
                state.lastLiveTs = null;
                state.roomHistory = {};
                setMode("replay");
                await fetchTimeseries();
                if (state.minTime !== null) {
                    const startReplayTs = Math.min(state.maxTime || state.minTime, state.minTime + 3600);
                    state.currentTime = startReplayTs;
                    setupScrubber(state.minTime, state.maxTime);
                    await fetchSnapshot(startReplayTs);
                }
            } catch (e) {
                console.error("Simulation error:", e);
                alert("Simulation failed: " + e.message);
            } finally {
                btnSimulate.disabled = false;
                btnSimulate.textContent = originalText;
            }
        });
    }

    // Reset Database & Auto-Refresh Page
    document.getElementById("btn-reset").addEventListener("click", async () => {
        if (confirm("Reset simulated database events and ground truth?")) {
            try {
                await fetch("/reset", { method: "POST" });
            } catch (e) {
                console.error("Reset request error:", e);
            }
            window.location.reload();
        }
    });

    // Search input
    document.getElementById("device-search").addEventListener("input", (e) => {
        state.searchQuery = e.target.value;
        renderVisitsTable();
    });

    // Filter pill buttons
    document.querySelectorAll(".pill-btn").forEach(btn => {
        btn.addEventListener("click", () => {
            document.querySelectorAll(".pill-btn").forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            state.filterStatus = btn.dataset.filter;
            renderVisitsTable();
        });
    });

    // Modal Close Button & backdrop click
    document.getElementById("modal-close-btn").addEventListener("click", () => {
        document.getElementById("device-modal").style.display = "none";
    });
    document.getElementById("device-modal").addEventListener("click", (e) => {
        if (e.target.id === "device-modal") {
            document.getElementById("device-modal").style.display = "none";
        }
    });

    // Sliders
    const thresholdSlider = document.getElementById("threshold-slider");
    const thresholdVal = document.getElementById("threshold-val");
    thresholdSlider.addEventListener("input", (e) => {
        state.threshold = parseFloat(e.target.value);
        thresholdVal.textContent = state.threshold.toFixed(2);
        debounceUpdate();
    });

    const minDurSlider = document.getElementById("min-duration-slider");
    const minDurVal = document.getElementById("min-duration-val");
    minDurSlider.addEventListener("input", (e) => {
        state.minMinutes = parseInt(e.target.value);
        minDurVal.textContent = `${state.minMinutes} min`;
        debounceUpdate();
    });

    // Scrubber
    document.getElementById("scrubber-slider").addEventListener("input", (e) => {
        if (state.mode === "live") setMode("replay");
        const ts = parseInt(e.target.value);
        state.currentTime = ts;
        updateTimeDisplays(ts);
        debounceUpdate();
    });
}

function setupScrubber(minTs, maxTs) {
    const scrubber = document.getElementById("scrubber-slider");
    scrubber.min = minTs;
    scrubber.max = maxTs;
    scrubber.value = state.currentTime || minTs;
}

function setMode(newMode) {
    state.mode = newMode;
    document.getElementById("mode-live-btn").classList.toggle("active", newMode === "live");
    document.getElementById("mode-replay-btn").classList.toggle("active", newMode === "replay");

    if (newMode === "live") {
        stopPlayLoop();
        updateStatusBadge("live", "LIVE");
        initWebSocket();
        fetchTimeseries();
    } else {
        if (state.ws) {
            state.ws.onclose = null;
            state.ws.close();
        }
        updateStatusBadge("replay", "REPLAY");
    }
}

function togglePlayPause() {
    state.isPlaying = !state.isPlaying;
    const btn = document.getElementById("btn-play-pause");
    btn.textContent = state.isPlaying ? "⏸" : "▶";
    if (state.isPlaying) {
        if (state.mode === "live") setMode("replay");
        startPlayLoop();
    } else {
        stopPlayLoop();
    }
}

function startPlayLoop() {
    stopPlayLoop();
    const intervalMs = Math.max(100, Math.round(60000 / state.speed));
    state.playInterval = setInterval(() => {
        if (!state.maxTime || !state.currentTime) return;
        state.currentTime += 60;
        if (state.currentTime > state.maxTime) {
            state.currentTime = state.minTime;
        }
        document.getElementById("scrubber-slider").value = state.currentTime;
        updateTimeDisplays(state.currentTime);
        fetchSnapshot(state.currentTime);
    }, intervalMs);
}

function stopPlayLoop() {
    if (state.playInterval) clearInterval(state.playInterval);
    state.playInterval = null;
}

function restartPlayLoop() {
    if (state.isPlaying) startPlayLoop();
}

function debounceUpdate() {
    clearTimeout(state.debounceTimer);
    state.debounceTimer = setTimeout(() => {
        const asOf = state.mode === "replay" ? state.currentTime : null;
        fetchSnapshot(asOf);
        fetchTimeseries();
        if (state.mode === "live") {
            initWebSocket();
        }
    }, 250);
}

function updateTimeDisplays(epochTs) {
    if (!epochTs) return;
    const d = new Date(epochTs * 1000);
    const dtStr = isRealtimeEpoch(epochTs)
        ? d.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" })
        : d.toISOString().substr(11, 8) + " UTC";
    document.getElementById("time-display").textContent = dtStr;
    document.getElementById("scrubber-time-val").textContent = dtStr;
}

function initMobileTabs() {
    const tabBtns = document.querySelectorAll(".mobile-tab-btn");
    const floorplanPanel = document.getElementById("panel-floorplan");
    const detailsPanel = document.getElementById("panel-details");

    if (floorplanPanel) floorplanPanel.classList.add("active-mobile-panel");

    tabBtns.forEach(btn => {
        btn.addEventListener("click", () => {
            tabBtns.forEach(b => b.classList.remove("active"));
            btn.classList.add("active");

            const tab = btn.dataset.tab;
            if (tab === "floorplan") {
                if (floorplanPanel) floorplanPanel.classList.add("active-mobile-panel");
                if (detailsPanel) detailsPanel.classList.remove("active-mobile-panel");
            } else {
                if (floorplanPanel) floorplanPanel.classList.remove("active-mobile-panel");
                if (detailsPanel) detailsPanel.classList.add("active-mobile-panel");
                if (state.chart) {
                    setTimeout(() => state.chart.resize(), 50);
                }
            }
        });
    });

    window.addEventListener("resize", () => {
        if (window.innerWidth > 767) {
            if (floorplanPanel) floorplanPanel.classList.remove("active-mobile-panel");
            if (detailsPanel) detailsPanel.classList.remove("active-mobile-panel");
        } else {
            const activeTab = document.querySelector(".mobile-tab-btn.active")?.dataset.tab || "floorplan";
            if (activeTab === "floorplan") {
                if (floorplanPanel) floorplanPanel.classList.add("active-mobile-panel");
                if (detailsPanel) detailsPanel.classList.remove("active-mobile-panel");
            } else {
                if (floorplanPanel) floorplanPanel.classList.remove("active-mobile-panel");
                if (detailsPanel) detailsPanel.classList.add("active-mobile-panel");
            }
        }
        if (state.chart) state.chart.resize();
    });
}

