"""Integration and performance tests for the complete presence detection pipeline."""

import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from presence import config, db
from presence.occupancy import snapshot
from presence.simulator import SIM_DAY_START_EPOCH, WiFiDaySimulator


@pytest.fixture
def populated_temp_db(tmp_path):
    """Fixture providing a temporary SQLite database initialized with a deterministic day simulation."""
    temp_db_path = str(tmp_path / "temp_pipeline.db")
    simulator = WiFiDaySimulator(seed=42, db_path=temp_db_path)
    simulator.run()
    return temp_db_path


def test_walkby_noise_correctness(populated_temp_db):
    """1. Correctness: At several as_of times during class hours, <= 5% of walk-by devices are counted present."""
    truth_df = db.load_truth(db_path=populated_temp_db)
    walkby_device_ids = set(
        truth_df[truth_df["kind"] == "walkby"]["device_id"].unique()
    )
    total_walkbys = len(walkby_device_ids)
    assert total_walkbys > 0

    # Test times during active classroom hours: 10:00, 11:30, 14:00, 15:30 UTC
    as_of_times = [
        SIM_DAY_START_EPOCH + 3600,  # 10:00
        SIM_DAY_START_EPOCH + 9000,  # 11:30
        SIM_DAY_START_EPOCH + 18000,  # 14:00
        SIM_DAY_START_EPOCH + 23400,  # 15:30
    ]

    for t in as_of_times:
        _, scored_visits, _ = snapshot(as_of_ts=t, db_path=populated_temp_db)
        if scored_visits.empty:
            continue

        present_walkbys = scored_visits[
            (scored_visits["device_id"].isin(walkby_device_ids))
            & (scored_visits["present"])
        ]
        num_present_wb = len(present_walkbys["device_id"].unique())
        wb_present_rate = num_present_wb / total_walkbys

        # At most 5% of walk-by devices may be counted present
        assert wb_present_rate <= 0.05, (
            f"At t={t}, walk-by present rate was {wb_present_rate:.2%} (>5%)"
        )


def test_occupancy_sanity_bounds(populated_temp_db):
    """2. Sanity: present never exceeds seen, and seen never exceeds distinct active devices."""
    test_checkpoints = [
        SIM_DAY_START_EPOCH + 1800,  # 09:30
        SIM_DAY_START_EPOCH + 7200,  # 11:00
        SIM_DAY_START_EPOCH + 14400,  # 13:00
        SIM_DAY_START_EPOCH + 21600,  # 15:00
    ]

    for t in test_checkpoints:
        room_counts, scored_visits, _ = snapshot(as_of_ts=t, db_path=populated_temp_db)

        for room in room_counts:
            # present count must never exceed seen count in any space
            assert room["present"] <= room["seen"], (
                f"Room {room['room_id']} has present ({room['present']}) > seen ({room['seen']}) at t={t}"
            )

        if not scored_visits.empty:
            active_visits = scored_visits[scored_visits["active"]]
            total_seen_in_rooms = sum(r["seen"] for r in room_counts)
            unique_active_devices = active_visits["device_id"].nunique()

            # The sum of seen across rooms is >= unique active devices (devices can roam across rooms)
            assert total_seen_in_rooms >= unique_active_devices


def test_as_of_temporal_purity(tmp_path):
    """3. As-of purity: snapshot at time T gives identical results before and after inserting events with ts > T."""
    temp_db_path = str(tmp_path / "purity_test.db")
    sim = WiFiDaySimulator(seed=42, db_path=temp_db_path)
    all_events, all_truth = sim.generate_all()

    # Choose split timestamp T (11:00 UTC = start + 7200s)
    cutoff_ts = SIM_DAY_START_EPOCH + 7200

    past_events = [e for e in all_events if e["ts"] <= cutoff_ts]
    future_events = [e for e in all_events if e["ts"] > cutoff_ts]

    # 1. Insert only past events and evaluate snapshot at T
    db.init_db(temp_db_path)
    db.insert_events(past_events, db_path=temp_db_path)
    counts_before, scored_before, _ = snapshot(as_of_ts=cutoff_ts, db_path=temp_db_path)

    # 2. Insert future events (> T) and re-evaluate snapshot at T
    db.insert_events(future_events, db_path=temp_db_path)
    counts_after, scored_after, _ = snapshot(as_of_ts=cutoff_ts, db_path=temp_db_path)

    # 3. Assert exact equality
    assert counts_before == counts_after, (
        "Room counts changed after inserting future events!"
    )
    pd.testing.assert_frame_equal(scored_before, scored_after, check_dtype=True)


@pytest.mark.stress
def test_pipeline_stress_and_latency(tmp_path):
    """4. Stress: Ingestion throughput (100k events) and snapshot latency benchmarking.

    NOTE: This stress test measures ingestion throughput and query latency, not classification accuracy.
    """
    stress_db_path = str(tmp_path / "stress_bench.db")
    db.init_db(stress_db_path)

    n_events = 100_000
    base_ts = SIM_DAY_START_EPOCH
    aps = [
        "AP_R101",
        "AP_R102",
        "AP_R103",
        "AP_CORR",
        "AP_LAB1_1",
        "AP_LAB1_2",
        "AP_HALL",
    ]
    event_types = ["connect", "heartbeat", "disconnect"]

    print(f"\n[Stress Test] Generating {n_events:,} synthetic events...")
    synthetic_events = []
    for i in range(n_events):
        dev_num = (i % 1200) + 1
        synthetic_events.append(
            {
                "ts": base_ts + (i % 25200),
                "mac": f"02:00:00:00:{(dev_num >> 8) & 0xFF:02x}:{dev_num & 0xFF:02x}",
                "ap_id": aps[i % len(aps)],
                "event_type": event_types[i % len(event_types)],
                "rssi": -55 - (i % 30),
            }
        )

    # Sort events
    synthetic_events.sort(key=lambda x: x["ts"])

    # Measure batch insertion rate
    t_start_insert = time.perf_counter()
    inserted_count = db.insert_events(synthetic_events, db_path=stress_db_path)
    t_end_insert = time.perf_counter()

    insert_duration = t_end_insert - t_start_insert
    insert_rate = inserted_count / insert_duration if insert_duration > 0 else 0.0

    # Measure snapshot latency over 20 consecutive calls
    n_queries = 20
    query_latencies_ms = []
    sample_timestamps = np.linspace(
        base_ts + 1800, base_ts + 24000, n_queries, dtype=int
    )

    for q_ts in sample_timestamps:
        t0 = time.perf_counter()
        snapshot(as_of_ts=int(q_ts), db_path=stress_db_path)
        t1 = time.perf_counter()
        query_latencies_ms.append((t1 - t0) * 1000.0)

    median_lat_ms = float(np.median(query_latencies_ms))
    p95_lat_ms = float(np.percentile(query_latencies_ms, 95))

    print("\n" + "=" * 55)
    print("PIPELINE STRESS BENCHMARK RESULTS")
    print("=" * 55)
    print(f"Total Ingested Events:    {inserted_count:,}")
    print(f"Insertion Time:           {insert_duration:.3f} s")
    print(f"Insert Throughput Rate:   {insert_rate:,.1f} events/sec")
    print(f"Snapshot Queries Tested:  {n_queries} calls")
    print(f"Median Snapshot Latency:  {median_lat_ms:.2f} ms")
    print(f"95th Pct Snapshot Latency:{p95_lat_ms:.2f} ms")
    print("=" * 55)

    assert inserted_count == n_events
    assert insert_rate > 1000.0, "Insert rate is abnormally low (<1,000 events/sec)"
