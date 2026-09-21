"""Presence scoring and classification engine for device visits."""

from typing import Optional, Union

import numpy as np
import pandas as pd

from presence import config


def score_visits(
    visits: pd.DataFrame,
    noise_flags: Union[np.ndarray, list, pd.Series],
    threshold: float = config.CONF_THRESHOLD,
    min_seconds: int = config.MIN_PRESENT_SEC,
    full_duration_sec: int = config.FULL_DURATION_SEC,
    rssi_std_max: float = config.RSSI_STD_MAX,
    w_duration: float = config.W_DURATION,
    w_ap: float = config.W_AP,
    w_rssi: float = config.W_RSSI,
    w_clean: float = config.W_CLEAN,
) -> pd.DataFrame:
    """Compute confidence scores and presence classifications for device room visits.

    Parameters:
        visits (pd.DataFrame): Visits DataFrame with columns:
            'device_id', 'room_id', 'first_seen', 'last_seen',
            'duration_sec', 'rssi_mean', 'rssi_std', 'room_share', 'active'.
        noise_flags (array-like): 0/1 array indicating whether each visit was flagged as noise.
        threshold (float): Minimum confidence threshold to classify as present.
        min_seconds (int): Minimum cumulative duration required to classify as present.
        full_duration_sec (int): Duration threshold for achieving maximum duration score.
        rssi_std_max (float): Maximum allowable RSSI standard deviation.
        w_duration, w_ap, w_rssi, w_clean (float): Component weights.

    Returns:
        pd.DataFrame: A copy of the visits DataFrame enriched with:
            'duration_score', 'ap_score', 'rssi_score', 'clean_score', 'confidence', 'present'.
    """
    if visits is None or visits.empty:
        df_empty = visits.copy() if visits is not None else pd.DataFrame()
        for col in ["duration_score", "ap_score", "rssi_score", "clean_score", "confidence"]:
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

    # 3. rssi_score = 1 - min(rssi_std / RSSI_STD_MAX, 1)
    rssi_std = df["rssi_std"].fillna(0).values.astype(float)
    rssi_score = 1.0 - np.clip(rssi_std / float(rssi_std_max), 0.0, 1.0)

    # 4. clean_score = 1 - noise_flag
    clean_score = 1.0 - np.clip(flags.astype(float), 0.0, 1.0)

    # 5. Combined confidence score
    confidence = (
        w_duration * duration_score
        + w_ap * ap_score
        + w_rssi * rssi_score
        + w_clean * clean_score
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
