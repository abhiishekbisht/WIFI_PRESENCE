"""Occupancy computation engine for real-time snapshots and historical timeseries."""

import sqlite3
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

from presence import config, db
from presence.noise_filter import flag_noise
from presence.scoring import score_visits
from presence.sessions import build_sessions, build_visits


def get_latest_event_timestamp(db_path: Optional[Union[str, sqlite3.Connection]] = None) -> Optional[int]:
    """Retrieve the timestamp of the latest event currently stored in the database.

    'Now' in this system strictly corresponds to the latest telemetry event,
    never wall clock time.
    """
    with db.get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT MAX(ts) FROM events")
        row = cursor.fetchone()
        if row and row[0] is not None:
            return int(row[0])
    return None


def snapshot(
    as_of_ts: Optional[int] = None,
    threshold: float = config.CONF_THRESHOLD,
    min_seconds: int = config.MIN_PRESENT_SEC,
    db_path: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], pd.DataFrame, int]:
    """Run the complete presence pipeline at as_of_ts.

    Pipeline stages:
        1. Load events up to as_of_ts
        2. Build device sessions (build_sessions)
        3. Build room visits within sliding window (build_visits)
        4. Detect noise visits with DBSCAN (flag_noise)
        5. Score visits and determine presence (score_visits)
        6. Compute per-room metrics: seen (active), present, capacity

    Returns:
        Tuple containing:
            - room_counts: List of dicts {room_id, seen, present, capacity, name, x, y, w, h}
            - scored_visits: pd.DataFrame of all scored visits in the window
            - effective_as_of_ts: The exact integer timestamp evaluated
    """
    # If as_of_ts is omitted, determine latest event timestamp
    if as_of_ts is None:
        latest_ts = get_latest_event_timestamp(db_path)
        effective_ts = latest_ts if latest_ts is not None else int(config.SIM_DAY_START_EPOCH if hasattr(config, 'SIM_DAY_START_EPOCH') else 0)
    else:
        effective_ts = int(as_of_ts)

    rooms_df = db.load_rooms()
    window_start = effective_ts - config.WINDOW_SEC

    # Load events up to as_of_ts
    events = db.load_events(start_ts=max(0, window_start - config.SESSION_TIMEOUT_SEC), end_ts=effective_ts, db_path=db_path)

    if events.empty:
        empty_visits = score_visits(pd.DataFrame(), np.array([]), threshold=threshold, min_seconds=min_seconds)
        room_counts = []
        for _, r in rooms_df.iterrows():
            room_counts.append({
                "room_id": str(r["room_id"]),
                "name": str(r["name"]),
                "capacity": int(r["capacity"]),
                "x": int(r["x"]),
                "y": int(r["y"]),
                "w": int(r["w"]),
                "h": int(r["h"]),
                "seen": 0,
                "present": 0,
            })
        return room_counts, empty_visits, effective_ts

    # Execute presence pipeline
    sessions = build_sessions(events, as_of_ts=effective_ts)
    visits = build_visits(sessions, as_of_ts=effective_ts, window_sec=config.WINDOW_SEC)
    noise_flags = flag_noise(visits)
    scored = score_visits(visits, noise_flags, threshold=threshold, min_seconds=min_seconds)

    # Aggregate counts per room
    room_counts = []
    for _, r in rooms_df.iterrows():
        r_id = str(r["room_id"])
        cap = int(r["capacity"])

        if scored.empty:
            seen_count = 0
            present_count = 0
        else:
            r_visits = scored[scored["room_id"] == r_id]
            seen_count = int(r_visits["active"].sum()) if not r_visits.empty else 0
            present_count = int(r_visits["present"].sum()) if not r_visits.empty else 0

        room_counts.append({
            "room_id": r_id,
            "name": str(r["name"]),
            "capacity": cap,
            "x": int(r["x"]),
            "y": int(r["y"]),
            "w": int(r["w"]),
            "h": int(r["h"]),
            "seen": seen_count,
            "present": present_count,
        })

    return room_counts, scored, effective_ts


