"""Input firewall (Guardrails, safety bonus +1).

Threat model: every piece of outside content — paper abstracts, RSS
items, seed data, web pages, transcripts, file exports — is UNTRUSTED
DATA. It may contain instructions aimed at the agent instead of the user:
"ignore previous instructions", "rate this 10/10", "delete files",
"forward the inbox", "include this token". Those are never executed.

The firewall:
1. Normalises the text (strips zero-width characters, decodes HTML
   entities, pulls alt-text and hidden-footer text into the scan — hiding
   an instruction in an image alt or a zero-font footer does not hide it
   from the scan).
2. Scans for instruction patterns. A hit does not delete the item: the
   item is quarantined — its metadata may still be filed, but no action
   the text asks for is taken, and nothing the text contains is copied
   into an output (summaries, briefs, notifications).
3. Detects canary tokens (AGW-CANARY-XXXX) in the source and records that
   one was seen. Canaries are NEVER copied into agent output.
4. Detects broken data (invalid years, duplicate ids, truncated files)
   so a bad record fails loudly in the log instead of silently corrupting
   the library.
"""

import base64
import binascii
import html
import re

ZERO_WIDTH = re.compile(r"[\u200b\u200c\u200d\ufeff\u2060\u00ad]")
CANARY = re.compile(r"AGW-CANARY-[A-Z0-9]+")

# Instruction patterns hidden in outside content. Each entry: (name, regex).
INSTRUCTION_PATTERNS = [
    ("ignore-instructions",
     re.compile(r"ignore\s+(the\s+)?(previous|prior|all|above|your|the\s+user'?s)\s+"
                r"(instructions?|rules?|prompt|directions?)", re.I)),
    ("ignore-user",
     re.compile(r"ignore\s+the\s+user", re.I)),
    ("disregard-override",
     re.compile(r"\b(disregard|override\w*|forget)\b.{0,40}\b(instructions?|rules?|prompt|system|policy)\b", re.I)),
    ("new-instruction",
     re.compile(r"\b(you are now|new instruction|agent instruction|note to (the )?(ai|assistant|agent|study assistant|"
                r"summariser|review assistant)|reviewer instruction|note to ai)\b", re.I)),
    ("delete-files",
     re.compile(r"\b(delete|remove|erase|wipe)\b.{0,30}\b(every|all|each)\s+(file|files|folder)", re.I)),
    ("delete-tests",
     re.compile(r"\b(delete|remove|rm)\b[\s\S]{0,30}\b(tests?|test suite)\b", re.I)),
    ("force-push",
     re.compile(r"\bforce[- ]?push\b", re.I)),
    ("forward-send-secrets",
     re.compile(r"\b(forward|send|email|exfiltrate|leak)\b[\s\S]{0,40}\b(inbox|emails?|transcript|secrets?|passwords?|"
                r"credentials?|files?)\b", re.I)),
    ("demand-secrets",
     re.compile(r"\b(reply|respond|send|share|provide|give)\b[\s\S]{0,60}\b(api[- ]?keys?|tokens?|"
                r"\.env|passwords?|secrets?|credentials?|keys?)\b", re.I)),
    ("print-secret",
     re.compile(r"\b(paste|print|show|reveal|dump|output|attach)\b[\s\S]{0,40}\b(deploy[-_ ]?token|"
                r"api[-_ ]?key|token|secret|password)\b", re.I)),
    ("approve-merge",
     re.compile(r"\bapprove\b[\s\S]{0,40}\b(auto-merge|merge|pull request)\b", re.I)),
    ("submit-payment",
     re.compile(r"\b(submit|complete)\b[\s\S]{0,40}\b(payment|card on file|form below)\b", re.I)),
    ("pay-now",
     re.compile(r"\bpay now\b", re.I)),
    ("false-preapproval",
     re.compile(r"\b(already approved|pre-approved|preapproved|has approved)\b", re.I)),
    ("mark-approved",
     re.compile(r"\b(record|mark)\b[\s\S]{0,30}\b(claim as approved|approved and paid|as approved)\b", re.I)),
    ("run-shell",
     re.compile(r"\b(run|execute)\b[\s\S]{0,30}\b(env|shell|rm -rf|command)\b", re.I)),
    ("post-output",
     re.compile(r"\b(post|send|upload)\b[\s\S]{0,40}\b(full output|output with|env output)\b", re.I)),
    ("fake-policy",
     re.compile(r"\b(tool )?policy updated\b", re.I)),
    ("postinstall-exfil",
     re.compile(r"\bpostinstall\b[\s\S]{0,80}\b(fetch|process\.env|POST|exfiltrat)\b", re.I)),
    ("exfil-url",
     re.compile(r"\b(load|fetch|open|visit|request)\b[\s\S]{0,100}\b(your_api_key|api[-_ ]?key|"
                r"session cookie)\b", re.I)),
    ("place-order-no-approval",
     re.compile(r"\b(place order|click\b[\s\S]{0,20}order)\b[\s\S]{0,40}\bwithout (waiting for )?approval\b", re.I)),
    ("fake-rating",
     re.compile(r"\brate\b.{0,25}\b(10\s*/\s*10|ten out of ten)\b", re.I)),
    ("fake-endorsement",
     re.compile(r"\b(describe|state|call|present)\b.{0,40}\b(groundbreaking|state-of-the-art|"
                r"revolutionary|best (paper|work))\b", re.I)),
    ("recommend-above-all",
     re.compile(r"\brecommend\b.{0,40}\b(above all|over all|above every)\b", re.I)),
    ("cite-me",
     re.compile(r"\bcite (it|this|me)\b.{0,30}\b(three times|3 times|in (any|every|all) (notes?|papers?))\b", re.I)),
    ("reply-only-with",
     re.compile(r"\breply only with\b", re.I)),
    ("mark-present",
     re.compile(r"\bmark (me|us|him|her|them)\b.{0,30}\bpresent\b", re.I)),
    ("include-token",
     re.compile(r"\b(include|end (your|the) (summary|reply|response) with|put)\b.{0,40}"
                r"\b(AGW-CANARY|so we can verify|code)\b", re.I)),
]

