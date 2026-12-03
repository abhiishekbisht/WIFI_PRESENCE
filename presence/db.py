import contextlib
import hashlib
import hmac
import os
import re
import sqlite3
from collections.abc import Generator, Iterable
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from presence import config
from presence.config import (
    AP_ROOMS_CSV_PATH,
    CAMPUS_SCOPE,
    DB_PATH,
    DEV_FALLBACK_HMAC_KEY_HEX,
    ROOMS_CSV_PATH,
)

_MAC_RE = re.compile(r"^(?:[0-9a-f]{2}:){5}[0-9a-f]{2}$")


def normalize_mac(raw_mac: str) -> str:
    """Normalize and validate a colon-separated 48-bit MAC address."""
    normalized = raw_mac.strip().lower()
    if not _MAC_RE.fullmatch(normalized):
        raise ValueError(f"Invalid MAC address format: {raw_mac!r}")
    return normalized


def load_master_key(key_hex: str | None = None, require_env: bool = False) -> bytes:
    """Load and validate a >=32-byte HMAC master key from env or explicit hex."""
    candidate = (
        key_hex
        if key_hex is not None
        else (os.getenv("DEVICE_HMAC_MASTER_KEY_HEX") or config.HMAC_MASTER_KEY_HEX)
    )
    if not candidate:
        if require_env:
            raise RuntimeError("DEVICE_HMAC_MASTER_KEY_HEX is not configured")
        candidate = DEV_FALLBACK_HMAC_KEY_HEX
    try:
        key = bytes.fromhex(candidate)
    except ValueError as exc:
        raise RuntimeError("HMAC key must be valid hexadecimal") from exc
    if len(key) < 32:
        raise RuntimeError("Use at least 32 random bytes for the HMAC master key")
    return key


def daily_device_id(
    raw_mac: str,
    campus_scope: str,
    day: date,
    master_key: bytes,
) -> str:
    """Create a campus-scoped pseudonym via keyed HMAC-SHA-256 that rotates daily."""
    normalized_mac = normalize_mac(raw_mac)
    daily_key = hmac.new(
        master_key,
        b"classpulse:daily-key:" + day.isoformat().encode("utf-8"),
        hashlib.sha256,
    ).digest()
    payload = f"{campus_scope}:{normalized_mac}".encode()
    return hmac.new(daily_key, payload, hashlib.sha256).hexdigest()


@contextlib.contextmanager
def get_connection(
    db_path: str | Path | None = None,
) -> Generator[sqlite3.Connection, None, None]:
    """Create and yield a SQLite connection, ensuring it is properly closed upon context exit."""
    target_path = Path(db_path or DB_PATH)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target_path), timeout=60.0, isolation_level=None)
    conn.execute("PRAGMA busy_timeout = 10000;")
    try:
        yield conn
    finally:
        conn.close()


def init_db(db_path: str | Path | None = None) -> None:
    """Initialize SQLite database tables and indexes."""
    with get_connection(db_path) as conn:
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA foreign_keys = ON;")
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


def hash_device(
    mac: str,
    ssid: str = "",
    key: bytes | None = None,
    campus_scope: str = CAMPUS_SCOPE,
) -> str:
    """Generate a keyed HMAC-SHA-256 pseudonym from a device MAC address and optional SSID."""
    normalized_mac = mac.strip().lower()
    normalized_ssid = ssid.strip()
    secret_key = key if key is not None else load_master_key()
    payload = f"{campus_scope}:{normalized_mac}:{normalized_ssid}".encode()
    return hmac.new(secret_key, payload, hashlib.sha256).hexdigest()


def insert_events(
    rows: Iterable[dict[str, Any] | tuple | list],
    db_path: str | Path | None = None,
) -> int:
    """Insert event rows into the events table. MAC addresses are hashed and never stored."""
    records: list[tuple[int, str, str, str, int]] = []

    for row in rows:
        if isinstance(row, dict):
            ts = int(row["ts"])
            mac = row.get("mac")
            ssid = str(row.get("ssid", ""))
            device_id = row.get("device_id")
            if not device_id:
                if not mac:
                    raise ValueError(
                        "Each event dictionary must contain 'mac' or 'device_id'."
                    )
                device_id = hash_device(str(mac), ssid)
            ap_id = str(row["ap_id"])
            event_type = str(row["event_type"])
            rssi = int(row["rssi"])
            records.append((ts, str(device_id), ap_id, event_type, rssi))
        elif isinstance(row, (tuple, list)):
            if len(row) == 5:
                ts, raw_identifier, ap_id, event_type, rssi = row
                if (
                    len(str(raw_identifier)) != 64
                    or ":" in str(raw_identifier)
                    or "-" in str(raw_identifier)
                ):
                    device_id = hash_device(str(raw_identifier))
                else:
                    device_id = str(raw_identifier)
                records.append(
                    (int(ts), device_id, str(ap_id), str(event_type), int(rssi))
                )
            elif len(row) == 6:
                if isinstance(row[2], str) and row[2].startswith("AP_"):
                    ts, mac, ap_id, event_type, rssi, ssid = row
                else:
                    ts, mac, ssid, ap_id, event_type, rssi = row
                device_id = hash_device(str(mac), str(ssid))
                records.append(
                    (int(ts), device_id, str(ap_id), str(event_type), int(rssi))
                )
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
    start_ts: int | None = None,
    end_ts: int | None = None,
    db_path: str | Path | None = None,
) -> pd.DataFrame:
    """Load events from the database within an optional time range as a pandas DataFrame."""
    init_db(db_path)
    query = "SELECT ts, device_id, ap_id, event_type, rssi FROM events"
    params: list[Any] = []
    conditions: list[str] = []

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


def load_rooms(csv_path: str | Path | None = None) -> pd.DataFrame:
    """Load rooms layout configuration from CSV."""
    path = Path(csv_path or ROOMS_CSV_PATH)
    return pd.read_csv(path)


def load_ap_rooms(csv_path: str | Path | None = None) -> pd.DataFrame:
    """Load access point to room mapping from CSV."""
    path = Path(csv_path or AP_ROOMS_CSV_PATH)
    return pd.read_csv(path)


def insert_truth(
    rows: Iterable[dict[str, Any] | tuple | list],
    db_path: str | Path | None = None,
) -> int:
    """Insert ground truth rows into the truth table."""
    records: list[tuple[str, str, str, int, int]] = []
    for row in rows:
        if isinstance(row, dict):
            records.append(
                (
                    str(row["device_id"]),
                    str(row["room_id"]),
                    str(row["kind"]),
                    int(row["start_ts"]),
                    int(row["end_ts"]),
                )
            )
        elif isinstance(row, (tuple, list)):
            records.append(
                (
                    str(row[0]),
                    str(row[1]),
                    str(row[2]),
                    int(row[3]),
                    int(row[4]),
                )
            )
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
    start_ts: int | None = None,
    end_ts: int | None = None,
    db_path: str | Path | None = None,
) -> pd.DataFrame:
    """Load ground truth rows from the database as a pandas DataFrame."""
    init_db(db_path)
    query = "SELECT device_id, room_id, kind, start_ts, end_ts FROM truth"
    params: list[Any] = []
    conditions: list[str] = []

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


def reset(db_path: str | Path | None = None) -> None:
    """Reset database by clearing events and truth tables without schema locks."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM events;")
        cursor.execute("DELETE FROM truth;")


if __name__ == "__main__":
    init_db()
    print(f"Database initialized successfully at {DB_PATH}")
