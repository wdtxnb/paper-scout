"""Human approval points.

Anything irreversible or externally visible — "add this paper to the
must-read list", "notify me about this deadline", "file this note" —
stops here as a pending approval. The agent never performs it on its
own. Approvals live in approvals.json; a human applies one with
`python3 run.py --approve <id>`, which is itself audit-logged.
"""

import json
import uuid

from . import config


def load() -> list[dict]:
    if not config.APPROVALS_FILE.exists():
        return []
    return json.loads(config.APPROVALS_FILE.read_text(encoding="utf-8"))


def save(items: list[dict]) -> None:
    config.APPROVALS_FILE.write_text(
        json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")


def request(action: str, detail: str) -> dict:
    items = load()
    item = {"id": uuid.uuid4().hex[:8], "action": action,
            "detail": detail, "status": "pending"}
    items.append(item)
    save(items)
    return item


def approve(item_id: str) -> dict | None:
    items = load()
    for item in items:
        if item["id"] == item_id and item["status"] == "pending":
            item["status"] = "approved"
            save(items)
            return item
    return None
