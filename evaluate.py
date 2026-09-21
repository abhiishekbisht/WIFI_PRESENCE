"""Evaluation script comparing Wi-Fi presence pipeline estimations with pilot audits."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from presence import config, db
from presence.occupancy import snapshot


def evaluate_pipeline(
    counts_csv: Path = Path("data/pilot_counts.csv"),
    devices_csv: Path = Path("data/pilot_devices.csv"),
    db_path: Optional[str] = None,
) -> None:
    """Run presence evaluation across pilot manual headcounts and consenting devices."""
    if not counts_csv.exists():
        print(f"Error: Pilot counts file not found at {counts_csv}")
        return

    df_counts = pd.read_csv(counts_csv)
    df_devices = pd.read_csv(devices_csv) if devices_csv.exists() else None

    # Load truth table for individual-level accuracy if devices exist
    truth_df = db.load_truth(db_path=db_path) if df_devices is not None else None

    results: List[Dict[str, Any]] = []
    total_tp = 0
    total_fp = 0
    total_fn = 0
    total_tn = 0

    consenting_device_ids = set()
    if df_devices is not None:
        consent_mask = df_devices["consent"].astype(str).str.lower().isin(["true", "1", "yes"])
        consenting_device_ids = set(df_devices[consent_mask]["device_id"].astype(str))

    for _, row in df_counts.iterrows():
        dt_str = f"{row['date']} {row['time']}"
        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = int(dt.timestamp())

        room_id = str(row["room_id"])
        manual_count = int(row["manual_count"])

        # Run pipeline snapshot
        room_counts, scored_visits, _ = snapshot(as_of_ts=ts, db_path=db_path)

        matching_room = next((r for r in room_counts if r["room_id"] == room_id), None)
        estimated_present = matching_room["present"] if matching_room else 0
        seen_count = matching_room["seen"] if matching_room else 0

        diff = estimated_present - manual_count
        abs_err = abs(diff)

        results.append({
            "date": str(row["date"]),
            "time": str(row["time"]),
            "room_id": room_id,
            "manual": manual_count,
            "seen": seen_count,
            "estimated": estimated_present,
            "diff": diff,
            "abs_error": abs_err,
        })

        # Precision / Recall for consenting devices
        if consenting_device_ids and truth_df is not None:
            # Ground truth in this room at this timestamp
            actual_in_room = set(
                truth_df[
                    (truth_df["room_id"] == room_id)
                    & (truth_df["start_ts"] <= ts)
                    & (truth_df["end_ts"] >= ts)
                    & (truth_df["device_id"].isin(consenting_device_ids))
                ]["device_id"]
            )

            # Estimated present in this room at this timestamp
            if not scored_visits.empty:
                predicted_in_room = set(
                    scored_visits[
                        (scored_visits["room_id"] == room_id)
                        & (scored_visits["present"])
                        & (scored_visits["device_id"].isin(consenting_device_ids))
                    ]["device_id"]
                )
            else:
                predicted_in_room = set()

            tp = len(actual_in_room & predicted_in_room)
            fp = len(predicted_in_room - actual_in_room)
            fn = len(actual_in_room - predicted_in_room)

            total_tp += tp
            total_fp += fp
            total_fn += fn

    df_res = pd.DataFrame(results)
    mae = df_res["abs_error"].mean()

    # Plain text summary output
    print("\n" + "=" * 68)
    print("WI-FI PRESENCE ESTIMATION EVALUATION REPORT")
    print("=" * 68)
    print(f"Total Audit Points Evaluated: {len(df_res)}")
    print(f"Mean Absolute Error (MAE):     {mae:.2f} persons/class")

    print("\nPer-Class Headcount Comparison Table:")
    print("-" * 68)
    print(f"{'Date':<11} {'Time':<9} {'Room':<6} {'Manual':>8} {'Seen':>6} {'Estimated':>10} {'Diff':>6} {'|Err|':>6}")
    print("-" * 68)
    for _, r in df_res.iterrows():
        diff_str = f"{r['diff']:+d}"
        print(f"{r['date']:<11} {r['time']:<9} {r['room_id']:<6} {r['manual']:>8} {r['seen']:>6} {r['estimated']:>10} {diff_str:>6} {r['abs_error']:>6}")
    print("-" * 68)

    if consenting_device_ids:
        precision = total_tp / (total_tp + total_fp) if (total_tp + total_fp) > 0 else 1.0
        recall = total_tp / (total_tp + total_fn) if (total_tp + total_fn) > 0 else 1.0
        f1 = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0

        print("\nConsenting Device Verification Metrics (Individual Precision & Recall):")
        print("-" * 68)
        print(f"Consenting Devices Monitored: {len(consenting_device_ids)}")
        print(f"True Positives (TP):          {total_tp}")
        print(f"False Positives (FP):         {total_fp}")
        print(f"False Negatives (FN):         {total_fn}")
        print(f"Precision:                    {precision:.2%}")
        print(f"Recall:                       {recall:.2%}")
        print(f"F1-Score:                     {f1:.2%}")
        print("-" * 68)

    print("=" * 68 + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate presence pipeline accuracy against pilot ground truth.")
    parser.add_argument("--counts", type=Path, default=Path("data/pilot_counts.csv"), help="Path to pilot_counts.csv")
    parser.add_argument("--devices", type=Path, default=Path("data/pilot_devices.csv"), help="Path to pilot_devices.csv")
    parser.add_argument("--db-path", type=str, default=None, help="Path to SQLite database.")

    args = parser.parse_args()
    evaluate_pipeline(counts_csv=args.counts, devices_csv=args.devices, db_path=args.db_path)
