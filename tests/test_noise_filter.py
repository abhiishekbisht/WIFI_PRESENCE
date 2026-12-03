"""Unit tests for presence/noise_filter.py DBSCAN noise filtering."""

import numpy as np
import pandas as pd
import pytest

from presence import config
from presence.noise_filter import flag_noise


def test_empty_visits():
    """Verify that passing an empty DataFrame returns an empty numpy array."""
    empty_df = pd.DataFrame(columns=["duration_sec", "rssi_mean", "rssi_std"])
    result = flag_noise(empty_df)
    assert isinstance(result, np.ndarray)
    assert len(result) == 0


def test_fewer_visits_than_min_samples():
    """Verify that fewer visits than DBSCAN_MIN_SAMPLES returns an all-zero array."""
    small_df = pd.DataFrame(
        [
            {"duration_sec": 10, "rssi_mean": -80.0, "rssi_std": 5.0},
            {"duration_sec": 1200, "rssi_mean": -55.0, "rssi_std": 2.0},
            {"duration_sec": 1500, "rssi_mean": -54.0, "rssi_std": 2.1},
        ]
    )
    assert len(small_df) < config.DBSCAN_MIN_SAMPLES

    result = flag_noise(small_df)
    assert isinstance(result, np.ndarray)
    assert len(result) == 3
    assert np.all(result == 0)


def test_walkby_noise_isolation():
    """Verify that an isolated walk-by visit is correctly flagged as noise (1) among dense attendees (0)."""
    # 15 typical attendee visits (duration ~ 1200s, rssi ~ -55 dBm, std ~ 2.0)
    attendees = [
        {
            "duration_sec": 1200 + i * 10,
            "rssi_mean": -55.0 + (i % 3) * 0.5,
            "rssi_std": 2.0 + (i % 2) * 0.2,
        }
        for i in range(15)
    ]
    # 1 transient walk-by visit (duration 15s, rssi -80 dBm, std 8.0)
    walkby = [{"duration_sec": 15, "rssi_mean": -80.0, "rssi_std": 8.0}]

    visits_df = pd.DataFrame(attendees + walkby)
    flags = flag_noise(visits_df)

    assert len(flags) == 16
    # Attendees should not be noise (0)
    assert np.all(flags[:15] == 0)
    # Walk-by at index 15 should be flagged as noise (1)
    assert flags[15] == 1
