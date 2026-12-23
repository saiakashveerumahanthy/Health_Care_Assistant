"""CareCompanion chat - the Foundry agent from Lab 2 / Lab 4.

The agent (instructions + file-search over the policy documents) lives in
Foundry. The web app only references it by name, so improving the agent
in Foundry improves the web app with no redeploy.
"""
import re

from app.azure_clients import get_openai_client
from app.config import get_settings

_CONVERSATION_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,200}$")
_INLINE_MARKERS_RE = re.compile(r"【[^】]*】")  # e.g. 【4:0†visiting_hours.md】

POLICY_TITLES = {
    "visiting_hours.md": "Visiting Hours Policy",
    "billing_faq.md": "Billing FAQ",
    "discharge_process.md": "Discharge Process",
}


def _title_for(filename: str) -> str:
    if filename in POLICY_TITLES:
        return POLICY_TITLES[filename]
    stem = filename.rsplit(".", 1)[0]
    return stem.replace("_", " ").replace("-", " ").title()


def extract_citations(response) -> list[dict]:
    """Collect the policy files the agent cited (file_search annotations)."""
    seen: dict[str, dict] = {}
    for item in getattr(response, "output", None) or []:
        if getattr(item, "type", None) != "message":
            continue
        for part in getattr(item, "content", None) or []:
            for ann in getattr(part, "annotations", None) or []:
                if getattr(ann, "type", None) != "file_citation":
                    continue
                name = getattr(ann, "filename", None) or getattr(ann, "file_id", "document")
                seen.setdefault(name, {"file": name, "title": _title_for(name)})
    return list(seen.values())


def valid_conversation_id(conversation_id: str | None) -> bool:
    return bool(conversation_id) and bool(_CONVERSATION_ID_RE.match(conversation_id))


def ask(message: str, conversation_id: str | None) -> dict:
    """Send one turn to the CareCompanion agent, keeping server-side memory."""
    client = get_openai_client()
    if not valid_conversation_id(conversation_id):
        conversation_id = client.conversations.create().id

    response = client.responses.create(
        conversation=conversation_id,
        input=message,
        extra_body={
            "agent_reference": {
                "name": get_settings().agent_name,
                "type": "agent_reference",
            }
        },
    )
    reply = _INLINE_MARKERS_RE.sub("", response.output_text or "").strip()
    return {
        "reply": reply,
        "conversation_id": conversation_id,
        "citations": extract_citations(response),
        "steps": [{"tool": "file_search", "label": "Searched hospital policies"}]
        if any(getattr(i, "type", "") == "file_search_call"
               for i in getattr(response, "output", None) or [])
        else [],
    }
