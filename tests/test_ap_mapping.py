"""Tests for Mohottige et al. (2022) AP-to-room clustering and synthetic scenario separation."""

from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import server
from presence import config
from presence.mapping import (
    cluster_all_rooms,
    compute_ap_room_features,
    evaluate_ap_mapping,
    generate_synthetic_dataset,
    run_comparators,
    run_room_ap_clustering,
)


def test_frac_class_and_class_frac_formulas() -> None:
    """Verify exact fracClass and classFrac definitions on a hand-worked window."""
    sessions = pd.DataFrame(
        [
            {
                "session_id": "S1",
                "device_pseudonym": "D1",
                "ap_id": "AP02",
                "start_ts": "2026-12-03T10:05:00",
                "end_ts": "2026-12-03T10:45:00",
                "event_source": "SYNTHETIC",
            },
            {
                "session_id": "S2",
                "device_pseudonym": "D2",
                "ap_id": "AP02",
                "start_ts": "2026-12-03T10:06:00",
                "end_ts": "2026-12-03T10:50:00",
                "event_source": "SYNTHETIC",
            },
            {
                "session_id": "S3",
                "device_pseudonym": "D3",
                "ap_id": "AP01",
                "start_ts": "2026-12-03T10:10:00",
                "end_ts": "2026-12-03T10:40:00",
                "event_source": "SYNTHETIC",
            },
            {
                "session_id": "S4",
                "device_pseudonym": "EXT1",
                "ap_id": "AP01",
                "start_ts": "2026-12-03T10:12:00",
                "end_ts": "2026-12-03T10:15:00",
                "event_source": "SYNTHETIC",
            },
        ]
    )
    schedule = pd.DataFrame(
        [
            {
                "class_id": "CLS1",
                "room_id": "R101",
                "start_time": "10:00",
                "end_time": "11:00",
            }
        ]
    )
    enrolment = pd.DataFrame(
        [
            {"class_id": "CLS1", "device_pseudonym": "D1"},
            {"class_id": "CLS1", "device_pseudonym": "D2"},
            {"class_id": "CLS1", "device_pseudonym": "D3"},
        ]
    )
    ap_inv = pd.DataFrame([{"ap_id": "AP01"}, {"ap_id": "AP02"}, {"ap_id": "AP03"}])

    feats = compute_ap_room_features(sessions, schedule, enrolment, ap_inv)
    by_ap = {r["ap_id"]: r for _, r in feats.iterrows()}
    assert by_ap["AP02"]["frac_class"] == pytest.approx(2 / 3, abs=1e-5)
    assert by_ap["AP02"]["class_frac"] == pytest.approx(1.0, abs=1e-5)
    assert by_ap["AP01"]["frac_class"] == pytest.approx(1 / 3, abs=1e-5)
    assert by_ap["AP01"]["class_frac"] == pytest.approx(0.5, abs=1e-5)
    assert by_ap["AP03"]["frac_class"] == 0.0 and by_ap["AP03"]["class_frac"] == 0.0


