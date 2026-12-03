"""Configurable synthetic Wi-Fi AP session generator with shared corridor coverage."""

import json
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from presence import config

SYNTHETIC_ROOMS = [
    {"room_id": "R101", "name": "Room 101", "room_type": "classroom", "capacity": 60},
    {"room_id": "R102", "name": "Room 102", "room_type": "classroom", "capacity": 60},
    {"room_id": "L1", "name": "Lab 1", "room_type": "lab", "capacity": 40},
    {"room_id": "L2", "name": "Lab 2", "room_type": "lab", "capacity": 40},
    {"room_id": "H1", "name": "Seminar Hall H1", "room_type": "hall", "capacity": 100},
    {"room_id": "C1", "name": "Corridor C1", "room_type": "corridor", "capacity": 0},
]

SYNTHETIC_APS = [
    {
        "ap_id": "AP01",
        "building_id": "B1",
        "floor_id": "F1",
        "known_install_zone": "CORRIDOR_C1",
    },
    {
        "ap_id": "AP02",
        "building_id": "B1",
        "floor_id": "F1",
        "known_install_zone": "NEAR_R101",
    },
    {
        "ap_id": "AP03",
        "building_id": "B1",
        "floor_id": "F1",
        "known_install_zone": "NEAR_R102",
    },
    {
        "ap_id": "AP04",
        "building_id": "B1",
        "floor_id": "F1",
        "known_install_zone": "NEAR_L1",
    },
    {
        "ap_id": "AP05",
        "building_id": "B1",
        "floor_id": "F1",
        "known_install_zone": "NEAR_L2",
    },
    {
        "ap_id": "AP06",
        "building_id": "B1",
        "floor_id": "F1",
        "known_install_zone": "NEAR_H1",
    },
]

DEFAULT_COVERAGE: dict[str, list[tuple[str, float]]] = {
    "R101": [("AP02", 0.62), ("AP01", 0.30), ("AP03", 0.08)],
    "R102": [("AP03", 0.60), ("AP01", 0.32), ("AP02", 0.08)],
    "L1": [("AP04", 0.56), ("AP01", 0.28), ("AP05", 0.16)],
    "L2": [("AP05", 0.58), ("AP01", 0.26), ("AP04", 0.16)],
    "H1": [("AP06", 0.68), ("AP01", 0.24), ("AP02", 0.08)],
}

EXPECTED_COVERAGE: dict[str, set[str]] = {
    "R101": {"AP02", "AP01"},
    "R102": {"AP03", "AP01"},
    "L1": {"AP04", "AP01"},
    "L2": {"AP05", "AP01"},
    "H1": {"AP06", "AP01"},
}

DEFAULT_SCHEDULE = [
    {
        "class_id": "CLS101",
        "room_id": "R101",
        "start_time": "10:00",
        "end_time": "11:00",
        "size": 44,
    },
    {
        "class_id": "CLS102",
        "room_id": "R102",
        "start_time": "10:00",
        "end_time": "11:00",
        "size": 42,
    },
    {
        "class_id": "CLS202",
        "room_id": "L1",
        "start_time": "10:00",
        "end_time": "11:00",
        "size": 30,
    },
    {
        "class_id": "CLS303",
        "room_id": "L2",
        "start_time": "11:00",
        "end_time": "12:00",
        "size": 32,
    },
    {
        "class_id": "CLS401",
        "room_id": "H1",
        "start_time": "11:00",
        "end_time": "12:00",
        "size": 68,
    },
]


def _pick_weighted(rng: random.Random, options: list[tuple[str, float]]) -> str:
    """Select an AP ID using weighted coverage probabilities."""
    total = sum(w for _, w in options)
    draw = rng.random() * total
    upto = 0.0
    for ap_id, weight in options:
        upto += weight
        if draw <= upto:
            return ap_id
    return options[-1][0]


