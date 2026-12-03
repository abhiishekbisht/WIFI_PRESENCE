"""Session and visit aggregation module for Wi-Fi presence telemetry."""

import math
from typing import Dict, List, Optional, Union

import numpy as np
import pandas as pd

from presence import config, db


def _get_ap_to_room_mapping() -> Dict[str, str]:
    """Retrieve AP ID to room ID mapping from CSV."""
    ap_df = db.load_ap_rooms()
    return dict(zip(ap_df["ap_id"], ap_df["room_id"]))


def build_sessions(
    events: pd.DataFrame,
    as_of_ts: int,
    session_timeout_sec: int = config.SESSION_TIMEOUT_SEC,
    ap_to_room: Optional[Dict[str, str]] = None,
) -> pd.DataFrame:
    """Build Wi-Fi sessions for devices from telemetry events up to as_of_ts.

    Columns:
        device_id, ap_id, room_id, start_ts, end_ts, duration_sec,
        n_events, rssi_mean, rssi_std, closed

    Rules:
        - Only events with ts <= as_of_ts are considered.
        - A session starts at a connect event (or the first heartbeat if no connect was seen).
        - A session continues while the gap between consecutive events is <= session_timeout_sec.
        - A session ends at a disconnect event, when the device switches AP,
          or when the timeout passes without further events.
        - A session still running within timeout of as_of_ts without a disconnect has closed = False.
    """
    columns = [
        "device_id",
        "ap_id",
        "room_id",
        "start_ts",
        "end_ts",
        "duration_sec",
        "n_events",
        "rssi_mean",
        "rssi_std",
        "closed",
    ]

    if events is None or events.empty:
        return pd.DataFrame(columns=columns)

    if ap_to_room is None:
        ap_to_room = _get_ap_to_room_mapping()

    # Filter strictly to events up to as_of_ts
    valid_events = events[events["ts"] <= as_of_ts].copy()
    if valid_events.empty:
        return pd.DataFrame(columns=columns)

    valid_events.sort_values(by=["device_id", "ts"], inplace=True)

    session_records: List[Dict[str, Union[str, int, float, bool]]] = []

    for device_id, group in valid_events.groupby("device_id", sort=False):
        current_session_events: List[pd.Series] = []
        current_ap: Optional[str] = None

        for _, event in group.iterrows():
            ts = int(event["ts"])
            ap_id = str(event["ap_id"])
            event_type = str(event["event_type"])
            rssi = int(event["rssi"])

            if not current_session_events:
                # Start new session
                current_session_events.append(event)
                current_ap = ap_id
                if event_type == "disconnect":
                    # Instant single-event disconnect session
                    room_id = ap_to_room.get(current_ap, "UNKNOWN")
                    session_records.append(
                        {
                            "device_id": str(device_id),
                            "ap_id": current_ap,
                            "room_id": room_id,
                            "start_ts": ts,
                            "end_ts": ts,
                            "duration_sec": 0,
                            "n_events": 1,
                            "rssi_mean": float(rssi),
                            "rssi_std": 0.0,
                            "closed": True,
                        }
                    )
                    current_session_events = []
                    current_ap = None
                continue

            prev_event = current_session_events[-1]
            prev_ts = int(prev_event["ts"])
            gap = ts - prev_ts

            # Check if previous session must close (due to timeout, AP change, or explicit connect)
            if (
                gap > session_timeout_sec
                or ap_id != current_ap
                or event_type == "connect"
            ):
                # Close previous session
                s_start = int(current_session_events[0]["ts"])
                s_end = int(current_session_events[-1]["ts"])
                rssis = [int(e["rssi"]) for e in current_session_events]
                room_id = ap_to_room.get(current_ap, "UNKNOWN")

                session_records.append(
                    {
                        "device_id": str(device_id),
                        "ap_id": current_ap,
                        "room_id": room_id,
                        "start_ts": s_start,
                        "end_ts": s_end,
                        "duration_sec": s_end - s_start,
                        "n_events": len(current_session_events),
                        "rssi_mean": float(np.mean(rssis)),
                        "rssi_std": float(np.std(rssis, ddof=1))
                        if len(rssis) > 1
                        else 0.0,
                        "closed": True,
                    }
                )

                current_session_events = [event]
                current_ap = ap_id

                if event_type == "disconnect":
                    # Single-event disconnect session
                    room_id = ap_to_room.get(current_ap, "UNKNOWN")
                    session_records.append(
                        {
                            "device_id": str(device_id),
                            "ap_id": current_ap,
                            "room_id": room_id,
                            "start_ts": ts,
                            "end_ts": ts,
                            "duration_sec": 0,
                            "n_events": 1,
                            "rssi_mean": float(rssi),
                            "rssi_std": 0.0,
                            "closed": True,
                        }
                    )
                    current_session_events = []
                    current_ap = None
            else:
                # Continue current session
                current_session_events.append(event)
                if event_type == "disconnect":
                    s_start = int(current_session_events[0]["ts"])
                    s_end = ts
                    rssis = [int(e["rssi"]) for e in current_session_events]
                    room_id = ap_to_room.get(current_ap, "UNKNOWN")

                    session_records.append(
                        {
                            "device_id": str(device_id),
                            "ap_id": current_ap,
                            "room_id": room_id,
                            "start_ts": s_start,
                            "end_ts": s_end,
                            "duration_sec": s_end - s_start,
                            "n_events": len(current_session_events),
                            "rssi_mean": float(np.mean(rssis)),
                            "rssi_std": float(np.std(rssis, ddof=1))
                            if len(rssis) > 1
                            else 0.0,
                            "closed": True,
                        }
                    )
                    current_session_events = []
                    current_ap = None

        # Check any pending/trailing session for the device
        if current_session_events:
            s_start = int(current_session_events[0]["ts"])
            s_end = int(current_session_events[-1]["ts"])
            rssis = [int(e["rssi"]) for e in current_session_events]
            room_id = ap_to_room.get(current_ap, "UNKNOWN")

            # If the gap between the last event and as_of_ts exceeds timeout, it's closed
            is_closed = (as_of_ts - s_end) > session_timeout_sec

            session_records.append(
                {
                    "device_id": str(device_id),
                    "ap_id": current_ap,
                    "room_id": room_id,
                    "start_ts": s_start,
                    "end_ts": s_end,
                    "duration_sec": s_end - s_start,
                    "n_events": len(current_session_events),
                    "rssi_mean": float(np.mean(rssis)),
                    "rssi_std": float(np.std(rssis, ddof=1)) if len(rssis) > 1 else 0.0,
                    "closed": is_closed,
                }
            )

    if not session_records:
        return pd.DataFrame(columns=columns)

    df_sessions = pd.DataFrame(session_records)
    return df_sessions[columns]


