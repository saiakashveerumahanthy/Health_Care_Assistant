"""CareCompanion web app - FastAPI entry point.

Run locally (from the project folder, with the virtual environment active):
    uvicorn app.main:app --reload
Then open http://127.0.0.1:8000

On Azure App Service the startup command is:
    gunicorn -w 1 -k uvicorn.workers.UvicornWorker --timeout 600 app.main:app
"""
import base64
import binascii
import json
import logging
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# Must come before hospital_tools: it puts src/ on the path. Vercel loads this
# file directly, so nothing else has imported the app package yet.
from app import __version__  # isort: split

import hospital_tools
import record_store
from app.config import PROJECT_ROOT, get_settings
from app.safety import EMERGENCY_MESSAGE, clean_user_text, looks_like_emergency
from app.telemetry import setup_telemetry

log = logging.getLogger("carecompanion")
STATIC_DIR = PROJECT_ROOT / "app" / "static"


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_telemetry()
    s = get_settings()
    log.info("CareCompanion %s starting (configured=%s, azure=%s)",
             __version__, s.is_configured, s.running_on_azure)
    yield


app = FastAPI(
    title="CareCompanion API",
    version=__version__,
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Middleware: security headers + simple per-IP rate limit for the AI routes
# ---------------------------------------------------------------------------
_hits: dict[str, deque] = defaultdict(deque)

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; "
    "script-src 'self'; connect-src 'self'; font-src 'self'; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].split(":")[0].strip()
    return request.client.host if request.client else "unknown"


def _password_ok(header: str, expected: str) -> bool:
    """Check an HTTP Basic header. Any user name works; only the password counts."""
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        _, _, given = base64.b64decode(encoded, validate=True).partition(b":")
    except (binascii.Error, ValueError):
        return False
    return secrets.compare_digest(given, expected.encode())


def _blocked(request: Request):
    """Password gate: on when APP_PASSWORD is set, and always required on Vercel."""
    s = get_settings()
    if request.url.path == "/health" or not (s.app_password or s.running_on_vercel):
        return None
    if not s.app_password:
        return PlainTextResponse("Set the APP_PASSWORD environment variable, then redeploy.", status_code=503)
    if _password_ok(request.headers.get("authorization", ""), s.app_password):
        return None
    return PlainTextResponse("Password required.", status_code=401,
                             headers={"WWW-Authenticate": 'Basic realm="CareCompanion", charset="UTF-8"'})


@app.middleware("http")
async def guard(request: Request, call_next):
    blocked = _blocked(request)
    if blocked is not None:
        return blocked
    if request.method == "POST" and request.url.path.startswith("/api/"):
        limit = get_settings().rate_limit_per_minute
        window = _hits[_client_ip(request)]
        now = time.monotonic()
        while window and now - window[0] > 60:
            window.popleft()
        if len(window) >= limit:
            return JSONResponse(
                {"detail": "Too many requests - please wait a minute and try again."},
                status_code=429,
            )
        window.append(now)

    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if not request.url.path.startswith("/api/docs"):
        response.headers["Content-Security-Policy"] = CSP
    if get_settings().running_on_azure or get_settings().running_on_vercel:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path.startswith("/api/"):
        log.info("%s %s -> %s in %.0f ms", request.method, request.url.path,
                 response.status_code, (time.perf_counter() - started) * 1000)
    return response


# ---------------------------------------------------------------------------
# Friendly errors: turn Azure/SDK failures into messages trainees can act on
# ---------------------------------------------------------------------------
def _error_chain(exc: BaseException) -> list[BaseException]:
    """The exception plus everything it wraps (SDKs nest the real cause)."""
    seen, todo = [], [exc]
    while todo and len(seen) < 10:
        e = todo.pop(0)
        if e is None or e in seen:
            continue
        seen.append(e)
        todo += [e.__cause__, e.__context__]
        todo += [a for a in getattr(e, "args", ()) if isinstance(a, BaseException)]
    return seen


def _friendly_error(exc: Exception) -> tuple[int, str]:
    chain = _error_chain(exc)
    names = {type(e).__name__ for e in chain}
    text = " ".join(str(e) for e in chain)
    status = next((s for e in chain
                   for s in (getattr(e, "status_code", None), getattr(e, "status", None))
                   if isinstance(s, int)), None)
    if names & {"CredentialUnavailableError", "ClientAuthenticationError"} or "CredentialUnavailable" in text:
        if get_settings().running_on_azure:
            return 503, ("The web app could not sign in to Azure. Check that "
                         "Identity > System assigned is On for the web app.")
        if get_settings().running_on_vercel:
            return 503, ("The web app could not sign in to Azure. Check AZURE_TENANT_ID, "
                         "AZURE_CLIENT_ID and AZURE_CLIENT_SECRET in the Vercel project settings.")
        return 503, "Not signed in to Azure. Run `az login` in the terminal and try again."
    if status in (401, 403) or "PermissionDenied" in text or "lacks the required data action" in text:
        return 503, ("Access denied by Microsoft Foundry. Give the web app's managed "
                     "identity the 'Foundry User' (Azure AI User) role on the Foundry "
                     "resource, wait 5 minutes, and try again.")
    if status == 404 or "DeploymentNotFound" in text or "not_found" in text.lower():
        return 502, ("A Foundry resource was not found. Check the endpoints, the model "
                     "deployment name and that Lab 2/Lab 4 created "
                     f"'{get_settings().agent_name}'.")
    if status == 429:
        return 503, "The model is busy (rate limit). Wait a few seconds and try again."
    return 502, "The AI service returned an error. Please try again in a moment."


@app.exception_handler(record_store.StoreError)
async def store_error(_: Request, exc: record_store.StoreError):
    log.error("Record store: %s (%s)", exc, type(exc.__cause__).__name__)
    return JSONResponse({"detail": "The patient records can't be reached right now. Please try again in a moment."},
                        status_code=503)


async def _guarded(coro_or_fn, *args):
    if not get_settings().is_configured:
        if hasattr(coro_or_fn, "close"):
            coro_or_fn.close()  # never-started coroutine: close it cleanly
        raise HTTPException(503, "Foundry endpoints are not configured yet. "
                                 "Fill in FOUNDRY_PROJECT_ENDPOINT and the other settings.")
    try:
        if callable(coro_or_fn):
            return await run_in_threadpool(coro_or_fn, *args)
        return await coro_or_fn
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - mapped to a friendly message
        status, message = _friendly_error(exc)
        log.exception("AI call failed: %s", type(exc).__name__)
        raise HTTPException(status, message) from exc


# ---------------------------------------------------------------------------
# Health + status
# ---------------------------------------------------------------------------
@app.get("/health", include_in_schema=False)
def health():
    """Liveness probe for App Service Health check and the CI/CD smoke test."""
    return {"status": "ok", "version": __version__}


@app.get("/api/status")
def status(request: Request):
    s = get_settings()
    return {
        "version": __version__,
        "configured": s.is_configured,
        "environment": "Azure App Service" if s.running_on_azure else "Vercel" if s.running_on_vercel else "Local",
        "model": s.model_deployment,
        "agent": s.agent_name,
        "monitoring": bool(s.appinsights_connection_string),
        "storage": record_store.describe(),
        # Set by App Service Authentication when sign-in is enabled (Section 17)
        "user": request.headers.get("x-ms-client-principal-name"),
    }


# ---------------------------------------------------------------------------
# Patients & appointments (direct data access - no AI needed)
# ---------------------------------------------------------------------------
@app.get("/api/patients")
def patients():
    by_patient = defaultdict(list)
    for a in hospital_tools.list_appointments():
        by_patient[a["patientId"]].append(a)
    return [{**p, "appointmentCount": len(by_patient[p["id"]]),
             "nextAppointment": next(filter(hospital_tools.is_upcoming, by_patient[p["id"]]), None)}
            for p in hospital_tools.list_patients()]


class PatientRequest(BaseModel):
    name: str = Field(..., max_length=80)
    birth_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    phone: str = Field("", max_length=25)
    primary_care: str = Field("", max_length=80)
    notes: str = Field("", max_length=200)


@app.post("/api/patients", status_code=201)
def create_patient(body: PatientRequest):
    result = json.loads(hospital_tools.add_patient(**body.model_dump()))
    if result["status"] != "registered":
        raise HTTPException(400, result["message"])
    return result["patient"]


@app.get("/api/patients/{patient_id}/appointments")
def patient_appointments(patient_id: str):
    if hospital_tools.get_patient(patient_id) is None:
        raise HTTPException(404, "Patient not found")
    return hospital_tools.list_appointments(patient_id)


class BookingRequest(BaseModel):
    patient_id: str = Field(..., max_length=20)
    department: str = Field(..., min_length=2, max_length=60)
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")


@app.post("/api/appointments")
def create_appointment(body: BookingRequest):
    result = json.loads(hospital_tools.book_appointment(
        body.patient_id, clean_user_text(body.department, 60), body.date))
    if result.get("status") != "confirmed":
        raise HTTPException(400, result.get("message", "Booking failed"))
    return result


# ---------------------------------------------------------------------------
# Chat with any of the four assistants
# ---------------------------------------------------------------------------
class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    assistant: Literal["carecompanion", "scheduling", "coordinator", "docs"] = "carecompanion"
    conversation_id: str | None = Field(None, max_length=200)


@app.post("/api/chat")
async def chat(body: ChatRequest):
    message = clean_user_text(body.message, get_settings().max_message_chars)
    if not message:
        raise HTTPException(400, "Message is empty.")
    emergency = looks_like_emergency(message)

    try:
        if body.assistant == "carecompanion":
            from app.services import carecompanion

            result = await _guarded(carecompanion.ask, message, body.conversation_id)
        else:
            from app.services import team

            result = await _guarded(team.ask(body.assistant, message, body.conversation_id))
    except HTTPException:
        if not emergency:
            raise
        # The AI is unavailable, but the 911 message must still reach the person
        result = {
            "reply": f"{EMERGENCY_MESSAGE} The assistant can't answer right now, so please don't wait for it.",
            "conversation_id": body.conversation_id,
            "citations": [],
            "steps": [],
        }

    result["emergency"] = emergency
    if emergency:
        result["emergency_message"] = EMERGENCY_MESSAGE
    return result


# ---------------------------------------------------------------------------
# Discharge assistant (Labs 5 and 6)
# ---------------------------------------------------------------------------
class NoteRequest(BaseModel):
    markdown: str = Field(..., min_length=20, max_length=60_000)


@app.post("/api/discharge/extract")
async def discharge_extract(
    file: UploadFile | None = File(None),
    use_sample: bool = Form(False),
):
    from app.services import discharge

    if use_sample or file is None:
        data, name = discharge.SAMPLE_PDF.read_bytes(), discharge.SAMPLE_PDF.name
    else:
        name = (file.filename or "upload").lower()
        data = await file.read(get_settings().max_upload_bytes + 1)
        if len(data) > get_settings().max_upload_bytes:
            raise HTTPException(413, "File is larger than 5 MB.")
        if name.endswith((".md", ".txt")):
            text = data.decode("utf-8", errors="replace")
            return {"markdown": text, "source": file.filename, "method": "text upload"}
        if not (name.endswith(".pdf") and data[:5] == b"%PDF-"):
            raise HTTPException(415, "Please upload a PDF, .md or .txt file.")

    markdown = await _guarded(discharge.extract_markdown, data)
    return {"markdown": markdown, "source": name, "method": "Content Understanding"}


@app.post("/api/discharge/structure")
async def discharge_structure(body: NoteRequest):
    from app.services import discharge

    try:
        record = await _guarded(discharge.to_structured, body.markdown)
    except HTTPException as exc:
        if isinstance(exc.__cause__, ValueError):  # model returned non-JSON
            raise HTTPException(502, "The model did not return valid JSON. Try again.") from exc
        raise
    return {"record": record}


@app.post("/api/discharge/summary")
async def discharge_summary(body: NoteRequest):
    from app.services import discharge

    summary = await _guarded(discharge.patient_summary(body.markdown))
    return {"summary": summary}


# ---------------------------------------------------------------------------
# Web interface
# ---------------------------------------------------------------------------
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_DIR / "index.html",
                        headers={"Cache-Control": "no-cache"})
