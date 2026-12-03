"""Occupancy computation engine for real-time snapshots and historical timeseries."""

import sqlite3
from typing import Any

import numpy as np
import pandas as pd

from presence import config, db
from presence.noise_filter import flag_noise
from presence.scoring import score_visits
from presence.sessions import build_sessions, build_visits


def get_latest_event_timestamp(
    db_path: str | sqlite3.Connection | None = None,
) -> int | None:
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


def _evaluate_snapshot(
    events: pd.DataFrame,
    rooms_df: pd.DataFrame,
    effective_ts: int,
    threshold: float,
    min_seconds: int,
) -> tuple[list[dict[str, Any]], pd.DataFrame, int]:
    """Compute room counts and scored visits from preloaded events and rooms."""
    if events.empty:
        empty_visits = score_visits(
            pd.DataFrame(), np.array([]), threshold=threshold, min_seconds=min_seconds
        )
        room_counts = [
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
        return room_counts, empty_visits, effective_ts

    sessions = build_sessions(events, as_of_ts=effective_ts)
    visits = build_visits(sessions, as_of_ts=effective_ts, window_sec=config.WINDOW_SEC)
    noise_flags = flag_noise(visits)
    scored = score_visits(
        visits, noise_flags, threshold=threshold, min_seconds=min_seconds
    )

    room_counts = []
    for _, r in rooms_df.iterrows():
        r_id = str(r["room_id"])
        seen_count = 0
        present_count = 0
        if not scored.empty:
            r_visits = scored[scored["room_id"] == r_id]
            if not r_visits.empty:
                seen_count = int(r_visits["active"].sum())
                present_count = int(r_visits["present"].sum())
        room_counts.append(
            {
                "room_id": r_id,
                "name": str(r["name"]),
                "capacity": int(r["capacity"]),
                "x": int(r["x"]),
                "y": int(r["y"]),
                "w": int(r["w"]),
                "h": int(r["h"]),
                "seen": seen_count,
                "present": present_count,
            }
        )
    return room_counts, scored, effective_ts


def snapshot(
    as_of_ts: int | None = None,
    threshold: float = config.CONF_THRESHOLD,
    min_seconds: int = config.MIN_PRESENT_SEC,
    db_path: str | None = None,
) -> tuple[list[dict[str, Any]], pd.DataFrame, int]:
    """Run the complete presence pipeline at as_of_ts."""
    if as_of_ts is None:
        latest_ts = get_latest_event_timestamp(db_path)
        effective_ts = latest_ts if latest_ts is not None else 0
    else:
        effective_ts = int(as_of_ts)

    rooms_df = db.load_rooms()
    window_start = effective_ts - config.WINDOW_SEC
    events = db.load_events(
        start_ts=max(0, window_start - config.SESSION_TIMEOUT_SEC),
        end_ts=effective_ts,
        db_path=db_path,
    )
    return _evaluate_snapshot(events, rooms_df, effective_ts, threshold, min_seconds)


def _format_series_point(
    room_counts: list[dict[str, Any]],
    eff_ts: int,
    room_id: str | None,
) -> dict[str, Any] | None:
    """Extract a single timeseries point for a specific room or floor aggregate."""
    if room_id:
        matching = [r for r in room_counts if r["room_id"] == room_id]
        if not matching:
            return None
        rm = matching[0]
        return {
            "ts": eff_ts,
            "room_id": room_id,
            "seen": rm["seen"],
            "present": rm["present"],
            "capacity": rm["capacity"],
        }
    return {
        "ts": eff_ts,
        "room_id": "ALL",
        "seen": sum(r["seen"] for r in room_counts),
        "present": sum(r["present"] for r in room_counts),
        "capacity": sum(r["capacity"] for r in room_counts),
    }


_TIMESERIES_CACHE: dict[tuple[Any, ...], dict[str, list[dict[str, Any]]]] = {}


def _build_all_room_series(
    all_events: pd.DataFrame,
    rooms_df: pd.DataFrame,
    timestamps: list[int],
    threshold: float,
    min_seconds: int,
) -> dict[str, list[dict[str, Any]]]:
    """Compute timeseries for ALL and every individual room in a single pass."""
    by_room: dict[str, list[dict[str, Any]]] = {"ALL": []}
    for _, r in rooms_df.iterrows():
        by_room[str(r["room_id"])] = []

    lookback = config.WINDOW_SEC + config.SESSION_TIMEOUT_SEC
    for ts in timestamps:
        win_start = max(0, ts - lookback)
        if all_events.empty:
            slice_df = all_events
        else:
            mask = (all_events["ts"] >= win_start) & (all_events["ts"] <= ts)
            slice_df = all_events.loc[mask]
        room_counts, _, eff_ts = _evaluate_snapshot(
            slice_df, rooms_df, ts, threshold, min_seconds
        )
        by_room["ALL"].append(_format_series_point(room_counts, eff_ts, None))
        for rm in room_counts:
            r_id = rm["room_id"]
            if r_id in by_room:
                by_room[r_id].append(
                    {
                        "ts": eff_ts,
                        "room_id": r_id,
                        "seen": rm["seen"],
                        "present": rm["present"],
                        "capacity": rm["capacity"],
                    }
                )
    return by_room


def timeseries(
    room_id: str | None = None,
    start_ts: int | None = None,
    end_ts: int | None = None,
    step_sec: int = 300,
    threshold: float = config.CONF_THRESHOLD,
    min_seconds: int = config.MIN_PRESENT_SEC,
    db_path: str | None = None,
) -> list[dict[str, Any]]:
    """Compute occupancy time series by evaluating snapshots across uniform time steps."""
    with db.get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*), MAX(ts) FROM events")
        row = cursor.fetchone()
        if not row or row[1] is None:
            return []
        event_count = int(row[0])
        max_db_ts = int(row[1])

        if max_db_ts > 1000000:
            cursor.execute("SELECT MIN(ts) FROM events WHERE ts >= 1000000")
            min_row = cursor.fetchone()
            min_db_ts = (
                int(min_row[0]) if (min_row and min_row[0] is not None) else max_db_ts
            )
        else:
            cursor.execute("SELECT MIN(ts) FROM events")
            min_row = cursor.fetchone()
            min_db_ts = (
                int(min_row[0]) if (min_row and min_row[0] is not None) else max_db_ts
            )

    t_start = int(start_ts) if start_ts is not None else int(min_db_ts)
    t_end = int(end_ts) if end_ts is not None else int(max_db_ts)

    if t_start > t_end or step_sec <= 0:
        return []

    if (t_end - t_start) / step_sec > 200:
        t_start = max(t_start, t_end - 200 * step_sec)

    cache_key = (
        str(db_path or config.DB_PATH),
        event_count,
        max_db_ts,
        t_start,
        t_end,
        int(step_sec),
        round(float(threshold), 4),
        int(min_seconds),
    )
    target_key = room_id or "ALL"
    if cache_key in _TIMESERIES_CACHE:
        return list(_TIMESERIES_CACHE[cache_key].get(target_key, []))

    rooms_df = db.load_rooms()
    preload_start = max(0, t_start - config.WINDOW_SEC - config.SESSION_TIMEOUT_SEC)
    all_events = db.load_events(start_ts=preload_start, end_ts=t_end, db_path=db_path)

    timestamps = list(range(t_start, t_end + 1, step_sec))
    if timestamps and timestamps[-1] < t_end:
        timestamps.append(t_end)

    by_room = _build_all_room_series(
        all_events, rooms_df, timestamps, threshold, min_seconds
    )
    if len(_TIMESERIES_CACHE) >= 16:
        _TIMESERIES_CACHE.clear()
    _TIMESERIES_CACHE[cache_key] = by_room
    return list(by_room.get(target_key, []))
