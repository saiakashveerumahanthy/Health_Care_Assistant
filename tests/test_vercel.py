"""Behaviour that only applies when the app runs on Vercel."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import hospital_tools as ht
import record_store


@pytest.fixture
def on_vercel(monkeypatch):
    from app.azure_clients import get_credential
    from app.config import get_settings

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("APP_PASSWORD", "s3cret-pass")
    get_settings.cache_clear()
    get_credential.cache_clear()
    yield
    get_credential.cache_clear()


def test_password_is_required(on_vercel, client):
    for path in ("/", "/api/patients", "/static/app.js", "/api/docs"):
        r = client.get(path)
        assert r.status_code == 401
        assert r.headers["WWW-Authenticate"].startswith("Basic")
        assert client.get(path, auth=("any", "wrong")).status_code == 401
        assert client.get(path, auth=("any", "s3cret-pass")).status_code == 200
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401


@pytest.mark.parametrize("header", ["", "Basic", "Basic !!!", "Bearer s3cret-pass", "Basic czNjcmV0LXBhc3M="])
def test_malformed_password_headers_are_rejected(on_vercel, client, header):
    assert client.get("/", headers={"Authorization": header}).status_code == 401


def test_health_stays_open(on_vercel, client):
    assert client.get("/health").status_code == 200


def test_site_stays_closed_without_a_password(on_vercel, client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("APP_PASSWORD", "")
    get_settings.cache_clear()
    assert client.get("/").status_code == 503


def test_status_and_credential(on_vercel, client):
    from azure.identity import EnvironmentCredential

    from app.azure_clients import get_credential

    assert client.get("/api/status", auth=("any", "s3cret-pass")).json()["environment"] == "Vercel"
    assert isinstance(get_credential(), EnvironmentCredential)


def test_bookings_go_to_the_temp_folder(on_vercel, monkeypatch, tmp_path):
    monkeypatch.setenv("CARECOMPANION_DATA_DIR", "")
    monkeypatch.setattr(record_store.tempfile, "gettempdir", lambda: str(tmp_path))
    assert json.loads(ht.book_appointment("PAT-1001", "Laboratory", "2027-01-05"))["status"] == "confirmed"
    assert (tmp_path / "carecompanion" / "bookings.json").exists()


def test_app_starts_when_loaded_by_file_path():
    """Vercel loads app/main.py as a file, without importing the app package first."""
    root = Path(__file__).resolve().parent.parent
    code = (
        "import importlib.util, sys; sys.path.insert(0, '.');"
        "s = importlib.util.spec_from_file_location('entry', 'app/main.py');"
        "m = importlib.util.module_from_spec(s); sys.modules['entry'] = m;"
        "s.loader.exec_module(m); print(m.app.title)"
    )
    r = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "CareCompanion API" in r.stdout
