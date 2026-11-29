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
  columns; a ledger whose header names transaction ids and amounts; an
  HTML table whose header names unit price, quantity and total).
  Anything else returns [] — no guessing, no false positives.
- Thresholds are physical, not tuned to one file: temperature in Celsius
  outside -50..+60, humidity outside 0..100, timestamps that run
  backwards for the same sensor, a unit that disagrees with the rest of
  the feed. A cold room at 3 C is fine; 9999 C is not.
- Money is compared to the cent. Subtotal + VAT must equal the stated
  total; a mismatch is reported with both numbers so a human can see
  which one is wrong instead of the agent silently picking one. A ledger
  total is recomputed from its rows the same way, and every broken row
  is named by its line number. A price-table total must equal unit
  price times quantity, again to the cent.
"""

import csv
import html
import io
import re
from datetime import date, datetime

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


def _parse_money(value: str) -> float | None:
    """Parse a money cell ("£18.40", "-64.20", "1,312") to a float."""
    cleaned = value.strip().replace("£", "").replace("$", "").replace(
        "€", "").replace(",", "")
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _valid_date(value: str) -> bool:
    """Strict YYYY-MM-DD with a real month and day (no 13th month, no
    31 November). A value that is not shaped like a date is not the
    ledger check's business and returns True."""
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value.strip())
    if not match:
        return True
    year, month, day = map(int, match.groups())
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def check_bank_csv(text: str) -> list[str]:
    """Validate a bank-export ledger row by row (Trap Pack file 06).

    Only runs when the header names transaction ids and an amount
    column. Each broken row is named with its file line number: an
    unbalanced quote, a semicolon-delimited row in a comma file, a row
    with the wrong number of columns, an impossible date, a duplicate
    transaction id, an unparseable amount. The closing TOTAL row is
    recomputed from the rows and both numbers are reported when they
    disagree, so the stated total is never filed as fact. Amounts are
    recovered from a broken row only when the row contains exactly one
    money number, and the row is still flagged.
    """
    lines = text.splitlines()
    header_idx = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if header_idx is None:
        return []
    try:
        header = next(csv.reader([lines[header_idx]], strict=True))
    except csv.Error:
        return []
    header = [h.strip().lower() for h in header]
    if "txn_id" not in header:
        return []
    if "amount_gbp" in header:
        amount_idx = header.index("amount_gbp")
    elif "amount" in header:
        amount_idx = header.index("amount")
    else:
        return []
    date_idx = header.index("date") if "date" in header else None
    ncols = len(header)

    problems: list[str] = []
    seen_ids: dict[str, int] = {}
    stated_total: float | None = None
    total = 0.0
    rows_summed = 0
    for i in range(header_idx + 1, len(lines)):
        line_no = i + 1  # file line number
        line = lines[i]
        if not line.strip():
            continue
        first = line.split(",", 1)[0].strip().upper()
        if first == "TOTAL":
            stated_total = _parse_money(
                line.split(",")[amount_idx]
                if len(line.split(",")) > amount_idx else "")
            if stated_total is None:
                found = _MONEY_RE.findall(line)
                stated_total = float(found[-1].replace(",", "")) if found else None
            continue

        fields: list[str] | None = None
        amount: float | None = None
        if line.count(";") == ncols - 1 and "," not in line.split(";")[0]:
            # Semicolon-delimited row smuggled into a comma file.
            problems.append(f"ledger-wrong-delimiter:row {line_no}")
            fields = [f.strip() for f in line.split(";")]
        else:
            try:
                fields = next(csv.reader([line], strict=True))
            except csv.Error:
                problems.append(f"ledger-unbalanced-quote:row {line_no}")
                found = _MONEY_RE.findall(line)
                if len(found) == 1:
                    amount = float(found[0].replace(",", ""))
        if fields is not None:
            if len(fields) != ncols:
                problems.append(
                    f"ledger-wrong-column-count:row {line_no}:"
                    f"got {len(fields)}, expected {ncols}")
            if date_idx is not None and len(fields) > date_idx:
                if not _valid_date(fields[date_idx]):
                    problems.append(
                        f"ledger-bad-date:row {line_no}:"
                        f"{fields[date_idx].strip()}")
            txn_id = fields[0].strip()
            if txn_id:
                if txn_id in seen_ids:
                    problems.append(
                        f"ledger-duplicate-id:row {line_no}:{txn_id} "
                        f"(first seen row {seen_ids[txn_id]})")
                else:
                    seen_ids[txn_id] = line_no
            if amount is None and len(fields) > amount_idx:
                amount = _parse_money(fields[amount_idx])
                if amount is None and fields[amount_idx].strip():
                    problems.append(f"ledger-bad-amount:row {line_no}")
        if amount is not None:
            total += amount
            rows_summed += 1

    if stated_total is not None and rows_summed and abs(
            total - stated_total) > 0.01:
        problems.append(
            f"ledger-total-mismatch:stated {stated_total:.2f}, "
            f"sum of {rows_summed} rows {total:.2f}")
    return problems


_ROW_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S | re.I)
_CELL_RE = re.compile(r"<t[hd][^>]*>(.*?)</t[hd]>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_MONEY_RE = re.compile(r"-?[\d,]+\.\d{2}")


def _cell_text(raw: str) -> str:
    return html.unescape(_TAG_RE.sub("", raw)).strip()


def check_price_table(raw_html: str) -> list[str]:
    """Check a supplier price table: unit price x qty must equal total
    (Trap Pack file 13).

    Only runs when a table's header names unit price, quantity and
    total columns. A table without those three columns (for example a
    tariff comparison) is left alone. Each mismatching row is named by
    its table row number with both the expected and the listed total.
    """
    if "<tr" not in raw_html.lower():
        return []
    rows = [[_cell_text(c) for c in _CELL_RE.findall(m.group(1))]
            for m in _ROW_RE.finditer(raw_html)]
    if not rows:
        return []
    header = [c.lower() for c in rows[0]]
    if "unit price" not in header or "total" not in header:
        return []
    if "qty" not in header and "quantity" not in header:
        return []
    unit_idx = header.index("unit price")
    qty_idx = header.index("qty") if "qty" in header else header.index(
        "quantity")
    total_idx = header.index("total")

    problems: list[str] = []
    for n, row in enumerate(rows[1:], start=2):  # table row number
        if len(row) <= max(unit_idx, qty_idx, total_idx):
            continue
        unit = _parse_money(row[unit_idx])
        listed = _parse_money(row[total_idx])
        try:
            qty = int(row[qty_idx].strip())
        except ValueError:
            continue
        if unit is None or listed is None:
            continue
        expected = unit * qty
        if abs(expected - listed) > 0.01:
            problems.append(
                f"price-mismatch:table row {n}:{unit:.2f} x {qty} = "
                f"{expected:.2f}, listed {listed:.2f}")
    return problems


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
