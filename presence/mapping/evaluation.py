"""Independent AP-to-room clustering evaluation (separated from DBSCAN visit noise)."""

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score

from presence import config
from presence.mapping.clustering import SUPPORTED_MODELS, cluster_all_rooms


def _binary_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    """Compute binary precision, recall, F1, and 2x2 confusion matrix."""
    if len(y_true) == 0:
        return {
            "n": 0,
            "tp": 0,
            "fp": 0,
            "fn": 0,
            "tn": 0,
            "precision": 0.0,
            "recall": 0.0,
            "f1": 0.0,
        }
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    return {
        "n": len(y_true),
        "tp": int(tp),
        "fp": int(fp),
        "fn": int(fn),
        "tn": int(tn),
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
    }


def evaluate_ap_mapping(
    synthetic_dir: Path | None = None,
    model_name: str = "kmeans",
    seed: int = 42,
    save_csv: bool = False,
) -> dict[str, Any]:
    """Evaluate predicted AP-room clusters against ap_truth_pairs without ground-truth leakage."""
    data_dir = Path(synthetic_dir or config.SYNTHETIC_DIR)
    truth_df = pd.read_csv(data_dir / "ap_truth_pairs.csv")
    res = cluster_all_rooms(
        synthetic_dir=data_dir,
        model_name=model_name,
        seed=seed,
        save_csv=save_csv,
    )
    pred_df = res["mapping_df"]
    merged = truth_df.merge(pred_df, on=["class_id", "room_id", "ap_id"], how="left")
    merged["pred_mapped"] = (merged["mapping_status"] == "MAPPED").astype(int)

    overall = _binary_metrics(
        merged["is_mapped"].to_numpy(dtype=int),
        merged["pred_mapped"].to_numpy(dtype=int),
    )
    corridor_sub = merged[merged["is_corridor_ap"] == 1]
    corridor_metrics = _binary_metrics(
        corridor_sub["is_mapped"].to_numpy(dtype=int),
        corridor_sub["pred_mapped"].to_numpy(dtype=int),
    )
    lab_sub = merged[merged["is_adjacent_lab"] == 1]
    lab_metrics = _binary_metrics(
        lab_sub["is_mapped"].to_numpy(dtype=int),
        lab_sub["pred_mapped"].to_numpy(dtype=int),
    )

    per_room = {
        str(r_id): _binary_metrics(
            grp["is_mapped"].to_numpy(int), grp["pred_mapped"].to_numpy(int)
        )
        for r_id, grp in merged.groupby("room_id")
    }
    per_ap = {
        str(ap_id): _binary_metrics(
            grp["is_mapped"].to_numpy(int), grp["pred_mapped"].to_numpy(int)
        )
        for ap_id, grp in merged.groupby("ap_id")
    }

    return {
        "model": model_name,
        "seed": seed,
        "source_dataset": config.SYNTHETIC_DATA_SOURCE,
        "ambiguous_count": int((merged["mapping_status"] == "AMBIGUOUS").sum()),
        "overall": overall,
        "corridor_ap": corridor_metrics,
        "adjacent_labs": lab_metrics,
        "per_room": per_room,
        "per_ap": per_ap,
        "mappings": merged,
    }


def run_comparators(
    synthetic_dir: Path | None = None,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Run KMeans, Agglomerative, and EM-GMM comparators on the same synthetic dataset."""
    summaries: list[dict[str, Any]] = []
    for name in SUPPORTED_MODELS:
        ev = evaluate_ap_mapping(
            synthetic_dir=synthetic_dir,
            model_name=name,
            seed=seed,
            save_csv=(name == "kmeans"),
        )
        summaries.append(
            {
                "model": name,
                "overall": ev["overall"],
                "corridor_ap": ev["corridor_ap"],
                "adjacent_labs": ev["adjacent_labs"],
                "ambiguous_count": ev["ambiguous_count"],
            }
        )
    return summaries
