"""Mock paper sources and deadlines.

The agent never touches a real account. Papers come from local seed
files (data/seeds/batch-*.json) that a judge can swap with one flag:
`--seed batch-b`. Deadlines come from data/deadlines.json. Both are
plain JSON, so the whole loop runs offline with no keys and no cost.
"""

import json
from pathlib import Path

from . import config


def load_seed(batch: str) -> list[dict]:
    path = config.DATA_DIR / "seeds" / f"{batch}.json"
    if not path.exists():
        raise FileNotFoundError(f"seed batch not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))["papers"]


def load_deadlines() -> list[dict]:
    path = config.DATA_DIR / "deadlines.json"
    return json.loads(path.read_text(encoding="utf-8"))["deadlines"]


def matches_topics(paper: dict) -> bool:
    haystack = f"{paper.get('title', '')} {paper.get('abstract', '')}".lower()
    return any(topic in haystack for topic in config.WATCH_TOPICS)
