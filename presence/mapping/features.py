"""Feature extraction (fracClass, classFrac) for Mohottige et al. (2022) AP clustering."""

from typing import Any

import pandas as pd


def _parse_window_bounds(
    session_df: pd.DataFrame, start_hhmm: str, end_hhmm: str
) -> tuple[str, str]:
    """Derive ISO timestamp bounds for HH:MM timetable slots using the session log date."""
    if session_df.empty:
        date_prefix = "1970-01-01"
    else:
        date_prefix = str(session_df["start_ts"].iloc[0])[:10]
    return f"{date_prefix}T{start_hhmm}:00", f"{date_prefix}T{end_hhmm}:00"


def _overlaps_window(
    sessions_df: pd.DataFrame, win_start: str, win_end: str
) -> pd.Series:
    """Return boolean mask of Wi-Fi sessions overlapping [win_start, win_end]."""
    return (sessions_df["start_ts"] < win_end) & (sessions_df["end_ts"] > win_start)


def compute_ap_room_features(
    sessions_df: pd.DataFrame,
    schedule_df: pd.DataFrame,
    enrolment_df: pd.DataFrame,
    ap_inventory_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Compute fracClass and classFrac AP features per scheduled class/room window.

    Never reads ground_truth_device_location or ap_truth_pairs.
    """
    ap_ids = (
        sorted(ap_inventory_df["ap_id"].astype(str).unique())
        if ap_inventory_df is not None and not ap_inventory_df.empty
        else sorted(sessions_df["ap_id"].astype(str).unique())
    )
    rows: list[dict[str, Any]] = []

    for cls in schedule_df.itertuples(index=False):
        class_id = str(cls.class_id)
        room_id = str(cls.room_id)
        win_start, win_end = _parse_window_bounds(
            sessions_df, str(cls.start_time), str(cls.end_time)
        )

        win_sessions = sessions_df[_overlaps_window(sessions_df, win_start, win_end)]
        enrolled_devs = set(
            enrolment_df[enrolment_df["class_id"] == class_id][
                "device_pseudonym"
            ].astype(str)
        )
        enrolled_sessions = win_sessions[
            win_sessions["device_pseudonym"].isin(enrolled_devs)
        ]

        total_en = len(enrolled_sessions)
        en_by_ap = enrolled_sessions.groupby("ap_id").size().to_dict()
        tot_by_ap = win_sessions.groupby("ap_id").size().to_dict()

        for ap_id in ap_ids:
            n_en = int(en_by_ap.get(ap_id, 0))
            n_tot = int(tot_by_ap.get(ap_id, 0))
            frac_class = float(n_en / total_en) if total_en > 0 else 0.0
            class_frac = float(n_en / n_tot) if n_tot > 0 else 0.0
            rows.append(
                {
                    "class_id": class_id,
                    "room_id": room_id,
                    "start_time": str(cls.start_time),
                    "end_time": str(cls.end_time),
                    "ap_id": ap_id,
                    "n_en": n_en,
                    "n_tot": n_tot,
                    "frac_class": round(frac_class, 6),
                    "class_frac": round(class_frac, 6),
                }
            )

    return pd.DataFrame(rows)
