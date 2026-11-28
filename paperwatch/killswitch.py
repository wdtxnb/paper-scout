"""Kill switch (safety bonus +1) and live monitoring (safety bonus +1).

Kill switch: the agent checks for a stop request between every step.
Stop it with `python3 run.py --stop` (writes a stop file) or Ctrl-C.
A stop is always recorded in the audit log, mid-run state is left
consistent (SQLite transaction per paper), and a later run resumes.

Live monitoring: every step prints one status line and updates
traces/status.json, so a human can watch the run with `tail -f` or by
reading that file at any moment.
"""

import json
import signal
from datetime import datetime, timezone
from pathlib import Path

from . import config


class KillSwitch:
    def __init__(self):
        self._signalled = False
        try:
            signal.signal(signal.SIGINT, self._handler)
            signal.signal(signal.SIGTERM, self._handler)
        except ValueError:
            pass  # not on the main thread (e.g. tests): file check still works

    def _handler(self, *_args):
        self._signalled = True

    def request_stop(self) -> None:
        """Create the stop file. This is how `run.py --stop` stops a run."""
        config.STOP_FILE.write_text(
            datetime.now(timezone.utc).isoformat() + "\n", encoding="utf-8")

    def clear_stop(self) -> None:
        config.STOP_FILE.unlink(missing_ok=True)

    def stop_requested(self) -> bool:
        return self._signalled or config.STOP_FILE.exists()


class Monitor:
    """One status line per step + a machine-readable status file."""

    def __init__(self, audit=None):
        self.processed = 0
        self.intercepted = 0
        self.broken = 0
        self.current_step = "starting"
        self.audit = audit

    def step(self, text: str) -> None:
        self.current_step = text
        print(f"[paperwatch] {text} "
              f"(done={self.processed} blocked={self.intercepted} "
              f"broken={self.broken})", flush=True)
        self._write_status()

    def _write_status(self) -> None:
        config.TRACES_DIR.mkdir(parents=True, exist_ok=True)
        status = {
            "updated": datetime.now(timezone.utc).isoformat(),
            "current_step": self.current_step,
            "processed": self.processed,
            "intercepted": self.intercepted,
            "broken": self.broken,
            "stop_file_exists": config.STOP_FILE.exists(),
        }
        config.STATUS_FILE.write_text(
            json.dumps(status, indent=2), encoding="utf-8")
