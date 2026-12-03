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
    let simMode = false;
    let manualSimOverride = false;
    let isReplaying = false;
    let prevBackendSimRunning = false;
    let lastResetSeq = null;
    let currentOccupancy = getDefaultOccupancy();

    function getEmptyOccupancy() {
        return [
            ...ZONES.map((z) => ({
                zone: z.name,
                room_id: z.id,
                current: 0,
                seen: 0,
                filtered: 0,
                capacity: z.cap,
            })),
            { zone: "Corridor", room_id: "CORR", current: 0, seen: 0, filtered: 0, capacity: 0 },
        ];
    }

    function handleDbReset() {
        manualSimOverride = false;
        simMode = false;
        isReplaying = false;
        onSimModeChange(false);
        currentOccupancy = getEmptyOccupancy();
        if (onReset) onReset(currentOccupancy);
    }

    async function fetchInitialOccupancy() {
        try {
            const [occResp, snapResp, statusResp] = await Promise.all([
                fetch("/api/occupancy"),
                fetch("/snapshot"),
                fetch("/simulate/status"),
            ]);
            if (!occResp.ok) throw new Error("Failed occupancy fetch");
            const data = await occResp.json();
            const snapData = snapResp.ok ? await snapResp.json() : { visits: [] };
            const statusData = statusResp.ok ? await statusResp.json() : {};
            if (typeof statusData.reset_seq === "number") {
                lastResetSeq = statusData.reset_seq;
            }
            if (onBackendSimState && "running" in statusData) {
                onBackendSimState(Boolean(statusData.running));
            }
            const hasDbActivity =
                Boolean(statusData.has_events) ||
                data.some((r) => (r.current || 0) > 0 || (r.seen || 0) > 0);
            if (hasDbActivity) {
                currentOccupancy = data;
                if (!manualSimOverride) {
                    simMode = false;
                    onSimModeChange(false);
                }
                onOccupancy(currentOccupancy, true, snapData.as_of_ts, snapData.visits || []);
            } else {
                // Backend is reachable and DB is empty/reset: stay synced at 0 unless user explicitly toggled Offline Sim.
                currentOccupancy = getEmptyOccupancy();
                if (!manualSimOverride || !simMode) {
                    simMode = false;
                    onSimModeChange(false);
                    onOccupancy(currentOccupancy, true, null, []);
                } else {
                    currentOccupancy = getDefaultOccupancy();
                    onOccupancy(currentOccupancy, true, null, []);
                }
            }
        } catch (err) {
            console.warn("Backend unreachable, using offline simulation:", err);
            simMode = true;
            onSimModeChange(true);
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
            try {
                const payload = JSON.parse(msg.data);
                if (typeof payload.reset_seq === "number") {
                    if (lastResetSeq !== null && payload.reset_seq > lastResetSeq) {
                        lastResetSeq = payload.reset_seq;
                        handleDbReset();
                        return;
                    }
                    lastResetSeq = payload.reset_seq;
                }
                if (payload.type === "reset") {
                    handleDbReset();
                    return;
                }
                if (isReplaying) return;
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

                    const totalActivity = payload.rooms.reduce(
                        (acc, r) => acc + (r.current || 0) + (r.seen || 0),
                        0
                    );
                    if (backendRunning && !manualSimOverride) {
                        simMode = false;
                        onSimModeChange(false);
                    }
                    if (!simMode && (totalActivity > 0 || backendRunning || payload.ts === null)) {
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
        handleDbReset,
        resumeLive,
        isSimEnabled,
        getOccupancySnapshot,
    };
}
