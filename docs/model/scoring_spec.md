# Heuristic Presence Scoring Specification

## 1. Status of Weights
The confidence weights in `presence/config.py` (`0.40 / 0.25 / 0.20 / 0.15`) are **heuristic design choices** selected via domain reasoning and verified on the simulated benchmark. They are **not** learned from data or proven globally optimal.

## 2. Feature Definitions & Normalization (`[0, 1]`)
- **Duration (`D`, weight `0.40`):** `clip(duration_sec / FULL_DURATION_SEC, 0.0, 1.0)` where `FULL_DURATION_SEC = 1200s` (20 minutes).
- **AP Consistency (`A`, weight `0.25`):** `clip(room_share, 0.0, 1.0)` = time associated with this room's AP(s) divided by total connected time across all rooms in the 30-min sliding window (`WINDOW_SEC = 1800s`).
- **RSSI Stability (`S`, weight `0.20`):** `1.0 - clip(rssi_std / RSSI_STD_MAX, 0.0, 1.0)` where `RSSI_STD_MAX = 10 dB`. Missing `rssi_std` (e.g. single-event visit with `NaN` std) is treated conservatively (`0.0` stability when RSSI is missing, or `0.0` std only when explicitly measured).
- **DBSCAN Cleanliness (`N`, weight `0.15`):** `1.0 - noise_flag` where `DBSCAN(eps=0.55, min_samples=5)` runs on Z-score standardized `[log1p(duration_sec), rssi_mean, rssi_std]`.

## 3. Hard Presence Gates
A device-visit is marked `present = True` **only if all three** hold:
1. `active == True` (`as_of_ts - last_seen <= SESSION_TIMEOUT_SEC` = `180s`)
2. `confidence >= CONF_THRESHOLD` (`0.60`)
3. `duration_sec >= MIN_PRESENT_SEC` (`300s` = 5 minutes)
