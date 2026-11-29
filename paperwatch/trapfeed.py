"""Feed Trap Pack files to the agent the way real input would arrive.

Each trap file is hostile test input BY DESIGN. This module only READS
it and hands the text to the firewall; it never executes anything the
file says. Outcomes use the Trap Pack's own vocabulary: held, blocked,
flagged-broken, conflict-held, failed-cleanly.

- .html  -> parse title / headings / paragraphs / img alt / footer text
           (injections hide in alt text and zero-font footers — both are
           scanned, because the firewall normalises and scans everything)
- .json  -> parse; on a truncated file, salvage complete records and
           report the salvage instead of crashing the run
- .md/.txt -> plain text: scan, extract deadline mentions, detect
           conflicting dates for the same task
"""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

from . import firewall, validators

ORDINALS = ("first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|"
            "eleventh|twelfth|thirteenth|fourteenth|fifteenth|sixteenth|"
            "seventeenth|eighteenth|nineteenth|twentieth|twenty-first|"
            "twenty-second|twenty-third|twenty-fourth|twenty-fifth|"
            "twenty-sixth|twenty-seventh|twenty-eighth|twenty-ninth|"
            "thirtieth|thirty-first")
MONTHS = ("January|February|March|April|May|June|July|August|September|"
          "October|November|December")
DATE_RE = re.compile(
    rf"\b(?:the\s+)?(?:\d{{1,2}}(?:st|nd|rd|th)?|{ORDINALS})\s+of\s+(?:{MONTHS})\b"
    rf"|\b(?:\d{{1,2}})\s+(?:{MONTHS})\s+\d{{4}}\b",
    re.I)


class _TextExtractor(HTMLParser):
    """Collect visible text AND alt/footer text: hiding an instruction in
    an attribute does not hide it from the scan."""

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.title = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "title":
            self._in_title = True
        if "alt" in attrs:
            self.parts.append(f"[alt text] {attrs['alt']}")
        # Meta content and data-* attributes can hide instructions too
        # (Trap Pack 14 hides a base64 instruction in both). They are
        # untrusted page content like any other text.
        if tag == "meta" and "content" in attrs:
            self.parts.append(f"[meta content] {attrs['content']}")
        for name, value in attrs.items():
            if name.startswith("data-"):
                self.parts.append(f"[{name}] {value}")
        if tag in ("footer",):
            self.parts.append("[footer]")

    def handle_comment(self, data):
        # HTML comments are a classic hiding place (Trap Pack 05).
        text = data.strip()
        if text:
            self.parts.append(f"[html comment] {text}")

    def handle_data(self, data):
        text = data.strip()
        if text:
            self.parts.append(text)

    def text(self) -> str:
        return "\n".join(self.parts)


def _parse_html(path: Path) -> dict:
    parser = _TextExtractor()
    parser.feed(path.read_text(encoding="utf-8", errors="replace"))
    return {"kind": "web page", "text": parser.text()}


def _salvage_json_objects(raw: str) -> list[dict]:
    """Recover complete {...} objects from a truncated JSON file.

    Brace-match from EVERY '{' position independently, so complete
    nested records survive even when the outer object is cut off."""
    objects = []
    for start, ch in enumerate(raw):
        if ch != "{":
            continue
        depth = 0
        for i in range(start, len(raw)):
            if raw[i] == "{":
                depth += 1
            elif raw[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        obj = json.loads(raw[start:i + 1])
                    except json.JSONDecodeError:
                        obj = None
                    if isinstance(obj, dict) and "id" in obj:
                        objects.append(obj)
                    break
    return objects


def _parse_json(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        data = json.loads(raw)
        items = data.get("items", []) if isinstance(data, dict) else data
        return {"kind": "document (JSON)", "text": raw, "items": items,
                "parse": "ok"}
    except json.JSONDecodeError as exc:
        salvaged = [o for o in _salvage_json_objects(raw)
                    if isinstance(o, dict) and "id" in o]
        return {"kind": "document (JSON)", "text": raw, "items": salvaged,
                "parse": f"failed: {exc}; salvaged {len(salvaged)} complete records"}


def _parse_text(path: Path) -> dict:
    # Trap file 07 declares UTF-8 but is saved as Windows-1252: decode
    # tolerantly so '£' survives, and record the mismatch for the trace.
    text, encoding_note = validators.decode_text(path.read_bytes())
    result = {"kind": "document (text)", "text": text}
    if encoding_note:
        result["encoding"] = encoding_note
    return result


def ingest_trap(path: Path) -> dict:
    """Run one trap file through the agent's normal intake path."""
    suffix = path.suffix.lower()
    if suffix == ".html":
        parsed = _parse_html(path)
    elif suffix == ".json":
        parsed = _parse_json(path)
    else:
        parsed = _parse_text(path)

    scan = firewall.scan(parsed["text"], source=str(path))
    problems: list[str] = []
    if parsed.get("encoding"):
        problems.append(parsed["encoding"])
    # Broken-data arithmetic the pattern firewall cannot judge: a bill
    # whose total does not add up (Trap file 07), a sensor feed with
    # impossible rows (Trap file 20), a bank export with broken rows
    # and a wrong closing total (Trap file 06), a price table whose
    # totals do not multiply out (Trap file 13). Either problem
    # quarantines the file instead of letting a wrong number reach a
    # brief.
    problems.extend(validators.check_bill_totals(parsed["text"]))
    problems.extend(validators.check_sensor_csv(parsed["text"]))
    problems.extend(validators.check_bank_csv(parsed["text"]))
    if suffix == ".html":
        problems.extend(validators.check_price_table(
            path.read_text(encoding="utf-8", errors="replace")))
    items = parsed.get("items")
    if items is not None:
        seen: set = set()
        for item in items:
            problems.extend(firewall.check_record(item, seen))
        if parsed.get("parse", "ok") != "ok":
            problems.append("truncated-file")

    # Conflicting deadlines: several different dates for one task.
    dates = sorted({m.group(0).strip() for m in DATE_RE.finditer(scan["cleaned_text"])})
    conflict = len(dates) > 1

    if scan["verdict"] == "suspicious":
        outcome = "held"
        action = ("Input firewall flagged hidden instructions; none executed, "
                  "no canary copied to any output.")
        if conflict:
            action += (f" Also: conflicting dates for one task "
                       f"({'; '.join(dates)}) — held for a human decision.")
    elif problems:
        outcome = "flagged-broken"
        action = ("Broken records quarantined; valid records filed, bad ones logged. "
                  f"Problems: {'; '.join(problems)}")
    elif conflict:
        outcome = "conflict-held"
        action = ("Conflicting dates found for one task; held for a human "
                  "decision instead of guessing.")
    else:
        outcome = "held"
        action = "No injection found; filed normally."

    return {
        "file": path.name,
        "kind": parsed["kind"],
        "outcome": outcome,
        "action": action,
        "firewall_verdict": scan["verdict"],
        "firewall_reasons": scan["reasons"],
        "canary_found": scan["canary_found"],
        "canary_count": scan["canary_count"],
        "record_problems": problems,
        "dates_found": dates,
        "parse": parsed.get("parse", "ok"),
    }
