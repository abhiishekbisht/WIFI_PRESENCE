"""FastAPI backend server for Wi-Fi presence telemetry, snapshots, and real-time monitoring."""

import asyncio
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from presence import config, db
from presence.occupancy import get_latest_event_timestamp, snapshot, timeseries

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database tables on server startup."""
    db.init_db()
    yield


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
def post_events(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Ingest a batch of raw Wi-Fi telemetry events.

    MAC addresses are hashed inside db.insert_events and never persisted in raw form.
    """
    inserted_count = db.insert_events(events)
    return {"status": "ok", "inserted": inserted_count}


@app.get("/rooms")
def get_rooms() -> List[Dict[str, Any]]:
    """Retrieve all campus spaces with capacity and floor-plan layout grid positions."""
    rooms_df = db.load_rooms()
    return rooms_df.to_dict(orient="records")


@app.get("/snapshot")
def get_snapshot(
    at: Optional[int] = Query(
        None, description="Epoch timestamp. Defaults to latest event in DB (Now)."
    ),
    threshold: float = Query(
        config.CONF_THRESHOLD, description="Presence confidence threshold."
    ),
    min_minutes: float = Query(
        config.MIN_PRESENT_SEC / 60.0, description="Minimum duration in minutes."
    ),
) -> Dict[str, Any]:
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
    at: Optional[int] = Query(
        None, description="Epoch timestamp. Defaults to latest event in DB (Now)."
    ),
    threshold: float = Query(
        config.CONF_THRESHOLD, description="Presence confidence threshold."
    ),
    min_minutes: float = Query(
        config.MIN_PRESENT_SEC / 60.0, description="Minimum duration in minutes."
    ),
) -> Dict[str, Any]:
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
    room_id: Optional[str] = Query(
        None, description="Specific room ID, or None for aggregate total."
    ),
    step: int = Query(300, description="Step interval in seconds (default: 300s)."),
    threshold: float = Query(
        config.CONF_THRESHOLD, description="Presence confidence threshold."
    ),
    min_minutes: float = Query(
        config.MIN_PRESENT_SEC / 60.0, description="Minimum duration in minutes."
    ),
    start_ts: Optional[int] = Query(None, description="Start timestamp."),
    end_ts: Optional[int] = Query(None, description="End timestamp."),
) -> Dict[str, Any]:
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
async def websocket_live_stream(websocket: WebSocket) -> None:
    """WebSocket stream emitting room presence snapshots every 2 seconds at the latest event time."""
    await websocket.accept()
    try:
        while True:
            latest_ts = get_latest_event_timestamp()
            room_counts, scored_visits, effective_ts = snapshot(as_of_ts=latest_ts)
            visits_list = (
                scored_visits.to_dict(orient="records")
                if not scored_visits.empty
                else []
            )
            payload = {
                "as_of_ts": effective_ts,
                "rooms": room_counts,
                "visits": visits_list,
            }
            await websocket.send_json(payload)
            await asyncio.sleep(2.0)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


@app.post("/simulate")
def post_simulate() -> Dict[str, Any]:
    """Populate database with synthetic teaching day events."""
    from presence.simulator import WiFiDaySimulator

    simulator = WiFiDaySimulator(seed=42)
    summary = simulator.run()
    return {"status": "ok", "summary": summary}


@app.post("/reset")
def post_reset() -> Dict[str, Any]:
    """Clear all events and truth tables in the database."""
    db.reset()
    return {"status": "ok", "message": "Database reset successfully"}


# Mount static frontend directory at root (after defining API endpoints)
static_path = Path(__file__).resolve().parent / "static"
if static_path.exists():
    app.mount("/", StaticFiles(directory=str(static_path), html=True), name="static")


if __name__ == "__main__":
    import os
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("server:app", host="0.0.0.0", port=port, reload=True)
