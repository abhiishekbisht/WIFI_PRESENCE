/**
 * Campus Flow 3D - Main Application Entry & 60fps Render Loop
 */

import { createCampusScene, ZONES, CORRIDOR_ZONE } from "./scene/campusScene.js";
import { buildCampusSeating } from "./seating/seatingBuilder.js";
import { createAgentManager } from "./agents/studentAgents.js";
import { createMovementFeed, getDefaultOccupancy } from "./hooks/useMovementFeed.js";

document.addEventListener("DOMContentLoaded", async () => {
    const viewport = document.getElementById("viewport-3d");
    const canvas = document.getElementById("campus-canvas");
    const tooltipEl = document.getElementById("room-tooltip-3d");

    const campus = createCampusScene(canvas, viewport);
    const seating = buildCampusSeating(campus.scene, campus.addBox);
    const agents = createAgentManager(campus.scene, seating);

    const feedList = [];
    const feedEl = document.getElementById("event-feed");
    const hudGrid = document.getElementById("zone-hud-grid");
    const statusBadge = document.getElementById("conn-badge");
    const statusText = document.getElementById("conn-text");
    const clockEl = document.getElementById("movement-clock");
    const simToggle = document.getElementById("toggle-sim-mode");
    const colorToggle = document.getElementById("toggle-state-color");
    const btnFollow = document.getElementById("btn-follow-student");
    const btnClassChange = document.getElementById("btn-class-change");
    const btnLiveSim = document.getElementById("btn-live-sim-3d");
    const btnFullDay = document.getElementById("btn-full-day-3d");
    const btnReset3d = document.getElementById("btn-reset-3d");
    const scrubber = document.getElementById("history-scrubber");
    const scrubberVal = document.getElementById("history-time-val");
    const btnResumeLive = document.getElementById("btn-resume-live");

    let backendSimRunning = false;
    function formatEpoch(ts) {
        const d = new Date(ts * 1000);
        if (Math.abs(Date.now() / 1000 - ts) < 86400) {
            return d.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
        }
        return d.toISOString().substr(11, 8) + " UTC";
    }

    function syncLiveSimBtn(running) {
        backendSimRunning = Boolean(running);
        if (!btnLiveSim) return;
        btnLiveSim.textContent = backendSimRunning ? "Stop Sim" : "Live Sim";
        btnLiveSim.classList.toggle("btn-outline-danger", backendSimRunning);
        btnLiveSim.classList.toggle("btn-primary", !backendSimRunning);
    }

    const sumPresentEl = document.getElementById("sum-present");
    const sumFilteredEl = document.getElementById("sum-filtered");
    const sumTransitEl = document.getElementById("sum-transit");
    const totalSeenBadge = document.getElementById("total-seen-badge");

    let followTarget = null;
    let simElapsed = 0;
    let hudTimer = 0;
    let selectedRoomId = null;
    let filterStatus = "all";
    let searchQuery = "";
    let liveVisits = [];
    let latestZoneStats = getDefaultOccupancy();
    const seenOffsetByZone = {};
    const filteredByZone = {};
    ZONES.forEach((z) => {
        seenOffsetByZone[z.id] = z.defaultSeen;
        filteredByZone[z.id] = Math.max(0, z.defaultSeen - z.defaultNow);
    });

    const roomNameById = { CORR: "Corridor" };
    ZONES.forEach((z) => { roomNameById[z.id] = z.name; });

    const tbody3d = document.getElementById("visits-tbody-3d");
    const visitsCount3d = document.getElementById("visits-count-3d");
    const visitsScope3d = document.getElementById("visits-scope-3d");
    const btnClearRoom3d = document.getElementById("btn-clear-room-3d");
    const searchInput3d = document.getElementById("device-search-3d");

    function selectRoomFilter(roomId) {
        selectedRoomId = roomId || null;
        if (visitsScope3d) {
            visitsScope3d.textContent = selectedRoomId
                ? `(${roomNameById[selectedRoomId] || selectedRoomId})`
                : "(All Rooms)";
        }
        if (btnClearRoom3d) {
            btnClearRoom3d.style.display = selectedRoomId ? "inline-flex" : "none";
        }
        renderVisitsTable3d();
    }

    function openDeviceModal3d(v) {
        const modal = document.getElementById("device-modal-3d");
        if (!modal) return;
        document.getElementById("modal3d-device-id").textContent = v.device_id;
        document.getElementById("modal3d-device-room").textContent =
            `Location: ${roomNameById[v.room_id] || v.room_id} (${v.room_id})`;

        const statusEl = document.getElementById("modal3d-stat-status");
        statusEl.className = v.present ? "tag-present font-mono" : "tag-filtered font-mono";
        statusEl.textContent = v.present ? "CONFIRMED PRESENT" : "FILTERED (NOISE/WALK-BY)";

        document.getElementById("modal3d-stat-conf").textContent = `${v.confidence.toFixed(2)} / 1.00`;
        document.getElementById("modal3d-stat-duration").textContent = `${Math.round(v.duration_sec / 60)} min (${v.duration_sec}s)`;
        document.getElementById("modal3d-stat-rssi").textContent = `${v.rssi_mean.toFixed(1)} dB (std: ${v.rssi_std.toFixed(1)})`;

        document.getElementById("modal3d-score-dur").textContent = `${(v.duration_score * 0.40).toFixed(3)} (${(v.duration_score * 100).toFixed(0)}%)`;
        document.getElementById("modal3d-bar-dur").style.width = `${Math.round(v.duration_score * 100)}%`;

        document.getElementById("modal3d-score-ap").textContent = `${(v.ap_score * 0.25).toFixed(3)} (${(v.ap_score * 100).toFixed(0)}%)`;
        document.getElementById("modal3d-bar-ap").style.width = `${Math.round(v.ap_score * 100)}%`;

        document.getElementById("modal3d-score-rssi").textContent = `${(v.rssi_score * 0.20).toFixed(3)} (${(v.rssi_score * 100).toFixed(0)}%)`;
        document.getElementById("modal3d-bar-rssi").style.width = `${Math.round(v.rssi_score * 100)}%`;

        document.getElementById("modal3d-score-cln").textContent = `${(v.clean_score * 0.15).toFixed(3)} (${(v.clean_score * 100).toFixed(0)}%)`;
        document.getElementById("modal3d-bar-cln").style.width = `${Math.round(v.clean_score * 100)}%`;

        modal.style.display = "flex";
    }

    function buildSimulatedVisits() {
        const rows = [];
        agents.students.forEach((stu) => {
            if (stu.state === "EXITED") return;
            const zi = stu.seat ? stu.seat.zi : 5;
            const roomId = zi < 5 ? ZONES[zi].id : "CORR";
            const isSeated = stu.state === "STAYING";
            rows.push({
                device_id: `${stu.id.toLowerCase()}_sim_${roomId.toLowerCase()}`,
                room_id: roomId,
                duration_sec: isSeated ? 720 : 25,
                rssi_mean: isSeated ? -54.0 : -77.5,
                rssi_std: isSeated ? 1.8 : 6.4,
                duration_score: isSeated ? 0.85 : 0.05,
                ap_score: isSeated ? 1.0 : 0.4,
                rssi_score: isSeated ? 0.9 : 0.25,
                clean_score: isSeated ? 1.0 : 0.0,
                confidence: isSeated ? 0.92 : 0.17,
                present: isSeated,
                active: true,
            });
        });
        return rows;
    }

    function renderVisitsTable3d() {
        if (!tbody3d) return;
        let rawList = (!feed.isSimEnabled() && liveVisits.length > 0) ? liveVisits : buildSimulatedVisits();
        if (selectedRoomId) {
            rawList = rawList.filter((v) => v.room_id === selectedRoomId);
        }

        const totalCount = rawList.length;
        const presCount = rawList.filter((v) => v.present).length;
        const noiseCount = rawList.filter((v) => !v.present).length;

        const pillAll = document.querySelector(".visits-section-3d .pill-btn[data-filter='all']");
        const pillPres = document.querySelector(".visits-section-3d .pill-btn[data-filter='present']");
        const pillNoise = document.querySelector(".visits-section-3d .pill-btn[data-filter='filtered']");
        if (pillAll) pillAll.textContent = `All (${totalCount})`;
        if (pillPres) pillPres.textContent = `Present (${presCount})`;
        if (pillNoise) pillNoise.textContent = `Noise (${noiseCount})`;

        let list = rawList;
        if (filterStatus === "present") list = list.filter((v) => v.present);
        else if (filterStatus === "filtered") list = list.filter((v) => !v.present);

        if (searchQuery) {
            const q = searchQuery.toLowerCase();
            list = list.filter(
                (v) =>
                    (v.device_id && v.device_id.toLowerCase().includes(q)) ||
                    (v.room_id && v.room_id.toLowerCase().includes(q))
            );
        }

        if (visitsCount3d) visitsCount3d.textContent = `${list.length} visits`;
        tbody3d.innerHTML = "";

        if (list.length === 0) {
            tbody3d.innerHTML = `<tr><td colspan="6" class="table-empty">No device visits match current filter</td></tr>`;
            return;
        }

        list.sort((a, b) => b.confidence - a.confidence);
        list.slice(0, 120).forEach((v) => {
            const tr = document.createElement("tr");
            const wDur = Math.round(v.duration_score * 40);
            const wAp = Math.round(v.ap_score * 25);
            const wRssi = Math.round(v.rssi_score * 20);
            const wCln = Math.round(v.clean_score * 15);
            const roomLabel = roomNameById[v.room_id] || v.room_id;
            const durMin = Math.max(1, Math.round(v.duration_sec / 60));
            tr.innerHTML = `
                <td><span class="room-badge font-mono">${roomLabel}</span></td>
                <td class="font-mono" title="${v.device_id}"><strong>${String(v.device_id).slice(0, 8)}</strong>…</td>
                <td class="font-mono">${durMin}m</td>
                <td class="font-mono">${v.rssi_mean.toFixed(0)} dB</td>
                <td>
                    <div class="conf-bar-container">
                        <span class="conf-val font-mono">${v.confidence.toFixed(2)}</span>
                        <div class="stacked-bar">
                            <div class="seg seg-dur" style="width: ${wDur}%;"></div>
                            <div class="seg seg-ap" style="width: ${wAp}%;"></div>
                            <div class="seg seg-rssi" style="width: ${wRssi}%;"></div>
                            <div class="seg seg-cln" style="width: ${wCln}%;"></div>
                        </div>
                    </div>
                </td>
                <td><span class="${v.present ? "tag-present" : "tag-filtered"}">${v.present ? "CONFIRMED PRESENT" : "FILTERED NOISE"}</span></td>
            `;
            tr.addEventListener("click", () => openDeviceModal3d(v));
            tbody3d.appendChild(tr);
        });
    }

    // Build HUD Cards (5 rooms + Corridor)
    const hudZones = [...ZONES, CORRIDOR_ZONE];
    const hudCards = hudZones.map((Z) => {
        const card = document.createElement("div");
        card.className = "hud-card";
        card.innerHTML = `
            <div class="hud-card-top">
                <span class="hud-zone-name">${Z.name}</span>
                <span class="hud-zone-count font-mono">0 / ${Z.cap || "transit"}</span>
            </div>
            <div class="hud-bar-track"><div class="hud-bar-fill"></div></div>
            <div class="hud-card-sub font-mono">seen 0 · ${Z.apIds.join(", ")}</div>
        `;
        card.addEventListener("click", () => {
            followTarget = null;
            btnFollow.textContent = "Follow Student";
            campus.setCameraPreset(Z.id);
            selectRoomFilter(Z.id);
        });
        hudGrid.appendChild(card);
        return card;
    });

    function pushFeedEvent(ev) {
        const dt = new Date((ev.ts || Math.floor(Date.now() / 1000)) * 1000);
        const timeStr = dt.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
        const fromAp = ev.from_ap || (ev.from_zone === "Corridor" ? "AP_CORR" : "EXT");
        const toAp = ev.to_ap || ev.ap_id || "";
        const item = {
            ...ev,
            fromAp,
            toAp,
            timeStr,
        };
        feedList.unshift(item);
        if (feedList.length > 10) feedList.length = 10;

        feedEl.innerHTML = feedList
            .map(
                (f) => `
            <div class="feed-item">
                <div class="feed-item-top">
                    <span class="feed-id font-mono">${f.student_hash}</span>
                    <span class="feed-time font-mono">${f.timeStr}</span>
                </div>
                <div class="feed-route">${f.from_zone} &rarr; <strong>${f.to_zone}</strong></div>
                <div class="feed-ap-handoff font-mono">AP: ${f.fromAp} &rarr; ${f.toAp}</div>
            </div>
        `
            )
            .join("");
    }

    function refreshHud(useLiveAgentCounts) {
        const counts = agents.getCountsPerZone();
        let totalPres = 0;
        let totalFilt = 0;
        let totalSeen = 0;

        hudZones.forEach((Z, i) => {
            const card = hudCards[i];
            const countEl = card.querySelector(".hud-zone-count");
            const fillEl = card.querySelector(".hud-bar-fill");
            const subEl = card.querySelector(".hud-card-sub");

            const stat = latestZoneStats.find((s) => s.room_id === Z.id || s.zone === Z.name);
            const nowCount = useLiveAgentCounts ? counts[i] : (stat ? stat.current : counts[i]);
            const seenCount = stat ? stat.seen : (seenOffsetByZone[Z.id] || 0);
            const filtCount = stat && typeof stat.filtered === "number"
                ? stat.filtered
                : Math.max(0, seenCount - nowCount);

            totalSeen += seenCount;
            totalFilt += filtCount;

            if (i < 5) {
                totalPres += nowCount;
                const ratio = Z.cap > 0 ? nowCount / Z.cap : 0;
                countEl.textContent = `${nowCount} / ${Z.cap}`;
                fillEl.style.width = `${Math.min(100, ratio * 100).toFixed(1)}%`;
                fillEl.className =
                    "hud-bar-fill " + (ratio > 0.9 ? "fill-danger" : ratio > 0.75 ? "fill-warning" : "fill-ok");
                subEl.textContent = `seen ${seenCount} · filtered ${filtCount} · ${Z.apIds[0]}`;
                campus.updateZoneLabel(i, `${nowCount}/${Z.cap}`);
            } else {
                const transitCount = counts[5];
                countEl.textContent = `${transitCount} moving`;
                fillEl.style.width = `${Math.min(100, transitCount * 8)}%`;
                fillEl.className = "hud-bar-fill fill-warning";
                subEl.textContent = `filtered ${filtCount} · ${Z.apIds[0]}`;
                campus.updateZoneLabel(i, `${transitCount} moving`);
            }
        });

        if (sumPresentEl) sumPresentEl.textContent = totalPres;
        if (sumFilteredEl) sumFilteredEl.textContent = totalFilt;
        if (sumTransitEl) sumTransitEl.textContent = counts[5];
        if (totalSeenBadge) totalSeenBadge.textContent = `${totalSeen} seen`;
    }

    const feed = createMovementFeed({
        onOccupancy: (rooms, resetScene, ts, visits) => {
            latestZoneStats = rooms;
            if (Array.isArray(visits)) {
                liveVisits = visits;
            }
            rooms.forEach((r) => {
                if (r.room_id && typeof r.seen === "number") {
                    seenOffsetByZone[r.room_id] = r.seen;
                }
            });
            if (resetScene) {
                agents.seedInitialOccupancy(rooms);
            } else {
                agents.reconcileOccupancy(rooms);
            }
            if (ts) {
                clockEl.textContent = formatEpoch(ts);
            }
            refreshHud(false);
            renderVisitsTable3d();
        },
        onEvent: (ev) => {
            agents.handleMovementEvent(ev);
            pushFeedEvent(ev);
        },
        onConnectionState: (state) => {
            statusBadge.className = `status-badge ${state === "connected" ? "live" : "disconnected"}`;
            statusText.textContent = state === "connected" ? "LIVE WS" : "RECONNECTING";
        },
        onSimModeChange: (enabled) => {
            simToggle.checked = enabled;
        },
        onBackendSimState: (running) => {
            syncLiveSimBtn(running);
        },
        onReset: () => {
            feedList.length = 0;
            feedEl.innerHTML = `<div class="feed-empty">Database reset — waiting for telemetry...</div>`;
            ZONES.forEach((z) => { seenOffsetByZone[z.id] = 0; });
            agents.seedInitialOccupancy(
                ZONES.map((z) => ({ zone: z.name, room_id: z.id, current: 0, seen: 0, capacity: z.cap }))
            );
            refreshHud(false);
        },
        onHistoryLoaded: (hist) => {
            if (hist && hist.min_ts && hist.max_ts) {
                scrubber.min = hist.min_ts;
                scrubber.max = hist.max_ts;
                scrubber.value = hist.max_ts;
                scrubber.disabled = false;
                scrubberVal.textContent = formatEpoch(hist.max_ts);
            }
            if (hist && Array.isArray(hist.events)) {
                hist.events.slice(-10).forEach(pushFeedEvent);
            }
        },
    });

    // Camera Presets Toolbar
    const presetButtons = [
        { label: "Overview", preset: "overview" },
        { label: "Top-Down", preset: "topdown" },
        ...ZONES.map((z) => ({ label: z.name, preset: z.id })),
        { label: "Corridor", preset: "CORR" },
    ];
    const presetContainer = document.getElementById("camera-presets");
    presetButtons.forEach(({ label, preset }) => {
        const btn = document.createElement("button");
        btn.className = "cam-btn";
        btn.textContent = label;
        btn.addEventListener("click", () => {
            followTarget = null;
            btnFollow.textContent = "Follow Student";
            campus.setCameraPreset(preset);
            selectRoomFilter(preset === "overview" || preset === "topdown" ? null : preset);
        });
        presetContainer.appendChild(btn);
    });

    btnFollow.addEventListener("click", () => {
        if (followTarget) {
            followTarget = null;
            btnFollow.textContent = "Follow Student";
            campus.setCameraPreset("overview");
            return;
        }
        const stu = agents.getRandomMovingStudent();
        if (stu) {
            followTarget = stu;
            btnFollow.textContent = "Stop Following";
        }
    });

    btnClassChange.addEventListener("click", () => {
        agents.triggerClassChangeBurst((ev) => {
            const zi = ZONES.findIndex((z) => z.name === ev.to_zone);
            if (zi >= 0) seenOffsetByZone[ZONES[zi].id] = (seenOffsetByZone[ZONES[zi].id] || 0) + 1;
            pushFeedEvent(ev);
        });
    });

    simToggle.addEventListener("change", (e) => {
        feed.setSimMode(e.target.checked);
    });

    if (btnLiveSim) {
        btnLiveSim.addEventListener("click", async () => {
            btnLiveSim.disabled = true;
            try {
                if (backendSimRunning) {
                    await fetch("/simulate/stop", { method: "POST" });
                    syncLiveSimBtn(false);
                } else {
                    feedList.length = 0;
                    feedEl.innerHTML = `<div class="feed-empty">Starting live stream...</div>`;
                    feed.setSimMode(false);
                    const res = await fetch("/simulate/live?realtime=true", { method: "POST" });
                    if (!res.ok) throw new Error("Live simulation failed");
                    syncLiveSimBtn(true);
                    await feed.fetchInitialOccupancy();
                }
            } catch (err) {
                console.error("3D Live Sim error:", err);
            } finally {
                btnLiveSim.disabled = false;
            }
        });
    }

    if (btnFullDay) {
        btnFullDay.addEventListener("click", async () => {
            const orig = btnFullDay.textContent;
            btnFullDay.disabled = true;
            btnFullDay.textContent = "Loading...";
            try {
                const res = await fetch("/simulate", { method: "POST" });
                if (!res.ok) throw new Error("Full day simulation failed");
                syncLiveSimBtn(false);
                feed.setSimMode(false);
                await feed.fetchHistory(480);
                const minTs = parseInt(scrubber.min, 10);
                const maxTs = parseInt(scrubber.max, 10);
                if (!Number.isNaN(minTs) && !Number.isNaN(maxTs)) {
                    const peakTs = Math.min(maxTs, minTs + 3600);
                    scrubber.value = peakTs;
                    scrubberVal.textContent = formatEpoch(peakTs);
                    clockEl.textContent = formatEpoch(peakTs);
                    btnResumeLive.style.display = "inline-flex";
                    await feed.fetchOccupancyAt(peakTs);
                }
            } catch (err) {
                console.error("3D Full Day error:", err);
            } finally {
                btnFullDay.disabled = false;
                btnFullDay.textContent = orig;
            }
        });
    }

    if (btnReset3d) {
        btnReset3d.addEventListener("click", async () => {
            if (confirm("Reset database events?")) {
                await fetch("/reset", { method: "POST" });
                syncLiveSimBtn(false);
                feedList.length = 0;
                feedEl.innerHTML = `<div class="feed-empty">Database cleared.</div>`;
                feed.setSimMode(true);
            }
        });
    }

    colorToggle.addEventListener("change", (e) => {
        agents.setColorByState(e.target.checked);
    });

    // Table filter pills, search, room clear, and modal close
    document.querySelectorAll(".visits-section-3d .pill-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            document.querySelectorAll(".visits-section-3d .pill-btn").forEach((b) => b.classList.remove("active"));
            btn.classList.add("active");
            filterStatus = btn.dataset.filter;
            renderVisitsTable3d();
        });
    });

    if (searchInput3d) {
        searchInput3d.addEventListener("input", (e) => {
            searchQuery = e.target.value;
            renderVisitsTable3d();
        });
    }

    if (btnClearRoom3d) {
        btnClearRoom3d.addEventListener("click", () => {
            selectRoomFilter(null);
            campus.setCameraPreset("overview");
        });
    }

    const modalCloseBtn3d = document.getElementById("modal3d-close-btn");
    const modalBackdrop3d = document.getElementById("device-modal-3d");
    if (modalCloseBtn3d && modalBackdrop3d) {
        modalCloseBtn3d.addEventListener("click", () => {
            modalBackdrop3d.style.display = "none";
        });
        modalBackdrop3d.addEventListener("click", (e) => {
            if (e.target.id === "device-modal-3d") modalBackdrop3d.style.display = "none";
        });
    }

    // Hover Tooltip tracking
    let hoveredZone = null;
    canvas.addEventListener("pointermove", (e) => {
        if (hoveredZone) {
            const rect = viewport.getBoundingClientRect();
            tooltipEl.style.left = `${Math.min(rect.width - 180, e.clientX - rect.left + 14)}px`;
            tooltipEl.style.top = `${Math.max(8, e.clientY - rect.top - 10)}px`;
        }
    });

    // History Time Scrubber
    let scrubTimer = null;
    scrubber.addEventListener("input", (e) => {
        const ts = parseInt(e.target.value, 10);
        scrubberVal.textContent = formatEpoch(ts);
        clockEl.textContent = formatEpoch(ts);
        btnResumeLive.style.display = "inline-flex";
        clearTimeout(scrubTimer);
        scrubTimer = setTimeout(() => {
            feed.fetchOccupancyAt(ts);
        }, 160);
    });

    btnResumeLive.addEventListener("click", () => {
        btnResumeLive.style.display = "none";
        feed.resumeLive();
    });

    // Initialize default occupancy -> fetch real API -> connect WebSocket
    agents.seedInitialOccupancy(getDefaultOccupancy());
    refreshHud(true);
    renderVisitsTable3d();
    await feed.fetchInitialOccupancy();
    await feed.fetchHistory();
    feed.connectWebSocket();

    // Main 60fps Animation Loop
    let lastNow = performance.now();
    function animate(now) {
        const dt = Math.min(0.05, (now - lastNow) / 1000);
        const t = now / 1000;
        lastNow = now;

        if (feed.isSimEnabled()) {
            simElapsed += dt;
            if (simElapsed >= 2.8) {
                simElapsed = 0;
                agents.stepSimulationCycle((ev) => {
                    const zi = ZONES.findIndex((z) => z.name === ev.to_zone);
                    if (zi >= 0) seenOffsetByZone[ZONES[zi].id] = (seenOffsetByZone[ZONES[zi].id] || 0) + 1;
                    pushFeedEvent(ev);
                });
                clockEl.textContent = new Date().toLocaleTimeString([], {
                    hour12: false,
                    hour: "2-digit",
                    minute: "2-digit",
                    second: "2-digit",
                });
                renderVisitsTable3d();
            }
        }

        agents.update(dt, t);

        let followPos = null;
        if (followTarget) {
            if (agents.students.includes(followTarget) && followTarget.path.length > 0) {
                followPos = followTarget.group.position;
            } else {
                followTarget = null;
                btnFollow.textContent = "Follow Student";
                campus.setCameraPreset("overview");
            }
        }

        campus.updateHover((idx, zoneObj) => {
            hoveredZone = zoneObj;
            if (!zoneObj) {
                tooltipEl.style.display = "none";
                return;
            }
            const counts = agents.getCountsPerZone();
            const stat = latestZoneStats.find((s) => s.room_id === zoneObj.id || s.zone === zoneObj.name);
            const cur = feed.isSimEnabled() ? (counts[idx] || 0) : (stat ? stat.current : (counts[idx] || 0));
            const seen = stat ? stat.seen : (seenOffsetByZone[zoneObj.id] || 0);
            const filt = stat && typeof stat.filtered === "number" ? stat.filtered : Math.max(0, seen - cur);
            tooltipEl.innerHTML =
                idx < 5
                    ? `<strong>${zoneObj.name} (${zoneObj.apIds.join(", ")})</strong><br><span class="font-mono">Present: ${cur} · Filtered: ${filt} · Seen: ${seen} · Cap: ${zoneObj.cap}</span>`
                    : `<strong>${zoneObj.name} (${zoneObj.apIds[0]})</strong><br><span class="font-mono">Moving: ${counts[5] || 0} · Filtered: ${filt}</span>`;
            tooltipEl.style.display = "block";
        });

        campus.updateCameraAndPulse(t, followPos);

        hudTimer += dt;
        if (hudTimer >= 0.35) {
            hudTimer = 0;
            refreshHud(feed.isSimEnabled());
        }

        campus.renderer.render(campus.scene, campus.camera);
        requestAnimationFrame(animate);
    }

    requestAnimationFrame(animate);
});
