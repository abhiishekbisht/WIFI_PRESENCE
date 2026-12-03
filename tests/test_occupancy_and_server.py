"""Unit tests for presence/occupancy.py and server.py FastAPI endpoints."""

from fastapi.testclient import TestClient

from server import app

client = TestClient(app)


def test_rooms_endpoint():
    """Verify GET /rooms returns all rooms with grid layout coordinates and capacity."""
    response = client.get("/rooms")
    assert response.status_code == 200
    rooms = response.json()
    assert len(rooms) == 6
    room_ids = [r["room_id"] for r in rooms]
    assert set(room_ids) == {"R101", "R102", "R103", "CORR", "LAB1", "HALL"}
    for r in rooms:
        assert "capacity" in r
        assert "x" in r and "y" in r and "w" in r and "h" in r


def test_reset_endpoint():
    """Verify POST /reset clears all tables."""
    response = client.post("/reset")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_simulate_endpoint():
    """Verify POST /simulate populates database with synthetic events."""
    response = client.post("/simulate")
    assert response.status_code == 200
    res = response.json()
    assert res["status"] == "ok"
    assert "summary" in res
    assert res["summary"]["total_events"] > 0


def test_events_ingestion_and_snapshot():
    """Verify event ingestion via POST /events and subsequent snapshot calculation."""
    client.post("/reset")

    # Ingest a batch of events
    events_payload = [
        {
            "ts": 1000,
            "mac": "02:00:00:00:00:01",
            "ap_id": "AP_R101",
            "event_type": "connect",
            "rssi": -52,
        },
        {
            "ts": 1060,
            "mac": "02:00:00:00:00:01",
            "ap_id": "AP_R101",
            "event_type": "heartbeat",
            "rssi": -50,
        },
        {
            "ts": 1120,
            "mac": "02:00:00:00:00:01",
            "ap_id": "AP_R101",
            "event_type": "heartbeat",
            "rssi": -51,
        },
        {
            "ts": 1180,
            "mac": "02:00:00:00:00:01",
            "ap_id": "AP_R101",
            "event_type": "heartbeat",
            "rssi": -53,
        },
        {
            "ts": 1240,
            "mac": "02:00:00:00:00:01",
            "ap_id": "AP_R101",
            "event_type": "heartbeat",
            "rssi": -52,
        },
        {
            "ts": 1300,
            "mac": "02:00:00:00:00:01",
            "ap_id": "AP_R101",
            "event_type": "heartbeat",
            "rssi": -50,
        },
        {
            "ts": 1360,
            "mac": "02:00:00:00:00:01",
            "ap_id": "AP_R101",
            "event_type": "heartbeat",
            "rssi": -52,
        },
    ]

    post_resp = client.post("/events", json=events_payload)
    assert post_resp.status_code == 200
    assert post_resp.json()["inserted"] == 7

    # Test GET /snapshot at latest time (ts = 1360)
    snap_resp = client.get("/snapshot?at=1360&min_minutes=5&threshold=0.60")
    assert snap_resp.status_code == 200
    data = snap_resp.json()
    assert data["as_of_ts"] == 1360

    r101 = next(r for r in data["rooms"] if r["room_id"] == "R101")
    assert r101["seen"] == 1
    assert r101["present"] == 1
    assert r101["capacity"] == 60

    # Test GET /rooms/R101 detail endpoint
    detail_resp = client.get("/rooms/R101?at=1360&min_minutes=5&threshold=0.60")
    assert detail_resp.status_code == 200
    detail_data = detail_resp.json()
    assert detail_data["room_id"] == "R101"
    assert len(detail_data["visits"]) == 1
    v = detail_data["visits"][0]
    assert "duration_score" in v
    assert "ap_score" in v
    assert "rssi_score" in v
    assert "clean_score" in v
    assert "confidence" in v
    assert v["present"] is True


def test_timeseries_endpoint():
    """Verify GET /timeseries endpoint."""
    resp = client.get("/timeseries?room_id=R101&step=300")
    assert resp.status_code == 200
    ts_data = resp.json()
    assert ts_data["room_id"] == "R101"
    assert isinstance(ts_data["series"], list)
    assert len(ts_data["series"]) >= 1


def test_websocket_live_connection():
    """Verify WebSocket /ws/live connects and streams snapshot messages."""
    with client.websocket_connect("/ws/live?threshold=0.60&min_minutes=5") as websocket:
        msg = websocket.receive_json()
        assert "as_of_ts" in msg
        assert "rooms" in msg
        assert "sim_running" in msg
        assert len(msg["rooms"]) == 6


def test_websocket_empty_db():
    """Verify WebSocket /ws/live handles empty database without epoch 0 timestamp."""
    client.post("/reset")
    with client.websocket_connect("/ws/live") as websocket:
        msg = websocket.receive_json()
        assert msg["as_of_ts"] is None
        assert msg["visits"] == []
        assert len(msg["rooms"]) == 6


def test_live_simulation_lifecycle():
    """Verify /simulate/live, /simulate/status, and /simulate/stop endpoints."""
    start_resp = client.post("/simulate/live?speed=120")
    assert start_resp.status_code == 200
    assert start_resp.json()["running"] is True

    status_resp = client.get("/simulate/status")
    assert status_resp.status_code == 200
    assert "running" in status_resp.json()

    stop_resp = client.post("/simulate/stop")
    assert stop_resp.status_code == 200
    assert stop_resp.json()["running"] is False


def test_movement_page_and_occupancy_api():
    """Verify /movement HTML page, /api/occupancy, /api/movement/history, and /ws/events."""
    page_resp = client.get("/movement")
    assert page_resp.status_code == 200
    assert "Campus Flow 3D" in page_resp.text

    occ_resp = client.get("/api/occupancy")
    assert occ_resp.status_code == 200
    occ_data = occ_resp.json()
    assert len(occ_data) == 6
    total_cap = sum(item["capacity"] for item in occ_data)
    assert total_cap == 305

    hist_resp = client.get("/api/movement/history?minutes=60")
    assert hist_resp.status_code == 200
    assert "events" in hist_resp.json()

    with client.websocket_connect("/ws/events") as ws:
        msg = ws.receive_json()
        assert msg["type"] in {"occupancy", "event"}
