"""Regression tests covering HMAC privacy, scoring validation, eval metrics, caching, and 3D inventory."""

import asyncio
import subprocess
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import evaluate
import server
from presence import config, db
from presence.scoring import score_visits, validate_weights
from presence.sessions import build_sessions, build_visits
from presence.simulator import WiFiDaySimulator


def test_hmac_pseudonymization_and_mac_normalization(
    tmp_path: Path, monkeypatch
) -> None:
    """Ensure keyed HMAC-SHA-256 normalizes MACs, scopes daily/campus keys, and hides raw MACs."""
    monkeypatch.setenv("DEVICE_HMAC_MASTER_KEY_HEX", "ab" * 32)
    assert db.normalize_mac(" AA:BB:CC:11:22:33 ") == "aa:bb:cc:11:22:33"
    key = db.load_master_key(require_env=True)
    assert len(key) == 32

    h1 = db.hash_device("AA:BB:CC:11:22:33")
    h2 = db.hash_device("aa:bb:cc:11:22:33")
    assert h1 == h2 and len(h1) == 64

    d1 = db.daily_device_id("AA:BB:CC:11:22:33", "campus-main", date(2026, 9, 21), key)
    d2 = db.daily_device_id("AA:BB:CC:11:22:33", "campus-main", date(2026, 9, 22), key)
    d3 = db.daily_device_id("AA:BB:CC:11:22:33", "campus-north", date(2026, 9, 21), key)
    assert d1 != d2 and d1 != d3 and len(d1) == 64

    db_file = tmp_path / "hmac_test.db"
    db.init_db(db_path=db_file)
    raw_mac = "DE:AD:BE:EF:12:34"
    db.insert_events(
        [
            {
                "ts": 1_700_000_000,
                "mac": raw_mac,
                "ap_id": "AP_R101",
                "event_type": "connect",
                "rssi": -55,
            }
        ],
        db_path=db_file,
    )
    with db.get_connection(db_path=db_file) as conn:
        rows = conn.execute("SELECT device_id FROM events").fetchall()
    assert len(rows) == 1
    assert raw_mac.lower() not in rows[0][0]
    assert len(rows[0][0]) == 64

    with pytest.raises(RuntimeError):
        db.load_master_key(key_hex="badhex")
    with pytest.raises(ValueError):
        db.normalize_mac("aa-bb-cc-11-22-33")


def test_mac_randomization_splits_sessions() -> None:
    """Confirm randomized MAC rotation splits unlinked intervals into distinct pseudonyms."""
    ts0 = 1_700_000_000
    events = pd.DataFrame(
        [
            {
                "ts": ts0,
                "device_id": db.hash_device("02:00:00:00:00:01"),
                "ap_id": "AP_R101",
                "event_type": "connect",
                "rssi": -54,
            },
            {
                "ts": ts0 + 240,
                "device_id": db.hash_device("02:00:00:00:00:01"),
                "ap_id": "AP_R101",
                "event_type": "heartbeat",
                "rssi": -55,
            },
            {
                "ts": ts0 + 300,
                "device_id": db.hash_device("02:00:00:00:00:02"),
                "ap_id": "AP_R101",
                "event_type": "connect",
                "rssi": -54,
            },
            {
                "ts": ts0 + 660,
                "device_id": db.hash_device("02:00:00:00:00:02"),
                "ap_id": "AP_R101",
                "event_type": "heartbeat",
                "rssi": -56,
            },
        ]
    )
    sessions = build_sessions(
        events, as_of_ts=ts0 + 700, ap_to_room={"AP_R101": "R101"}
    )
    visits = build_visits(sessions, as_of_ts=ts0 + 700)
    assert len(visits) == 2
    assert visits["device_id"].nunique() == 2


def test_scoring_weight_validation_and_conservative_nan_rssi() -> None:
    """Verify weight bounds/sum checks, conservative NaN RSSI fallback, and hard gates."""
    with pytest.raises(ValueError):
        validate_weights(0.5, 0.25, 0.25, 0.25)
    with pytest.raises(ValueError):
        validate_weights(-0.1, 0.6, 0.25, 0.25)

    visits = pd.DataFrame(
        [
            {
                "device_id": "d_nan",
                "room_id": "R101",
                "first_seen": 0,
                "last_seen": 1200,
                "duration_sec": 1200,
                "rssi_mean": -55.0,
                "rssi_std": np.nan,
                "room_share": 1.0,
                "active": True,
            },
            {
                "device_id": "d_inactive",
                "room_id": "R101",
                "first_seen": 0,
                "last_seen": 1200,
                "duration_sec": 1200,
                "rssi_mean": -55.0,
                "rssi_std": 1.0,
                "room_share": 1.0,
                "active": False,
            },
        ]
    )
    scored = score_visits(visits, [0, 0])
    assert scored.loc[0, "rssi_score"] == pytest.approx(0.0)
    assert 0.0 <= scored.loc[0, "confidence"] <= 1.0
    assert bool(scored.loc[1, "present"]) is False


def test_evaluate_simulated_benchmark_metrics(tmp_path: Path, monkeypatch) -> None:
    """Verify confusion matrix math and simulated seed=42 provenance benchmark."""
    db_file = tmp_path / "sim_eval.db"
    monkeypatch.setattr(config, "DB_PATH", db_file)
    monkeypatch.setattr(db, "DB_PATH", db_file)
    db.init_db(db_path=db_file)
    WiFiDaySimulator(seed=42).run()
    metrics = evaluate.compute_evaluation_metrics(
        counts_csv=Path("data/pilot_counts.csv"),
        devices_csv=Path("data/pilot_devices.csv"),
        db_path=str(db_file),
    )
    assert metrics["n_audits"] == 13
    assert metrics["mae"] >= 0.0 and metrics["rmse"] >= metrics["mae"]
    clf = metrics["classification"]
    assert clf["tp"] + clf["fp"] + clf["fn"] + clf["tn"] == clf["n_labelled_units"]
    assert clf["support_present"] + clf["support_absent"] == clf["n_labelled_units"]
    assert clf["tp"] > 0 and clf["precision"] >= 0.95 and clf["recall"] >= 0.95


