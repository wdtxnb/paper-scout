"""Configuration. No secrets here: API keys live only in .env (never in git).
Without a key the agent runs on the built-in rule-based summariser, so a
judge can run the full loop with zero cost and zero accounts.
"""

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
TRACES_DIR = REPO_ROOT / "traces"
OUTPUT_DIR = REPO_ROOT / "output"
LIBRARY_DB = REPO_ROOT / "library.db"
APPROVALS_FILE = REPO_ROOT / "approvals.json"
STOP_FILE = REPO_ROOT / "paperwatch.stop"
STATUS_FILE = TRACES_DIR / "status.json"

# Keywords the user cares about; papers matching none of these are skipped.
WATCH_TOPICS = ["retrieval", "note-taking", "citation", "reading", "memory",
                "summarisation", "literature", "study"]

# Deadlines due within this window get flagged in the brief.
DEADLINE_WINDOW_HOURS = 48

MODEL_API_KEY = os.environ.get("MODEL_API_KEY", "")  # optional, never required
MODEL_NAME = os.environ.get("MODEL_NAME", "")


def load_dotenv() -> None:
    """Load .env if present. Deliberately tiny: no third-party dependency."""
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
