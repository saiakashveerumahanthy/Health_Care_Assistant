"""Function tools over Northfield General's (mock) hospital systems.

Each function is written to be readable by a language model: the
docstring says what it does, and every argument carries a description.

The same functions are used by the command-line labs (Lab 3, Lab 6) and
by the CareCompanion web app, so a booking made in one shows up in the
other.

Seed data (patients.json, appointments.json) is read-only. New patients
and bookings are saved by record_store.py: in a database when DATABASE_URL
is set, otherwise in JSON files.
"""
import json
import re
import unicodedata
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from typing import Annotated

import record_store
from record_store import DATA_DIR, DuplicateRecord

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PHONE_RE = re.compile(r"^[0-9+()\-. ]{3,25}$")

# The web app puts a list here before it runs an agent; every successful
# save is added to it, so the app knows what really changed.
saved_changes: ContextVar[list | None] = ContextVar("saved_changes", default=None)


def today() -> date:
    """Today's date in the time zone where the day ends last.

    The server runs on UTC, so this never treats someone's "today" as past.
    """
    return (datetime.now(timezone.utc) - timedelta(hours=12)).date()


def _load(filename: str) -> list[dict]:
    return json.loads((DATA_DIR / filename).read_text(encoding="utf-8"))


def _note_change(what: str) -> None:
    changes = saved_changes.get()
    if changes is not None:
        changes.append(what)


def _error(message: str) -> str:
    return json.dumps({"status": "error", "message": message})


def _parse_date(text: str) -> date | None:
    if not _DATE_RE.match(text or ""):
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Plain helpers (used by the web app; not exposed to the model)
# ---------------------------------------------------------------------------
def list_patients() -> list[dict]:
    """Return every patient in the registry."""
    return _load("patients.json") + record_store.load("patient")


def get_patient(patient_id: str) -> dict | None:
    """Return one patient record, or None."""
    return next((p for p in list_patients() if p["id"] == patient_id), None)


def list_appointments(patient_id: str | None = None) -> list[dict]:
    """Seeded appointments plus saved bookings, sorted by date/time."""
    appts = _load("appointments.json") + record_store.load("booking")
    if patient_id:
        appts = [a for a in appts if a["patientId"] == patient_id]
    return sorted(appts, key=lambda a: a.get("datetime", ""))


def is_upcoming(appointment: dict) -> bool:
    return appointment.get("datetime", "")[:10] >= today().isoformat()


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
    """Return a patient's appointments. "when" says if each one is past or upcoming."""
    appts = list_appointments(patient_id)
    if not appts:
        return "No appointments for this patient."
    return json.dumps([{**a, "when": "upcoming" if is_upcoming(a) else "past"} for a in appts])


def book_appointment(
    patient_id: Annotated[str, "Patient identifier, e.g. 'PAT-1001'"],
    department: Annotated[str, "Department, e.g. 'Cardiology'"],
    preferred_day: Annotated[str, "Preferred date, format YYYY-MM-DD"],
) -> str:
    """Book a new appointment and return the confirmation details."""
    if get_patient(patient_id) is None:
        return _error(f"Unknown patient ID {patient_id}.")
    if not _DATE_RE.match(preferred_day or ""):
        return _error("Date must be in YYYY-MM-DD format.")
    day = _parse_date(preferred_day)
    if day is None:
        return _error(f"{preferred_day} is not a real date.")
    if day < today():
        return _error(f"{preferred_day} is in the past. Choose today or a later date.")
    department = (department or "").strip()[:60] or "General"

    confirmation = f"NGH-{patient_id[-4:]}-{preferred_day.replace('-', '')}"
    booking = record_store.add("booking", lambda number, _: {
        "resourceType": "Appointment",
        "appointmentId": f"APT-{3000 + number}",
        "patientId": patient_id,
        "department": department,
        "provider": "To be assigned",
        "datetime": f"{preferred_day}T09:00",
        "location": "Patient Services will confirm",
        "status": "booked",
        "confirmationCode": confirmation,
        "bookedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    })
    _note_change("booking")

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


def register_patient(
    name: Annotated[str, "Patient's full name, e.g. 'Asha Verma'"],
    birth_date: Annotated[str, "Date of birth, format YYYY-MM-DD"],
    phone: Annotated[str, "Phone number, or an empty string if not given"] = "",
) -> str:
    """Add a new patient to the registry and return the new patient ID."""
    return add_patient(name, birth_date, phone)


def add_patient(name: str, birth_date: str, phone: str = "", primary_care: str = "", notes: str = "") -> str:
    """Check and save a new patient (used by register_patient and the web form)."""
    name, phone, primary_care, notes = (_one_line(v) for v in (name, phone, primary_care, notes))
    if not 2 <= len(name) <= 80 or sum(ch.isalpha() for ch in name) < 2:
        return _error("Enter the patient's full name (2 to 80 characters).")
    born = _parse_date(birth_date)
    if born is None:
        return _error("Date of birth must be a real date in YYYY-MM-DD format.")
    if born > today() + timedelta(days=1) or born.year < 1900:
        return _error("Date of birth must be between 1900 and today.")
    if phone and not _PHONE_RE.match(phone):
        return _error("Phone can only contain digits, spaces and + ( ) - . characters.")

    def same_person(p: dict) -> bool:
        return p["name"].lower() == name.lower() and p["birthDate"] == birth_date

    def make(number: int, added: list[dict]) -> dict:
        if any(same_person(p) for p in added):
            raise DuplicateRecord
        return {
            "resourceType": "Patient",
            "id": f"PAT-{len(seed) + 1000 + number}",
            "name": name,
            "birthDate": birth_date,
            "phone": phone or "Not given",
            "primaryCareProvider": primary_care[:80] or "To be assigned",
            "notes": notes[:200],
        }

    seed = _load("patients.json")
    try:
        if any(same_person(p) for p in seed):
            raise DuplicateRecord
        patient = record_store.add("patient", make)
    except DuplicateRecord:
        return _error(f"{name}, born {birth_date}, is already registered.")
    _note_change("patient")
    return json.dumps({"status": "registered", "patient": patient})


def _one_line(text: str) -> str:
    """Drop control characters and repeated spaces."""
    text = unicodedata.normalize("NFC", text or "")
    return " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())


if __name__ == "__main__":
    # Quick self-check: python hospital_tools.py
    print(f"Patients in registry : {len(list_patients())}")
    print(f"Appointments (total) : {len(list_appointments())}")
    print(f"Saved bookings       : {len(record_store.load('booking'))}")
    print(f"Saved in             : {record_store.describe()}")
    print("\nfind_patient('Rivera') ->")
    print(find_patient("Rivera"))
