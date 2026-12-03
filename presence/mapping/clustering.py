"""Unsupervised AP-to-room clustering (KMeans, Agglomerative, EM-GMM) with ambiguity handling."""

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.cluster import AgglomerativeClustering, KMeans
from sklearn.mixture import GaussianMixture
from sklearn.preprocessing import StandardScaler

from presence import config

SUPPORTED_MODELS = ("kmeans", "agglomerative", "gmm")


def _fit_two_cluster_model(
    x_raw: np.ndarray,
    model_name: str,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    """Fit a 2-cluster model on [frac_class, class_frac] and return (mapped_mask, confidence)."""
    n_samples = len(x_raw)
    if n_samples < 2 or np.allclose(x_raw.sum(axis=1), 0.0):
        return np.zeros(n_samples, dtype=bool), np.zeros(n_samples, dtype=float)

    unique_rows = np.unique(np.round(x_raw, 6), axis=0)
    if len(unique_rows) < 2:
        is_active = x_raw[:, 0] >= config.AP_MAPPING_MIN_FRAC_CLASS
        return is_active, np.full(n_samples, 0.5, dtype=float)

    x_scaled = StandardScaler().fit_transform(x_raw)
    name = model_name.lower()

    if name == "kmeans":
        model = KMeans(n_clusters=2, n_init=10, random_state=seed)
        labels = model.fit_predict(x_scaled)
        raw_scores = _cluster_strength_scores(x_raw, labels)
        dists = model.transform(x_scaled)
        margin = np.abs(dists[:, 0] - dists[:, 1])
        conf = np.clip(0.5 + 0.5 * (margin / (margin.max() + 1e-6)), 0.0, 1.0)
    elif name == "agglomerative":
        model = AgglomerativeClustering(n_clusters=2)
        labels = model.fit_predict(x_scaled)
        raw_scores = _cluster_strength_scores(x_raw, labels)
        conf = np.clip(0.5 + 0.5 * (x_raw[:, 0] + x_raw[:, 1]) / 2.0, 0.0, 1.0)
    elif name == "gmm":
        model = GaussianMixture(
            n_components=2, covariance_type="full", random_state=seed, reg_covar=1e-4
        )
        labels = model.fit_predict(x_scaled)
        probs = model.predict_proba(x_scaled)
        raw_scores = _cluster_strength_scores(x_raw, labels)
        mapped_comp = int(np.argmax(raw_scores))
        conf = probs[:, mapped_comp]
        return labels == mapped_comp, np.clip(conf, 0.0, 1.0)
    else:
        raise ValueError(f"Unsupported clustering model: {model_name!r}")

    mapped_label = int(np.argmax(raw_scores))
    return labels == mapped_label, conf


def _cluster_strength_scores(x_raw: np.ndarray, labels: np.ndarray) -> np.ndarray:
    """Compute mean [frac_class + class_frac] score per cluster ID (0, 1)."""
    scores = np.zeros(2, dtype=float)
    for cid in (0, 1):
        mask = labels == cid
        if np.any(mask):
            scores[cid] = float(x_raw[mask].sum(axis=1).mean())
    return scores


def run_room_ap_clustering(
    features_df: pd.DataFrame,
    model_name: str = "kmeans",
    seed: int = 42,
    source_dataset: str = config.SYNTHETIC_DATA_SOURCE,
    enrolment_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Cluster APs into associated vs non-associated per scheduled room window."""
    if features_df.empty:
        return pd.DataFrame()

    run_id = f"map_{model_name}_{uuid.uuid4().hex[:8]}"
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out_frames: list[pd.DataFrame] = []

    for class_id, grp in features_df.groupby("class_id", sort=False):
        sub = grp.copy().reset_index(drop=True)
        x_raw = sub[["frac_class", "class_frac"]].to_numpy(dtype=float)
        mapped_mask, conf = _fit_two_cluster_model(
            x_raw, model_name=model_name, seed=seed
        )

        # Suppress empty or spurious zero-share APs even in degenerate clusters
        mapped_mask = mapped_mask & (
            (sub["frac_class"].to_numpy() >= config.AP_MAPPING_MIN_FRAC_CLASS)
            | (sub["class_frac"].to_numpy() >= config.AP_MAPPING_MIN_CLASS_FRAC)
        )

        statuses: list[str] = []
        for idx, is_map in enumerate(mapped_mask):
            c_val = float(conf[idx])
            if sub.loc[idx, "n_en"] == 0 and sub.loc[idx, "n_tot"] == 0:
                statuses.append("NOT_MAPPED")
            elif (
                model_name.lower() == "gmm"
                and config.GMM_AMBIGUOUS_LOW <= c_val <= config.GMM_AMBIGUOUS_HIGH
            ):
                statuses.append("AMBIGUOUS")
            elif is_map:
                statuses.append("MAPPED")
            else:
                statuses.append("NOT_MAPPED")

        sub["mapping_run_id"] = run_id
        sub["model_name"] = model_name.lower()
        sub["cluster_label"] = mapped_mask.astype(int)
        sub["mapping_status"] = statuses
        sub["mapping_confidence"] = np.round(conf, 4)
        sub["source_dataset"] = source_dataset
        sub["created_at"] = created_at
        out_frames.append(sub)

    combined = pd.concat(out_frames, ignore_index=True)
    return _flag_simultaneous_ambiguity(combined, enrolment_df=enrolment_df)


def _flag_simultaneous_ambiguity(
    df: pd.DataFrame,
    enrolment_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Mark overlapping same-window room mappings as AMBIGUOUS when cohorts overlap or features tie."""
    out = df.copy()
    if enrolment_df is None or enrolment_df.empty:
        return out
    cohort_map = {
        str(cid): set(grp["device_pseudonym"].astype(str))
        for cid, grp in enrolment_df.groupby("class_id")
    }
    mapped = out[out["mapping_status"] == "MAPPED"]
    for (start_t, end_t, ap_id), grp in mapped.groupby(
        ["start_time", "end_time", "ap_id"]
    ):
        if grp["room_id"].nunique() < 2:
            continue
        cids = list(grp["class_id"].astype(str).unique())
        shared = False
        for i in range(len(cids)):
            for j in range(i + 1, len(cids)):
                s1, s2 = cohort_map.get(cids[i], set()), cohort_map.get(cids[j], set())
                union = len(s1 | s2)
                if union > 0 and (len(s1 & s2) / union) >= 0.5:
                    shared = True
        vals = grp[["frac_class", "class_frac"]].to_numpy(dtype=float)
        spread = float(np.ptp(vals[:, 0]) + np.ptp(vals[:, 1]))
        if shared and spread <= config.AP_MAPPING_AMBIGUITY_MARGIN:
            mask = (
                (out["start_time"] == start_t)
                & (out["end_time"] == end_t)
                & (out["ap_id"] == ap_id)
                & (out["mapping_status"] == "MAPPED")
            )
            out.loc[mask, "mapping_status"] = "AMBIGUOUS"
    return out


def cluster_all_rooms(
    synthetic_dir: Path | None = None,
    model_name: str = "kmeans",
    seed: int = 42,
    save_csv: bool = True,
) -> dict[str, Any]:
    """Load synthetic logs/schedule/enrolment, extract features, and write ap_room_mapping.csv."""
    from presence.mapping.features import compute_ap_room_features

    data_dir = Path(synthetic_dir or config.SYNTHETIC_DIR)
    sessions_df = pd.read_csv(data_dir / "wifi_sessions.csv")
    schedule_df = pd.read_csv(data_dir / "class_schedule.csv")
    enrolment_df = pd.read_csv(data_dir / "class_enrolment.csv")
    ap_inv_df = pd.read_csv(data_dir / "ap_inventory.csv")

    features_df = compute_ap_room_features(
        sessions_df=sessions_df,
        schedule_df=schedule_df,
        enrolment_df=enrolment_df,
        ap_inventory_df=ap_inv_df,
    )
    mapping_df = run_room_ap_clustering(
        features_df,
        model_name=model_name,
        seed=seed,
        enrolment_df=enrolment_df,
    )

    cols = [
        "mapping_run_id",
        "room_id",
        "ap_id",
        "class_id",
        "model_name",
        "cluster_label",
        "frac_class",
        "class_frac",
        "mapping_status",
        "mapping_confidence",
        "source_dataset",
        "created_at",
    ]
    if save_csv and not mapping_df.empty:
        mapping_df[cols].to_csv(data_dir / "ap_room_mapping.csv", index=False)

    return {
        "mapping_df": mapping_df,
        "features_df": features_df,
        "ap_inventory_df": ap_inv_df,
    }