def test_corridor_many_to_many_and_empty_window_handling() -> None:
    """Confirm disjoint classes allow shared corridor AP mapping and empty windows yield NOT_MAPPED."""
    feats = pd.DataFrame(
        [
            {
                "class_id": "C1",
                "room_id": "R101",
                "start_time": "10:00",
                "end_time": "11:00",
                "ap_id": "AP01",
                "n_en": 15,
                "n_tot": 25,
                "frac_class": 0.40,
                "class_frac": 0.60,
            },
            {
                "class_id": "C1",
                "room_id": "R101",
                "start_time": "10:00",
                "end_time": "11:00",
                "ap_id": "AP02",
                "n_en": 22,
                "n_tot": 25,
                "frac_class": 0.60,
                "class_frac": 0.88,
            },
            {
                "class_id": "C1",
                "room_id": "R101",
                "start_time": "10:00",
                "end_time": "11:00",
                "ap_id": "AP03",
                "n_en": 0,
                "n_tot": 10,
                "frac_class": 0.00,
                "class_frac": 0.00,
            },
            {
                "class_id": "C2",
                "room_id": "R102",
                "start_time": "10:00",
                "end_time": "11:00",
                "ap_id": "AP01",
                "n_en": 16,
                "n_tot": 25,
                "frac_class": 0.42,
                "class_frac": 0.64,
            },
            {
                "class_id": "C2",
                "room_id": "R102",
                "start_time": "10:00",
                "end_time": "11:00",
                "ap_id": "AP03",
                "n_en": 22,
                "n_tot": 25,
                "frac_class": 0.58,
                "class_frac": 0.88,
            },
            {
                "class_id": "C2",
                "room_id": "R102",
                "start_time": "10:00",
                "end_time": "11:00",
                "ap_id": "AP02",
                "n_en": 0,
                "n_tot": 10,
                "frac_class": 0.00,
                "class_frac": 0.00,
            },
            {
                "class_id": "C_EMPTY",
                "room_id": "H1",
                "start_time": "15:00",
                "end_time": "16:00",
                "ap_id": "AP01",
                "n_en": 0,
                "n_tot": 0,
                "frac_class": 0.00,
                "class_frac": 0.00,
            },
            {
                "class_id": "C_EMPTY",
                "room_id": "H1",
                "start_time": "15:00",
                "end_time": "16:00",
                "ap_id": "AP06",
                "n_en": 0,
                "n_tot": 0,
                "frac_class": 0.00,
                "class_frac": 0.00,
            },
        ]
    )
    enrol = pd.DataFrame(
        [
            {"class_id": "C1", "device_pseudonym": "A1"},
            {"class_id": "C2", "device_pseudonym": "B1"},
        ]
    )
    res = run_room_ap_clustering(feats, model_name="kmeans", enrolment_df=enrol)
    mapped_ap01 = res[(res["ap_id"] == "AP01") & (res["mapping_status"] == "MAPPED")]
    assert set(mapped_ap01["room_id"]) == {"R101", "R102"}
    assert all(res[res["class_id"] == "C_EMPTY"]["mapping_status"] == "NOT_MAPPED")


def test_overlapping_cohort_adjacent_labs_trigger_ambiguous(tmp_path: Path) -> None:
    """Confirm simultaneous same-cohort adjacent labs produce AMBIGUOUS rather than inventing room separation."""
    syn_dir = tmp_path / "syn_amb"
    generate_synthetic_dataset(
        output_dir=syn_dir, seed=42, include_ambiguous_overlap=True
    )
    res = cluster_all_rooms(
        synthetic_dir=syn_dir, model_name="kmeans", seed=42, save_csv=True
    )
    df = res["mapping_df"]
    amb_rows = df[
        df["class_id"].str.startswith("CLS_AMB") & (df["mapping_status"] == "AMBIGUOUS")
    ]
    assert len(amb_rows) >= 2
    csv_df = pd.read_csv(syn_dir / "ap_room_mapping.csv")
    assert {
        "mapping_run_id",
        "room_id",
        "ap_id",
        "frac_class",
        "class_frac",
        "mapping_status",
        "source_dataset",
    }.issubset(csv_df.columns)
    assert all(csv_df["source_dataset"] == "SYNTHETIC")


def test_comparators_and_api_endpoints(tmp_path: Path, monkeypatch) -> None:
    """Verify KMeans, Agglomerative, and GMM comparators plus FastAPI /api/ap-mapping routes."""
    syn_dir = tmp_path / "syn_api"
    generate_synthetic_dataset(output_dir=syn_dir, seed=42)
    monkeypatch.setattr(config, "SYNTHETIC_DIR", syn_dir)

    comps = run_comparators(synthetic_dir=syn_dir, seed=42)
    assert [c["model"] for c in comps] == ["kmeans", "agglomerative", "gmm"]
    for c in comps:
        assert 0.0 <= c["overall"]["f1"] <= 1.0
        assert c["corridor_ap"]["n"] == 5
        assert c["adjacent_labs"]["n"] == 12

    ev_k = evaluate_ap_mapping(synthetic_dir=syn_dir, model_name="kmeans", seed=42)
    assert ev_k["source_dataset"] == "SYNTHETIC"

    client = TestClient(server.app)
    r_get = client.get("/api/ap-mapping?model=gmm")
    assert r_get.status_code == 200
    body = r_get.json()
    assert body["source_dataset"] == "SYNTHETIC"
    assert (
        "no" in body["disclaimer"].lower()
        or "not provided" in body["disclaimer"].lower()
    )
    assert len(body["comparators"]) == 3

    r_post = client.post(
        "/api/ap-mapping/run?model=agglomerative&include_ambiguous=true&seed=101"
    )
    assert r_post.status_code == 200
    assert r_post.json()["include_ambiguous"] is True
    assert r_post.json()["ambiguous_count"] >= 1
