"""Discharge assistant - Lab 5 (extract + structure) and Lab 6 (pipeline).

Three separate steps so the web page can show progress as each finishes:
  1. extract_markdown  - Content Understanding reads the PDF (Lab 5)
  2. to_structured     - the model turns the note into JSON (Lab 5)
  3. patient_summary   - two-agent sequential workflow (Lab 6)
"""
import json
import re

from app.azure_clients import (
    get_content_understanding_client,
    get_openai_client,
    make_chat_client,
)
from app.config import DATA_DIR, get_settings

SAMPLE_PDF = DATA_DIR / "discharge_note.pdf"
SAMPLE_MD = DATA_DIR / "discharge_note.md"

STRUCTURE_PROMPT = """Extract these fields from the discharge note below and reply
with JSON only (no code fences, no commentary):
- patient_name (string)
- discharge_date (YYYY-MM-DD)
- diagnosis (string)
- medications (array of {name, dose, schedule})
- follow_up ({department, timeframe})
- warning_signs (array of strings)

--- DISCHARGE NOTE ---
"""

EXTRACTOR_INSTRUCTIONS = (
    "From the discharge note you are given, produce a terse bullet "
    "list of: diagnosis, each medication with dose and schedule, "
    "follow-up appointments, activity limits, and warning signs. "
    "Facts only - no interpretation, no advice."
)
WRITER_INSTRUCTIONS = (
    "Rewrite the extracted facts as a warm after-visit summary a "
    "patient can read at a sixth-grade level. Keep every fact, "
    "change none, add no medical advice. End with: 'Questions? "
    "Call your care team at 555-0100.'"
)


def extract_markdown(pdf_bytes: bytes) -> str:
    """Lab 5: prebuilt-layout analyzer -> Markdown."""
    client = get_content_understanding_client()
    poller = client.begin_analyze_binary(
        analyzer_id="prebuilt-layout",
        binary_input=pdf_bytes,
    )
    result = poller.result()
    return result.contents[0].markdown or ""


def _parse_json(text: str) -> dict:
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1:
        text = text[start:end + 1]
    return json.loads(text)


def to_structured(markdown: str) -> dict:
    """Lab 5: discharge note -> structured JSON record."""
    response = get_openai_client().responses.create(
        model=get_settings().model_deployment,
        input=STRUCTURE_PROMPT + markdown,
    )
    return _parse_json(response.output_text)


async def patient_summary(markdown: str) -> str:
    """Lab 6: NoteExtractor -> PatientWriter sequential workflow."""
    from agent_framework import Agent
    from agent_framework.orchestrations import SequentialBuilder

    extractor = Agent(client=make_chat_client(), name="NoteExtractor",
                      instructions=EXTRACTOR_INSTRUCTIONS)
    writer = Agent(client=make_chat_client(), name="PatientWriter",
                   instructions=WRITER_INSTRUCTIONS)
    workflow = SequentialBuilder(participants=[extractor, writer]).build()
    result = await workflow.run(
        "Create the after-visit summary for this note:\n\n" + markdown
    )
    outputs = result.get_outputs()
    if not outputs:
        return ""
    last = outputs[-1]
    if hasattr(last, "text"):
        return last.text
    if isinstance(last, list) and last and hasattr(last[-1], "text"):
        return last[-1].text
    return str(last)
