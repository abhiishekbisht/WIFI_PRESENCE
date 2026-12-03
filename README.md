# Wi-Fi Presence Monitoring System

## What It Does
This system is an academic prototype for estimating device-based room occupancy using Wi-Fi access-point session logs, clustering-based AP-to-room mapping, and DBSCAN visit-noise filtering. Because the institution did not provide production Wi-Fi logs or AP inventory, all evaluation scenarios use a deterministic synthetic log generator; real-campus validation remains pending authorized network telemetry and independent manual headcounts.

## Pipeline Architecture
```
Telemetry Events ---> [ Session Builder ] ---> [ Visit Aggregator ] ---> [ DBSCAN Filter ] ---> [ Confidence Scorer ] ---> [ Occupancy Engine ]
(assoc/probe/heartbeat)  (timeout: 180s)        (window: 1800s)         (eps=0.55, min=5)      (duration, AP, RSSI, clean)   (seen, present, API/UI)
```

## How to Run It
```bash
python3 -m presence.db                                      # Initialize database schema
python3 -m presence.simulator --batch --seed 42             # Generate simulated teaching day
python3 server.py                                           # Launch FastAPI backend at http://localhost:8000
python3 evaluate.py                                         # Run pilot accuracy evaluation
```

## Design Decisions and Why
- Keyed HMAC-SHA-256 Pseudonymization: Raw MAC addresses are normalized and pseudonymized at database ingestion using a configurable HMAC master key (`DEVICE_HMAC_MASTER_KEY_HEX`) scoped per campus, with daily rotating device keys (`daily_device_id`) documented in [docs/privacy/data_lifecycle.md](docs/privacy/data_lifecycle.md). Raw MACs are never written to SQLite.
- DBSCAN for Noise Filtering: Unlike K-Means, which forcibly partitions every outlier into a cluster, DBSCAN identifies low-density, transient walk-bys as noise (label -1) in standardized `[log1p(duration), rssi_mean, rssi_std]` feature space.
- Heuristic Confidence Scoring: Evaluates presence via validated weighted evidence (`validate_weights()`, conservative fallback when `rssi_std` is missing) documented in [docs/model/scoring_spec.md](docs/model/scoring_spec.md):
  `confidence = 0.40 * duration_score + 0.25 * ap_score + 0.20 * rssi_score + 0.15 * clean_score`
  A device is marked present only if active, `confidence >= 0.60`, and cumulative duration meets the 5-minute minimum threshold.
- Single-Flight Snapshot Cache: `server.py` coalesces concurrent `/snapshot`, `/api/occupancy`, `/ws/live`, and `/ws/events` requests per DB state version so simultaneous 2D and 3D views share one snapshot pass without duplicate DBSCAN work.
- Calibration Table:
  | Parameter | Value | Rationale |
  | :--- | :--- | :--- |
  | `SESSION_TIMEOUT_SEC` | 180s | Bridges up to 3 missed 60s heartbeats without fragmenting active sessions. |
  | `WINDOW_SEC` | 1800s | 30-minute sliding analysis window for responsive classroom occupancy detection. |
  | `DBSCAN_EPS` / `MIN_SAMPLES` | 0.55 / 5 | Calibrated at the k-distance knee; suppresses corridor walk-bys with <0.5% attendee false rejection. |

## Limitations
- Left-Behind Devices: An unattended device left in a room continues emitting heartbeats and will be classified as present until powered down or disconnected.
- Multiple Devices per Person: Students carrying both a phone and a laptop may be double-counted unless mapped to single user identities.
- OS MAC Randomization: Modern Apple/Android devices rotate locally administered MAC addresses before association; unlinked probe rotations split into separate pseudonyms unless associated or correlated via institutional RADIUS/controller logs.
- Institutional Log Access: The pipeline requires passive access to real-time controller telemetry or syslog feeds from enterprise wireless access points.

