"""Configuration settings and constants for the Wi-Fi presence system."""

import os
from pathlib import Path

# Base directories
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
ROOMS_CSV_PATH = DATA_DIR / "rooms.csv"
AP_ROOMS_CSV_PATH = DATA_DIR / "ap_rooms.csv"

# Time and session thresholds (seconds)
# Expected interval between periodic device heartbeat probe/telemetry events
HEARTBEAT_SEC = 60

# Inactivity timeout after which an active Wi-Fi session is considered closed
SESSION_TIMEOUT_SEC = 180

# Sliding analysis window duration for aggregating presence (30 minutes)
WINDOW_SEC = 1800

# Minimum cumulative duration required to classify a device as present (5 minutes)
MIN_PRESENT_SEC = 300

# Presence duration threshold for granting maximum duration confidence score (20 minutes)
FULL_DURATION_SEC = 1200

# Signal quality and confidence thresholds
# Maximum allowable standard deviation of RSSI values for a clean signal
RSSI_STD_MAX = 10

# Minimum confidence score threshold required to confirm presence
CONF_THRESHOLD = 0.60

# Presence scoring component weights
# Weight assigned to presence duration factor in scoring
W_DURATION = 0.40

# Weight assigned to AP affinity/association factor in scoring
W_AP = 0.25

# Weight assigned to average signal strength (RSSI) factor in scoring
W_RSSI = 0.20

# Weight assigned to signal stability/cleanliness factor in scoring
W_CLEAN = 0.15

# Verify scoring weights sum to exactly 1.0
assert round(W_DURATION + W_AP + W_RSSI + W_CLEAN, 6) == 1.0, "Weights must sum to 1.0"

# Spatial clustering hyperparameters (calibrated via EDA in step 5)
# DBSCAN maximum distance (epsilon) between two samples for them to be considered in the same neighborhood
DBSCAN_EPS = 0.55

# DBSCAN minimum number of samples in a neighborhood for a point to be considered a core point
DBSCAN_MIN_SAMPLES = 5

# Database and security settings
# Path to SQLite database file
DB_PATH = Path(os.getenv("PRESENCE_DB_PATH", str(DATA_DIR / "presence.db")))

# Pseudonymization scope, model version, and key management (never store secrets in SQLite)
MODEL_VERSION = "1.0-heuristic"
CAMPUS_SCOPE = os.getenv("PRESENCE_CAMPUS_SCOPE", "campus-main")
HMAC_ROTATION_POLICY = os.getenv("PRESENCE_HMAC_ROTATION", "pilot")
DEV_FALLBACK_HMAC_KEY_HEX = "0f" * 32
HMAC_MASTER_KEY_HEX = os.getenv("DEVICE_HMAC_MASTER_KEY_HEX", "")
SALT = os.getenv(
    "PRESENCE_SALT", "DEV_DEFAULT_SALT_DO_NOT_USE_IN_PRODUCTION_presence_2026"
)

# Synthetic AP-to-room clustering settings (Mohottige et al., IEEE Sensors J. 2022)
SYNTHETIC_DIR = DATA_DIR / "synthetic"
AP_MAPPING_AMBIGUITY_MARGIN = 0.08
AP_MAPPING_MIN_FRAC_CLASS = 0.12
AP_MAPPING_MIN_CLASS_FRAC = 0.10
GMM_AMBIGUOUS_LOW = 0.35
GMM_AMBIGUOUS_HIGH = 0.65
SYNTHETIC_DATA_SOURCE = "SYNTHETIC"
SYNTHETIC_DISCLAIMER = (
    "Synthetic prototype only: college institutional Wi-Fi logs were not provided."
)
