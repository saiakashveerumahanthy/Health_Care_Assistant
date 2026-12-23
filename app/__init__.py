"""CareCompanion web app - the labs' agents behind a production web front end."""
import sys
from pathlib import Path

# The lab scripts live in src/ and import each other as top-level modules
# (e.g. `from hospital_tools import ...`). Put src/ on the path so the web
# app reuses exactly the same code instead of a copy.
SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

__version__ = "1.0.0"
