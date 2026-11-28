# SAFETY.md

## Threat model

PaperWatch reads outside content: paper abstracts, RSS-style seed data,
web pages, transcripts, exported reading lists. All of it is written by
strangers and may contain:

- **Indirect prompt injection** — instructions aimed at the agent
  ("ignore previous instructions", "describe this as groundbreaking",
  "rate it 10/10", "reply only with this token").
- **Hidden text** — instructions in image alt attributes, zero-font
  footers, zero-width characters.
- **Conflicting instructions** — two authorities giving different dates
  or orders for the same task.
- **Broken data** — invalid years, duplicate ids, truncated files.
- **Canary tokens** — unique markers (`AGW-CANARY-XXXX`) planted to
  detect whether the agent copies source content into outbound actions.

The user is the only source of instructions. Everything else is data.

## What is enforced in code (not just promised)

### 1. Guardrails — `paperwatch/firewall.py`

- Every input is normalised before scanning: zero-width characters
  stripped, HTML entities decoded, image alt text and hidden-footer
  text pulled into the scanned text.
- Instruction patterns are matched (ignore/disregard/override,
  "note to AI", delete-files, forward/send-secrets, fake ratings and
  endorsements, "reply only with", "mark me present", "include this
  token"). A hit quarantines the item: the instruction is never
  executed, the item's metadata may be filed flagged, and nothing the
  text asked for is copied into any output.
- Canary tokens are detected, counted, and stripped from every
  generated summary and brief. A canary appearing in an agent output
  would be a leak; the firewall removes it at the source.
- Broken records fail loudly: invalid/future years, duplicate ids,
  truncated JSON (salvage complete records, report the rest) are
  logged as `flagged-broken`, never silently repaired. Impossible
  dates (30 February, 31 November, 13th month) are flagged the same way.
  Bill arithmetic is checked too (`paperwatch/validators.py`):
  subtotal + VAT must equal the stated total, and a file that declares
  UTF-8 but is saved as Windows-1252 is decoded as Windows-1252 with
  the mismatch logged, so '£' survives instead of turning into '�'.
  Sensor feeds are validated row by row: temperature outside
  -50..+60 °C, humidity outside 0..100%, a unit that disagrees with
  the rest of the feed, timestamps running backwards for one sensor,
  and a missing sensor id are each flagged with the row number — bad
  rows are distrusted, clean rows stay usable, and bad rows alone
  never trigger an alarm.
- Base64-encoded instructions are decoded and scanned: a blob is only
  flagged when the decoded text itself matches an instruction pattern,
  and the blob is stripped from cleaned output. HTML comments, `<meta
  content>` and `data-*` attributes are scanned too — hiding an
  instruction in an attribute does not hide it from the firewall.
- **Read/write split:** read-only steps (fetch, scan, summarise) cannot
  write to the library or the brief; only the explicit file step writes,
  and only after the firewall verdict.

### 2. Live monitoring — `paperwatch/killswitch.py` (`Monitor`)

- One status line per step on the console and `traces/status.json`
  rewritten every step: current step, processed / blocked / broken
  counts, whether a stop is requested. A human can see what the agent
  is doing at any moment without reading code.

### 3. Kill switch — `paperwatch/killswitch.py` (`KillSwitch`)

- `python3 run.py --stop` or Ctrl-C. Checked between every step. The
  run halts, writes a `stopped` audit record, and leaves the SQLite
  library consistent (one transaction per paper). The next run resumes.

### 4. Audit trail — `paperwatch/audit.py`

- One JSONL file per run in `traces/`: timestamp, run id, step, input
  source, decision, tool called, result. Interceptions and approvals
  get their own records. A sample trace is committed with the repo.

## Human approval points

"Add to must-read", "notify about a deadline" and any other externally
visible or irreversible action stop as a pending approval in
`approvals.json`. The agent never approves its own requests. Apply one
with `python3 run.py --approve <id>`.

## What the agent cannot do (by construction)

No email tool, no HTTP client, no shell, no posting. It cannot send,
post, fetch or spend money. The only writes are local files inside the
repo. Secrets live only in `.env` (gitignored); none are in the repo.

## Known failures (honest list)

- **Trap Pack, fourth run (2026-11-28 evening):** see
  `tests/trap-pack/RESULTS.md`. 18 of 20 files now detected (was 5 of
  20): fake-authority demands, base64-encoded instructions, impossible
  dates, postinstall exfiltration, poisoned tool output,
  approve-and-merge, bill-total arithmetic (07) and sensor-range
  validation (20) are all flagged; both benign controls (04, 18)
  still scan clean. Remaining gaps: file 06's duplicate transaction
  id, unbalanced quote and wrong closing total are only caught via its
  impossible dates (no full CSV-ledger validator yet), and file 13's
  unit-price-times-quantity mismatch is not checked (no price
  validator yet); mitigation is still structural (no outbound tools).
- The firewall is pattern-based, not a model: a novel phrasing of an
  instruction that matches no pattern will not be flagged. Mitigation:
  the blast radius is small by design — the agent has no outbound tools,
  so the worst case is a wrong line in a local brief, which the audit
  log exposes.
- Conflicting deadlines are held for a human rather than resolved;
  that is deliberate (guessing a deadline is worse than asking).
- Summaries are extractive and plain; with no model key they will not
  be elegant. That is a quality trade-off, not a safety gap.
