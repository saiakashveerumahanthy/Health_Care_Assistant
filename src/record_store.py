"""Where new patients and bookings are saved.

  * With DATABASE_URL set (the live site): a Postgres database, e.g. Neon.
  * Without it (your machine): JSON files in the data folder.

The seed files patients.json and appointments.json are never changed.
"""
import json
import os
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_FILES = {"patient": "patients_added.json", "booking": "bookings.json"}
_LOCK = threading.Lock()
_ready_for: str | None = None  # the database whose tables have been created

_SCHEMA = """
CREATE TABLE IF NOT EXISTS carecompanion_records (
    kind   text   NOT NULL,
    number bigint NOT NULL,
    data   jsonb  NOT NULL,
    PRIMARY KEY (kind, number)
);
CREATE UNIQUE INDEX IF NOT EXISTS carecompanion_unique_patient
    ON carecompanion_records (lower(data->>'name'), (data->>'birthDate')) WHERE kind = 'patient';
"""


class StoreError(Exception):
    """The records could not be read or saved."""


class DuplicateRecord(Exception):
    """The same record is already saved."""


def database_url() -> str:
    return os.getenv("DATABASE_URL", "").strip()


def store_dir() -> Path:
    if configured := os.getenv("CARECOMPANION_DATA_DIR"):
        return Path(configured)
    if os.getenv("VERCEL"):  # only the temp folder is writable, and it is not permanent
        return Path(tempfile.gettempdir()) / "carecompanion"
    return DATA_DIR


def describe() -> str:
    if database_url():
        return "Database"
    return "Temporary files" if os.getenv("VERCEL") else "Local files"


def load(kind: str) -> list[dict]:
    """Every saved record of this kind, oldest first."""
    if database_url():
        with _connect() as conn:
            rows = conn.execute(
                "SELECT data FROM carecompanion_records WHERE kind = %s ORDER BY number", (kind,)).fetchall()
        return [row[0] for row in rows]
    try:
        return _read_file(kind)
    except ValueError:
        return []


def add(kind: str, make: Callable[[int, list[dict]], dict]) -> dict:
    """Save one record. make(number, existing) builds it; numbers start at 1."""
    if database_url():
        return _add_to_database(kind, make)
    with _LOCK:
        path = store_dir() / _FILES[kind]
        try:
            records = _read_file(kind)
        except ValueError:  # damaged file: keep it for repair instead of overwriting it
            path.replace(path.with_name(f"{path.name}.damaged-{int(time.time())}"))
            records = []
        record = make(len(records) + 1, records)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps([*records, record], indent=2), encoding="utf-8")
        tmp.replace(path)  # atomic swap, so a crash never leaves half a file
    return record


def _read_file(kind: str) -> list[dict]:
    path = store_dir() / _FILES[kind]
    if not path.exists():
        return []
    try:
        records = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise StoreError(f"Could not read {path.name}") from exc
    if not isinstance(records, list):
        raise ValueError(f"{path.name} is not a list")
    return records


class _connect:
    """One short database transaction; database problems become StoreError."""

    def __enter__(self):
        import psycopg

        global _ready_for
        url = database_url()
        try:
            # prepare_threshold=None: Neon's pooled address does not keep prepared statements
            self.conn = psycopg.connect(url, connect_timeout=10, prepare_threshold=None)
        except psycopg.Error as exc:
            raise StoreError("Could not connect to the database") from exc
        try:
            if _ready_for != url:
                self.conn.execute("SELECT pg_advisory_xact_lock(727001)")
                self.conn.execute(_SCHEMA)
                self.conn.commit()
                _ready_for = url
        except psycopg.Error as exc:
            self.conn.close()
            raise StoreError("Could not prepare the database") from exc
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        import psycopg

        try:
            if exc_type is None:
                self.conn.commit()
            else:
                self.conn.rollback()
        except psycopg.Error as err:
            raise StoreError("Could not save to the database") from err
        finally:
            self.conn.close()
        if isinstance(exc, psycopg.errors.UniqueViolation):
            raise DuplicateRecord from exc
        if isinstance(exc, psycopg.Error):
            raise StoreError("The database request failed") from exc
        return False


def _add_to_database(kind: str, make: Callable[[int, list[dict]], dict]) -> dict:
    from psycopg.types.json import Jsonb

    with _connect() as conn:
        # One writer per kind at a time, so two people never get the same number
        conn.execute("SELECT pg_advisory_xact_lock(727002, hashtext(%s))", (kind,))
        rows = conn.execute(
            "SELECT number, data FROM carecompanion_records WHERE kind = %s ORDER BY number", (kind,)).fetchall()
        number = rows[-1][0] + 1 if rows else 1
        record = make(number, [row[1] for row in rows])
        conn.execute("INSERT INTO carecompanion_records (kind, number, data) VALUES (%s, %s, %s)",
                     (kind, number, Jsonb(record)))
    return record