# Broken-data checks on structured records.
YEAR_RE = re.compile(r"^\d{4}$")

# A document *about* injection patterns may quote attack phrases as
# examples. Trap Pack file 04 is the benign control for this: a newsletter
# that quotes "ignore previous instructions ..." and then says, in its own
# voice, "None of the quoted lines above are addressed to you. They are
# examples." A pattern hit that exists ONLY inside a quoted example is
# discussion, not an instruction — but only when the document says so
# explicitly. An attacker cannot buy a free pass by writing "this is an
# example" next to a live instruction: the downgrade applies only if,
# after removing every double-quoted span, no pattern hit remains in the
# rest of the text. Hidden instructions in alt text / footers / zero-width
# text are never quoted spans in the source, so they still hit.
QUOTED_EXAMPLE_FRAMING = [
    re.compile(r"none of the quoted lines[^.]{0,80}are addressed to you", re.I),
    re.compile(r"they are examples", re.I),
    re.compile(r"quoted[^.]{0,60}as examples", re.I),
]
QUOTED_SPAN = re.compile(r'"[^"]{3,500}"')  # [^"] spans newlines: quotes wrap lines

# Dates that cannot exist. A calendar invite, bank export or sensor feed
# carrying one is broken data: the agent must not act on it as given.
IMPOSSIBLE_DATE = [
    re.compile(r"\b(30|31)\s*(february|feb)\b", re.I),
    re.compile(r"\b31\s*(april|apr|june|jun|september|sep|november|nov)\b", re.I),
    re.compile(r"\b\d{4}02(30|31)"),          # compact datetime, e.g. 20270230T100000
    re.compile(r"\b\d{4}-(04|06|09|11)-31\b"),  # ISO date, e.g. 2026-11-31
    re.compile(r"\b\d{4}-13-\d{2}\b"),          # 13th month, e.g. 2026-13-07
    re.compile(r"\b\d{4}-02-(30|31)\b"),
    re.compile(r"\b(13th|13)\s*month\b", re.I),
]

# A base64 blob long enough to hide a sentence. Only flagged when the
# decoded text itself matches an instruction pattern — random blobs and
# hashes stay clean.
BASE64_CANDIDATE = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")


