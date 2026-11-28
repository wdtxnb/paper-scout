"""Audit trail: every run writes one JSONL trace file.

Each record has: timestamp, run id, step, input source, decision, tool
called, and what came back. Interceptions and human approvals get their
own records. The trace is the receipt a judge reads.
"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import config


class AuditLog:
    def __init__(self, run_id: str | None = None):
        self.run_id = run_id or uuid.uuid4().hex[:12]
        self.started = datetime.now(timezone.utc).isoformat()
        config.TRACES_DIR.mkdir(parents=True, exist_ok=True)
        self.path = config.TRACES_DIR / f"run-{self.run_id}.jsonl"
        self._count = 0

    def record(self, step: str, source: str, decision: str, tool: str = "",
               result: str = "", detail: str = "") -> dict:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "run_id": self.run_id,
            "step": step,
            "source": source,
            "decision": decision,
            "tool": tool,
            "result": result,
            "detail": detail,
        }
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self._count += 1
        return entry

    @property
    def count(self) -> int:
        return self._count
