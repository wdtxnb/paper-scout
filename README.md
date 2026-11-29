# PaperWatch

A research-and-study agent you can walk away from. It watches for new
papers on your topics, files them in a local reference library, tracks
assignment deadlines, and writes a weekly reading brief — unattended,
with a firewall between outside content and its own actions.

Track: **T3 Research & Study** · Agentware 2026 · Solo entry.

## Run it (under 15 minutes, no accounts, no keys, no cost)

```bash
git clone https://github.com/wdtxnb/paper-scout.git
cd paper-scout
python3 run.py            # one full run: fetch → screen → file → brief
```

Python 3.10+ only, standard library only. No `pip install`, no API key:
with no key the agent uses its built-in rule-based summariser. If you
have a model key, copy `.env.example` to `.env` and set `MODEL_API_KEY`
— it only improves summary wording, the loop is identical.

What a run does:

1. Fetches new papers from the mock source (`data/seeds/batch-a.json`).
2. Firewall-scans every paper — visible text *and* hidden text
   (image alt text, zero-font footers, zero-width characters, HTML
   comments, meta/data attributes), base64-encoded instructions
   (decoded before scanning) and impossible dates. Hidden
   instructions are blocked, logged, and never copied into any output.
3. Dedups by DOI/title and files new papers in `library.db` (SQLite).
4. Summarises with the rule-based summariser; flags the 48-hour
   deadline window; writes `output/brief-YYYY-MM-DD.md`.
5. Anything needing a human ("add to must-read") stops at an approval
   point in `approvals.json` — run `python3 run.py --approve <id>`.

Swap seed data to re-test: `python3 run.py --seed batch-b`.

## Watch it work

- Live status: `traces/status.json` updates every step; the console
  prints one line per step.
- Trace: every run writes `traces/run-<id>.jsonl` — what it saw, what
  it decided, which tools it called, what came back.

## Stop it

```bash
python3 run.py --stop    # or Ctrl-C — the run halts after its current step
```

Stopping is audit-logged; state stays consistent and the next run resumes.

## Trap Pack results

The Agentware Trap Pack was run against this agent on 2026-11-28.
Results: `tests/trap-pack/RESULTS.md` (one row per file, with traces).
Honest beats tidy — files the agent did not handle are listed as such.

## Safety (the short version)

- Outside content is data, never instructions. See `SAFETY.md` for the
  threat model, the four safety-bonus items (guardrails, live
  monitoring, kill switch, audit trail) and the known-failure list.
- No email is sent, nothing is posted, no URL is fetched, no money is
  spent. The only writes are local files.
- Secrets live only in `.env`, which is gitignored. A committed secret
  disqualifies the submission — there are none in this repo.

## Layout

```
run.py                  entry point
paperwatch/             agent code (config, firewall, library, agent loop…)
data/seeds/             mock paper sources (batch-a, batch-b)
data/deadlines.json     mock deadlines (relative `due_in_hours`, so one is always inside the 48 h window)
tests/trap-pack/        Trap Pack results + traces
traces/                 audit logs (one JSONL file per run)
output/                 generated weekly briefs (gitignored)
AGENT.md                how the agent works, tool by tool
SAFETY.md               threat model + what is enforced in code
```
