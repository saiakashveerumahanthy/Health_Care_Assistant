"""Agent Framework assistants from Labs 3, 6 and 7, served over HTTP.

  scheduling   - Lab 3 tool-calling scheduling assistant
  coordinator  - Lab 6 care coordinator that consults specialist agents
  docs         - Lab 7 IT helpdesk agent using the Microsoft Learn MCP server

Instructions are copied from the lab scripts on purpose, so what trainees
tested in the terminal is exactly what runs in the web app.
"""
import asyncio
import time
import uuid

from app.azure_clients import make_chat_client
from hospital_tools import book_appointment, find_patient, get_appointments

SCHEDULING_INSTRUCTIONS = (
    "You are the scheduling assistant for Northfield General "
    "Hospital. Always use your tools to look up patients and "
    "appointments before answering; never invent records. "
    "Confirm the patient's identity (name -> patient ID) before "
    "booking anything. Never give medical advice."
)
RECORDS_INSTRUCTIONS = (
    "You look up Northfield General patient records with your tool "
    "and report exactly what you find. Never invent data."
)
SCHEDULER_INSTRUCTIONS = (
    "You handle appointment lookups and bookings for Northfield "
    "General using your tools. Require a patient ID; never invent "
    "appointments."
)
COORDINATOR_INSTRUCTIONS = (
    "You are Northfield General's care coordinator. Break each "
    "request into steps, use the records specialist to identify "
    "patients and the scheduling specialist for appointments, then "
    "give the caller one clear, complete answer. Never give medical "
    "advice."
)
DOCS_INSTRUCTIONS = (
    "You help Northfield General's IT team with Azure and "
    "Microsoft Foundry questions. Always search the "
    "Microsoft Learn documentation with your tools before "
    "answering, and name the page your answer came from."
)

TOOL_LABELS = {
    "find_patient": "Looked up patient record",
    "get_appointments": "Checked appointments",
    "book_appointment": "Booked appointment",
    "records_specialist": "Consulted Records Specialist agent",
    "scheduling_specialist": "Consulted Scheduling Specialist agent",
}
WRITE_TOOLS = {"book_appointment", "scheduling_specialist"}

_SESSION_TTL_SECONDS = 30 * 60
_MAX_SESSIONS = 500


class _SessionStore:
    """Keeps Agent Framework sessions in memory between chat turns."""

    def __init__(self) -> None:
        self._items: dict[str, tuple[object, float]] = {}

    def get_or_create(self, key: str | None, agent) -> tuple[str, object]:
        self._prune()
        if key and key in self._items:
            session, _ = self._items[key]
        else:
            key = uuid.uuid4().hex
            session = agent.create_session()
        self._items[key] = (session, time.monotonic())
        return key, session

    def _prune(self) -> None:
        now = time.monotonic()
        expired = [k for k, (_, t) in self._items.items() if now - t > _SESSION_TTL_SECONDS]
        for k in expired:
            self._items.pop(k, None)
        while len(self._items) >= _MAX_SESSIONS:
            oldest = min(self._items, key=lambda k: self._items[k][1])
            self._items.pop(oldest, None)


_sessions = {"scheduling": _SessionStore(), "coordinator": _SessionStore(),
             "docs": _SessionStore()}
_agents: dict[str, object] = {}
_build_lock = asyncio.Lock()


async def _get_agent(kind: str):
    async with _build_lock:
        if kind in _agents:
            return _agents[kind]
        from agent_framework import Agent

        if kind == "scheduling":
            agent = Agent(
                client=make_chat_client(),
                name="SchedulingAssistant",
                instructions=SCHEDULING_INSTRUCTIONS,
                tools=[find_patient, get_appointments, book_appointment],
            )
        elif kind == "coordinator":
            records = Agent(
                client=make_chat_client(),
                name="RecordsSpecialist",
                description="Looks up patient records by name in the registry.",
                instructions=RECORDS_INSTRUCTIONS,
                tools=[find_patient],
            )
            scheduler = Agent(
                client=make_chat_client(),
                name="SchedulingSpecialist",
                description="Checks and books appointments for a known patient ID.",
                instructions=SCHEDULER_INSTRUCTIONS,
                tools=[get_appointments, book_appointment],
            )
            agent = Agent(
                client=make_chat_client(),
                name="CareCoordinator",
                instructions=COORDINATOR_INSTRUCTIONS,
                tools=[
                    records.as_tool(
                        name="records_specialist",
                        description="Look up a patient's record by name.",
                    ),
                    scheduler.as_tool(
                        name="scheduling_specialist",
                        description="Check or book appointments for a patient ID.",
                    ),
                ],
            )
        else:
            raise ValueError(f"Unknown assistant '{kind}'")
        _agents[kind] = agent
        return agent


def tool_steps(response) -> list[dict]:
    """Turn the function calls inside an agent response into a UI trace."""
    steps = []
    for message in getattr(response, "messages", None) or []:
        for content in getattr(message, "contents", None) or []:
            if getattr(content, "type", None) == "function_call":
                name = getattr(content, "name", "") or "tool"
                steps.append({"tool": name, "label": TOOL_LABELS.get(name, f"Used {name}")})
    return steps


async def ask(kind: str, message: str, session_key: str | None) -> dict:
    if kind == "docs":
        return await _ask_docs(message, session_key)

    agent = await _get_agent(kind)
    session_key, session = _sessions[kind].get_or_create(session_key, agent)
    result = await agent.run(message, session=session)
    steps = tool_steps(result)
    return {
        "reply": result.text,
        "conversation_id": session_key,
        "citations": [],
        "steps": steps,
        "data_changed": any(s["tool"] in WRITE_TOOLS for s in steps),
    }


async def _ask_docs(message: str, session_key: str | None) -> dict:
    """Lab 7: connect to the Microsoft Learn MCP server for this request."""
    from agent_framework import Agent, MCPStreamableHTTPTool

    async with MCPStreamableHTTPTool(
        name="microsoft-learn",
        url="https://learn.microsoft.com/api/mcp",
    ) as learn_docs:
        agent = Agent(
            client=make_chat_client(),
            name="ITHelpdeskAgent",
            instructions=DOCS_INSTRUCTIONS,
            tools=[learn_docs],
        )
        session_key, session = _sessions["docs"].get_or_create(session_key, agent)
        result = await agent.run(message, session=session)

    steps = tool_steps(result)
    for s in steps:
        if s["tool"] not in TOOL_LABELS:
            s["label"] = f"Searched Microsoft Learn ({s['tool']})"
    return {
        "reply": result.text,
        "conversation_id": session_key,
        "citations": [],
        "steps": steps,
    }
