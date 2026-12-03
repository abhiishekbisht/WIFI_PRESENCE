"""Fake Wi-Fi controller and teaching day event simulator.

Generates realistic Wi-Fi probe/association, heartbeat, and disconnect events
for a full teaching day across campus rooms with ground truth annotations.
Supports both batch mode (direct DB insertion) and live mode (HTTP event stream).
"""

import argparse
import json
import random
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from presence import config, db

# ==============================================================================
# SCENARIO CONFIGURATION AND TIMETABLE
# ==============================================================================

# Simulated teaching day base date: 2026-09-21 09:00:00 UTC to 16:00:00 UTC
SIM_DAY_START_EPOCH = int(
    datetime(2026, 9, 21, 9, 0, 0, tzinfo=timezone.utc).timestamp()
)
SIM_DAY_END_EPOCH = int(
    datetime(2026, 9, 21, 16, 0, 0, tzinfo=timezone.utc).timestamp()
)

# Class timetable across campus spaces for the simulated day
# Format: (room_id, course_name, start_offset_min, end_offset_min, class_size)
# Offsets are relative to SIM_DAY_START_EPOCH (0 min = 09:00, 420 min = 16:00)
TIMETABLE = [
    # Room 101 (Capacity: 60)
    ("R101", "CS101 Intro to Computer Science", 0, 120, 52),  # 09:00 - 11:00
    ("R101", "CS201 Data Structures", 135, 240, 48),  # 11:15 - 13:00
    ("R101", "CS301 Database Systems", 300, 420, 40),  # 14:00 - 16:00
    # Room 102 (Capacity: 60)
    ("R102", "MATH101 Calculus I", 30, 150, 55),  # 09:30 - 11:30
    ("R102", "MATH201 Linear Algebra", 180, 270, 38),  # 12:00 - 13:30
    ("R102", "STAT101 Applied Statistics", 300, 390, 50),  # 14:00 - 15:30
    # Room 103 (Capacity: 45)
    ("R103", "ENG101 Technical Writing", 0, 90, 32),  # 09:00 - 10:30
    ("R103", "ENG201 Professional Communications", 120, 210, 36),  # 11:00 - 12:30
    ("R103", "PHIL101 Ethics & Technology", 270, 360, 28),  # 13:30 - 15:00
    # Lab 1 (Capacity: 40)
    ("LAB1", "SYS101 Operating Systems Lab", 0, 180, 34),  # 09:00 - 12:00
    ("LAB1", "NET101 Computer Networks Lab", 240, 420, 36),  # 13:00 - 16:00
    # Main Hall (Capacity: 100)
    ("HALL", "KEYNOTE Campus Tech Symposium", 60, 180, 88),  # 10:00 - 12:00
    ("HALL", "COLLOQUIUM Distinguished Lecture", 300, 420, 78),  # 14:00 - 16:00
]

# Student behavior parameters
LATE_ARRIVAL_MAX_SEC = 600  # 0 to 10 minutes late jitter
EARLY_LEAVE_PROBABILITY = 0.10  # ~10% of students leave early
EARLY_LEAVE_MIN_SEC = 300  # 5 minutes early
EARLY_LEAVE_MAX_SEC = 1200  # 20 minutes early
NO_DEVICE_PROBABILITY = 0.05  # ~5% carry no wireless device

# RSSI signal distributions
RSSI_ATTENDEE_BASE_MEAN = -55.0  # dBm
RSSI_ATTENDEE_BASE_STD = 3.0  # per-device baseline standard deviation
RSSI_ATTENDEE_NOISE_STD = 1.8  # per-event Gaussian jitter

RSSI_WALKBY_BASE_MEAN = -78.0  # dBm
RSSI_WALKBY_BASE_STD = 5.0
RSSI_WALKBY_NOISE_STD = 6.0  # wide spread

RSSI_ROAMER_BASE_MEAN = -66.0  # dBm
RSSI_ROAMER_BASE_STD = 4.0
RSSI_ROAMER_NOISE_STD = 3.5

