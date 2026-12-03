"""Unit tests for presence/scoring.py visit confidence scoring and classification."""

import numpy as np
import pandas as pd
import pytest

from presence.scoring import score_visits


def test_steady_student_scoring():
    """Worked Example 1: Steady seated student in classroom.

    Parameters:
        duration_sec = 600 s
        room_share = 1.0
        rssi_std = 2.0 dBm
        noise_flag = 0
        active = True

    Arithmetic calculation:
        - duration_score = min(600 / 1200, 1.0) = 0.50
          Weight contribution: 0.40 * 0.50 = 0.20
        - ap_score = 1.0
          Weight contribution: 0.25 * 1.0 = 0.25
        - rssi_score = 1.0 - min(2.0 / 10.0, 1.0) = 0.80
          Weight contribution: 0.20 * 0.80 = 0.16
        - clean_score = 1.0 - 0 = 1.0
          Weight contribution: 0.15 * 1.0 = 0.15
        - confidence = 0.20 + 0.25 + 0.16 + 0.15 = 0.76

    Presence criteria:
        - active: True
        - confidence: 0.76 >= threshold (0.60)
        - duration_sec: 600 >= min_seconds (300)
        -> present = True
    """
    visits = pd.DataFrame(
        [
            {
                "device_id": "dev_student",
                "room_id": "R101",
                "first_seen": 1000,
                "last_seen": 1600,
                "duration_sec": 600,
                "rssi_mean": -55.0,
                "rssi_std": 2.0,
                "room_share": 1.0,
                "active": True,
            }
        ]
    )
    noise_flags = np.array([0])

    scored = score_visits(visits, noise_flags)

    assert len(scored) == 1
    row = scored.iloc[0]

    assert pytest.approx(row["duration_score"], 1e-4) == 0.50
    assert pytest.approx(row["ap_score"], 1e-4) == 1.00
    assert pytest.approx(row["rssi_score"], 1e-4) == 0.80
    assert pytest.approx(row["clean_score"], 1e-4) == 1.00
    assert pytest.approx(row["confidence"], 1e-4) == 0.76
    assert bool(row["present"]) is True


def test_walkby_scoring():
    """Worked Example 2: Transient walk-by device along corridor.

    Parameters:
        duration_sec = 8 s
        room_share = 1.0
        rssi_std = 6.0 dBm
        noise_flag = 1
        active = True

    Arithmetic calculation:
        - duration_score = min(8 / 1200, 1.0) = 0.0066667
          Weight contribution: 0.40 * (8 / 1200) = 0.0026667 (~0.003)
        - ap_score = 1.0
          Weight contribution: 0.25 * 1.0 = 0.25
        - rssi_score = 1.0 - min(6.0 / 10.0, 1.0) = 0.40
          Weight contribution: 0.20 * 0.40 = 0.08
        - clean_score = 1.0 - 1 = 0.0
          Weight contribution: 0.15 * 0.0 = 0.00
        - confidence = 0.0026667 + 0.25 + 0.08 + 0.00 = 0.3326667 (~0.33)

    Presence criteria:
        - duration_sec: 8 < min_seconds (300) -> Fails
        - confidence: 0.332667 < threshold (0.60) -> Fails
        -> present = False
    """
    visits = pd.DataFrame(
        [
            {
                "device_id": "dev_walkby",
                "room_id": "CORR",
                "first_seen": 2000,
                "last_seen": 2008,
                "duration_sec": 8,
                "rssi_mean": -78.0,
                "rssi_std": 6.0,
                "room_share": 1.0,
                "active": True,
            }
        ]
    )
    noise_flags = np.array([1])

    scored = score_visits(visits, noise_flags)

    assert len(scored) == 1
    row = scored.iloc[0]

    assert pytest.approx(row["duration_score"], 1e-4) == 8.0 / 1200.0
    assert pytest.approx(row["ap_score"], 1e-4) == 1.00
    assert pytest.approx(row["rssi_score"], 1e-4) == 0.40
    assert pytest.approx(row["clean_score"], 1e-4) == 0.00
    assert pytest.approx(row["confidence"], 1e-4) == (
        0.40 * (8 / 1200) + 0.25 * 1.0 + 0.20 * 0.40 + 0.15 * 0.0
    )
    assert bool(row["present"]) is False


def test_threshold_parameter_tuning_borderline_visit():
    """Verify that tuning the confidence threshold dynamically changes the presence outcome for borderline visits."""
    # A borderline visit:
    # duration = 450s (score = 450/1200 = 0.375 -> weight = 0.15)
    # room_share = 0.80 (weight = 0.25 * 0.80 = 0.20)
    # rssi_std = 3.0 (score = 1 - 0.30 = 0.70 -> weight = 0.20 * 0.70 = 0.14)
    # noise_flag = 0 (clean_score = 1.0 -> weight = 0.15 * 1.0 = 0.15)
    # Total confidence = 0.15 + 0.20 + 0.14 + 0.15 = 0.64
    borderline_visit = pd.DataFrame(
        [
            {
                "device_id": "dev_borderline",
                "room_id": "LAB1",
                "first_seen": 3000,
                "last_seen": 3450,
                "duration_sec": 450,
                "rssi_mean": -60.0,
                "rssi_std": 3.0,
                "room_share": 0.80,
                "active": True,
            }
        ]
    )
    noise_flags = np.array([0])

    # Case 1: Standard threshold (0.60) -> confidence 0.64 >= 0.60 -> present = True
    scored_std = score_visits(borderline_visit, noise_flags, threshold=0.60)
    assert pytest.approx(scored_std.iloc[0]["confidence"], 1e-4) == 0.64
    assert bool(scored_std.iloc[0]["present"]) is True

    # Case 2: Stricter threshold (0.70) -> confidence 0.64 < 0.70 -> present = False
    scored_strict = score_visits(borderline_visit, noise_flags, threshold=0.70)
    assert pytest.approx(scored_strict.iloc[0]["confidence"], 1e-4) == 0.64
    assert bool(scored_strict.iloc[0]["present"]) is False

    # Case 3: Stricter min_seconds (600s) -> duration 450 < 600 -> present = False
    scored_longer = score_visits(
        borderline_visit, noise_flags, threshold=0.60, min_seconds=600
    )
    assert bool(scored_longer.iloc[0]["present"]) is False