def _iso_ts(base_date: str, hhmm: str, offset_sec: int) -> str:
    """Format an ISO timestamp offset in seconds from HH:MM on base_date."""
    dt = datetime.fromisoformat(f"{base_date}T{hhmm}:00+00:00")
    epoch = int(dt.timestamp()) + offset_sec
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _emit_student_sessions(
    rng: random.Random,
    dev_id: str,
    cls: dict[str, Any],
    base_date: str,
    coverage: dict[str, list[tuple[str, float]]],
    sess_counter: list[int],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Generate imperfect Wi-Fi sessions and truth rows for one enrolled device."""
    sessions: list[dict[str, str]] = []
    truth: list[dict[str, str]] = []
    if rng.random() < 0.06:
        return sessions, truth  # Student absent or Wi-Fi sleeping

    room_id = str(cls["room_id"])
    late = rng.randint(0, 480)
    dur = rng.randint(1500, 3400) if rng.random() > 0.10 else rng.randint(600, 1500)
    ap_id = _pick_weighted(rng, coverage[room_id])
    delay = rng.randint(0, 45) if rng.random() < 0.08 else 0
    sess_counter[0] += 1
    sessions.append(
        {
            "session_id": f"S{sess_counter[0]:04d}",
            "device_pseudonym": dev_id,
            "ap_id": ap_id,
            "start_ts": _iso_ts(base_date, cls["start_time"], late + delay),
            "end_ts": _iso_ts(base_date, cls["start_time"], min(3600, late + dur)),
            "event_source": config.SYNTHETIC_DATA_SOURCE,
        }
    )
    truth.append(
        {
            "device_pseudonym": dev_id,
            "timestamp": _iso_ts(base_date, cls["start_time"], late + 300),
            "actual_zone": room_id,
            "scenario": "ATTENDING_CLASS",
        }
    )
    if rng.random() < 0.14:
        roam_ap = _pick_weighted(rng, coverage[room_id])
        sess_counter[0] += 1
        roam_start = min(3300, late + dur // 2)
        sessions.append(
            {
                "session_id": f"S{sess_counter[0]:04d}",
                "device_pseudonym": dev_id,
                "ap_id": roam_ap,
                "start_ts": _iso_ts(base_date, cls["start_time"], roam_start),
                "end_ts": _iso_ts(
                    base_date, cls["start_time"], min(3600, roam_start + 900)
                ),
                "event_source": config.SYNTHETIC_DATA_SOURCE,
            }
        )
    if rng.random() < 0.05:
        sess_counter[0] += 1
        sessions.append(dict(sessions[-1], session_id=f"S{sess_counter[0]:04d}"))
    if rng.random() < 0.04:
        sess_counter[0] += 1
        sessions.append(
            {
                "session_id": f"S{sess_counter[0]:04d}",
                "device_pseudonym": dev_id,
                "ap_id": ap_id,
                "start_ts": _iso_ts(base_date, cls["start_time"], 3600),
                "end_ts": _iso_ts(base_date, cls["start_time"], 4500),
                "event_source": config.SYNTHETIC_DATA_SOURCE,
            }
        )
        truth.append(
            {
                "device_pseudonym": dev_id,
                "timestamp": _iso_ts(base_date, cls["start_time"], 3900),
                "actual_zone": room_id,
                "scenario": "LEFT_BEHIND_DEVICE",
            }
        )
    return sessions, truth


def _emit_background_noise(
    rng: random.Random,
    schedule: list[dict[str, Any]],
    base_date: str,
    sess_counter: list[int],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Generate unassigned corridor walk-throughs and adjacent non-class AP noise."""
    sessions: list[dict[str, str]] = []
    truth: list[dict[str, str]] = []
    ap_ids = [a["ap_id"] for a in SYNTHETIC_APS]
    for idx in range(95):
        pseudo = f"DEV_EXT_{idx + 1:04d}"
        cls = schedule[idx % len(schedule)]
        ap_id = "AP01" if rng.random() < 0.62 else rng.choice(ap_ids)
        offset = rng.randint(0, 3400)
        stay = rng.randint(45, 240)
        sess_counter[0] += 1
        sessions.append(
            {
                "session_id": f"S{sess_counter[0]:04d}",
                "device_pseudonym": pseudo,
                "ap_id": ap_id,
                "start_ts": _iso_ts(base_date, cls["start_time"], offset),
                "end_ts": _iso_ts(base_date, cls["start_time"], offset + stay),
                "event_source": config.SYNTHETIC_DATA_SOURCE,
            }
        )
        truth.append(
            {
                "device_pseudonym": pseudo,
                "timestamp": _iso_ts(base_date, cls["start_time"], offset + 30),
                "actual_zone": "C1" if ap_id == "AP01" else "ADJACENT_HALL",
                "scenario": "WALK_THROUGH" if ap_id == "AP01" else "UNASSIGNED_DEVICE",
            }
        )
    return sessions, truth


def generate_synthetic_dataset(
    output_dir: Path | None = None,
    seed: int = 42,
    base_date: str = "2026-12-03",
    include_ambiguous_overlap: bool = False,
) -> dict[str, Any]:
    """Generate synthetic AP sessions and separate ground-truth CSVs under data/synthetic/."""
    out = Path(output_dir or config.SYNTHETIC_DIR)
    out.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    schedule = [dict(c) for c in DEFAULT_SCHEDULE]
    coverage = {k: list(v) for k, v in DEFAULT_COVERAGE.items()}
    if include_ambiguous_overlap:
        schedule.extend(
            [
                {
                    "class_id": "CLS_AMB1",
                    "room_id": "L1",
                    "start_time": "12:00",
                    "end_time": "13:00",
                    "size": 25,
                },
                {
                    "class_id": "CLS_AMB2",
                    "room_id": "L2",
                    "start_time": "12:00",
                    "end_time": "13:00",
                    "size": 25,
                },
            ]
        )

    enrolment: list[dict[str, str]] = []
    sessions: list[dict[str, str]] = []
    truth_rows: list[dict[str, str]] = []
    sess_counter = [0]
    dev_idx = 1

    shared_cohort = (
        [f"DEV_{9000 + i:04d}" for i in range(25)] if include_ambiguous_overlap else []
    )
    amb_coverage = {
        "L1": [("AP01", 0.50), ("AP04", 0.25), ("AP05", 0.25)],
        "L2": [("AP01", 0.50), ("AP04", 0.25), ("AP05", 0.25)],
    }

    for cls in schedule:
        is_amb = cls["class_id"].startswith("CLS_AMB")
        cls_devs = (
            shared_cohort
            if is_amb
            else [f"DEV_{dev_idx + i:04d}" for i in range(cls["size"])]
        )
        if not is_amb:
            dev_idx += cls["size"]
        cls_cov = amb_coverage if is_amb else coverage
        for d in cls_devs:
            enrolment.append({"class_id": cls["class_id"], "device_pseudonym": d})
            if rng.random() < 0.08:
                enrolment.append(
                    {"class_id": cls["class_id"], "device_pseudonym": f"{d}_ALT"}
                )
            s_rows, t_rows = _emit_student_sessions(
                rng, d, cls, base_date, cls_cov, sess_counter
            )
            sessions.extend(s_rows)
            truth_rows.extend(t_rows)

    n_rows, nt_rows = _emit_background_noise(rng, schedule, base_date, sess_counter)
    sessions.extend(n_rows)
    truth_rows.extend(nt_rows)

    ap_truth_rows: list[dict[str, Any]] = []
    for cls in schedule:
        expected = EXPECTED_COVERAGE.get(cls["room_id"], set())
        for ap in SYNTHETIC_APS:
            ap_truth_rows.append(
                {
                    "class_id": cls["class_id"],
                    "room_id": cls["room_id"],
                    "ap_id": ap["ap_id"],
                    "is_mapped": int(ap["ap_id"] in expected),
                    "is_corridor_ap": int(ap["ap_id"] == "AP01"),
                    "is_adjacent_lab": int(cls["room_id"] in {"L1", "L2"}),
                }
            )

    pd.DataFrame(SYNTHETIC_APS).to_csv(out / "ap_inventory.csv", index=False)
    pd.DataFrame(SYNTHETIC_ROOMS).to_csv(out / "room_catalog.csv", index=False)
    pd.DataFrame(
        [{k: v for k, v in c.items() if k != "size"} for c in schedule]
    ).to_csv(out / "class_schedule.csv", index=False)
    pd.DataFrame(enrolment).to_csv(out / "class_enrolment.csv", index=False)
    pd.DataFrame(sessions).to_csv(out / "wifi_sessions.csv", index=False)
    pd.DataFrame(truth_rows).to_csv(
        out / "ground_truth_device_location.csv", index=False
    )
    pd.DataFrame(ap_truth_rows).to_csv(out / "ap_truth_pairs.csv", index=False)

    sim_cfg = {
        "seed": seed,
        "base_date": base_date,
        "source_dataset": config.SYNTHETIC_DATA_SOURCE,
        "include_ambiguous_overlap": include_ambiguous_overlap,
        "n_rooms": len(SYNTHETIC_ROOMS),
        "n_aps": len(SYNTHETIC_APS),
        "n_sessions": len(sessions),
    }
    (out / "simulation_config.json").write_text(
        json.dumps(sim_cfg, indent=2), encoding="utf-8"
    )
    return sim_cfg
