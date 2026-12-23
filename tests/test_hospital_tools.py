import json

import hospital_tools as ht


def test_find_patient_partial_name():
    result = json.loads(ht.find_patient("rivera"))
    assert result[0]["id"] == "PAT-1001"


def test_find_patient_no_match():
    assert ht.find_patient("Nobody") == "No matching patient found."


def test_get_appointments_for_patient():
    appts = json.loads(ht.get_appointments("PAT-1002"))
    assert {a["department"] for a in appts} == {"Orthopedics", "Physical Therapy"}


def test_booking_is_saved_and_returned(tmp_path):
    result = json.loads(ht.book_appointment("PAT-1001", "Laboratory", "2026-07-24"))
    assert result["status"] == "confirmed"
    assert result["confirmationCode"] == "NGH-1001-20260724"
    assert (tmp_path / "bookings.json").exists()

    appts = json.loads(ht.get_appointments("PAT-1001"))
    assert any(a["department"] == "Laboratory" and a["status"] == "booked" for a in appts)


def test_booking_rejects_unknown_patient():
    result = json.loads(ht.book_appointment("PAT-9999", "Cardiology", "2026-08-05"))
    assert result["status"] == "error"


def test_booking_rejects_bad_date():
    assert json.loads(ht.book_appointment("PAT-1001", "Cardiology", "05/08/2026"))["status"] == "error"
    assert json.loads(ht.book_appointment("PAT-1001", "Cardiology", "2026-02-30"))["status"] == "error"


def test_appointments_sorted_by_date():
    ht.book_appointment("PAT-1003", "Radiology", "2026-01-02")
    dates = [a["datetime"] for a in ht.list_appointments("PAT-1003")]
    assert dates == sorted(dates)