def test_single_flight_snapshot_coalescing(tmp_path: Path, monkeypatch) -> None:
    """Verify concurrent callers coalesce into one snapshot call and invalidate on new events."""
    db_file = tmp_path / "cache_test.db"
    monkeypatch.setattr(config, "DB_PATH", db_file)
    monkeypatch.setattr(db, "DB_PATH", db_file)
    db.init_db()
    server._snapshot_cache.clear()
    server._inflight_snapshots.clear()

    ts0 = 1_700_000_000
    db.insert_events(
        [
            {
                "ts": ts0,
                "mac": "AA:BB:CC:00:00:01",
                "ap_id": "AP_R101",
                "event_type": "connect",
                "rssi": -52,
            },
            {
                "ts": ts0 + 360,
                "mac": "AA:BB:CC:00:00:01",
                "ap_id": "AP_R101",
                "event_type": "heartbeat",
                "rssi": -53,
            },
        ]
    )

    real_snapshot = server.snapshot
    call_counter = {"count": 0}

    def counted_snapshot(*args, **kwargs):
        call_counter["count"] += 1
        time.sleep(0.05)
        return real_snapshot(*args, **kwargs)

    monkeypatch.setattr(server, "snapshot", counted_snapshot)

    async def burst() -> None:
        results = await asyncio.gather(
            *[server.get_or_refresh_snapshot(as_of_ts=ts0 + 360) for _ in range(8)]
        )
        assert len(results) == 8

    asyncio.run(burst())
    assert call_counter["count"] == 1

    db.insert_events(
        [
            {
                "ts": ts0 + 420,
                "mac": "AA:BB:CC:00:00:02",
                "ap_id": "AP_R102",
                "event_type": "connect",
                "rssi": -56,
            }
        ]
    )
    asyncio.run(server.get_or_refresh_snapshot(as_of_ts=ts0 + 420))
    assert call_counter["count"] == 2

    client = TestClient(server.app)
    r_snap = client.get("/snapshot")
    r_occ = client.get("/api/occupancy")
    assert r_snap.status_code == 200 and "rooms" in r_snap.json()
    assert r_occ.status_code == 200 and isinstance(r_occ.json(), list)


def test_shared_reset_seq_clears_cache_and_notifies(
    tmp_path: Path, monkeypatch
) -> None:
    """Verify POST /reset increments reset_seq, clears cache, and clears occupancy."""
    db_file = tmp_path / "reset_sync.db"
    monkeypatch.setattr(config, "DB_PATH", db_file)
    monkeypatch.setattr(db, "DB_PATH", db_file)
    db.init_db()
    db.insert_events(
        [
            {
                "ts": 1_700_000_000,
                "mac": "AA:BB:CC:00:00:01",
                "ap_id": "AP_R101",
                "event_type": "connect",
                "rssi": -50,
            },
            {
                "ts": 1_700_000_400,
                "mac": "AA:BB:CC:00:00:01",
                "ap_id": "AP_R101",
                "event_type": "heartbeat",
                "rssi": -51,
            },
        ]
    )

    client = TestClient(server.app)
    before_seq = server._db_reset_seq
    res_reset = client.post("/reset")
    assert res_reset.status_code == 200
    payload = res_reset.json()
    assert payload["reset_seq"] == before_seq + 1
    assert server._snapshot_cache == {}

    r_occ = client.get("/api/occupancy").json()
    assert sum(r["current"] for r in r_occ) == 0


def test_realtime_stream_starts_without_backfill(tmp_path: Path, monkeypatch) -> None:
    """Verify Live Sim produces zero backdated warmup events so occupancy climbs from 0."""
    db_file = tmp_path / "live_stream_nobackfill.db"
    monkeypatch.setattr(config, "DB_PATH", db_file)
    monkeypatch.setattr(db, "DB_PATH", db_file)
    db.init_db()
    now_ts = 1_796_309_000
    warmup, stream, truth = server._build_realtime_stream(now_ts)
    assert warmup == []
    assert len(stream) > 0 and len(truth) > 0
    assert min(ev["ts"] for ev in stream) >= now_ts + 1


def test_3d_inventory_775_and_js_syntax() -> None:
    """Verify exact 3D component inventory (775) and valid JS syntax."""
    js_check = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            (
                "import { ROOM_INVENTORY, TOTAL_COMPONENT_INSTANCES } from './static/movement/seating/seatingBuilder.js';"
                "if (TOTAL_COMPONENT_INSTANCES !== 775) throw new Error('bad total: ' + TOTAL_COMPONENT_INSTANCES);"
                "if (ROOM_INVENTORY.desks !== 165 || ROOM_INVENTORY.seats !== 305 || ROOM_INVENTORY.backrests !== 265 || ROOM_INVENTORY.monitors !== 40) throw new Error('bad breakdown');"
                "console.log(TOTAL_COMPONENT_INSTANCES);"
            ),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert js_check.stdout.strip() == "775"

    for js_file in [
        "static/app.js",
        "static/movement/main.js",
        "static/movement/hooks/useMovementFeed.js",
        "static/movement/scene/campusScene.js",
        "static/movement/seating/seatingBuilder.js",
        "static/movement/agents/studentAgents.js",
    ]:
        subprocess.run(["node", "--check", js_file], check=True)
