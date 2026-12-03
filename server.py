"""FastAPI backend server for Wi-Fi presence telemetry, snapshots, and real-time monitoring."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from presence import config, db
from presence.occupancy import get_latest_event_timestamp, snapshot, timeseries


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database tables on server startup."""
    db.init_db()
    yield
    await _stop_live_simulation()


_live_sim_task: asyncio.Task | None = None
_live_sim_state: dict[str, Any] = {
    "running": False,
    "speed": 60.0,
    "events_sent": 0,
    "total_events": 0,
    "current_ts": None,
}


async def _stop_live_simulation() -> None:
    """Cancel any active background live simulation task."""
    global _live_sim_task
    if _live_sim_task and not _live_sim_task.done():
        _live_sim_task.cancel()
        try:
            await _live_sim_task
        except asyncio.CancelledError:
            pass
    _live_sim_task = None
    _live_sim_state["running"] = False


def _build_realtime_stream(
    now_ts: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Generate a calm, realistic campus stream: settled class + gradual arrivals + sparse walk-bys & transfers."""
    import random

    import numpy as np

    from presence.simulator import WiFiDaySimulator

    sim = WiFiDaySimulator(seed=int(now_ts) % 10000)
    rng = random.Random(int(now_ts) % 10000)
    np_rng = np.random.default_rng(int(now_ts) % 10000)
    warmup_events: list[dict[str, Any]] = []
    stream_events: list[dict[str, Any]] = []
    truth: list[dict[str, Any]] = []

    room_targets = [
        ("R101", 18, 5),
        ("R102", 19, 5),
        ("R103", 12, 4),
        ("LAB1", 13, 4),
        ("HALL", 27, 8),
    ]
    for room_id, settled_count, late_count in room_targets:
        aps = sim.room_to_aps.get(room_id, ["AP_CORR"])
        for idx in range(settled_count + late_count):
            mac = sim._generate_mac()
            dev_id = db.hash_device(mac)
            ap = rng.choice(aps)
            base_rssi = float(np_rng.normal(-55.0, 2.8))

            if idx < settled_count:
                arr_ts = now_ts - rng.randint(310, 450)
                dep_ts = now_ts + rng.randint(900, 1800)
                t = arr_ts
                while t <= now_ts:
                    ev_type = "connect" if t == arr_ts else "heartbeat"
                    rssi = int(np.clip(base_rssi + np_rng.normal(0, 1.5), -90, -35))
                    warmup_events.append(
                        {
                            "ts": t,
                            "mac": mac,
                            "device_id": dev_id,
                            "ap_id": ap,
                            "event_type": ev_type,
                            "rssi": rssi,
                        }
                    )
                    t += 10
                while t < dep_ts:
                    rssi = int(np.clip(base_rssi + np_rng.normal(0, 1.5), -90, -35))
                    stream_events.append(
                        {
                            "ts": t,
                            "mac": mac,
                            "device_id": dev_id,
                            "ap_id": ap,
                            "event_type": "heartbeat",
                            "rssi": rssi,
                        }
                    )
                    t += 10
                stream_events.append(
                    {
                        "ts": dep_ts,
                        "mac": mac,
                        "device_id": dev_id,
                        "ap_id": ap,
                        "event_type": "disconnect",
                        "rssi": int(np.clip(base_rssi, -90, -35)),
                    }
                )
            else:
                arr_ts = now_ts + rng.randint(8, 1750)
                dep_ts = arr_ts + rng.randint(600, 1500)
                stream_events.append(
                    {
                        "ts": arr_ts,
                        "mac": mac,
                        "device_id": dev_id,
                        "ap_id": ap,
                        "event_type": "connect",
                        "rssi": int(np.clip(base_rssi, -90, -35)),
                    }
                )
                t = arr_ts + 10
                while t < dep_ts:
                    rssi = int(np.clip(base_rssi + np_rng.normal(0, 1.5), -90, -35))
                    stream_events.append(
                        {
                            "ts": t,
                            "mac": mac,
                            "device_id": dev_id,
                            "ap_id": ap,
                            "event_type": "heartbeat",
                            "rssi": rssi,
                        }
                    )
                    t += 10
                stream_events.append(
                    {
                        "ts": dep_ts,
                        "mac": mac,
                        "device_id": dev_id,
                        "ap_id": ap,
                        "event_type": "disconnect",
                        "rssi": int(np.clip(base_rssi, -90, -35)),
                    }
                )

            truth.append(
                {
                    "device_id": dev_id,
                    "room_id": room_id,
                    "kind": "attendee",
                    "start_ts": arr_ts,
                    "end_ts": dep_ts,
                }
            )

    # Sparse real-world corridor passers-by (~1 every 35s) flagged as Filtered Noise
    for k in range(48):
        mac = sim._generate_mac()
        dev_id = db.hash_device(mac)
        arr_ts = now_ts + 5 + k * 36 + rng.randint(0, 14)
        dep_ts = arr_ts + rng.randint(6, 14)
        ap = "AP_CORR" if rng.random() < 0.75 else rng.choice(sim.all_aps)
        room_id = (
            "CORR"
            if ap == "AP_CORR"
            else next(r for r, aps in sim.room_to_aps.items() if ap in aps)
        )
        rssi = int(np.clip(np_rng.normal(-78.0, 5.0), -96, -58))
        stream_events.append(
            {
                "ts": arr_ts,
                "mac": mac,
                "device_id": dev_id,
                "ap_id": ap,
                "event_type": "connect",
                "rssi": rssi,
            }
        )
        stream_events.append(
            {
                "ts": dep_ts,
                "mac": mac,
                "device_id": dev_id,
                "ap_id": ap,
                "event_type": "disconnect",
                "rssi": rssi - 3,
            }
        )
        truth.append(
            {
                "device_id": dev_id,
                "room_id": room_id,
                "kind": "walkby",
                "start_ts": arr_ts,
                "end_ts": dep_ts,
            }
        )

    # Calm scheduled room-to-room AP handoff transfers (~1 every 38s)
    room_ids = [r for r, _, _ in room_targets]
    for k in range(28):
        mac = sim._generate_mac()
        dev_id = db.hash_device(mac)
        r_from, r_to = rng.sample(room_ids, 2)
        ap_from = rng.choice(sim.room_to_aps.get(r_from, ["AP_R101"]))
        ap_to = rng.choice(sim.room_to_aps.get(r_to, ["AP_R102"]))
        t0 = now_ts - rng.randint(180, 340)
        t_leave = now_ts + 8 + k * 38 + rng.randint(0, 12)
        t_arrive = t_leave + rng.randint(6, 10)
        t_end = t_arrive + rng.randint(300, 900)
        base_rssi = float(np_rng.normal(-56.0, 2.8))

        t = t0
        while t < t_leave:
            ev = {
                "ts": t,
                "mac": mac,
                "device_id": dev_id,
                "ap_id": ap_from,
                "event_type": "connect" if t == t0 else "heartbeat",
                "rssi": int(np.clip(base_rssi + np_rng.normal(0, 1.5), -90, -35)),
            }
            (warmup_events if t <= now_ts else stream_events).append(ev)
            t += 10

        stream_events.append(
            {
                "ts": t_leave,
                "mac": mac,
                "device_id": dev_id,
                "ap_id": "AP_CORR",
                "event_type": "heartbeat",
                "rssi": -66,
            }
        )
        stream_events.append(
            {
                "ts": t_leave + 4,
                "mac": mac,
                "device_id": dev_id,
                "ap_id": "AP_CORR",
                "event_type": "heartbeat",
                "rssi": -68,
            }
        )

        t = t_arrive
        while t < t_end:
            stream_events.append(
                {
                    "ts": t,
                    "mac": mac,
                    "device_id": dev_id,
                    "ap_id": ap_to,
                    "event_type": "heartbeat",
                    "rssi": int(np.clip(base_rssi + np_rng.normal(0, 1.5), -90, -35)),
                }
            )
            t += 10
        stream_events.append(
            {
                "ts": t_end,
                "mac": mac,
                "device_id": dev_id,
                "ap_id": ap_to,
                "event_type": "disconnect",
                "rssi": int(np.clip(base_rssi, -90, -35)),
            }
        )
        truth.append(
            {
                "device_id": dev_id,
                "room_id": r_to,
                "kind": "attendee",
                "start_ts": t_arrive,
                "end_ts": t_end,
            }
        )

    warmup_events.sort(key=lambda e: e["ts"])
    stream_events.sort(key=lambda e: e["ts"])
    return warmup_events, stream_events, truth


async def _run_live_simulation(
    speed: float = 60.0,
    chunk_sim_sec: int = 60,
    realtime: bool = False,
) -> None:
    """Stream simulated teaching-day events into the database in real time."""
    import time

    from presence.simulator import (
        SIM_DAY_END_EPOCH,
        SIM_DAY_START_EPOCH,
        WiFiDaySimulator,
    )

    if realtime:
        now_ts = int(time.time())
        warmup_events, all_events, all_truth = _build_realtime_stream(now_ts)
        sim_start = now_ts
        sim_end = all_events[-1]["ts"] if all_events else now_ts + 1800
        chunk_sim_sec = 1
        real_interval = 1.0
    else:
        warmup_events = []
        simulator = WiFiDaySimulator(seed=42)
        all_events, all_truth = simulator.generate_all()
        sim_start = SIM_DAY_START_EPOCH
        sim_end = SIM_DAY_END_EPOCH
        real_interval = max(0.2, chunk_sim_sec / max(1.0, speed))

    db.reset()
    db.insert_truth(all_truth)
    if warmup_events:
        db.insert_events(warmup_events)

    print(
        f"[LIVE SIM] Started (realtime={realtime}, warmup={len(warmup_events)}, stream={len(all_events)})",
        flush=True,
    )

    _live_sim_state.update(
        {
            "running": True,
            "speed": 1.0 if realtime else speed,
            "realtime": realtime,
            "events_sent": 0,
            "total_events": len(all_events),
            "current_ts": sim_start,
        }
    )

    event_idx = 0
    n_total = len(all_events)
    window_start = sim_start + 1 if realtime else sim_start

    try:
        tick_start = time.time()
        while window_start <= sim_end and event_idx < n_total:
            window_end = window_start + chunk_sim_sec
            chunk: list[dict[str, Any]] = []
            while event_idx < n_total and all_events[event_idx]["ts"] < window_end:
                chunk.append(all_events[event_idx])
                event_idx += 1

            if chunk:
                await asyncio.to_thread(db.insert_events, chunk)
                counts: dict[str, int] = {}
                aps: set[str] = set()
                for ev in chunk:
                    et = ev["event_type"]
                    counts[et] = counts.get(et, 0) + 1
                    aps.add(ev["ap_id"])
                ts_label = time.strftime("%H:%M:%S", time.localtime(window_start))
                summary_str = ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
                ap_str = ", ".join(sorted(aps)[:4]) + ("..." if len(aps) > 4 else "")
                print(
                    f"[{ts_label}] +{len(chunk):2d} events ({summary_str}) | APs: {ap_str} | {event_idx}/{n_total}",
                    flush=True,
                )

            _live_sim_state["events_sent"] = event_idx
            _live_sim_state["current_ts"] = window_start
            window_start = window_end

            if realtime:
                sleep_for = max(0.05, window_start - time.time())
                await asyncio.sleep(sleep_for)
            else:
                tick_start += real_interval
                await asyncio.sleep(max(0.05, tick_start - time.time()))
    except asyncio.CancelledError:
        print("[LIVE SIM] Stopped by user/reset", flush=True)
        raise
    finally:
        _live_sim_state["running"] = False
        print("[LIVE SIM] Finished", flush=True)


app = FastAPI(
    title="Wi-Fi Presence Monitoring Server", version="1.0.0", lifespan=lifespan
)

# Enable CORS for dashboard clients
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.post("/events")
def post_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Ingest a batch of raw Wi-Fi telemetry events.

    MAC addresses are hashed inside db.insert_events and never persisted in raw form.
    """
    inserted_count = db.insert_events(events)
    return {"status": "ok", "inserted": inserted_count}


@app.get("/rooms")
def get_rooms() -> list[dict[str, Any]]:
    """Retrieve all campus spaces with capacity and floor-plan layout grid positions."""
    rooms_df = db.load_rooms()
    return rooms_df.to_dict(orient="records")


@app.get("/snapshot")
def get_snapshot(
    at: int | None = Query(
        None, description="Epoch timestamp. Defaults to latest event in DB (Now)."
    ),
    threshold: float = Query(
        config.CONF_THRESHOLD, description="Presence confidence threshold."
    ),
    min_minutes: float = Query(
        config.MIN_PRESENT_SEC / 60.0, description="Minimum duration in minutes."
    ),
) -> dict[str, Any]:
    """Compute instantaneous room occupancy metrics across all campus spaces."""
    min_seconds = int(min_minutes * 60)
    room_counts, scored_visits, effective_ts = snapshot(
        as_of_ts=at,
        threshold=threshold,
        min_seconds=min_seconds,
    )
    visits_list = (
        scored_visits.to_dict(orient="records") if not scored_visits.empty else []
    )
    return {
        "as_of_ts": effective_ts,
        "rooms": room_counts,
        "visits": visits_list,
    }


@app.get("/rooms/{room_id}")
def get_room_details(
    room_id: str,
    at: int | None = Query(
        None, description="Epoch timestamp. Defaults to latest event in DB (Now)."
    ),
    threshold: float = Query(
        config.CONF_THRESHOLD, description="Presence confidence threshold."
    ),
    min_minutes: float = Query(
        config.MIN_PRESENT_SEC / 60.0, description="Minimum duration in minutes."
    ),
) -> dict[str, Any]:
    """Retrieve detailed scored visits and component scores for a specific room or ALL rooms."""
    min_seconds = int(min_minutes * 60)
    _, scored_visits, effective_ts = snapshot(
        as_of_ts=at,
        threshold=threshold,
        min_seconds=min_seconds,
    )

    if scored_visits.empty:
        room_visits = []
    elif room_id == "ALL":
        room_visits = scored_visits.to_dict(orient="records")
    else:
        filtered = scored_visits[scored_visits["room_id"] == room_id]
        room_visits = filtered.to_dict(orient="records")

    return {
        "room_id": room_id,
        "as_of_ts": effective_ts,
        "visits": room_visits,
    }


@app.get("/timeseries")
def get_timeseries(
    room_id: str | None = Query(
        None, description="Specific room ID, or None for aggregate total."
    ),
    step: int = Query(300, description="Step interval in seconds (default: 300s)."),
    threshold: float = Query(
        config.CONF_THRESHOLD, description="Presence confidence threshold."
    ),
    min_minutes: float = Query(
        config.MIN_PRESENT_SEC / 60.0, description="Minimum duration in minutes."
    ),
    start_ts: int | None = Query(None, description="Start timestamp."),
    end_ts: int | None = Query(None, description="End timestamp."),
) -> dict[str, Any]:
    """Compute historical occupancy time series."""
    min_seconds = int(min_minutes * 60)
    target_room = None if (room_id == "ALL" or room_id is None) else room_id
    series_data = timeseries(
        room_id=target_room,
        start_ts=start_ts,
        end_ts=end_ts,
        step_sec=step,
        threshold=threshold,
        min_seconds=min_seconds,
    )
    return {
        "room_id": room_id or "ALL",
        "series": series_data,
    }


@app.websocket("/ws/live")
async def websocket_live_stream(
    websocket: WebSocket,
    threshold: float = Query(config.CONF_THRESHOLD),
    min_minutes: float = Query(config.MIN_PRESENT_SEC / 60.0),
) -> None:
    """WebSocket stream emitting room presence snapshots at the latest event time."""
    import time

    await websocket.accept()
    min_seconds = int(min_minutes * 60)
    try:
        while True:
            if _live_sim_state["running"] and _live_sim_state.get("realtime"):
                latest_ts = int(time.time())
            else:
                latest_ts = get_latest_event_timestamp()
            if latest_ts is None:
                rooms_df = db.load_rooms()
                empty_rooms = [
                    {
                        "room_id": str(r["room_id"]),
                        "name": str(r["name"]),
                        "capacity": int(r["capacity"]),
                        "x": int(r["x"]),
                        "y": int(r["y"]),
                        "w": int(r["w"]),
                        "h": int(r["h"]),
                        "seen": 0,
                        "present": 0,
                    }
                    for _, r in rooms_df.iterrows()
                ]
                payload = {
                    "as_of_ts": None,
                    "rooms": empty_rooms,
                    "visits": [],
                    "sim_running": _live_sim_state["running"],
                }
            else:
                room_counts, scored_visits, effective_ts = await asyncio.to_thread(
                    snapshot,
                    as_of_ts=latest_ts,
                    threshold=threshold,
                    min_seconds=min_seconds,
                )
                visits_list = (
                    scored_visits.to_dict(orient="records")
                    if not scored_visits.empty
                    else []
                )
                payload = {
                    "as_of_ts": effective_ts,
                    "rooms": room_counts,
                    "visits": visits_list,
                    "sim_running": _live_sim_state["running"],
                }
            await websocket.send_json(payload)
            await asyncio.sleep(1.0 if _live_sim_state["running"] else 2.0)
    except (WebSocketDisconnect, RuntimeError):
        pass


@app.post("/simulate")
async def post_simulate() -> dict[str, Any]:
    """Populate database with synthetic teaching day events."""
    from presence.simulator import WiFiDaySimulator

    await _stop_live_simulation()
    simulator = WiFiDaySimulator(seed=42)
    summary = simulator.run()
    return {"status": "ok", "summary": summary}


@app.post("/simulate/live")
async def post_simulate_live(
    speed: float = Query(
        60.0, ge=1.0, le=600.0, description="Simulation speed multiplier."
    ),
    realtime: bool = Query(
        True, description="Align simulation to current wall-clock time."
    ),
) -> dict[str, Any]:
    """Start streaming simulated teaching-day events in real time."""
    global _live_sim_task
    await _stop_live_simulation()
    _live_sim_task = asyncio.create_task(
        _run_live_simulation(speed=speed, realtime=realtime)
    )
    return {"status": "ok", "running": True, "speed": speed, "realtime": realtime}


@app.post("/simulate/stop")
async def post_simulate_stop() -> dict[str, Any]:
    """Stop any running live simulation stream."""
    await _stop_live_simulation()
    return {"status": "ok", "running": False}


@app.get("/simulate/status")
def get_simulate_status() -> dict[str, Any]:
    """Return current live simulation streaming status."""
    return dict(_live_sim_state)


@app.post("/reset")
async def post_reset() -> dict[str, Any]:
    """Clear all events and truth tables in the database."""
    await _stop_live_simulation()
    db.reset()
    return {"status": "ok", "message": "Database reset successfully"}


def _load_ap_room_names() -> tuple[dict[str, str], dict[str, str]]:
    """Return mappings from ap_id -> room_id and room_id -> display zone name."""
    ap_df = db.load_ap_rooms()
    rooms_df = db.load_rooms()
    ap_to_room = {str(r["ap_id"]): str(r["room_id"]) for _, r in ap_df.iterrows()}
    room_to_name = {str(r["room_id"]): str(r["name"]) for _, r in rooms_df.iterrows()}
    return ap_to_room, room_to_name


def _derive_zone_transitions(
    events_df: Any,
    ap_to_room: dict[str, str],
    room_to_name: dict[str, str],
    device_last_zone: dict[str, str],
    device_last_ap: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Convert raw telemetry rows into anonymous student zone-transition events with AP handoff."""
    transitions: list[dict[str, Any]] = []
    if events_df.empty:
        return transitions
    ap_map = device_last_ap if device_last_ap is not None else {}
    for row in events_df.itertuples(index=False):
        dev_hash = str(row.device_id)
        ap_id = str(row.ap_id)
        room_id = ap_to_room.get(ap_id, "CORR")
        to_zone = room_to_name.get(room_id, room_id)
        ev_type = str(row.event_type)
        prev_zone = device_last_zone.get(dev_hash)
        prev_ap = ap_map.get(dev_hash, "EXT")

        if ev_type == "disconnect":
            if prev_zone:
                transitions.append(
                    {
                        "student_hash": dev_hash[:10],
                        "from_zone": prev_zone,
                        "to_zone": "Exit",
                        "from_ap": prev_ap,
                        "to_ap": "OFF",
                        "ts": int(row.ts),
                        "ap_id": ap_id,
                    }
                )
            device_last_zone.pop(dev_hash, None)
            ap_map.pop(dev_hash, None)
        elif prev_zone != to_zone:
            transitions.append(
                {
                    "student_hash": dev_hash[:10],
                    "from_zone": prev_zone or "Entrance",
                    "to_zone": to_zone,
                    "from_ap": prev_ap if prev_zone else "EXT",
                    "to_ap": ap_id,
                    "ts": int(row.ts),
                    "ap_id": ap_id,
                }
            )
            device_last_zone[dev_hash] = to_zone
            ap_map[dev_hash] = ap_id
    return transitions


@app.get("/movement")
def get_movement_page() -> FileResponse:
    """Serve the 3D Campus Flow visualization page."""
    return FileResponse(
        str(Path(__file__).resolve().parent / "static" / "movement.html")
    )


def _compute_occupancy_with_visits(
    at: int | None = None,
    threshold: float = config.CONF_THRESHOLD,
    min_minutes: float = config.MIN_PRESENT_SEC / 60.0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute normalized occupancy list and scored visits list in a single snapshot pass."""
    eval_ts = at if at is not None else get_latest_event_timestamp()
    if eval_ts is None:
        rooms_df = db.load_rooms()
        empty_occ = [
            {
                "zone": str(r["name"]),
                "room_id": str(r["room_id"]),
                "current": 0,
                "seen": 0,
                "filtered": 0,
                "capacity": int(r["capacity"]),
            }
            for _, r in rooms_df.iterrows()
        ]
        return empty_occ, []
    room_counts, scored_visits, _ = snapshot(
        as_of_ts=eval_ts,
        threshold=threshold,
        min_seconds=int(min_minutes * 60),
    )
    filtered_by_room: dict[str, int] = {}
    if not scored_visits.empty:
        noise_df = scored_visits[~scored_visits["present"]]
        for r_id, grp in noise_df.groupby("room_id"):
            filtered_by_room[str(r_id)] = len(grp)
    occ = [
        {
            "zone": r["name"],
            "room_id": r["room_id"],
            "current": r["present"],
            "seen": r["seen"],
            "filtered": filtered_by_room.get(r["room_id"], 0),
            "capacity": r["capacity"],
        }
        for r in room_counts
    ]
    visits_list = (
        scored_visits.to_dict(orient="records") if not scored_visits.empty else []
    )
    return occ, visits_list


def _compute_api_occupancy(
    at: int | None = None,
    threshold: float = config.CONF_THRESHOLD,
    min_minutes: float = config.MIN_PRESENT_SEC / 60.0,
) -> list[dict[str, Any]]:
    """Compute normalized occupancy list [{zone, room_id, current, seen, filtered, capacity}]."""
    occ, _ = _compute_occupancy_with_visits(
        at=at, threshold=threshold, min_minutes=min_minutes
    )
    return occ


@app.get("/api/occupancy")
def get_api_occupancy(
    at: int | None = Query(None, description="Optional epoch timestamp."),
    threshold: float = Query(config.CONF_THRESHOLD),
    min_minutes: float = Query(config.MIN_PRESENT_SEC / 60.0),
) -> list[dict[str, Any]]:
    """Return normalized occupancy list [{zone, room_id, current, seen, capacity}]."""
    return _compute_api_occupancy(at=at, threshold=threshold, min_minutes=min_minutes)


@app.get("/api/movement/history")
def get_movement_history(
    minutes: int = Query(60, ge=5, le=480),
) -> dict[str, Any]:
    """Return recent zone transitions and timeline range for the 3D scrubber."""
    latest_ts = get_latest_event_timestamp()
    if latest_ts is None:
        return {"min_ts": None, "max_ts": None, "events": []}
    start_ts = max(0, latest_ts - minutes * 60)
    events_df = db.load_events(start_ts=start_ts, end_ts=latest_ts)
    ap_to_room, room_to_name = _load_ap_room_names()
    device_last_zone: dict[str, str] = {}
    transitions = _derive_zone_transitions(
        events_df, ap_to_room, room_to_name, device_last_zone
    )
    min_ts = int(events_df["ts"].min()) if not events_df.empty else start_ts
    return {
        "min_ts": min_ts,
        "max_ts": int(latest_ts),
        "events": transitions[-100:],
    }


@app.websocket("/ws/events")
async def websocket_movement_events(websocket: WebSocket) -> None:
    """Stream real-time anonymous student movement transitions and occupancy updates."""
    import time

    await websocket.accept()
    ap_to_room, room_to_name = _load_ap_room_names()
    device_last_zone: dict[str, str] = {}
    device_last_ap: dict[str, str] = {}
    last_rowid = 0

    with db.get_connection() as conn:
        row = conn.execute("SELECT COALESCE(MAX(rowid), 0) FROM events").fetchone()
        last_rowid = int(row[0]) if row else 0
        seed_rows = conn.execute(
            "SELECT device_id, ap_id, event_type FROM events WHERE rowid > ? ORDER BY rowid ASC",
            (max(0, last_rowid - 2000),),
        ).fetchall()
        for dev_id, ap_id, ev_type in seed_rows:
            if ev_type == "disconnect":
                device_last_zone.pop(str(dev_id), None)
                device_last_ap.pop(str(dev_id), None)
            else:
                r_id = ap_to_room.get(str(ap_id), "CORR")
                device_last_zone[str(dev_id)] = room_to_name.get(r_id, r_id)
                device_last_ap[str(dev_id)] = str(ap_id)

    last_occ_push = 0.0
    try:
        while True:
            with db.get_connection() as conn:
                max_id_row = conn.execute(
                    "SELECT COALESCE(MAX(rowid), 0) FROM events"
                ).fetchone()
                cur_max_id = int(max_id_row[0]) if max_id_row else 0
                if cur_max_id < last_rowid:
                    last_rowid = 0
                    device_last_zone.clear()
                    device_last_ap.clear()
                    await websocket.send_json({"type": "reset"})
                new_rows = conn.execute(
                    "SELECT rowid, ts, device_id, ap_id, event_type FROM events WHERE rowid > ? ORDER BY rowid ASC LIMIT 200",
                    (last_rowid,),
                ).fetchall()

            if new_rows:
                last_rowid = int(new_rows[-1][0])
                import pandas as pd

                df_new = pd.DataFrame(
                    [(r[1], r[2], r[3], r[4]) for r in new_rows],
                    columns=["ts", "device_id", "ap_id", "event_type"],
                )
                transitions = _derive_zone_transitions(
                    df_new, ap_to_room, room_to_name, device_last_zone, device_last_ap
                )
                for ev in transitions[-25:]:
                    await websocket.send_json({"type": "event", **ev})

            now_mono = time.monotonic()
            if now_mono - last_occ_push >= 1.0 or new_rows:
                last_occ_push = now_mono
                eval_ts = (
                    int(time.time())
                    if (_live_sim_state["running"] and _live_sim_state.get("realtime"))
                    else get_latest_event_timestamp()
                )
                occ, visits_list = await asyncio.to_thread(
                    _compute_occupancy_with_visits, eval_ts
                )
                await websocket.send_json(
                    {
                        "type": "occupancy",
                        "ts": eval_ts,
                        "sim_running": _live_sim_state["running"],
                        "rooms": occ,
                        "visits": visits_list,
                    }
                )

            await asyncio.sleep(0.4)
    except (WebSocketDisconnect, RuntimeError):
        pass


# Mount static frontend directory at root (after defining API endpoints)
static_path = Path(__file__).resolve().parent / "static"
if static_path.exists():
    app.mount("/", StaticFiles(directory=str(static_path), html=True), name="static")


if __name__ == "__main__":
    import os

    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("server:app", host="0.0.0.0", port=port, reload=True)
