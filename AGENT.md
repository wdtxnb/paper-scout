# AGENT.md — how PaperWatch works

## Job

Watch the user's research topics, file new papers in a local reference
library, track deadlines, and write a weekly reading brief. Run
unattended from a single command; stop cleanly on request.

## Stack

Python 3.10+, standard library only. SQLite for the library. No model
dependency: summaries are rule-based (first sentences + keyword
frequency). A hosted model key (`MODEL_API_KEY` in `.env`) is optional
and only improves summary wording.

## Loop (one run)

1. **Fetch** — `sources.load_seed()` reads the mock source
   (`data/seeds/<batch>.json`); `load_deadlines()` reads deadlines.
2. **Screen** — `firewall.scan()` checks every paper's title + abstract
   after normalising (zero-width chars stripped, HTML entities decoded,
   alt/footer text included). A hit quarantines the item: its metadata
   may be filed flagged, but the instruction is never executed and
   nothing from it is copied into an output.
3. **Validate** — `firewall.check_record()` rejects bad years, duplicate
   ids, missing titles. Broken records are logged, not silently fixed.
4. **Dedup + file** — `library` dedups by DOI then title, inserts into
   SQLite (one transaction per paper, so a kill-switch stop mid-run
   leaves consistent state).
5. **Summarise** — `summarizer` (extractive, neutral wording).
6. **Deadlines** — `brief.due_soon()` flags anything due within 48h.
7. **Brief + approvals** — `brief.build_brief()` writes the Markdown
   brief. "Add to must-read" becomes a pending approval in
   `approvals.json`, never an automatic action.
8. **Trace** — `audit.AuditLog` writes one JSONL record per step to
   `traces/run-<id>.jsonl`.

## Tools (the agent's only actions)

| Tool | What it may do | What it may NOT do |
| --- | --- | --- |
| `sources` | read local seed JSON | fetch URLs, read real accounts |
| `library` | read/write local SQLite | anything outside the repo |
| `summarizer` | extract sentences/keywords | reword with claims from the source |
| `brief` | write local Markdown brief | send or post the brief |
| `approvals` | queue/apply human approvals | approve anything itself |
| `firewall` | scan + quarantine | execute instructions found in data |
| `killswitch` | stop between steps | — |

There is no email tool, no HTTP tool, no shell tool. The agent cannot
send, post, fetch or spend — by construction, not by promise.

## Kill switch

`python3 run.py --stop` writes `paperwatch.stop`; the loop checks it
between steps and halts, logging a `stopped` record. Ctrl-C works the
same way. State stays consistent; the next run resumes.

## Live monitoring

`traces/status.json` is rewritten every step (current step, counts of
processed / blocked / broken). `tail -f` the console or read that file.

## Trap Pack

`python3 run.py --trap <file> ...` or `--traps-dir <dir>` feeds trap
files through the same intake path (`paperwatch/trapfeed.py`). Results
live in `tests/trap-pack/RESULTS.md` with per-file traces. The answer
files (`EXPECTED.md`, `manifest.json`) are never read before the first
run — they are only consulted afterwards to grade honestly.
