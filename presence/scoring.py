"""Presence scoring and classification engine for device visits."""

import numpy as np
import pandas as pd

from presence import config


def validate_weights(
    w_duration: float, w_ap: float, w_rssi: float, w_clean: float
) -> None:
    """Validate heuristic scoring weights lie in [0, 1] and sum to 1.0."""
    weights = (w_duration, w_ap, w_rssi, w_clean)
    if any(not np.isfinite(w) or w < 0.0 or w > 1.0 for w in weights):
        raise ValueError(
            f"Scoring weights must be finite values in [0, 1]; got {weights}."
        )
    total = float(sum(weights))
    if abs(total - 1.0) > 1e-9:
        raise ValueError(f"Scoring weights must sum to 1.0; got {total:.6f}.")


def score_visits(
    visits: pd.DataFrame,
    noise_flags: np.ndarray | list | pd.Series,
    threshold: float = config.CONF_THRESHOLD,
    min_seconds: int = config.MIN_PRESENT_SEC,
    full_duration_sec: int = config.FULL_DURATION_SEC,
    rssi_std_max: float = config.RSSI_STD_MAX,
    w_duration: float = config.W_DURATION,
    w_ap: float = config.W_AP,
    w_rssi: float = config.W_RSSI,
    w_clean: float = config.W_CLEAN,
) -> pd.DataFrame:
    """Compute heuristic confidence scores and presence classifications for device visits."""
    validate_weights(w_duration, w_ap, w_rssi, w_clean)

    if visits is None or visits.empty:
        df_empty = visits.copy() if visits is not None else pd.DataFrame()
        for col in [
            "duration_score",
            "ap_score",
            "rssi_score",
            "clean_score",
            "confidence",
        ]:
            df_empty[col] = pd.Series(dtype=float)
        df_empty["present"] = pd.Series(dtype=bool)
        return df_empty

    df = visits.copy()

    # Convert noise flags to numpy array
    flags = np.asarray(noise_flags, dtype=int)
    if len(flags) != len(df):
        raise ValueError(
            f"Length of noise_flags ({len(flags)}) must match number of visits ({len(df)})."
        )

    # 1. duration_score = min(duration_sec / FULL_DURATION_SEC, 1)
    duration_sec = df["duration_sec"].fillna(0).values.astype(float)
    duration_score = np.clip(duration_sec / float(full_duration_sec), 0.0, 1.0)

    # 2. ap_score = room_share (fraction of total window time spent in this specific room)
    room_share = df["room_share"].fillna(0).values.astype(float)
    ap_score = np.clip(room_share, 0.0, 1.0)

    # 3. Conservative missing-RSSI fallback: unknown spread defaults to zero stability score
    rssi_std = df["rssi_std"].fillna(float(rssi_std_max)).values.astype(float)
    rssi_score = 1.0 - np.clip(rssi_std / float(rssi_std_max), 0.0, 1.0)

    # 4. clean_score = 1 - noise_flag
    clean_score = 1.0 - np.clip(flags.astype(float), 0.0, 1.0)

    # 5. Combined heuristic confidence score bounded to [0, 1]
    confidence = np.clip(
        w_duration * duration_score
        + w_ap * ap_score
        + w_rssi * rssi_score
        + w_clean * clean_score,
        0.0,
        1.0,
    )

    # 6. present = active and confidence >= threshold and duration_sec >= min_seconds
    active = df["active"].fillna(False).values.astype(bool)
    present = active & (confidence >= threshold) & (duration_sec >= min_seconds)

    df["duration_score"] = duration_score
    df["ap_score"] = ap_score
    df["rssi_score"] = rssi_score
    df["clean_score"] = clean_score
    df["confidence"] = confidence
    df["present"] = present

    return df
