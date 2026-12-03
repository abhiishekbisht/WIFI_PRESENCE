"""AP-to-room clustering package aligned with Mohottige et al. (2022)."""

from presence.mapping.clustering import cluster_all_rooms, run_room_ap_clustering
from presence.mapping.evaluation import evaluate_ap_mapping, run_comparators
from presence.mapping.features import compute_ap_room_features
from presence.mapping.synthetic_scenario import generate_synthetic_dataset

__all__ = [
    "cluster_all_rooms",
    "compute_ap_room_features",
    "evaluate_ap_mapping",
    "generate_synthetic_dataset",
    "run_comparators",
    "run_room_ap_clustering",
]