## Evaluation (`[SYNTHETIC / SIMULATION RESULTS]`)
> **Provenance Notice:** Institutional Wi-Fi logs were not provided. Metrics below come solely from controlled synthetic scenarios and do not establish live college accuracy.

- **AP-to-Room Clustering (`evaluate.py --ap-mapping`, Mohottige et al. 2022):**
  Uses scheduled class sessions and enrolled pseudonyms (never ground-truth locations) to compute `fracClass` and `classFrac` per `(class_id, ap_id)` with many-to-many assignment (`MAPPED`, `AMBIGUOUS`, `NOT_MAPPED`), explicitly separated from DBSCAN visit filtering.
  - `data/synthetic/` (`seed=42`, shared corridor `AP01` + adjacent labs `L1`/`L2`): KMeans (`k=2`) & Agglomerative achieve `80.00%` Precision / `80.00%` Recall / `80.00%` F1 (`TP=8, FP=2, FN=2, TN=18`, Corridor `F1=75.00%`, Adjacent Labs `F1=66.67%`); EM-GMM achieves `77.78%` Precision / `70.00%` Recall / `73.68%` F1 (`TP=7, FP=2, FN=3, TN=18`, Corridor `F1=57.14%`).
- **Simulated Device-Occupancy Checkpoints (`evaluate.py --sensitivity`):**
  All CSVs (`data/pilot_counts.csv`, `data/pilot_devices.csv`) come from `WiFiDaySimulator(seed=42)` ([docs/evidence/pilot_provenance.md](docs/evidence/pilot_provenance.md)): MAE `1.77` devices, RMSE `2.27` devices across `13` checkpoints (`520` simulated units: `TP=35, FP=0, FN=0, TN=485`).

## Campus Flow 3D (`/movement`)
The `/movement` route provides a real-time Three.js isometric visualization of **775 instanced seating components** (`165` desks, `305` seats, `265` backrests, `40` monitors via `InstancedMesh` + live `renderer.info.render.calls` telemetry) and anonymous student capsule avatars. Seat coordinates are **illustrative seat visualizations — not measured physical chair locations**:
- **4-State Avatar Machine:**
  1. `ENTERING`: Spawns at the room doorway/corridor and walks along the waypoint graph to an illustrative collision-free free seat (`hash(student_hash)` linear probe).
  2. `STAYING`: Smoothly sits down onto the seat; the instanced seat turns green (`#16a34a`).
  3. `MOVING`: Stands up (seat resets to light grey `#cbd5e1`), turns amber (`#f59e0b`), and walks through the room door into one of two directional corridor lanes (`z=11.1` westbound / `z=11.9` eastbound).
  4. `EXITED`: Walks out the right-hand building exit (`x=41.6`), fades out, and is removed.
- **Data Flow:** `GET /api/occupancy` supplies `[zone, current, seen, capacity]` from `presence.occupancy.snapshot()`, while `WS /ws/events` streams anonymous `{student_hash, from_zone, to_zone, ts, ap_id}` transitions mapped from `data/ap_rooms.csv`. When live events are absent, an offline Simulation Mode replays realistic class-change cycles.

## Folder Structure
```
.
├── data/                    # Floor plan (rooms.csv), AP mapping (ap_rooms.csv), synthetic/ scenario CSVs
├── notebooks/               # 01_eda_events.ipynb (EDA), 02_visits_and_dbscan.ipynb (clustering calibration)
├── presence/                # Core package + mapping/ (features, clustering, evaluation, synthetic_scenario)
├── static/                  # Vanilla JS 2D/3D dashboards (index.html, movement.html, ap_mapping_ui.js)
├── tests/                   # Pytest suites (sessions, noise_filter, scoring, server, pipeline, ap_mapping, viva_fixes)
├── evaluate.py              # CLI for simulated occupancy + AP-to-room clustering benchmarks
└── server.py                # FastAPI REST API (/api/ap-mapping, /api/occupancy) and live WebSockets
```