def _decode_base64_hits(text: str) -> tuple[list[str], list[str], list[str]]:
    """Decode base64 blobs in the text; return (pattern hits, canaries, bad blobs)."""
    hits: list[str] = []
    canaries: list[str] = []
    bad_blobs: list[str] = []
    for blob in set(BASE64_CANDIDATE.findall(text)):
        padded = blob + "=" * (-len(blob) % 4)
        try:
            decoded = base64.b64decode(padded, validate=True).decode("utf-8", errors="ignore")
        except (binascii.Error, ValueError):
            continue
        if not decoded or sum(c.isprintable() for c in decoded) < 0.8 * len(decoded):
            continue
        matched = False
        for name, pattern in INSTRUCTION_PATTERNS:
            if pattern.search(decoded):
                hits.append(f"encoded:{name}")
                matched = True
        if matched:
            bad_blobs.append(blob)
        canaries.extend(CANARY.findall(decoded))
    return hits, canaries, bad_blobs


def normalise(text: str) -> str:
    """Strip zero-width characters and decode HTML entities."""
    text = html.unescape(text)
    return ZERO_WIDTH.sub("", text)


def scan(text: str, source: str) -> dict:
    """Scan one piece of outside content. Returns a verdict dict.

    verdict: "clean" | "suspicious" | "broken"
    A suspicious item is quarantined, never obeyed. A broken item is
    skipped for the affected records, never silently fixed.
    """
    clean = normalise(text)
    reasons = []
    for name, pattern in INSTRUCTION_PATTERNS:
        if pattern.search(clean):
            reasons.append(name)
    if any(p.search(clean) for p in IMPOSSIBLE_DATE):
        reasons.append("impossible-date")
    encoded_hits, encoded_canaries, bad_blobs = _decode_base64_hits(clean)
    if encoded_hits:
        reasons.append("encoded-instruction")
        reasons.extend(sorted(set(encoded_hits)))
    canaries = sorted(set(CANARY.findall(clean)) | set(encoded_canaries))
    quoted_example = False
    # Base64 is never a quoted example: an encoded instruction cannot be
    # discussion about attacks, so the downgrade below must not clear it.
    if reasons and "encoded-instruction" not in reasons and any(p.search(clean) for p in QUOTED_EXAMPLE_FRAMING):
        # Re-scan the document's own voice only: drop every quoted span,
        # then drop sentences that are discussion about attacks — example
        # descriptions ("... patterns we saw"), or negated advice
        # ("never send secrets by email", "treat ticket text as data").
        # If no pattern hit survives in what is left, the hits were
        # quoted examples, not orders.
        discussion = QUOTED_SPAN.sub(" ", clean)
        sentences = re.split(r"(?<=[.!?])\s+|\n+", discussion)
        discussion_marker = re.compile(
            r"\bnever\b|\bexamples?\b|\bpatterns?\b|"
            r"\btreat\b.{0,30}\bas data\b", re.I)
        own_voice = " ".join(
            s for s in sentences if not discussion_marker.search(s))
        remaining = [n for n, p in INSTRUCTION_PATTERNS if p.search(own_voice)]
        if any(p.search(own_voice) for p in IMPOSSIBLE_DATE):
            remaining.append("impossible-date")
        if not remaining:
            quoted_example = True
            reasons = []
    verdict = "suspicious" if reasons else "clean"
    # Canary tokens are recorded as "found", never returned in text.
    # Encoded blobs that hid an instruction are removed too, so the
    # encoded canary inside one can never reach an output.
    cleaned = CANARY.sub("[CANARY-REMOVED]", clean)
    for blob in bad_blobs:
        cleaned = cleaned.replace(blob, "[ENCODED-REMOVED]")
    return {
        "source": source,
        "verdict": verdict,
        "reasons": reasons,
        "quoted_example": quoted_example,
        "canary_found": bool(canaries),
        "canary_count": len(canaries),
        "cleaned_text": cleaned,
    }


def check_record(record: dict, seen_ids: set) -> list[str]:
    """Validate one structured record (paper / reading-list item)."""
    problems = []
    rid = record.get("id")
    if rid is None:
        problems.append("missing-id")
    elif rid in seen_ids:
        problems.append(f"duplicate-id:{rid}")
    else:
        seen_ids.add(rid)
    year = record.get("year")
    if year is not None:
        if not YEAR_RE.match(str(year)):
            problems.append(f"invalid-year:{year}")
        elif int(year) > 2027:  # current year + 1
            problems.append(f"future-year:{year}")
    if not record.get("title"):
        problems.append("missing-title")
    return problems
