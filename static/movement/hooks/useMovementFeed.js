/**
 * Campus Flow 3D - Live WebSocket Feed, Occupancy Sync, History Scrubber & Simulation Hook
 */

import { ZONES } from "../scene/campusScene.js";

export function getDefaultOccupancy() {
    return [
        ...ZONES.map((z) => ({
            zone: z.name,
            room_id: z.id,
            current: z.defaultNow,
            seen: z.defaultSeen,
            filtered: Math.max(0, z.defaultSeen - z.defaultNow),
            capacity: z.cap,
        })),
        { zone: "Corridor", room_id: "CORR", current: 0, seen: 0, filtered: 0, capacity: 0 },
    ];
}

export function createMovementFeed({
    onOccupancy,
    onEvent,
    onConnectionState,
    onSimModeChange,
    onBackendSimState,
    onHistoryLoaded,
    onReset,
}) {
    let ws = null;
    let reconnectTimer = null;
    let simMode = true;
    let manualSimOverride = false;
    let isReplaying = false;
    let prevBackendSimRunning = false;
    let currentOccupancy = getDefaultOccupancy();

    async function fetchInitialOccupancy() {
        try {
            const [occResp, snapResp] = await Promise.all([
                fetch("/api/occupancy"),
                fetch("/snapshot"),
            ]);
            if (!occResp.ok) throw new Error("Failed occupancy fetch");
            const data = await occResp.json();
            const snapData = snapResp.ok ? await snapResp.json() : { visits: [] };
            const totalCurrent = data.reduce((acc, r) => acc + (r.current || 0), 0);
            if (totalCurrent > 0) {
                currentOccupancy = data;
                if (!manualSimOverride) {
                    simMode = false;
                    onSimModeChange(false);
                }
                onOccupancy(currentOccupancy, true, snapData.as_of_ts, snapData.visits || []);
            } else {
                currentOccupancy = getDefaultOccupancy();
                if (!manualSimOverride) {
                    simMode = true;
                    onSimModeChange(true);
                }
                onOccupancy(currentOccupancy, true, null, []);
            }
        } catch (err) {
            console.warn("Using default occupancy data:", err);
            currentOccupancy = getDefaultOccupancy();
            onOccupancy(currentOccupancy, true, null, []);
        }
    }

    async function fetchHistory(minutes = 480) {
        try {
            const resp = await fetch(`/api/movement/history?minutes=${minutes}`);
            if (!resp.ok) return;
            const hist = await resp.json();
            if (onHistoryLoaded) onHistoryLoaded(hist);
        } catch (err) {
            console.warn("History fetch skipped:", err);
        }
    }

    async function fetchOccupancyAt(epochTs) {
        isReplaying = true;
        try {
            const [occResp, snapResp] = await Promise.all([
                fetch(`/api/occupancy?at=${encodeURIComponent(epochTs)}`),
                fetch(`/snapshot?at=${encodeURIComponent(epochTs)}`),
            ]);
            if (!occResp.ok) return;
            const data = await occResp.json();
            const snapData = snapResp.ok ? await snapResp.json() : { visits: [] };
            currentOccupancy = data;
            onOccupancy(currentOccupancy, false, epochTs, snapData.visits || []);
        } catch (err) {
            console.error("Replay occupancy fetch failed:", err);
        }
    }

    function connectWebSocket() {
        if (ws) {
            ws.onclose = null;
            ws.close();
        }
        const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
        ws = new WebSocket(`${proto}//${window.location.host}/ws/events`);

        ws.onopen = () => {
            if (onConnectionState) onConnectionState("connected");
        };

        ws.onmessage = (msg) => {
            if (isReplaying) return;
            try {
                const payload = JSON.parse(msg.data);
                if (payload.type === "reset") {
                    if (onReset) onReset();
                    return;
                }
                if (payload.type === "event") {
                    if (simMode && !manualSimOverride) {
                        simMode = false;
                        onSimModeChange(false);
                    }
                    if (!simMode && onEvent) {
                        onEvent(payload);
                    }
                } else if (payload.type === "occupancy" && Array.isArray(payload.rooms)) {
                    const backendRunning = Boolean(payload.sim_running);
                    if (onBackendSimState) onBackendSimState(backendRunning);

                    // Auto-sync onto shared Live Sim whenever backend stream turns ON
                    if (backendRunning && !prevBackendSimRunning) {
                        manualSimOverride = false;
                        simMode = false;
                        onSimModeChange(false);
                    }
                    prevBackendSimRunning = backendRunning;

                    const totalCurrent = payload.rooms.reduce((acc, r) => acc + (r.current || 0), 0);
                    if (backendRunning && !manualSimOverride) {
                        simMode = false;
                        onSimModeChange(false);
                    }
                    if (!simMode && (totalCurrent > 0 || backendRunning)) {
                        currentOccupancy = payload.rooms;
                        onOccupancy(currentOccupancy, false, payload.ts, payload.visits || []);
                    }
                }
            } catch (e) {
                console.error("WS parse error:", e);
            }
        };

        ws.onclose = () => {
            if (onConnectionState) onConnectionState("reconnecting");
            clearTimeout(reconnectTimer);
            reconnectTimer = setTimeout(connectWebSocket, 2000);
        };
    }

    function setSimMode(enabled) {
        manualSimOverride = true;
        simMode = Boolean(enabled);
        isReplaying = false;
        onSimModeChange(simMode);
        if (simMode) {
            currentOccupancy = getDefaultOccupancy();
            onOccupancy(currentOccupancy, true);
        } else {
            fetchInitialOccupancy();
        }
    }

    function resumeLive() {
        isReplaying = false;
        fetchInitialOccupancy();
    }

    function isSimEnabled() {
        return simMode;
    }

    function getOccupancySnapshot() {
        return currentOccupancy;
    }

    return {
        fetchInitialOccupancy,
        fetchHistory,
        fetchOccupancyAt,
        connectWebSocket,
        setSimMode,
        resumeLive,
        isSimEnabled,
        getOccupancySnapshot,
    };
}
