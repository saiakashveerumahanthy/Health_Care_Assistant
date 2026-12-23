from types import SimpleNamespace


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_status_reports_local_and_configured(client):
    body = client.get("/api/status").json()
    assert body["configured"] is True
    assert body["environment"] == "Local"
    assert body["model"] == "gpt-5-mini"


def test_status_shows_signed_in_user(client):
    body = client.get("/api/status", headers={"X-MS-CLIENT-PRINCIPAL-NAME": "trainee@contoso.com"}).json()
    assert body["user"] == "trainee@contoso.com"


def test_home_page_and_security_headers(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "CareCompanion" in r.text
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]


def test_patients_list(client):
    patients = client.get("/api/patients").json()
    assert len(patients) == 3
    maria = next(p for p in patients if p["id"] == "PAT-1001")
    assert maria["nextAppointment"]["department"] == "Cardiology"


def test_unknown_patient_404(client):
    assert client.get("/api/patients/PAT-0000/appointments").status_code == 404


def test_book_appointment_then_list(client):
    r = client.post("/api/appointments",
                    json={"patient_id": "PAT-1003", "department": "Laboratory", "date": "2026-08-03"})
    assert r.status_code == 200
    assert r.json()["confirmationCode"] == "NGH-1003-20260803"
    appts = client.get("/api/patients/PAT-1003/appointments").json()
    assert any(a["status"] == "booked" for a in appts)


def test_book_appointment_validation(client):
    r = client.post("/api/appointments",
                    json={"patient_id": "PAT-1003", "department": "Lab", "date": "tomorrow"})
    assert r.status_code == 422


def test_chat_carecompanion(client, fake_ai):
    r = client.post("/api/chat", json={"message": "ICU visiting hours?"})
    body = r.json()
    assert r.status_code == 200
    assert body["citations"][0]["title"] == "Visiting Hours Policy"
    assert body["emergency"] is False
    assert fake_ai == [("carecompanion", "ICU visiting hours?")]


def test_chat_routes_to_each_assistant(client, fake_ai):
    for kind in ("scheduling", "coordinator", "docs"):
        r = client.post("/api/chat", json={"message": "hello", "assistant": kind})
        assert r.status_code == 200
        assert r.json()["reply"] == f"{kind} answer"


def test_chat_flags_emergency(client, fake_ai):
    body = client.post("/api/chat", json={"message": "my mum has chest pain"}).json()
    assert body["emergency"] is True
    assert "911" in body["emergency_message"]


def test_emergency_message_shown_when_ai_is_down(client, monkeypatch):
    from app.services import carecompanion, team

    def boom(message, conversation_id):
        raise RuntimeError("AI down")

    async def team_boom(kind, message, key):
        raise RuntimeError("AI down")

    monkeypatch.setattr(carecompanion, "ask", boom)
    monkeypatch.setattr(team, "ask", team_boom)
    for kind in ("carecompanion", "scheduling"):
        r = client.post("/api/chat", json={"message": "I have chest pain", "assistant": kind})
        assert r.status_code == 200
        assert r.json()["emergency"] is True
        assert "911" in r.json()["emergency_message"]
        assert "911" in r.json()["reply"]
        assert client.post("/api/chat", json={"message": "hi", "assistant": kind}).status_code == 502


def test_chat_rejects_unknown_assistant(client, fake_ai):
    assert client.post("/api/chat", json={"message": "hi", "assistant": "root"}).status_code == 422


def test_chat_when_not_configured(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("FOUNDRY_PROJECT_ENDPOINT", "https://<your-resource>.services.ai.azure.com/api/projects/<your-project>")
    get_settings.cache_clear()
    r = client.post("/api/chat", json={"message": "hi", "assistant": "scheduling"})
    assert r.status_code == 503
    assert "not configured" in r.json()["detail"]


def test_ai_errors_become_friendly_messages(client, monkeypatch):
    from app.services import carecompanion

    class PermissionDenied(Exception):
        status_code = 403

    def boom(message, conversation_id):
        raise PermissionDenied("The principal lacks the required data action")

    monkeypatch.setattr(carecompanion, "ask", boom)
    r = client.post("/api/chat", json={"message": "hi"})
    assert r.status_code == 503
    assert "Foundry User" in r.json()["detail"]


def test_rate_limit(client, fake_ai):
    from app.config import get_settings

    limit = get_settings().rate_limit_per_minute
    codes = [client.post("/api/chat", json={"message": "hi"}).status_code for _ in range(limit + 1)]
    assert codes[-1] == 429


def test_discharge_flow(client, fake_ai):
    ex = client.post("/api/discharge/extract", data={"use_sample": "true"}).json()
    assert ex["method"] == "Content Understanding"
    st = client.post("/api/discharge/structure", json={"markdown": ex["markdown"]}).json()
    assert st["record"]["patient_name"] == "Maria Rivera"
    su = client.post("/api/discharge/summary", json={"markdown": ex["markdown"]}).json()
    assert su["summary"].endswith("555-0100.")


def test_discharge_upload_rejects_non_pdf(client, fake_ai):
    r = client.post("/api/discharge/extract",
                    files={"file": ("note.exe", b"MZ....", "application/octet-stream")})
    assert r.status_code == 415


def test_discharge_text_upload_skips_content_understanding(client, fake_ai):
    r = client.post("/api/discharge/extract",
                    files={"file": ("note.md", b"# Note\nPatient: Test Person", "text/markdown")})
    assert r.json()["method"] == "text upload"


def test_extract_citations_from_response():
    from app.services.carecompanion import extract_citations

    ann = SimpleNamespace(type="file_citation", filename="visiting_hours.md", file_id="f1")
    response = SimpleNamespace(output=[
        SimpleNamespace(type="file_search_call"),
        SimpleNamespace(type="message", content=[SimpleNamespace(annotations=[ann, ann])]),
    ])
    assert extract_citations(response) == [{"file": "visiting_hours.md", "title": "Visiting Hours Policy"}]


def test_tool_steps_from_agent_response():
    from agent_framework import AgentResponse, Content, Message

    from app.services.team import tool_steps

    response = AgentResponse(messages=[
        Message("assistant", [Content.from_function_call(call_id="1", name="find_patient", arguments="{}")]),
        Message("assistant", [Content.from_function_call(call_id="2", name="book_appointment", arguments="{}")]),
        Message("tool", [Content.from_function_result(call_id="2", result='{"status": "confirmed"}')]),
        Message("assistant", [Content.from_function_call(call_id="3", name="book_appointment", arguments="{}")]),
        Message("tool", [Content.from_function_result(call_id="3", result='{"status": "error"}')]),
    ])
    assert [s["label"] for s in tool_steps(response)] == [
        "Looked up patient record", "Booked appointment", "Tried to book, but nothing was booked"]


def test_wrapped_credential_error_says_az_login(client, monkeypatch):
    from app.services import team

    class CredentialUnavailableError(Exception):
        pass

    class ChatClientException(Exception):
        pass

    async def boom(kind, message, key):
        raise ChatClientException("service failed", CredentialUnavailableError("Azure CLI not found on path"))

    monkeypatch.setattr(team, "ask", boom)
    r = client.post("/api/chat", json={"message": "hi", "assistant": "scheduling"})
    assert r.status_code == 503
    assert "az login" in r.json()["detail"]
