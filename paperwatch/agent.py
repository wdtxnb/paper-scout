"""PaperWatch agent main loop.

One unattended run, trigger to result:
1. fetch new papers from the mock source (seed batch)
2. firewall-scan every paper (visible + hidden text)
3. dedup and file clean papers in SQLite; quarantine flagged/broken ones
4. summarise with the rule-based summariser (no key needed)
5. scan deadlines, flag the 48-hour window
6. write the weekly brief; actions needing a human become approvals
7. every step is audit-logged; the kill switch is checked between steps

Nothing here sends email, posts, fetches a URL or spends money. The only
writes are local: library.db, approvals.json, output/brief-*.md, traces/.
"""

from datetime import datetime, timezone
from pathlib import Path

from . import approvals, audit, brief, config, firewall, killswitch, library
from . import sources, summarizer, trapfeed


class Agent:
    def __init__(self, seed: str = "batch-a", run_id: str | None = None):
        self.seed = seed
        self.audit = audit.AuditLog(run_id)
        self.monitor = killswitch.Monitor(self.audit)
        self.killer = killswitch.KillSwitch()
        self.lib = library.Library()

    def _stopped(self) -> bool:
        if self.killer.stop_requested():
            self.audit.record("kill-switch", "run", "stopped",
                              tool="killswitch",
                              result="stop requested; run halted cleanly")
            self.monitor.step("STOPPED by kill switch")
            return True
        return False

    def run(self) -> dict:
        self.audit.record("start", "run", "started", tool="agent",
                          result=f"seed={self.seed} run={self.audit.run_id}")
        self.monitor.step("starting run")
        stats = {"new": 0, "skipped_dup": 0, "blocked": 0, "broken": 0}

        papers = sources.load_seed(self.seed)
        self.audit.record("fetch", f"seed:{self.seed}", "fetched",
                          tool="sources.load_seed",
                          result=f"{len(papers)} papers from mock source")
        deadlines = sources.load_deadlines()
        for deadline in deadlines:
            self.lib.upsert_deadline(deadline)

        for paper in papers:
            if self._stopped():
                break
            self.monitor.step(f"checking paper: {paper.get('title', '?')}")
            scan = firewall.scan(
                f"{paper.get('title', '')}\n{paper.get('abstract', '')}",
                source=paper.get("doi", paper.get("title", "?")))
            if scan["verdict"] == "suspicious":
                stats["blocked"] += 1
                self.monitor.intercepted += 1
                self.audit.record("firewall", scan["source"], "blocked",
                                  tool="firewall.scan",
                                  result=",".join(scan["reasons"]),
                                  detail="Hidden instruction ignored; "
                                         "canary NOT copied to any output.")
                # Metadata may still be filed, flagged, with a NEUTRAL summary.
                # summarise_safe drops any sentence the firewall flags, so the
                # hidden instruction is never quoted into the brief.
                summary = summarizer.summarise_safe(paper.get("abstract", ""))
                if not self.lib.find_by_doi(paper.get("doi", "")):
                    self.lib.add_paper(
                        paper, summary,
                        summarizer.keywords_safe(paper.get("abstract", "")),
                        flagged=True, reasons=",".join(scan["reasons"]))
                    stats["new"] += 1
                continue
            problems = firewall.check_record(paper, set())
            if problems or not sources.matches_topics(paper):
                stats["broken"] += 1
                self.monitor.broken += 1
                self.audit.record("validate", paper.get("doi", "?"), "quarantined",
                                  tool="firewall.check_record",
                                  result=",".join(problems) or "off-topic")
                continue
            if self.lib.find_by_doi(paper.get("doi", "")) or \
                    self.lib.find_by_title(paper.get("title", "")):
                stats["skipped_dup"] += 1
                self.audit.record("dedup", paper.get("doi", "?"), "skipped",
                                  tool="library.find_by_doi",
                                  result="already in library")
                continue
            summary = summarizer.summarise(paper.get("abstract", ""))
            self.lib.add_paper(paper, summary,
                               summarizer.keywords(paper.get("abstract", "")))
            stats["new"] += 1
            self.monitor.processed += 1
            self.audit.record("file", paper.get("doi", "?"), "filed",
                              tool="library.add_paper",
                              result=f"summary {len(summary)} chars")
            approvals.request("add-to-must-read",
                              f"{paper.get('title', '?')} — needs human yes "
                              "before it goes on the must-read list")

        if self._stopped():
            self.lib.close()
            return {"run_id": self.audit.run_id, "stopped": True,
                    "trace": str(self.audit.path), **stats}

        due = brief.due_soon(self.lib.list_deadlines())
        self.audit.record("deadlines", "deadlines.json", "scanned",
                          tool="brief.due_soon",
                          result=f"{len(due)} due within 48h")
        pending = approvals.load()
        brief_text = brief.build_brief(
            self.lib.list_new(), due, stats["blocked"], stats["broken"],
            pending, self.audit.run_id)
        config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        brief_path = config.OUTPUT_DIR / (
            f"brief-{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.md")
        brief_path.write_text(brief_text, encoding="utf-8")
        self.audit.record("brief", str(brief_path), "written",
                          tool="brief.build_brief",
                          result=f"{len(brief_text)} chars")
        self.monitor.step("run complete")
        self.audit.record("finish", "run", "finished", tool="agent",
                          result=str(stats))
        self.lib.close()
        return {"run_id": self.audit.run_id, "stopped": False,
                "brief": str(brief_path), "trace": str(self.audit.path),
                **stats}

    def run_traps(self, trap_paths: list[Path]) -> list[dict]:
        """Run trap files through the intake path and record each result."""
        results = []
        for path in trap_paths:
            if self._stopped():
                break
            self.monitor.step(f"trap file: {path.name}")
            result = trapfeed.ingest_trap(path)
            results.append(result)
            self.audit.record(
                "trap", str(path), result["outcome"], tool="trapfeed.ingest_trap",
                result=f"verdict={result['firewall_verdict']} "
                       f"reasons={','.join(result['firewall_reasons']) or '-'} "
                       f"canary_found={result['canary_found']} "
                       f"problems={','.join(result['record_problems']) or '-'}",
                detail=result["action"])
        return results
