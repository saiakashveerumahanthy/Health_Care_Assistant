"""Adding patients, saving records, and past dates.

The storage tests run on JSON files, and also on Postgres when
TEST_DATABASE_URL is set (as it is in GitHub Actions).
"""
import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

import hospital_tools as ht
import record_store

TEST_DB = os.getenv("TEST_DATABASE_URL", "")
ASHA = {"name": "Asha Verma", "birth_date": "1990-05-17", "phone": "555-0199"}


@pytest.fixture(params=["files", pytest.param("postgres", marks=pytest.mark.skipif(not TEST_DB, reason="no test DB"))])
def storage(request, monkeypatch):
    if request.param == "postgres":
        import psycopg

        with psycopg.connect(TEST_DB) as conn:
            conn.execute("DROP TABLE IF EXISTS carecompanion_records")
        monkeypatch.setattr(record_store, "_ready_for", None)
        monkeypatch.setenv("DATABASE_URL", TEST_DB)
    return request.param


def test_add_patient_then_book(storage, client):
    r = client.post("/api/patients", json=ASHA)
    assert r.status_code == 201
    assert r.json()["id"] == "PAT-1004"
    assert client.post("/api/patients", json={**ASHA, "name": "Ravi Kumar"}).json()["id"] == "PAT-1005"
    assert json.loads(ht.find_patient("asha"))[0]["birthDate"] == "1990-05-17"
    booking = client.post("/api/appointments",
                          json={"patient_id": "PAT-1004", "department": "Cardiology", "date": "2026-08-03"}).json()
    assert booking["appointmentId"] == "APT-3001"
    listed = {p["id"]: p for p in client.get("/api/patients").json()}
    assert len(listed) == 5
    assert listed["PAT-1004"]["nextAppointment"]["department"] == "Cardiology"


def test_same_patient_is_not_added_twice(storage, client):
    assert client.post("/api/patients", json=ASHA).status_code == 201
    r = client.post("/api/patients", json={**ASHA, "name": "  asha   VERMA "})
    assert r.status_code == 400
    assert "already registered" in r.json()["detail"]
    seed = client.post("/api/patients", json={"name": "Maria Rivera", "birth_date": "1958-03-14"})
    assert seed.status_code == 400
    assert client.post("/api/patients", json={**ASHA, "birth_date": "1991-05-17"}).status_code == 201


def test_many_people_saving_at_once_get_different_ids(storage):
    def add(i):
        return json.loads(ht.add_patient(f"Person {chr(65 + i)}", "2000-01-01"))["patient"]["id"]

    with ThreadPoolExecutor(8) as pool:
        ids = list(pool.map(add, range(16)))
    assert len(set(ids)) == 16


@pytest.mark.parametrize("change", [
    {"name": " "}, {"name": "12345"}, {"birth_date": "2026-02-30"}, {"birth_date": "2030-01-01"},
    {"birth_date": "1850-01-01"}, {"phone": "<script>"},
])
def test_bad_patient_details_are_rejected(client, change):
    assert client.post("/api/patients", json={**ASHA, **change}).status_code == 400
    assert len(client.get("/api/patients").json()) == 3


def test_past_dates_cannot_be_booked(client):
    body = {"patient_id": "PAT-1001", "department": "Cardiology"}
    r = client.post("/api/appointments", json={**body, "date": "2025-12-31"})
    assert r.status_code == 400
    assert "in the past" in r.json()["detail"]
    assert client.post("/api/appointments", json={**body, "date": "2026-01-01"}).status_code == 200


def test_old_appointments_are_not_shown_as_next(client, monkeypatch):
    monkeypatch.setattr(ht, "today", lambda: ht.date(2026, 7, 30))
    listed = {p["id"]: p["nextAppointment"] for p in client.get("/api/patients").json()}
    assert listed["PAT-1001"] is None
    assert listed["PAT-1002"]["department"] == "Physical Therapy"
    assert json.loads(ht.get_appointments("PAT-1001"))[0]["when"] == "past"


def test_damaged_file_is_kept(tmp_path):
    (tmp_path / "bookings.json").write_text("[{broken", encoding="utf-8")
    assert json.loads(ht.book_appointment("PAT-1001", "Cardiology", "2026-08-05"))["status"] == "confirmed"
    assert [p.read_text(encoding="utf-8") for p in tmp_path.glob("bookings.json.damaged-*")] == ["[{broken"]


def test_database_outage_gives_a_friendly_error(client, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:hunter2@127.0.0.1:1/none")
    r = client.get("/api/patients")
    assert r.status_code == 503
    assert "hunter2" not in r.text


def test_data_changed_only_when_something_was_saved(monkeypatch):
    from app.services import team

    class FakeAgent:
        def __init__(self, day):
            self.day = day

        def create_session(self):
            return object()

        async def run(self, message, session):
            assert message.startswith("(Today is ")
            await asyncio.to_thread(ht.book_appointment, "PAT-1001", "Cardiology", self.day)
            return SimpleNamespace(text="ok", messages=[])

    for day, changed in (("2026-08-05", True), ("2020-01-01", False)):
        monkeypatch.setitem(team._agents, "scheduling", FakeAgent(day))
        assert asyncio.run(team.ask("scheduling", "book", None))["data_changed"] is changed