def build_visits(
    sessions: pd.DataFrame,
    as_of_ts: int,
    window_sec: int = config.WINDOW_SEC,
    session_timeout_sec: int = config.SESSION_TIMEOUT_SEC,
) -> pd.DataFrame:
    """Build room visits by grouping a device's sessions within the last WINDOW_SEC.

    Columns:
        device_id, room_id, first_seen, last_seen, duration_sec,
        rssi_mean, rssi_std, room_share, active

    Rules:
        - Window is [as_of_ts - window_sec, as_of_ts].
        - Durations are clipped to the window boundaries.
        - room_share = device time in this room / device total connected time in the window.
        - active = last_seen is within session_timeout_sec of as_of_ts.
    """
    columns = [
        "device_id",
        "room_id",
        "first_seen",
        "last_seen",
        "duration_sec",
        "rssi_mean",
        "rssi_std",
        "room_share",
        "active",
    ]

    if sessions is None or sessions.empty:
        return pd.DataFrame(columns=columns)

    window_start = as_of_ts - window_sec

    # Filter sessions overlapping with the window [window_start, as_of_ts]
    # A session overlaps if end_ts >= window_start and start_ts <= as_of_ts
    valid_sessions = sessions[
        (sessions["end_ts"] >= window_start) & (sessions["start_ts"] <= as_of_ts)
    ].copy()

    if valid_sessions.empty:
        return pd.DataFrame(columns=columns)

    # Compute clipped start, end, and duration for each session within the window
    valid_sessions["clipped_start"] = valid_sessions["start_ts"].clip(
        lower=window_start, upper=as_of_ts
    )
    valid_sessions["clipped_end"] = valid_sessions["end_ts"].clip(
        lower=window_start, upper=as_of_ts
    )
    valid_sessions["clipped_duration"] = (
        valid_sessions["clipped_end"] - valid_sessions["clipped_start"]
    ).clip(lower=0)

    # Compute total connected time per device within the window across all rooms
    total_device_duration = (
        valid_sessions.groupby("device_id")["clipped_duration"].sum().to_dict()
    )

    visit_records: List[Dict[str, Union[str, int, float, bool]]] = []

    for (device_id, room_id), group in valid_sessions.groupby(["device_id", "room_id"]):
        first_seen = int(group["clipped_start"].min())
        last_seen = int(group["clipped_end"].max())
        room_duration = int(group["clipped_duration"].sum())

        # Weighted RSSI mean and pooled standard deviation
        total_n = int(group["n_events"].sum())
        if total_n > 0:
            weighted_rssi_mean = float(
                np.sum(group["rssi_mean"] * group["n_events"]) / total_n
            )

            # Pooled variance: sum(n_i * (std_i^2 + (mean_i - pooled_mean)^2)) / total_n
            variance_sum = np.sum(
                group["n_events"]
                * (
                    group["rssi_std"] ** 2
                    + (group["rssi_mean"] - weighted_rssi_mean) ** 2
                )
            )
            pooled_std = float(math.sqrt(max(0.0, variance_sum / total_n)))
        else:
            weighted_rssi_mean = 0.0
            pooled_std = 0.0

        dev_total_dur = total_device_duration.get(device_id, 0)
        if dev_total_dur > 0:
            room_share = float(room_duration / dev_total_dur)
        else:
            # If all clipped durations are 0 (e.g. single instantaneous events), distribute equally among visited rooms
            rooms_for_device = len(
                valid_sessions[valid_sessions["device_id"] == device_id][
                    "room_id"
                ].unique()
            )
            room_share = 1.0 / max(1, rooms_for_device)

        is_active = bool((as_of_ts - last_seen) <= session_timeout_sec)

        visit_records.append(
            {
                "device_id": str(device_id),
                "room_id": str(room_id),
                "first_seen": first_seen,
                "last_seen": last_seen,
                "duration_sec": room_duration,
                "rssi_mean": weighted_rssi_mean,
                "rssi_std": pooled_std,
                "room_share": room_share,
                "active": is_active,
            }
        )

    df_visits = pd.DataFrame(visit_records)
    return df_visits[columns]
