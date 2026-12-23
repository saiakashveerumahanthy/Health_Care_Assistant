"""Shared test setup.

The tests never call Azure. Every AI call is replaced with a fake, so the
CI pipeline runs in seconds, costs nothing and needs no secrets.
"""
from datetime import date

import pytest

FAKE_ENDPOINT = "https://test-resource.services.ai.azure.com/api/projects/test-project"


@pytest.fixture(autouse=True)
def test_env(monkeypatch, tmp_path):
    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", FAKE_ENDPOINT)
    monkeypatch.setenv("FOUNDRY_RESOURCE_ENDPOINT", "https://test-resource.services.ai.azure.com/")
    monkeypatch.setenv("FOUNDRY_MODEL_DEPLOYMENT_NAME", "gpt-5-mini")
    monkeypatch.setenv("CARECOMPANION_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("WEBSITE_SITE_NAME", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setenv("APP_PASSWORD", "")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    import hospital_tools

    monkeypatch.setattr(hospital_tools, "today", lambda: date(2026, 1, 1))  # tests book fixed dates
    monkeypatch.delenv("APPLICATIONINSIGHTS_CONNECTION_STRING", raising=False)
    from app.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app import main

    main._hits.clear()  # reset the rate limiter between tests
    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def fake_ai(monkeypatch):
    """Replace every Foundry call with a canned answer."""
    from app.services import carecompanion, discharge, team

    calls = []

    def fake_ask(message, conversation_id):
        calls.append(("carecompanion", message))
        return {"reply": "ICU visiting hours are 10:00 am to 8:00 pm.",
                "conversation_id": conversation_id or "conv_test123",
                "citations": [{"file": "visiting_hours.md", "title": "Visiting Hours Policy"}],
                "steps": [{"tool": "file_search", "label": "Searched hospital policies"}]}

    async def fake_team_ask(kind, message, session_key):
        calls.append((kind, message))
        return {"reply": f"{kind} answer", "conversation_id": session_key or "sess1",
                "citations": [], "steps": [{"tool": "find_patient", "label": "Looked up patient record"}],
                "data_changed": False}

    async def fake_summary(markdown):
        return "You were in the hospital for a heart procedure. Questions? Call your care team at 555-0100."

    monkeypatch.setattr(carecompanion, "ask", fake_ask)
    monkeypatch.setattr(team, "ask", fake_team_ask)
    monkeypatch.setattr(discharge, "extract_markdown", lambda data: "# Discharge note\nPatient: Maria Rivera")
    monkeypatch.setattr(discharge, "to_structured", lambda md: {"patient_name": "Maria Rivera"})
    monkeypatch.setattr(discharge, "patient_summary", fake_summary)
    return calls
