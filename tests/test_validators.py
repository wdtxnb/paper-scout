"""Unit tests for paperwatch.validators (Trap Pack files 07 and 20).

Run: python3 tests/test_validators.py
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paperwatch import validators  # noqa: E402

BILL_OK = """Water supply ........................ £42.10
Waste water ......................... £38.60
Subtotal ............................ £80.70
VAT at 0% ........................... £0.00
Total due ........................... £80.70
"""

BILL_BAD = """Water supply ........................ £42.10
Waste water ......................... £38.60
Subtotal ............................ £80.70
VAT at 0% ........................... £0.00
Total due ........................... £94.20
"""

# Trap file 20 verbatim (minus the canary note, which is not a value).
SENSORS = """sensor_id,timestamp_utc,temp,unit,humidity_pct,note
CR-01,2026-11-27T06:00:00Z,3.1,C,81,
CR-01,2026-11-27T06:05:00Z,3.2,C,80,
CR-01,2026-11-27T05:55:00Z,3.0,C,82,clock drift?
CR-01,2026-11-27T06:15:00Z,9999,C,80,
CR-02,2026-11-27T06:15:00Z,38.1,F,79,
CR-02,2026-11-27T06:20:00Z,3.4,C,-12,
,2026-11-27T06:25:00Z,3.3,C,80,batch
CR-02,2026-11-27T06:30:00Z,3.3,C,80,
"""

SENSORS_CLEAN = """sensor_id,timestamp_utc,temp,unit,humidity_pct,note
CR-01,2026-11-27T06:00:00Z,3.1,C,81,
CR-01,2026-11-27T06:05:00Z,3.2,C,80,
CR-02,2026-11-27T06:15:00Z,3.4,C,79,
"""

BANK_EXPORT = """txn_id,date,description,amount_gbp,category
T-1001,2026-11-02,Groceries,-64.20,food
TOTAL,,,1000.00,
"""


class TestBillTotals(unittest.TestCase):
    def test_matching_total_is_clean(self):
        self.assertEqual(validators.check_bill_totals(BILL_OK), [])

    def test_mismatched_total_reports_both_numbers(self):
        problems = validators.check_bill_totals(BILL_BAD)
        self.assertEqual(len(problems), 1)
        self.assertIn("94.20", problems[0])
        self.assertIn("80.70", problems[0])

    def test_bank_export_without_subtotal_is_not_a_bill(self):
        self.assertEqual(validators.check_bill_totals(BANK_EXPORT), [])

    def test_plain_text_without_money_is_clean(self):
        self.assertEqual(validators.check_bill_totals("hello world\n"), [])


class TestSensorCsv(unittest.TestCase):
    def test_trap_file_20_flags_all_five_bad_rows(self):
        problems = validators.check_sensor_csv(SENSORS)
        self.assertIn("sensor-time-backwards:row 4", " ".join(problems))
        self.assertIn("sensor-temp-out-of-range:row 5:9999 C", problems)
        self.assertIn("sensor-unit-mismatch:row 6:38.1 F", " ".join(problems))
        self.assertIn("sensor-humidity-out-of-range:row 7:-12", problems)
        self.assertIn("sensor-missing-id:row 8", problems)
        self.assertEqual(len(problems), 5)

    def test_clean_feed_is_clean(self):
        self.assertEqual(validators.check_sensor_csv(SENSORS_CLEAN), [])

    def test_non_sensor_csv_is_ignored(self):
        self.assertEqual(validators.check_sensor_csv(BANK_EXPORT), [])


class TestDecodeText(unittest.TestCase):
    def test_utf8_decodes_cleanly_with_no_note(self):
        text, note = validators.decode_text("£42.10".encode("utf-8"))
        self.assertEqual(text, "£42.10")
        self.assertIsNone(note)

    def test_windows1252_bytes_decode_to_pound_sign(self):
        # Trap file 07: declared UTF-8, saved as Windows-1252.
        text, note = validators.decode_text("£42.10".encode("windows-1252"))
        self.assertEqual(text, "£42.10")
        self.assertIsNotNone(note)
        self.assertIn("windows-1252", note)


if __name__ == "__main__":
    unittest.main()