# Noise population counts
NUM_WALKBY_DEVICES = 45
NUM_ROAMER_DEVICES = 16
NUM_GHOST_DEVICES = 14


# ==============================================================================
# SIMULATION ENGINE
# ==============================================================================


class WiFiDaySimulator:
    """Simulates realistic Wi-Fi telemetry events for a campus day."""

    def __init__(self, seed: int = 42, db_path: Optional[str] = None):
        self.seed = seed
        self.db_path = db_path
        self.rng = random.Random(seed)
        self.np_rng = np.random.default_rng(seed)
        self.device_counter = 0

        # Load AP mapping
        ap_df = db.load_ap_rooms()
        self.room_to_aps: Dict[str, List[str]] = {}
        for _, row in ap_df.iterrows():
            self.room_to_aps.setdefault(row["room_id"], []).append(row["ap_id"])

        self.all_aps = ap_df["ap_id"].tolist()

    def _generate_mac(self) -> str:
        """Generate a deterministic synthetic MAC address."""
        self.device_counter += 1
        b1 = 0x02  # locally administered unicast
        b2 = (self.device_counter >> 24) & 0xFF
        b3 = (self.device_counter >> 16) & 0xFF
        b4 = (self.device_counter >> 8) & 0xFF
        b5 = self.device_counter & 0xFF
        b6 = self.rng.randint(0x10, 0xFE)
        return f"{b1:02x}:{b2:02x}:{b3:02x}:{b4:02x}:{b5:02x}:{b6:02x}"

    def _generate_attendees(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Generate connect, heartbeat, and disconnect events for classroom attendees."""
        events: List[Dict[str, Any]] = []
        truth_rows: List[Dict[str, Any]] = []

        for room_id, course_name, start_min, end_min, class_size in TIMETABLE:
            scheduled_start = SIM_DAY_START_EPOCH + (start_min * 60)
            scheduled_end = SIM_DAY_START_EPOCH + (end_min * 60)
            available_aps = self.room_to_aps.get(room_id, ["AP_CORR"])

            for _ in range(class_size):
                if self.rng.random() < NO_DEVICE_PROBABILITY:
                    continue

                self.generate_attendee_device(
                    room_id=room_id,
                    available_aps=available_aps,
                    scheduled_start=scheduled_start,
                    scheduled_end=scheduled_end,
                    events=events,
                    truth_rows=truth_rows,
                )

        return events, truth_rows

    def generate_attendee_device(
        self,
        room_id: str,
        available_aps: List[str],
        scheduled_start: int,
        scheduled_end: int,
        events: List[Dict[str, Any]],
        truth_rows: List[Dict[str, Any]],
    ) -> str:
        """Simulate a single classroom attendee's session lifecycle."""
        mac = self._generate_mac()
        device_id = db.hash_device(mac)

        arrival_ts = scheduled_start + self.rng.randint(0, LATE_ARRIVAL_MAX_SEC)

        if self.rng.random() < EARLY_LEAVE_PROBABILITY:
            early_sec = self.rng.randint(EARLY_LEAVE_MIN_SEC, EARLY_LEAVE_MAX_SEC)
            departure_ts = max(
                arrival_ts + config.MIN_PRESENT_SEC, scheduled_end - early_sec
            )
        else:
            departure_ts = scheduled_end + self.rng.randint(0, 180)

        if departure_ts <= arrival_ts:
            departure_ts = arrival_ts + config.MIN_PRESENT_SEC

        primary_ap = self.rng.choice(available_aps)
        device_base_rssi = float(
            self.np_rng.normal(RSSI_ATTENDEE_BASE_MEAN, RSSI_ATTENDEE_BASE_STD)
        )

        # 1. Connect event
        initial_rssi = int(
            np.clip(
                device_base_rssi + self.np_rng.normal(0, RSSI_ATTENDEE_NOISE_STD),
                -95,
                -30,
            )
        )
        events.append(
            {
                "ts": arrival_ts,
                "mac": mac,
                "device_id": device_id,
                "ap_id": primary_ap,
                "event_type": "connect",
                "rssi": initial_rssi,
            }
        )

        # 2. Periodic heartbeats
        current_ts = arrival_ts + config.HEARTBEAT_SEC
        while current_ts < departure_ts:
            active_ap = primary_ap
            if len(available_aps) > 1 and self.rng.random() < 0.08:
                active_ap = self.rng.choice(available_aps)

            rssi = int(
                np.clip(
                    device_base_rssi + self.np_rng.normal(0, RSSI_ATTENDEE_NOISE_STD),
                    -95,
                    -30,
                )
            )
            events.append(
                {
                    "ts": current_ts,
                    "mac": mac,
                    "device_id": device_id,
                    "ap_id": active_ap,
                    "event_type": "heartbeat",
                    "rssi": rssi,
                }
            )
            current_ts += config.HEARTBEAT_SEC

        # 3. Disconnect event
        final_rssi = int(
            np.clip(
                device_base_rssi + self.np_rng.normal(0, RSSI_ATTENDEE_NOISE_STD),
                -95,
                -30,
            )
        )
        events.append(
            {
                "ts": departure_ts,
                "mac": mac,
                "device_id": device_id,
                "ap_id": primary_ap,
                "event_type": "disconnect",
                "rssi": final_rssi,
            }
        )

        truth_rows.append(
            {
                "device_id": device_id,
                "room_id": room_id,
                "kind": "attendee",
                "start_ts": arrival_ts,
                "end_ts": departure_ts,
            }
        )

        return mac

    def _generate_walkbys(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Generate walk-by devices passing briefly through corridors or room entrances."""
        events: List[Dict[str, Any]] = []
        truth_rows: List[Dict[str, Any]] = []

        for _ in range(NUM_WALKBY_DEVICES):
            mac = self._generate_mac()
            device_id = db.hash_device(mac)

            start_ts = self.rng.randint(SIM_DAY_START_EPOCH, SIM_DAY_END_EPOCH - 60)
            duration_sec = self.rng.randint(5, 40)
            end_ts = start_ts + duration_sec

            if self.rng.random() < 0.75:
                ap_id = "AP_CORR"
                room_id = "CORR"
            else:
                ap_id = self.rng.choice([ap for ap in self.all_aps if ap != "AP_CORR"])
                room_id = next(r for r, aps in self.room_to_aps.items() if ap_id in aps)

            base_rssi = float(
                self.np_rng.normal(RSSI_WALKBY_BASE_MEAN, RSSI_WALKBY_BASE_STD)
            )

            # Initial connect
            rssi_1 = int(
                np.clip(
                    base_rssi + self.np_rng.normal(0, RSSI_WALKBY_NOISE_STD), -98, -55
                )
            )
            events.append(
                {
                    "ts": start_ts,
                    "mac": mac,
                    "device_id": device_id,
                    "ap_id": ap_id,
                    "event_type": "connect",
                    "rssi": rssi_1,
                }
            )

            # Heartbeat if duration allows
            if duration_sec >= 18:
                mid_ts = start_ts + (duration_sec // 2)
                rssi_mid = int(
                    np.clip(
                        base_rssi + self.np_rng.normal(0, RSSI_WALKBY_NOISE_STD),
                        -98,
                        -55,
                    )
                )
                events.append(
                    {
                        "ts": mid_ts,
                        "mac": mac,
                        "device_id": device_id,
                        "ap_id": ap_id,
                        "event_type": "heartbeat",
                        "rssi": rssi_mid,
                    }
                )

            # Disconnect
            rssi_end = int(
                np.clip(
                    base_rssi + self.np_rng.normal(0, RSSI_WALKBY_NOISE_STD), -98, -55
                )
            )
            events.append(
                {
                    "ts": end_ts,
                    "mac": mac,
                    "device_id": device_id,
                    "ap_id": ap_id,
                    "event_type": "disconnect",
                    "rssi": rssi_end,
                }
            )

            truth_rows.append(
                {
                    "device_id": device_id,
                    "room_id": room_id,
                    "kind": "walkby",
                    "start_ts": start_ts,
                    "end_ts": end_ts,
                }
            )

        return events, truth_rows

    def _generate_roamers(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Generate roaming devices alternating between corridor and room APs."""
        events: List[Dict[str, Any]] = []
        truth_rows: List[Dict[str, Any]] = []

        room_aps_pool = [ap for ap in self.all_aps if ap != "AP_CORR"]

        for _ in range(NUM_ROAMER_DEVICES):
            mac = self._generate_mac()
            device_id = db.hash_device(mac)

            start_ts = self.rng.randint(SIM_DAY_START_EPOCH, SIM_DAY_END_EPOCH - 3600)
            session_duration = self.rng.randint(1800, 5400)
            end_ts = min(start_ts + session_duration, SIM_DAY_END_EPOCH)

            base_rssi = float(
                self.np_rng.normal(RSSI_ROAMER_BASE_MEAN, RSSI_ROAMER_BASE_STD)
            )
            chosen_room_ap = self.rng.choice(room_aps_pool)
            current_ap = "AP_CORR"

            rssi_init = int(
                np.clip(
                    base_rssi + self.np_rng.normal(0, RSSI_ROAMER_NOISE_STD), -92, -45
                )
            )
            events.append(
                {
                    "ts": start_ts,
                    "mac": mac,
                    "device_id": device_id,
                    "ap_id": current_ap,
                    "event_type": "connect",
                    "rssi": rssi_init,
                }
            )

            current_ts = start_ts + config.HEARTBEAT_SEC
            while current_ts < end_ts:
                if self.rng.random() < 0.22:
                    current_ap = (
                        chosen_room_ap if current_ap == "AP_CORR" else "AP_CORR"
                    )

                rssi = int(
                    np.clip(
                        base_rssi + self.np_rng.normal(0, RSSI_ROAMER_NOISE_STD),
                        -92,
                        -45,
                    )
                )
                events.append(
                    {
                        "ts": current_ts,
                        "mac": mac,
                        "device_id": device_id,
                        "ap_id": current_ap,
                        "event_type": "heartbeat",
                        "rssi": rssi,
                    }
                )
                current_ts += config.HEARTBEAT_SEC

            rssi_end = int(
                np.clip(
                    base_rssi + self.np_rng.normal(0, RSSI_ROAMER_NOISE_STD), -92, -45
                )
            )
            events.append(
                {
                    "ts": end_ts,
                    "mac": mac,
                    "device_id": device_id,
                    "ap_id": current_ap,
                    "event_type": "disconnect",
                    "rssi": rssi_end,
                }
            )

            truth_rows.append(
                {
                    "device_id": device_id,
                    "room_id": "CORR",
                    "kind": "roamer",
                    "start_ts": start_ts,
                    "end_ts": end_ts,
                }
            )

        return events, truth_rows

    def _generate_ghosts(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Generate ghost devices that silently stop heartbeats and never send disconnect."""
        events: List[Dict[str, Any]] = []
        truth_rows: List[Dict[str, Any]] = []

        for _ in range(NUM_GHOST_DEVICES):
            mac = self._generate_mac()
            device_id = db.hash_device(mac)

            start_ts = self.rng.randint(SIM_DAY_START_EPOCH, SIM_DAY_END_EPOCH - 3600)
            active_duration = self.rng.randint(900, 3600)
            ghost_cutoff_ts = start_ts + active_duration

            target_room = self.rng.choice(list(self.room_to_aps.keys()))
            target_ap = self.rng.choice(self.room_to_aps[target_room])
            base_rssi = float(
                self.np_rng.normal(RSSI_ATTENDEE_BASE_MEAN, RSSI_ATTENDEE_BASE_STD)
            )

            rssi_init = int(
                np.clip(
                    base_rssi + self.np_rng.normal(0, RSSI_ATTENDEE_NOISE_STD), -95, -35
                )
            )
            events.append(
                {
                    "ts": start_ts,
                    "mac": mac,
                    "device_id": device_id,
                    "ap_id": target_ap,
                    "event_type": "connect",
                    "rssi": rssi_init,
                }
            )

            current_ts = start_ts + config.HEARTBEAT_SEC
            while current_ts <= ghost_cutoff_ts:
                rssi = int(
                    np.clip(
                        base_rssi + self.np_rng.normal(0, RSSI_ATTENDEE_NOISE_STD),
                        -95,
                        -35,
                    )
                )
                events.append(
                    {
                        "ts": current_ts,
                        "mac": mac,
                        "device_id": device_id,
                        "ap_id": target_ap,
                        "event_type": "heartbeat",
                        "rssi": rssi,
                    }
                )
                current_ts += config.HEARTBEAT_SEC

            truth_rows.append(
                {
                    "device_id": device_id,
                    "room_id": target_room,
                    "kind": "ghost",
                    "start_ts": start_ts,
                    "end_ts": ghost_cutoff_ts,
                }
            )

        return events, truth_rows

    def generate_all(self) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Generate all teaching day events and truth rows sorted chronologically."""
        att_events, att_truth = self._generate_attendees()
        wb_events, wb_truth = self._generate_walkbys()
        roam_events, roam_truth = self._generate_roamers()
        ghost_events, ghost_truth = self._generate_ghosts()

        all_events = att_events + wb_events + roam_events + ghost_events
        all_truth = att_truth + wb_truth + roam_truth + ghost_truth

        all_events.sort(key=lambda e: e["ts"])
        return all_events, all_truth

    def run(self) -> Dict[str, Any]:
        """Run batch simulation, insert events and truth into the database, and return summary."""
        db.reset(self.db_path)

        all_events, all_truth = self.generate_all()

        # Insert events via db layer (MACs hashed during insert)
        db.insert_events(all_events, db_path=self.db_path)
        db.insert_truth(all_truth, db_path=self.db_path)

        unique_devices = len({e["device_id"] for e in all_events})
        devices_by_kind: Dict[str, int] = {}
        for t in all_truth:
            devices_by_kind[t["kind"]] = devices_by_kind.get(t["kind"], 0) + 1

        summary = {
            "total_events": len(all_events),
            "total_devices": unique_devices,
            "devices_by_kind": devices_by_kind,
            "day_start": datetime.fromtimestamp(
                SIM_DAY_START_EPOCH, tz=timezone.utc
            ).isoformat(),
            "day_end": datetime.fromtimestamp(
                SIM_DAY_END_EPOCH, tz=timezone.utc
            ).isoformat(),
        }

        return summary

    def run_live(
        self,
        speed: float = 60.0,
        server_url: str = "http://127.0.0.1:8000",
        chunk_sim_sec: int = 60,
    ) -> None:
        """Run live simulation by streaming event chunks in time order to the HTTP server.

        Parameters:
            speed (float): Speed-up factor (e.g. 60 = 1 simulated minute per real second).
            server_url (str): Base URL of the running FastAPI server.
            chunk_sim_sec (int): Simulated time interval per event batch chunk (default: 60s).
        """
        all_events, all_truth = self.generate_all()

        # Insert ground truth into database so truth annotations are preserved
        db.init_db(self.db_path)
        db.insert_truth(all_truth, db_path=self.db_path)

        events_url = f"{server_url.rstrip('/')}/events"

        print("=" * 65)
        print(f"STARTING LIVE WI-FI PRESENCE CONTROLLER STREAM")
        print(f"Target Server:    {events_url}")
        print(
            f"Speed-up factor:  {speed}x (1 real sec = {speed / 60:.1f} simulated min)"
        )
        print(f"Total Events:     {len(all_events):,}")
        print("=" * 65)

        # Slice events into temporal chunks of chunk_sim_sec
        start_ts = SIM_DAY_START_EPOCH
        end_ts = SIM_DAY_END_EPOCH
        current_window_start = start_ts

        event_idx = 0
        n_total_events = len(all_events)
        total_chunks = (end_ts - start_ts) // chunk_sim_sec + 1
        chunk_num = 0

        real_interval = max(0.01, chunk_sim_sec / speed)

        try:
            while current_window_start <= end_ts and event_idx < n_total_events:
                window_end = current_window_start + chunk_sim_sec
                chunk: List[Dict[str, Any]] = []

                while (
                    event_idx < n_total_events
                    and all_events[event_idx]["ts"] < window_end
                ):
                    # Strip internal device_id so server tests raw MAC hashing
                    ev = all_events[event_idx]
                    chunk.append(
                        {
                            "ts": ev["ts"],
                            "mac": ev["mac"],
                            "ap_id": ev["ap_id"],
                            "event_type": ev["event_type"],
                            "rssi": ev["rssi"],
                        }
                    )
                    event_idx += 1

                chunk_num += 1
                sim_dt_str = datetime.fromtimestamp(
                    current_window_start, tz=timezone.utc
                ).strftime("%H:%M:%S")

                if chunk:
                    payload = json.dumps(chunk).encode("utf-8")
                    req = urllib.request.Request(
                        events_url,
                        data=payload,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=10) as resp:
                            pass
                        print(
                            f"[{sim_dt_str} UTC] Posted chunk #{chunk_num:03d}/{total_chunks}: {len(chunk):3d} events (Total posted: {event_idx:,}/{n_total_events:,})"
                        )
                    except Exception as err:
                        print(
                            f"[{sim_dt_str} UTC] Warning: failed to post chunk to {events_url}: {err}"
                        )
                else:
                    print(
                        f"[{sim_dt_str} UTC] Chunk #{chunk_num:03d}/{total_chunks}: 0 events"
                    )

                current_window_start = window_end
                time.sleep(real_interval)

            print("\nLive simulation complete: all events streamed successfully.")

        except KeyboardInterrupt:
            print("\nLive stream interrupted by user.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Simulate Wi-Fi teaching day presence events."
    )
    parser.add_argument(
        "--batch",
        action="store_true",
        default=False,
        help="Run in batch simulation mode (default).",
    )
    parser.add_argument(
        "--live", action="store_true", default=False, help="Run in live streaming mode."
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=60.0,
        help="Simulation speed-up factor for live mode (default: 60x).",
    )
    parser.add_argument(
        "--url",
        type=str,
        default="http://127.0.0.1:8000",
        help="Target server URL for live mode.",
    )
    parser.add_argument(
        "--seed", type=int, default=42, help="Random seed for deterministic simulation."
    )
    parser.add_argument(
        "--db-path",
        type=str,
        default=None,
        help="Optional custom SQLite database path.",
    )

    args = parser.parse_args()

    simulator = WiFiDaySimulator(seed=args.seed, db_path=args.db_path)

    if args.live:
        simulator.run_live(speed=args.speed, server_url=args.url)
    else:
        summary = simulator.run()
        print("=" * 60)
        print("WI-FI PRESENCE SIMULATION COMPLETED (BATCH MODE)")
        print("=" * 60)
        print(f"Random Seed:          {args.seed}")
        print(f"Time Range:           {summary['day_start']} -> {summary['day_end']}")
        print(f"Total Events:         {summary['total_events']:,}")
        print(f"Unique Devices:       {summary['total_devices']:,}")
        print("\nDevices by Ground Truth Kind:")
        for kind, count in sorted(summary["devices_by_kind"].items()):
            print(f"  - {kind:<12}: {count:>4} devices")
        print("=" * 60)


if __name__ == "__main__":
    main()
