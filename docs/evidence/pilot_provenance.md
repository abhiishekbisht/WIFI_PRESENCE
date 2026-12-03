# Evaluation Dataset Provenance

| Field | Value |
|---|---|
| **Dataset ID and version** | `sim-day-seed42-v2` (HMAC-migrated from `v1`) |
| **Dataset type** | `simulated` (synthetic benchmark — **not** real institutional AP logs) |
| **Source system** | `presence.simulator.WiFiDaySimulator(seed=42)` |
| **Simulated time window** | `2026-09-21T09:00:00Z` to `2026-09-21T16:00:00Z` (68,020 events, 664 simulated devices) |
| **Device sample (`data/pilot_devices.csv`)** | 45 pseudonymous simulated device records (40 `Student_001..040` with 35 `consent=True`, plus 5 `Visitor_001..005` with `consent=True`, totaling 40 `consent=True` simulated records) |
| **Audit sample (`data/pilot_counts.csv`)** | 13 scheduled class-room checkpoint rows across `R101`, `R102`, `R103`, `LAB1`, and `HALL` |
| **Manual ground truth** | Synthetic scheduled `TIMETABLE` sizes and simulator `truth` table (`start_ts`, `end_ts`, `kind`) |
| **Auditors** | None (generated programmatically by `WiFiDaySimulator`; no human observers) |
| **Consent / authorization** | Synthetic `consent` column in `data/pilot_devices.csv` for software testing only; no real human subjects |
| **Label unit** | Per-(audit checkpoint, pseudonymous `device_id`) binary presence for P/R/F1; per-room headcount for MAE/RMSE |
| **Dataset checksums (SHA-256)** | `data/pilot_counts.csv`: `6b034be4a0c0d1602b305c13cb0d2583bf19d9c496acfc3942c1a140a9b9f127`<br>`data/pilot_devices.csv`: `cedb425883f84a631f56b109c7a9c027ae7d508d980c966fed3226e615ad6d8d` |
| **Baseline code version** | Git commit `744e295` (updated in follow-up viva-fixes commit) |

## Interpretation Policy
- Metrics computed by `evaluate.py` on this dataset validate pipeline behavior under the assumptions encoded in `WiFiDaySimulator`.
- They must **not** be presented as empirical real-campus accuracy or a guarantee of 100% performance on real university Wi-Fi logs.
- Real-campus validation requires an authorized institutional pilot with independent manual observer counts recorded prior to viewing system estimates.
