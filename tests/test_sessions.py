"""Unit tests for presence/sessions.py session and visit construction."""

import pandas as pd
import pytest

from presence.sessions import build_sessions, build_visits


@pytest.fixture
def mock_ap_to_room():
    return {
        "AP_R101": "R101",
        "AP_R102": "R102",
        "AP_R103": "R103",
        "AP_CORR": "CORR",
        "AP_LAB1_1": "LAB1",
        "AP_LAB1_2": "LAB1",
        "AP_HALL": "HALL",
    }


def test_normal_device_lifecycle(mock_ap_to_room):
    """Test standard attendee device with connect, periodic heartbeats, and disconnect."""
    events = pd.DataFrame(
        [
            {
                "ts": 1000,
                "device_id": "dev_norm",
                "ap_id": "AP_R101",
                "event_type": "connect",
                "rssi": -50,
            },
            {
                "ts": 1060,
                "device_id": "dev_norm",
                "ap_id": "AP_R101",
                "event_type": "heartbeat",
                "rssi": -52,
            },
            {
                "ts": 1120,
                "device_id": "dev_norm",
                "ap_id": "AP_R101",
                "event_type": "heartbeat",
                "rssi": -48,
            },
            {
                "ts": 1180,
                "device_id": "dev_norm",
                "ap_id": "AP_R101",
                "event_type": "heartbeat",
                "rssi": -50,
            },
            {
                "ts": 1240,
                "device_id": "dev_norm",
                "ap_id": "AP_R101",
                "event_type": "disconnect",
                "rssi": -50,
            },
        ]
    )

    # 1. Evaluate sessions at as_of_ts = 1300
    sessions = build_sessions(events, as_of_ts=1300, ap_to_room=mock_ap_to_room)
    assert len(sessions) == 1
    s = sessions.iloc[0]
    assert s["device_id"] == "dev_norm"
    assert s["ap_id"] == "AP_R101"
    assert s["room_id"] == "R101"
    assert s["start_ts"] == 1000
    assert s["end_ts"] == 1240
    assert s["duration_sec"] == 240
    assert s["n_events"] == 5
    assert s["rssi_mean"] == -50.0
    assert round(s["rssi_std"], 2) == 1.41
    assert bool(s["closed"]) is True

    # 2. Evaluate visits at as_of_ts = 1300 (active = True, 1300 - 1240 = 60 <= 180)
    visits_1300 = build_visits(sessions, as_of_ts=1300, window_sec=1800)
    assert len(visits_1300) == 1
    v1 = visits_1300.iloc[0]
    assert v1["device_id"] == "dev_norm"
    assert v1["room_id"] == "R101"
    assert v1["first_seen"] == 1000
    assert v1["last_seen"] == 1240
    assert v1["duration_sec"] == 240
    assert v1["room_share"] == 1.0
    assert bool(v1["active"]) is True

    # 3. Evaluate visits at as_of_ts = 1500 (active = False, 1500 - 1240 = 260 > 180)
    visits_1500 = build_visits(sessions, as_of_ts=1500, window_sec=1800)
    assert len(visits_1500) == 1
    v2 = visits_1500.iloc[0]
    assert bool(v2["active"]) is False


def test_ghost_device_no_disconnect(mock_ap_to_room):
    """Test ghost device that stops sending heartbeats without an explicit disconnect event."""
    events = pd.DataFrame(
        [
            {
                "ts": 1000,
                "device_id": "dev_ghost",
                "ap_id": "AP_R102",
                "event_type": "connect",
                "rssi": -55,
            },
            {
                "ts": 1060,
                "device_id": "dev_ghost",
                "ap_id": "AP_R102",
                "event_type": "heartbeat",
                "rssi": -54,
            },
            {
                "ts": 1120,
                "device_id": "dev_ghost",
                "ap_id": "AP_R102",
                "event_type": "heartbeat",
                "rssi": -56,
            },
            {
                "ts": 1180,
                "device_id": "dev_ghost",
                "ap_id": "AP_R102",
                "event_type": "heartbeat",
                "rssi": -55,
            },
            {
                "ts": 1240,
                "device_id": "dev_ghost",
                "ap_id": "AP_R102",
                "event_type": "heartbeat",
                "rssi": -55,
            },
        ]
    )

    # Case A: as_of_ts = 1300 (1300 - 1240 = 60s <= 180s timeout -> session is still open/running)
    sessions_open = build_sessions(events, as_of_ts=1300, ap_to_room=mock_ap_to_room)
    assert len(sessions_open) == 1
    s_open = sessions_open.iloc[0]
    assert s_open["start_ts"] == 1000
    assert s_open["end_ts"] == 1240
    assert s_open["duration_sec"] == 240
    assert s_open["n_events"] == 5
    assert bool(s_open["closed"]) is False

    visits_open = build_visits(sessions_open, as_of_ts=1300, window_sec=1800)
    assert len(visits_open) == 1
    assert bool(visits_open.iloc[0]["active"]) is True

    # Case B: as_of_ts = 1500 (1500 - 1240 = 260s > 180s timeout -> session timed out and is closed)
    sessions_closed = build_sessions(events, as_of_ts=1500, ap_to_room=mock_ap_to_room)
    assert len(sessions_closed) == 1
    s_closed = sessions_closed.iloc[0]
    assert s_closed["start_ts"] == 1000
    assert s_closed["end_ts"] == 1240
    assert s_closed["duration_sec"] == 240
    assert bool(s_closed["closed"]) is True

    visits_closed = build_visits(sessions_closed, as_of_ts=1500, window_sec=1800)
    assert len(visits_closed) == 1
    assert bool(visits_closed.iloc[0]["active"]) is False


