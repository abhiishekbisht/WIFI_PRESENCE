# Privacy & Data Lifecycle Policy

## 1. Pseudonymization (Not Anonymization)
- Raw Wi-Fi MAC addresses are **never** persisted to SQLite, exported, or logged.
- At the ingestion boundary (`presence/db.py`), `hash_device()` and `daily_device_id()` transform `(campus_scope, normalized_mac, ssid)` using **keyed HMAC-SHA-256**.
- Secret master key is supplied via environment variable `DEVICE_HMAC_MASTER_KEY_HEX` (>= 32 random bytes) outside source control and outside SQLite. A deterministic dev-only fallback (`DEV_FALLBACK_HMAC_KEY_HEX`) exists solely for local tests.
- Keyed HMAC digests are **pseudonymous** and remain linkable within their configured scope; they are not claimed to be irreversible anonymization.

## 2. Key Rotation Policy (`HMAC_ROTATION_POLICY`)
- **Daily (`daily_device_id`)**: Derives a day-scoped key `HMAC(master_key, "classpulse:daily-key:" + YYYY-MM-DD)`. Prevents cross-day linkability; splits overnight sessions at midnight UTC.
- **Pilot / Term (`hash_device`)**: Stable within a defined pilot window when needed for multi-hour evaluation (`PRESENCE_CAMPUS_SCOPE`).
- No cross-day lookup table is maintained.

## 3. MAC Randomization Behavior
- **Apple (iOS 18+):** Supports `Off`, `Fixed`, and `Rotating` per network (`Fixed` is typical on WPA2+ networks; `Rotating` rotates every ~2 weeks or on weak/open networks).
- **Android (10+ / 12+):** Persistent per-network-profile randomization is default; non-persistent mode in specific configurations can rotate on reconnect.
- When a device rotates its MAC, its HMAC pseudonym changes, appearing as a new session/device. The system never merges distinct IDs based on RSSI/timing heuristics.

## 4. DPDP-Aware Design Safeguards
- Designed in alignment with India's Digital Personal Data Protection (DPDP) Act & Rules principles (phased commencement per Gazette notifications dated 13 Nov 2025 / 13 May 2027).
- Safeguards for any real institutional deployment: clear participant notice, institutional authorization & opt-out/consent basis, strict purpose limitation (aggregate room occupancy only, never individual punitive attendance), data minimization (no student names or seat-level claims), key separation, and defined retention deletion.
