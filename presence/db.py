import contextlib
import hashlib
import sqlite3
from pathlib import Path
from typing import Any, Dict, Generator, Iterable, List, Optional, Tuple, Union

import pandas as pd

from presence.config import (
    AP_ROOMS_CSV_PATH,
    DB_PATH,
    ROOMS_CSV_PATH,
    SALT,
)


@contextlib.contextmanager
def get_connection(db_path: Optional[Union[str, Path]] = None) -> Generator[sqlite3.Connection, None, None]:
    """Create and yield a SQLite connection, ensuring it is properly closed upon context exit."""
    target_path = Path(db_path or DB_PATH)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target_path), timeout=60.0, isolation_level=None)
    conn.execute("PRAGMA busy_timeout = 10000;")
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: Optional[Union[str, Path]] = None) -> None:
    """Initialize SQLite database tables and indexes."""
    with get_connection(db_path) as conn:
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
        except sqlite3.OperationalError:
            pass
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                ts INTEGER NOT NULL,
                device_id TEXT NOT NULL,
                ap_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                rssi INTEGER NOT NULL
            );
            """
        )
        cursor.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS truth (
                device_id TEXT NOT NULL,
                room_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                start_ts INTEGER NOT NULL,
                end_ts INTEGER NOT NULL
            );
            """
        )


def hash_device(mac: str, ssid: str = "") -> str:
    """Generate a salted SHA-256 hash from a device MAC address and optional SSID."""
    normalized_mac = mac.strip().lower()
    normalized_ssid = ssid.strip()
    raw = f"{SALT}:{normalized_mac}:{normalized_ssid}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def insert_events(
    rows: Iterable[Union[Dict[str, Any], Tuple, List]],
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Insert event rows into the events table. MAC addresses are hashed and never stored."""
    records: List[Tuple[int, str, str, str, int]] = []

    for row in rows:
        if isinstance(row, dict):
            ts = int(row["ts"])
            mac = row.get("mac")
            ssid = str(row.get("ssid", ""))
            device_id = row.get("device_id")
            if not device_id:
                if not mac:
                    raise ValueError("Each event dictionary must contain 'mac' or 'device_id'.")
                device_id = hash_device(str(mac), ssid)
            ap_id = str(row["ap_id"])
            event_type = str(row["event_type"])
            rssi = int(row["rssi"])
            records.append((ts, str(device_id), ap_id, event_type, rssi))
        elif isinstance(row, (tuple, list)):
            if len(row) == 5:
                ts, raw_identifier, ap_id, event_type, rssi = row
                if len(str(raw_identifier)) != 64 or ":" in str(raw_identifier) or "-" in str(raw_identifier):
                    device_id = hash_device(str(raw_identifier))
                else:
                    device_id = str(raw_identifier)
                records.append((int(ts), device_id, str(ap_id), str(event_type), int(rssi)))
            elif len(row) == 6:
                if isinstance(row[2], str) and row[2].startswith("AP_"):
                    ts, mac, ap_id, event_type, rssi, ssid = row
                else:
                    ts, mac, ssid, ap_id, event_type, rssi = row
                device_id = hash_device(str(mac), str(ssid))
                records.append((int(ts), device_id, str(ap_id), str(event_type), int(rssi)))
            else:
                raise ValueError(f"Unsupported event row format: {row}")
        else:
            raise TypeError(f"Row must be a dict, tuple, or list, got {type(row)}")

    if not records:
        return 0

    init_db(db_path)
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.executemany(
            """
            INSERT INTO events (ts, device_id, ap_id, event_type, rssi)
            VALUES (?, ?, ?, ?, ?)
            """,
            records,
        )

    return len(records)


def load_events(
    start_ts: Optional[int] = None,
    end_ts: Optional[int] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> pd.DataFrame:
    """Load events from the database within an optional time range as a pandas DataFrame."""
    init_db(db_path)
    query = "SELECT ts, device_id, ap_id, event_type, rssi FROM events"
    params: List[Any] = []
    conditions: List[str] = []

    if start_ts is not None:
        conditions.append("ts >= ?")
        params.append(int(start_ts))
    if end_ts is not None:
        conditions.append("ts <= ?")
        params.append(int(end_ts))

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY ts ASC"

    with get_connection(db_path) as conn:
        df = pd.read_sql_query(query, conn, params=params)

    return df


def load_rooms(csv_path: Optional[Union[str, Path]] = None) -> pd.DataFrame:
    """Load rooms layout configuration from CSV."""
    path = Path(csv_path or ROOMS_CSV_PATH)
    return pd.read_csv(path)


def load_ap_rooms(csv_path: Optional[Union[str, Path]] = None) -> pd.DataFrame:
    """Load access point to room mapping from CSV."""
    path = Path(csv_path or AP_ROOMS_CSV_PATH)
    return pd.read_csv(path)


def insert_truth(
    rows: Iterable[Union[Dict[str, Any], Tuple, List]],
    db_path: Optional[Union[str, Path]] = None,
) -> int:
    """Insert ground truth rows into the truth table."""
    records: List[Tuple[str, str, str, int, int]] = []
    for row in rows:
        if isinstance(row, dict):
            records.append((
                str(row["device_id"]),
                str(row["room_id"]),
                str(row["kind"]),
                int(row["start_ts"]),
                int(row["end_ts"]),
            ))
        elif isinstance(row, (tuple, list)):
            records.append((
                str(row[0]),
                str(row[1]),
                str(row[2]),
                int(row[3]),
                int(row[4]),
            ))
        else:
            raise TypeError(f"Truth row must be dict, tuple or list, got {type(row)}")

    if not records:
        return 0

    init_db(db_path)
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.executemany(
            """
            INSERT INTO truth (device_id, room_id, kind, start_ts, end_ts)
            VALUES (?, ?, ?, ?, ?)
            """,
            records,
        )

    return len(records)


def load_truth(
    start_ts: Optional[int] = None,
    end_ts: Optional[int] = None,
    db_path: Optional[Union[str, Path]] = None,
) -> pd.DataFrame:
    """Load ground truth rows from the database as a pandas DataFrame."""
    init_db(db_path)
    query = "SELECT device_id, room_id, kind, start_ts, end_ts FROM truth"
    params: List[Any] = []
    conditions: List[str] = []

    if start_ts is not None:
        conditions.append("end_ts >= ?")
        params.append(int(start_ts))
    if end_ts is not None:
        conditions.append("start_ts <= ?")
        params.append(int(end_ts))

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY start_ts ASC"

    with get_connection(db_path) as conn:
        df = pd.read_sql_query(query, conn, params=params)

    return df


def reset(db_path: Optional[Union[str, Path]] = None) -> None:
    """Reset database by clearing events and truth tables without schema locks."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM events;")
        cursor.execute("DELETE FROM truth;")


if __name__ == "__main__":
    init_db()
    print(f"Database initialized successfully at {DB_PATH}")
