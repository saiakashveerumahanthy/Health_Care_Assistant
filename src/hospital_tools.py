"""Function tools over Northfield General's (mock) hospital systems.

Each function is written to be readable by a language model: the
docstring says what it does, and every argument carries a description.

The same functions are used by the command-line labs (Lab 3, Lab 6) and
by the CareCompanion web app, so a booking made in one shows up in the
other.

Seed data (patients.json, appointments.json) is read-only. New bookings
are saved to bookings.json in the folder named by the environment
variable CARECOMPANION_DATA_DIR (default: the project's data/ folder).
On Azure App Service this is set to /home/data so bookings survive
restarts and redeployments. On Vercel bookings go to a temporary folder,
so they disappear when Vercel restarts the app.
"""
import json
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LOCK = threading.Lock()


def _store_dir() -> Path:
    if configured := os.getenv("CARECOMPANION_DATA_DIR"):
        return Path(configured)
    if os.getenv("VERCEL"):  # only the temp folder is writable, and it is not permanent
        return Path(tempfile.gettempdir()) / "carecompanion"
    return DATA_DIR


def _bookings_path() -> Path:
    return _store_dir() / "bookings.json"


def _load(filename: str) -> list[dict]:
    return json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))


def _load_bookings() -> list[dict]:
    path = _bookings_path()
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


def _save_bookings(bookings: list[dict]) -> None:
    path = _bookings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(bookings, indent=2), encoding="utf-8")
    tmp.replace(path)  # atomic swap, so a crash never leaves half a file


# ---------------------------------------------------------------------------
# Plain helpers (used by the web app; not exposed to the model)
# ---------------------------------------------------------------------------
def list_patients() -> list[dict]:
    """Return every patient in the registry."""
    return _load("patients.json")


def get_patient(patient_id: str) -> dict | None:
    """Return one patient record, or None."""
    return next((p for p in list_patients() if p["id"] == patient_id), None)


def list_appointments(patient_id: str | None = None) -> list[dict]:
    """Seeded appointments plus saved bookings, sorted by date/time."""
    appts = _load("appointments.json") + _load_bookings()
    if patient_id:
        appts = [a for a in appts if a["patientId"] == patient_id]
    return sorted(appts, key=lambda a: a.get("datetime", ""))


# ---------------------------------------------------------------------------
# Tools the agents can call
# ---------------------------------------------------------------------------
def find_patient(
    name: Annotated[str, "Full or partial patient name, e.g. 'Rivera'"],
) -> str:
    """Look up patient records by name in the hospital registry."""
    matches = [
        p for p in list_patients()
        if name.lower() in p["name"].lower()
    ]
    if not matches:
        return "No matching patient found."
    return json.dumps(matches)


def get_appointments(
    patient_id: Annotated[str, "Patient identifier, e.g. 'PAT-1001'"],
) -> str:
    """Return all upcoming appointments for a patient ID."""
    appts = list_appointments(patient_id)
    if not appts:
        return "No upcoming appointments for this patient."
    return json.dumps(appts)


def book_appointment(
    patient_id: Annotated[str, "Patient identifier, e.g. 'PAT-1001'"],
    department: Annotated[str, "Department, e.g. 'Cardiology'"],
    preferred_day: Annotated[str, "Preferred date, format YYYY-MM-DD"],
) -> str:
    """Book a new appointment and return the confirmation details."""
    patient = get_patient(patient_id)
    if patient is None:
        return json.dumps({"status": "error",
                           "message": f"Unknown patient ID {patient_id}."})
    if not _DATE_RE.match(preferred_day or ""):
        return json.dumps({"status": "error",
                           "message": "Date must be in YYYY-MM-DD format."})
    try:
        datetime.strptime(preferred_day, "%Y-%m-%d")
    except ValueError:
        return json.dumps({"status": "error",
                           "message": f"{preferred_day} is not a real date."})
    department = (department or "").strip()[:60] or "General"

    confirmation = f"NGH-{patient_id[-4:]}-{preferred_day.replace('-', '')}"
    with _LOCK:
        bookings = _load_bookings()
        booking = {
            "resourceType": "Appointment",
            "appointmentId": f"APT-{3001 + len(bookings)}",
            "patientId": patient_id,
            "department": department,
            "provider": "To be assigned",
            "datetime": f"{preferred_day}T09:00",
            "location": "Patient Services will confirm",
            "status": "booked",
            "confirmationCode": confirmation,
            "bookedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        bookings.append(booking)
        _save_bookings(bookings)

    return json.dumps({
        "status": "confirmed",
        "confirmationCode": confirmation,
        "appointmentId": booking["appointmentId"],
        "patientId": patient_id,
        "department": department,
        "date": preferred_day,
        "instructions": "Arrive 15 minutes early with photo ID and "
                        "insurance card.",
    })


if __name__ == "__main__":
    # Quick self-check: python hospital_tools.py
    print(f"Patients in registry : {len(list_patients())}")
    print(f"Appointments (total) : {len(list_appointments())}")
    print(f"Saved bookings       : {len(_load_bookings())}")
    print(f"Bookings file        : {_bookings_path()}")
    print("\nfind_patient('Rivera') ->")
    print(find_patient("Rivera"))