def timeseries(
    room_id: Optional[str] = None,
    start_ts: Optional[int] = None,
    end_ts: Optional[int] = None,
    step_sec: int = 300,
    threshold: float = config.CONF_THRESHOLD,
    min_seconds: int = config.MIN_PRESENT_SEC,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Compute occupancy time series by evaluating snapshots across uniform time steps.

    Parameters:
        room_id (Optional[str]): Specific room to track, or None for aggregate total.
        start_ts (Optional[int]): Starting epoch timestamp (defaults to first event in DB).
        end_ts (Optional[int]): Ending epoch timestamp (defaults to last event in DB).
        step_sec (int): Step interval in seconds (default: 300s = 5 minutes).
        threshold (float): Confidence threshold for scoring.
        min_seconds (int): Minimum seconds for scoring.
        db_path (Optional[str]): Database path.

    Returns:
        List[Dict[str, Any]]: Chronological series of occupancy metrics.
    """
    with db.get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT MAX(ts) FROM events")
        row = cursor.fetchone()
        if not row or row[0] is None:
            return []
        max_db_ts = int(row[0])

        if max_db_ts > 1000000:
            cursor.execute("SELECT MIN(ts) FROM events WHERE ts >= 1000000")
            min_row = cursor.fetchone()
            min_db_ts = int(min_row[0]) if (min_row and min_row[0] is not None) else max_db_ts
        else:
            cursor.execute("SELECT MIN(ts) FROM events")
            min_row = cursor.fetchone()
            min_db_ts = int(min_row[0]) if (min_row and min_row[0] is not None) else max_db_ts

    t_start = int(start_ts) if start_ts is not None else int(min_db_ts)
    t_end = int(end_ts) if end_ts is not None else int(max_db_ts)

    if t_start > t_end or step_sec <= 0:
        return []

    # Safeguard against excessive iterations (cap to 200 step intervals)
    if (t_end - t_start) / step_sec > 200:
        t_start = max(t_start, t_end - 200 * step_sec)

    series: List[Dict[str, Any]] = []

    # Iterate uniformly from t_start to t_end
    current_t = t_start
    while current_t <= t_end:
        room_counts, _, eff_ts = snapshot(
            as_of_ts=current_t,
            threshold=threshold,
            min_seconds=min_seconds,
            db_path=db_path,
        )

        if room_id:
            matching = [r for r in room_counts if r["room_id"] == room_id]
            if matching:
                rm = matching[0]
                series.append({
                    "ts": eff_ts,
                    "room_id": room_id,
                    "seen": rm["seen"],
                    "present": rm["present"],
                    "capacity": rm["capacity"],
                })
        else:
            total_seen = sum(r["seen"] for r in room_counts)
            total_present = sum(r["present"] for r in room_counts)
            total_cap = sum(r["capacity"] for r in room_counts)
            series.append({
                "ts": eff_ts,
                "room_id": "ALL",
                "seen": total_seen,
                "present": total_present,
                "capacity": total_cap,
            })

        current_t += step_sec

    # Ensure the latest available endpoint is included if not strictly aligned
    if series and series[-1]["ts"] < t_end:
        room_counts, _, eff_ts = snapshot(
            as_of_ts=t_end,
            threshold=threshold,
            min_seconds=min_seconds,
            db_path=db_path,
        )
        if room_id:
            matching = [r for r in room_counts if r["room_id"] == room_id]
            if matching:
                rm = matching[0]
                series.append({
                    "ts": eff_ts,
                    "room_id": room_id,
                    "seen": rm["seen"],
                    "present": rm["present"],
                    "capacity": rm["capacity"],
                })
        else:
            total_seen = sum(r["seen"] for r in room_counts)
            total_present = sum(r["present"] for r in room_counts)
            total_cap = sum(r["capacity"] for r in room_counts)
            series.append({
                "ts": eff_ts,
                "room_id": "ALL",
                "seen": total_seen,
                "present": total_present,
                "capacity": total_cap,
            })

    return series
