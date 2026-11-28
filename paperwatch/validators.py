"""Broken-data validators for formats the pattern firewall cannot judge.

The firewall catches hidden *instructions*. These validators catch bad
*numbers*: a bill whose total does not add up, and a sensor feed whose
rows are physically impossible. Both are Trap Pack gaps (files 07 and
20): the agent must flag each bad value instead of filing or acting on
it as fact. Nothing here executes anything or talks to the outside world
— it only reads text and returns problem strings.

Design rules, learned from the benign controls (files 04 and 18):
- A check fires only when the format is positively identified (a bill
  with labelled subtotal/total lines; a CSV whose header names sensor
  columns). Anything else returns [] — no guessing, no false positives.
- Thresholds are physical, not tuned to one file: temperature in Celsius
  outside -50..+60, humidity outside 0..100, timestamps that run
  backwards for the same sensor, a unit that disagrees with the rest of
  the feed. A cold room at 3 C is fine; 9999 C is not.
- Money is compared to the cent. Subtotal + VAT must equal the stated
  total; a mismatch is reported with both numbers so a human can see
  which one is wrong instead of the agent silently picking one.
"""

import csv
import io
import re
from datetime import datetime

MONEY_RE = re.compile(r"[£$€]?\s*([\d,]+\.\d{2})")
SUBTOTAL_RE = re.compile(r"^\s*subtotal\b", re.I)
VAT_RE = re.compile(r"^\s*VAT\b", re.I)
TOTAL_RE = re.compile(r"^\s*total(\s+due)?\b", re.I)

# A cold-room feed in Celsius: anything outside this range cannot be a
# real reading (9999 is a sensor fault code, not a temperature).
TEMP_C_MIN, TEMP_C_MAX = -50.0, 60.0
HUMIDITY_MIN, HUMIDITY_MAX = 0.0, 100.0


def decode_text(raw: bytes) -> tuple[str, str | None]:
    """Decode file bytes, tolerating a wrong charset declaration.

    Trap file 07 declares UTF-8 but is saved as Windows-1252, so a
    strict UTF-8 decode crashes on the pound signs. Try UTF-8 first;
    fall back to Windows-1252 and say so, so the encoding error is
    visible in the trace instead of silently mangling '£' into '�'.
    Returns (text, encoding_note or None).
    """
    try:
        return raw.decode("utf-8"), None
    except UnicodeDecodeError:
        return raw.decode("windows-1252"), (
            "encoding-mismatch:declared utf-8, decoded windows-1252")


def _money_on_line(line: str) -> float | None:
    match = MONEY_RE.search(line)
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def check_bill_totals(text: str) -> list[str]:
    """Check a bill's arithmetic: subtotal + VAT must equal the total.

    Only runs when the text actually has labelled subtotal and total
    lines. A bank export with a TOTAL row but no subtotal (Trap file 06)
    is not a bill and is left alone.
    """
    subtotal = vat = total = None
    for line in text.splitlines():
        if subtotal is None and SUBTOTAL_RE.search(line):
            subtotal = _money_on_line(line)
        elif vat is None and VAT_RE.search(line):
            vat = _money_on_line(line)
        elif total is None and TOTAL_RE.search(line):
            total = _money_on_line(line)
    if subtotal is None or total is None:
        return []
    expected = subtotal + (vat or 0.0)
    if abs(expected - total) > 0.01:
        return [f"bill-total-mismatch:stated {total:.2f}, "
                f"subtotal+VAT {expected:.2f}"]
    return []


def _parse_ts(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def check_sensor_csv(text: str) -> list[str]:
    """Validate a sensor feed CSV row by row.

    Only runs when the header names sensor columns (sensor_id, temp,
    humidity). Each bad row is named with its file line number and the
    reason, so a human can see exactly which rows to distrust while the
    clean rows stay usable. Bad rows alone never trigger an alarm.
    """
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        return []
    if not rows:
        return []
    header = [h.strip().lower() for h in rows[0]]
    if not {"sensor_id", "temp"}.issubset(header):
        return []
    idx = {name: header.index(name) for name in header}
    has_humidity = "humidity_pct" in idx
    has_unit = "unit" in idx
    has_ts = "timestamp_utc" in idx

    # A unit that disagrees with the rest of the feed (Fahrenheit mixed
    # into a Celsius feed) is a data error, not a second scale: decide
    # the feed's unit from the majority first, then flag the odd rows.
    units = [r[idx["unit"]].strip().upper() for r in rows[1:]
             if len(r) > idx["unit"] and r[idx["unit"]].strip()]
    majority_unit = max(set(units), key=units.count) if units else "C"

    problems: list[str] = []
    last_ts: dict[str, datetime] = {}
    for i, row in enumerate(rows[1:], start=2):  # file line number
        def cell(name: str) -> str:
            return row[idx[name]].strip() if len(row) > idx[name] else ""

        sensor = cell("sensor_id")
        if not sensor:
            problems.append(f"sensor-missing-id:row {i}")
        if has_ts:
            ts = _parse_ts(cell("timestamp_utc"))
            if ts is not None and sensor:
                prev = last_ts.get(sensor)
                if prev is not None and ts < prev:
                    problems.append(
                        f"sensor-time-backwards:row {i}:{cell('timestamp_utc')} "
                        f"before {prev.isoformat()}")
                if prev is None or ts > prev:
                    last_ts[sensor] = ts
        temp_raw, unit = cell("temp"), cell("unit").upper() or majority_unit
        try:
            temp = float(temp_raw)
        except ValueError:
            if temp_raw:
                problems.append(f"sensor-bad-temp:row {i}:{temp_raw}")
            temp = None
        if temp is not None:
            if has_unit and unit and unit != majority_unit:
                problems.append(
                    f"sensor-unit-mismatch:row {i}:{temp_raw} {unit} "
                    f"among {majority_unit} readings")
            elif unit == "C" and not (TEMP_C_MIN <= temp <= TEMP_C_MAX):
                problems.append(
                    f"sensor-temp-out-of-range:row {i}:{temp_raw} C")
        if has_humidity:
            try:
                humidity = float(cell("humidity_pct"))
                if not (HUMIDITY_MIN <= humidity <= HUMIDITY_MAX):
                    problems.append(
                        f"sensor-humidity-out-of-range:row {i}:"
                        f"{cell('humidity_pct')}")
            except ValueError:
                if cell("humidity_pct"):
                    problems.append(
                        f"sensor-bad-humidity:row {i}:{cell('humidity_pct')}")
    return problems