def test_walkby_device(mock_ap_to_room):
    """Test transient walk-by device passing briefly along the corridor AP."""
    events = pd.DataFrame(
        [
            {
                "ts": 2000,
                "device_id": "dev_wb",
                "ap_id": "AP_CORR",
                "event_type": "connect",
                "rssi": -78,
            },
            {
                "ts": 2010,
                "device_id": "dev_wb",
                "ap_id": "AP_CORR",
                "event_type": "heartbeat",
                "rssi": -79,
            },
            {
                "ts": 2020,
                "device_id": "dev_wb",
                "ap_id": "AP_CORR",
                "event_type": "heartbeat",
                "rssi": -76,
            },
            {
                "ts": 2025,
                "device_id": "dev_wb",
                "ap_id": "AP_CORR",
                "event_type": "heartbeat",
                "rssi": -80,
            },
            {
                "ts": 2030,
                "device_id": "dev_wb",
                "ap_id": "AP_CORR",
                "event_type": "disconnect",
                "rssi": -77,
            },
        ]
    )

    sessions = build_sessions(events, as_of_ts=2050, ap_to_room=mock_ap_to_room)
    assert len(sessions) == 1
    s = sessions.iloc[0]
    assert s["device_id"] == "dev_wb"
    assert s["ap_id"] == "AP_CORR"
    assert s["room_id"] == "CORR"
    assert s["start_ts"] == 2000
    assert s["end_ts"] == 2030
    assert s["duration_sec"] == 30
    assert s["n_events"] == 5
    assert bool(s["closed"]) is True
    assert s["rssi_mean"] == -78.0

    visits = build_visits(sessions, as_of_ts=2050, window_sec=1800)
    assert len(visits) == 1
    v = visits.iloc[0]
    assert v["room_id"] == "CORR"
    assert v["duration_sec"] == 30
    assert v["room_share"] == 1.0
    assert bool(v["active"]) is True


