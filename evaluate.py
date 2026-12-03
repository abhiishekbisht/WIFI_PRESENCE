"""Reproducible evaluation script comparing Wi-Fi presence pipeline estimations with benchmark audits."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import (
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_score,
    recall_score,
)

from presence import config, db
from presence.noise_filter import flag_noise
from presence.occupancy import snapshot
from presence.scoring import score_visits
from presence.sessions import build_sessions, build_visits


def compute_evaluation_metrics(
    counts_csv: Path = Path("data/pilot_counts.csv"),
    devices_csv: Path = Path("data/pilot_devices.csv"),
    db_path: str | None = None,
    threshold: float = config.CONF_THRESHOLD,
    min_seconds: int = config.MIN_PRESENT_SEC,
    weights: tuple[float, float, float, float] | None = None,
) -> dict[str, Any]:
    """Compute headcount MAE/RMSE and full 2x2 confusion-matrix metrics."""
    df_counts = pd.read_csv(counts_csv)
    df_devices = pd.read_csv(devices_csv) if devices_csv.exists() else None
    truth_df = db.load_truth(db_path=db_path) if df_devices is not None else None

    consenting_ids: list[str] = []
    if df_devices is not None:
        consent_mask = (
            df_devices["consent"].astype(str).str.lower().isin(["true", "1", "yes"])
        )
        consenting_ids = sorted(
            df_devices[consent_mask]["device_id"].astype(str).unique()
        )

    w_tup = weights or (config.W_DURATION, config.W_AP, config.W_RSSI, config.W_CLEAN)
    results: list[dict[str, Any]] = []
    y_true_all: list[int] = []
    y_pred_all: list[int] = []

    for _, row in df_counts.iterrows():
        dt_str = f"{row['date']} {row['time']}"
        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = int(dt.timestamp())
        room_id = str(row["room_id"])
        manual_count = int(row["manual_count"])

        if weights is None:
            room_counts, scored_visits, _ = snapshot(
                as_of_ts=ts,
                threshold=threshold,
                min_seconds=min_seconds,
                db_path=db_path,
            )
            matching = next((r for r in room_counts if r["room_id"] == room_id), None)
            est_present = matching["present"] if matching else 0
            seen_count = matching["seen"] if matching else 0
        else:
            win_start = max(0, ts - config.WINDOW_SEC - config.SESSION_TIMEOUT_SEC)
            events = db.load_events(start_ts=win_start, end_ts=ts, db_path=db_path)
            sessions = build_sessions(events, as_of_ts=ts)
            visits = build_visits(sessions, as_of_ts=ts, window_sec=config.WINDOW_SEC)
            noise_flags = flag_noise(visits)
            scored_visits = score_visits(
                visits,
                noise_flags,
                threshold=threshold,
                min_seconds=min_seconds,
                w_duration=w_tup[0],
                w_ap=w_tup[1],
                w_rssi=w_tup[2],
                w_clean=w_tup[3],
            )
            r_visits = (
                scored_visits[scored_visits["room_id"] == room_id]
                if not scored_visits.empty
                else pd.DataFrame()
            )
            est_present = int(r_visits["present"].sum()) if not r_visits.empty else 0
            seen_count = int(r_visits["active"].sum()) if not r_visits.empty else 0

        diff = est_present - manual_count
        results.append(
            {
                "date": str(row["date"]),
                "time": str(row["time"]),
                "room_id": room_id,
                "manual": manual_count,
                "seen": seen_count,
                "estimated": est_present,
                "diff": diff,
                "abs_error": abs(diff),
            }
        )

        if consenting_ids and truth_df is not None:
            actual_in_room = set(
                truth_df[
                    (truth_df["room_id"] == room_id)
                    & (truth_df["start_ts"] <= ts)
                    & (truth_df["end_ts"] >= ts)
                    & (truth_df["device_id"].isin(consenting_ids))
                ]["device_id"]
            )
            if not scored_visits.empty:
                pred_in_room = set(
                    scored_visits[
                        (scored_visits["room_id"] == room_id)
                        & (scored_visits["present"])
                        & (scored_visits["device_id"].isin(consenting_ids))
                    ]["device_id"]
                )
            else:
                pred_in_room = set()

            for dev_id in consenting_ids:
                y_true_all.append(1 if dev_id in actual_in_room else 0)
                y_pred_all.append(1 if dev_id in pred_in_room else 0)

    df_res = pd.DataFrame(results)
    mae = float(mean_absolute_error(df_res["manual"], df_res["estimated"]))
    rmse = float(np.sqrt(mean_squared_error(df_res["manual"], df_res["estimated"])))

    clf_report: dict[str, Any] = {}
    if y_true_all:
        y_t = np.asarray(y_true_all, dtype=int)
        y_p = np.asarray(y_pred_all, dtype=int)
        tn, fp, fn, tp = confusion_matrix(y_t, y_p, labels=[0, 1]).ravel()
        clf_report = {
            "n_consenting_devices": len(consenting_ids),
            "n_labelled_units": len(y_t),
            "support_absent": int((y_t == 0).sum()),
            "support_present": int((y_t == 1).sum()),
            "tn": int(tn),
            "fp": int(fp),
            "fn": int(fn),
            "tp": int(tp),
            "precision": float(precision_score(y_t, y_p, zero_division=0)),
            "recall": float(recall_score(y_t, y_p, zero_division=0)),
            "f1": float(f1_score(y_t, y_p, zero_division=0)),
        }

    return {
        "rows": df_res,
        "n_audits": len(df_res),
        "mae": mae,
        "rmse": rmse,
        "classification": clf_report,
    }


def run_sensitivity_analysis(
    counts_csv: Path, devices_csv: Path, db_path: str | None
) -> None:
    """Run threshold, duration-gate, weight perturbation, and feature ablation checks."""
    print("\n" + "=" * 72)
    print("SENSITIVITY & ABLATION ANALYSIS (SIMULATED BENCHMARK — EXPLORATORY)")
    print("=" * 72)
    configs: list[tuple[str, float, int, tuple[float, float, float, float]]] = [
        ("Baseline (0.60, 5m)", 0.60, 300, (0.40, 0.25, 0.20, 0.15)),
        ("Threshold 0.50", 0.50, 300, (0.40, 0.25, 0.20, 0.15)),
        ("Threshold 0.70", 0.70, 300, (0.40, 0.25, 0.20, 0.15)),
        ("Min Duration 3m", 0.60, 180, (0.40, 0.25, 0.20, 0.15)),
        ("Min Duration 10m", 0.60, 600, (0.40, 0.25, 0.20, 0.15)),
        (
            "Dur +20% (renorm)",
            0.60,
            300,
            (0.48 / 1.08, 0.25 / 1.08, 0.20 / 1.08, 0.15 / 1.08),
        ),
        ("Ablate Clean (w=0)", 0.60, 300, (0.40 / 0.85, 0.25 / 0.85, 0.20 / 0.85, 0.0)),
    ]
    print(
        f"{'Configuration':<22} {'MAE':>6} {'RMSE':>6} {'TP':>4} {'FP':>4} {'FN':>4} {'F1':>7}"
    )
    print("-" * 72)
    for label, thr, min_s, w in configs:
        out = compute_evaluation_metrics(
            counts_csv, devices_csv, db_path, thr, min_s, w
        )
        c = out["classification"]
        print(
            f"{label:<22} {out['mae']:>6.2f} {out['rmse']:>6.2f} "
            f"{c.get('tp', 0):>4} {c.get('fp', 0):>4} {c.get('fn', 0):>4} {c.get('f1', 0.0):>7.2%}"
        )
    print("=" * 72 + "\n")


def evaluate_pipeline(
    counts_csv: Path = Path("data/pilot_counts.csv"),
    devices_csv: Path = Path("data/pilot_devices.csv"),
    db_path: str | None = None,
    sensitivity: bool = False,
) -> None:
    """Print reproducible headcount and confusion-matrix evaluation report."""
    if not counts_csv.exists():
        print(f"Error: Counts file not found at {counts_csv}")
        return

    out = compute_evaluation_metrics(
        counts_csv=counts_csv, devices_csv=devices_csv, db_path=db_path
    )
    df_res = out["rows"]
    clf = out["classification"]

    print("\n" + "=" * 72)
    print("WI-FI PRESENCE ESTIMATION EVALUATION REPORT [SIMULATED BENCHMARK]")
    print("Provenance: docs/evidence/pilot_provenance.md (WiFiDaySimulator seed=42)")
    print("=" * 72)
    print(f"Audit Checkpoints Evaluated:   {out['n_audits']}")
    print(f"Room Count MAE (devices):      {out['mae']:.2f}")
    print(f"Room Count RMSE (devices):     {out['rmse']:.2f}")

    print("\nPer-Class Headcount Comparison Table:")
    print("-" * 72)
    print(
        f"{'Date':<11} {'Time':<9} {'Room':<6} {'Target':>8} {'Seen':>6} {'Estimated':>10} {'Diff':>6} {'|Err|':>6}"
    )
    print("-" * 72)
    for _, r in df_res.iterrows():
        print(
            f"{r['date']:<11} {r['time']:<9} {r['room_id']:<6} {r['manual']:>8} {r['seen']:>6} {r['estimated']:>10} {r['diff']:+6d} {r['abs_error']:>6}"
        )
    print("-" * 72)

    if clf:
        print("\nBinary Device-Visit Confusion Matrix (Checkpoints x Consenting IDs):")
        print("-" * 72)
        print(f"Consenting Simulated IDs:      {clf['n_consenting_devices']}")
        print(
            f"Total Labelled Units:          {clf['n_labelled_units']} (present={clf['support_present']}, absent={clf['support_absent']})"
        )
        print(f"TP={clf['tp']}  FP={clf['fp']}  FN={clf['fn']}  TN={clf['tn']}")
        print(f"Precision:                     {clf['precision']:.2%}")
        print(f"Recall:                        {clf['recall']:.2%}")
        print(f"F1-Score:                      {clf['f1']:.2%}")
        print("-" * 72)

    print("=" * 72 + "\n")
    if sensitivity:
        run_sensitivity_analysis(counts_csv, devices_csv, db_path)


def evaluate_ap_mapping_report(seed: int = 42) -> None:
    """Print AP-to-room clustering evaluation separated from DBSCAN visit filtering."""
    from presence.mapping import (
        evaluate_ap_mapping,
        generate_synthetic_dataset,
        run_comparators,
    )

    if not (config.SYNTHETIC_DIR / "wifi_sessions.csv").exists():
        generate_synthetic_dataset(seed=seed)

    print("\n" + "=" * 72)
    print("AP-TO-ROOM CLUSTERING EVALUATION [SYNTHETIC — NO INSTITUTIONAL LOGS]")
    print(
        "Method: Mohottige et al. (2022) [fracClass, classFrac] | Separate from DBSCAN"
    )
    print("=" * 72)
    comps = run_comparators(seed=seed)
    print(
        f"{'Model':<14} {'Prec':>7} {'Rec':>7} {'F1':>7} {'TP/FP/FN/TN':>14} {'CorrF1':>8} {'LabF1':>7} {'Amb':>4}"
    )
    print("-" * 72)
    for row in comps:
        o = row["overall"]
        cm = f"{o['tp']}/{o['fp']}/{o['fn']}/{o['tn']}"
        print(
            f"{row['model']:<14} {o['precision']:>7.2%} {o['recall']:>7.2%} {o['f1']:>7.2%} "
            f"{cm:>14} {row['corridor_ap']['f1']:>8.2%} {row['adjacent_labs']['f1']:>7.2%} {row['ambiguous_count']:>4}"
        )

    import tempfile

    print("\nMulti-Seed KMeans Stability (42, 101, 202):")
    with tempfile.TemporaryDirectory() as tmp_root:
        for s in (42, 101, 202):
            tmp_dir = Path(tmp_root) / f"seed_{s}"
            generate_synthetic_dataset(output_dir=tmp_dir, seed=s)
            ev = evaluate_ap_mapping(
                synthetic_dir=tmp_dir, model_name="kmeans", seed=s, save_csv=False
            )
            o = ev["overall"]
            print(
                f"  seed={s:<3} -> F1={o['f1']:.2%} (P={o['precision']:.2%}, R={o['recall']:.2%}, CorrF1={ev['corridor_ap']['f1']:.2%})"
            )
    print("=" * 72 + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate presence pipeline accuracy.")
    parser.add_argument("--counts", type=Path, default=Path("data/pilot_counts.csv"))
    parser.add_argument("--devices", type=Path, default=Path("data/pilot_devices.csv"))
    parser.add_argument("--db-path", type=str, default=None)
    parser.add_argument(
        "--sensitivity",
        action="store_true",
        help="Run weight/threshold sensitivity sweep.",
    )
    parser.add_argument(
        "--ap-mapping",
        action="store_true",
        help="Run synthetic AP-to-room clustering benchmark (Mohottige et al. 2022).",
    )
    args = parser.parse_args()
    evaluate_pipeline(
        counts_csv=args.counts,
        devices_csv=args.devices,
        db_path=args.db_path,
        sensitivity=args.sensitivity,
    )
    if args.ap_mapping:
        evaluate_ap_mapping_report()
