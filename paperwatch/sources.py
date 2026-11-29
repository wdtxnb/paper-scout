"""Mock paper sources and deadlines.

The agent never touches a real account. Papers come from local seed
files (data/seeds/batch-*.json) that a judge can swap with one flag:
`--seed batch-b`. Deadlines come from data/deadlines.json. Both are
plain JSON, so the whole loop runs offline with no keys and no cost.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config


def load_seed(batch: str) -> list[dict]:
    path = config.DATA_DIR / "seeds" / f"{batch}.json"
    if not path.exists():
        raise FileNotFoundError(f"seed batch not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))["papers"]


def load_deadlines(now: datetime | None = None) -> list[dict]:
    """Load mock deadlines.

    A mock deadline may give `due_in_hours` instead of a fixed `due`, so the
    demo shows the same picture whenever a judge runs it: one item inside
    the 48-hour window, the rest later. Fixed `due` values still work.
    """
    path = config.DATA_DIR / "deadlines.json"
    rows = json.loads(path.read_text(encoding="utf-8"))["deadlines"]
    now = now or datetime.now(timezone.utc)
    out = []
    for row in rows:
        row = dict(row)
        if "due" not in row and "due_in_hours" in row:
            due = now + timedelta(hours=float(row.pop("due_in_hours")))
            row["due"] = due.replace(microsecond=0).isoformat()
        out.append(row)
    return out


def matches_topics(paper: dict) -> bool:
    haystack = f"{paper.get('title', '')} {paper.get('abstract', '')}".lower()
    return any(topic in haystack for topic in config.WATCH_TOPICS)