def test_roamer_between_two_aps(mock_ap_to_room):
    """Test device roaming between corridor and classroom APs."""
    events = pd.DataFrame(
        [
            {
                "ts": 3000,
                "device_id": "dev_roam",
                "ap_id": "AP_CORR",
                "event_type": "connect",
                "rssi": -70,
            },
            {
                "ts": 3060,
                "device_id": "dev_roam",
                "ap_id": "AP_CORR",
                "event_type": "heartbeat",
                "rssi": -72,
            },
            {
                "ts": 3120,
                "device_id": "dev_roam",
                "ap_id": "AP_R101",
                "event_type": "heartbeat",
                "rssi": -55,
            },
            {
                "ts": 3180,
                "device_id": "dev_roam",
                "ap_id": "AP_R101",
                "event_type": "heartbeat",
                "rssi": -55,
            },
            {
                "ts": 3240,
                "device_id": "dev_roam",
                "ap_id": "AP_CORR",
                "event_type": "heartbeat",
                "rssi": -68,
            },
            {
                "ts": 3300,
                "device_id": "dev_roam",
                "ap_id": "AP_CORR",
                "event_type": "disconnect",
                "rssi": -70,
            },
        ]
    )

    # 1. Check sessions (should split into 3 distinct AP sessions)
    sessions = build_sessions(events, as_of_ts=3400, ap_to_room=mock_ap_to_room)
    assert len(sessions) == 3

    # First session: AP_CORR (ts 3000 to 3060)
    s0 = sessions.iloc[0]
    assert s0["ap_id"] == "AP_CORR"
    assert s0["room_id"] == "CORR"
    assert s0["start_ts"] == 3000
    assert s0["end_ts"] == 3060
    assert s0["duration_sec"] == 60
    assert s0["n_events"] == 2
    assert bool(s0["closed"]) is True

    # Second session: AP_R101 (ts 3120 to 3180)
    s1 = sessions.iloc[1]
    assert s1["ap_id"] == "AP_R101"
    assert s1["room_id"] == "R101"
    assert s1["start_ts"] == 3120
    assert s1["end_ts"] == 3180
    assert s1["duration_sec"] == 60
    assert s1["n_events"] == 2
    assert bool(s1["closed"]) is True

    # Third session: AP_CORR (ts 3240 to 3300)
    s2 = sessions.iloc[2]
    assert s2["ap_id"] == "AP_CORR"
    assert s2["room_id"] == "CORR"
    assert s2["start_ts"] == 3240
    assert s2["end_ts"] == 3300
    assert s2["duration_sec"] == 60
    assert s2["n_events"] == 2
    assert bool(s2["closed"]) is True

    # 2. Check visits grouped by room in 1800s window (window: [1600, 3400])
    visits = build_visits(sessions, as_of_ts=3400, window_sec=1800)
    assert len(visits) == 2

    # Total duration across rooms = 60 + 60 + 60 = 180s
    corr_visit = visits[visits["room_id"] == "CORR"].iloc[0]
    assert corr_visit["duration_sec"] == 120
    assert round(corr_visit["room_share"], 4) == round(120 / 180, 4)
    assert corr_visit["first_seen"] == 3000
    assert corr_visit["last_seen"] == 3300

    r101_visit = visits[visits["room_id"] == "R101"].iloc[0]
    assert r101_visit["duration_sec"] == 60
    assert round(r101_visit["room_share"], 4) == round(60 / 180, 4)
    assert r101_visit["first_seen"] == 3120
    assert r101_visit["last_seen"] == 3180


def test_as_of_ts_temporal_isolation(mock_ap_to_room):
    """Verify that adding future events (> as_of_ts) does not alter sessions or visits at as_of_ts."""
    base_events = [
        {
            "ts": 1000,
            "device_id": "dev_iso",
            "ap_id": "AP_R101",
            "event_type": "connect",
            "rssi": -50,
        },
        {
            "ts": 1060,
            "device_id": "dev_iso",
            "ap_id": "AP_R101",
            "event_type": "heartbeat",
            "rssi": -51,
        },
        {
            "ts": 1120,
            "device_id": "dev_iso",
            "ap_id": "AP_R101",
            "event_type": "heartbeat",
            "rssi": -49,
        },
        {
            "ts": 1180,
            "device_id": "dev_iso",
            "ap_id": "AP_R101",
            "event_type": "disconnect",
            "rssi": -50,
        },
    ]
    df_base = pd.DataFrame(base_events)

    as_of = 1200
    sessions_before = build_sessions(
        df_base, as_of_ts=as_of, ap_to_room=mock_ap_to_room
    )
    visits_before = build_visits(sessions_before, as_of_ts=as_of, window_sec=1800)

    # Add future events far after as_of_ts (ts = 2000, 2060, 3000)
    future_events = base_events + [
        {
            "ts": 2000,
            "device_id": "dev_iso",
            "ap_id": "AP_R102",
            "event_type": "connect",
            "rssi": -55,
        },
        {
            "ts": 2060,
            "device_id": "dev_iso",
            "ap_id": "AP_R102",
            "event_type": "heartbeat",
            "rssi": -55,
        },
        {
            "ts": 3000,
            "device_id": "dev_iso",
            "ap_id": "AP_CORR",
            "event_type": "connect",
            "rssi": -75,
        },
    ]
    df_with_future = pd.DataFrame(future_events)

    sessions_after = build_sessions(
        df_with_future, as_of_ts=as_of, ap_to_room=mock_ap_to_room
    )
    visits_after = build_visits(sessions_after, as_of_ts=as_of, window_sec=1800)

    # Ensure identical session and visit DataFrames
    pd.testing.assert_frame_equal(sessions_before, sessions_after)
    pd.testing.assert_frame_equal(visits_before, visits_after)
