"""Noise filtering module using DBSCAN clustering on device visit features."""

import numpy as np
import pandas as pd
from sklearn.cluster import DBSCAN
from sklearn.preprocessing import StandardScaler

from presence import config


def flag_noise(visits: pd.DataFrame) -> np.ndarray:
    """Identify and flag transient noise visits using DBSCAN density clustering.

    Parameters:
        visits (pd.DataFrame): DataFrame containing device visits in the current window.
            Must contain columns: 'duration_sec', 'rssi_mean', 'rssi_std'.

    Returns:
        np.ndarray: Integer 0/1 array of length len(visits), where 1 indicates that
            DBSCAN identified the visit as an outlier/noise (label == -1), and 0
            indicates a dense core or border visit.
    """
    if visits is None or visits.empty:
        return np.array([], dtype=int)

    n_visits = len(visits)

    # If there are fewer visits than DBSCAN_MIN_SAMPLES in the current window,
    # there is insufficient sample density to distinguish meaningful clusters from noise.
    # We return all zeros (no visit flagged as noise); downstream minimum-duration
    # and confidence scoring rules will handle short-duration classification.
    if n_visits < config.DBSCAN_MIN_SAMPLES:
        return np.zeros(n_visits, dtype=int)

    # Feature extraction:
    # 1. log1p(duration_sec): log-transformed duration to compress high temporal dynamic range
    # 2. rssi_mean: average received signal strength indicator
    # 3. rssi_std: standard deviation of signal strength (stability indicator)
    log_duration = np.log1p(visits["duration_sec"].fillna(0).values)
    rssi_mean = visits["rssi_mean"].fillna(-100.0).values
    rssi_std = visits["rssi_std"].fillna(0.0).values

    feature_matrix = np.column_stack([log_duration, rssi_mean, rssi_std])

    # Standardize features (Z-score normalization) to ensure equal weighting in Euclidean distance
    scaler = StandardScaler()
    scaled_features = scaler.fit_transform(feature_matrix)

    # Note on global room clustering:
    # We fit DBSCAN on all visits in the observation window across all rooms together,
    # rather than fitting separate models per room. A single small classroom or lab may
    # contain very few visits during off-peak intervals, which would starve density-based
    # algorithms of the critical mass needed to form clusters. Pooling visits across rooms
    # establishes a robust campus-wide baseline density for stationary vs transient devices.
    db = DBSCAN(
        eps=config.DBSCAN_EPS,
        min_samples=config.DBSCAN_MIN_SAMPLES,
    )
    db.fit(scaled_features)

    # DBSCAN assigns label -1 to noise/outlier samples
    is_noise = (db.labels_ == -1).astype(int)
    return is_noise
