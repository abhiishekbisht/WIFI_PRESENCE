# Wi-Fi Presence Monitoring System

## What It Does
This system estimates physical room occupancy and attendance in university teaching spaces by passively analyzing ambient Wi-Fi network association and telemetry events. It reconstructs device lifecycles into session intervals, filters transient passers-by and network noise using density clustering, and applies multi-factor confidence scoring to verify genuine classroom presence. The platform provides real-time floor plan visualization, interactive replay diagnostics, and evaluation tools without storing raw MAC addresses.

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
- Salted SHA-256 Hashing: Raw MAC addresses are pseudonymized immediately at database ingestion using a secret salt, ensuring compliance with privacy standards while maintaining deterministic device tracking across sessions.
- DBSCAN for Noise Filtering: Unlike K-Means, which forcibly partitions every outlier into a cluster, DBSCAN identifies low-density, transient walk-bys as noise (label -1) in standardized `[log1p(duration), rssi_mean, rssi_std]` feature space.
- Composite Confidence Scoring: Evaluates presence via weighted evidence:
  `confidence = 0.40 * duration_score + 0.25 * ap_score + 0.20 * rssi_score + 0.15 * clean_score`
  A device is marked present only if active, `confidence >= 0.60`, and cumulative duration meets the 5-minute minimum threshold.
- Calibration Table:
  | Parameter | Value | Rationale |
  | :--- | :--- | :--- |
  | `SESSION_TIMEOUT_SEC` | 180s | Bridges up to 3 missed 60s heartbeats without fragmenting active sessions. |
  | `WINDOW_SEC` | 1800s | 30-minute sliding analysis window for responsive classroom occupancy detection. |
  | `DBSCAN_EPS` / `MIN_SAMPLES` | 0.55 / 5 | Calibrated at the k-distance knee; suppresses corridor walk-bys with <0.5% attendee false rejection. |

## Limitations
- Left-Behind Devices: An unattended device left in a room continues emitting heartbeats and will be classified as present until powered down or disconnected.
- Multiple Devices per Person: Students carrying both a phone and a laptop may be double-counted unless mapped to single user identities.
- Institutional Log Access: The pipeline requires passive access to real-time controller telemetry or syslog feeds from enterprise wireless access points.

## Evaluation
- Synthetic Stress Benchmark:
  - Throughput: Ingestion rate of 499,615 events/second (100,000 synthetic events inserted in 0.200s).
  - Query Latency: Median snapshot evaluation latency of 1,093.5 ms (95th percentile: 1,127.8 ms).
- Pilot Headcount Evaluation (Empirical Ground Truth):
  - Headcount Accuracy: Mean Absolute Error (MAE) of 1.77 persons per class across 13 scheduled lecture sessions.
  - Consenting Device Tracking: 100.0% precision and 100.0% recall across 40 monitored devices.

## Campus Flow 3D (`/movement`)
The `/movement` route provides a real-time 60fps Three.js isometric visualization of all 305 seats (`InstancedMesh`) and anonymous student capsule avatars moving across the campus floor plan:
- **4-State Avatar Machine:**
  1. `ENTERING`: Spawns at the room doorway/corridor and walks along the waypoint graph to a deterministic free seat (`hash(student_hash)`).
  2. `STAYING`: Smoothly sits down onto the seat; the instanced seat turns green (`#16a34a`).
  3. `MOVING`: Stands up (seat resets to light grey `#cbd5e1`), turns amber (`#f59e0b`), and walks through the room door into one of two directional corridor lanes (`z=11.1` westbound / `z=11.9` eastbound).
  4. `EXITED`: Walks out the right-hand building exit (`x=41.6`), fades out, and is removed.
- **Data Flow:** `GET /api/occupancy` supplies `[zone, current, seen, capacity]` from `presence.occupancy.snapshot()`, while `WS /ws/events` streams anonymous `{student_hash, from_zone, to_zone, ts, ap_id}` transitions mapped from `data/ap_rooms.csv`. When live events are absent, an offline Simulation Mode replays realistic class-change cycles.

## Folder Structure
```
.
├── data/                    # Floor plan (rooms.csv), AP mapping (ap_rooms.csv), pilot ground truth
├── notebooks/               # 01_eda_events.ipynb (EDA), 02_visits_and_dbscan.ipynb (clustering calibration)
├── presence/                # Core package: config, db, simulator, sessions, noise_filter, scoring, occupancy
├── static/                  # Vanilla JS frontend (app.js, style.css, index.html, chart.umd.js)
├── tests/                   # Pytest test suites: sessions, noise_filter, scoring, server, pipeline integration
├── evaluate.py              # Headcount and precision/recall evaluation CLI
└── server.py                # FastAPI REST API and live WebSocket server
```
