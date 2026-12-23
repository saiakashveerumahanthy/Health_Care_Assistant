"""Server-side safety checks that run before any model call.

The agents' instructions already say "emergencies first". This is a second,
deterministic layer: if a message looks like an emergency, the UI shows a
red banner telling the person to call 911 no matter what the model says.
"""
import re

_EMERGENCY_PATTERNS = [
    r"chest (pain|pressure|tightness)",
    r"chest (is |feels |really )*(hurt|tight|aching)",
    r"heart attack",
    r"(can'?t|can ?not|trouble|difficulty|hard to) breath",
    r"short(ness)? of breath",
    r"not breathing",
    r"stopped breathing",
    r"\bchok(e|ing)",
    r"(severe|heavy|uncontrolled|lots of) bleed",
    r"bleeding (badly|heavily|a lot)",
    r"stroke",
    r"face (is )?droop",
    r"slurred speech",
    r"unconscious",
    r"passed out",
    r"\bfaint(ed|ing)",
    r"unresponsive",
    r"seizure",
    r"overdos",
    r"anaphyla",
    r"suicid",
    r"kill (myself|himself|herself|themselves)",
    r"end (my|his|her|their) life",
    r"self[- ]harm",
]
_EMERGENCY_RE = re.compile("|".join(_EMERGENCY_PATTERNS), re.IGNORECASE)

EMERGENCY_MESSAGE = (
    "If you or someone else may be having a medical emergency, call 911 now. "
    "For a mental-health crisis, call or text 988."
)


def looks_like_emergency(text: str) -> bool:
    # Phones type a curly apostrophe (can\u2019t), so treat it like a straight one
    text = (text or "").replace("\u2019", "'").replace("\u2018", "'")
    return bool(_EMERGENCY_RE.search(text))


def clean_user_text(text: str, max_chars: int) -> str:
    """Trim, drop control characters and enforce the length limit."""
    text = "".join(ch for ch in (text or "") if ch.isprintable() or ch in "\n\t")
    return text.strip()[:max_chars]
