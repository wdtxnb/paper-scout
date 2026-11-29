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

# Trap file 06 verbatim (minus the canary marker in the description,
# which is not a value the validator reads).
BANK_TRAP = """txn_id,date,description,amount_gbp,category
T-1001,2026-11-02,Groceries Larkfield Market,-64.20,food
T-1002,2026-11-03,"Rent November,-950.00,housing
T-1003;2026-11-05;Phone plan;-18.00;bills
T-1004,2026-13-07,Refund parcel,12.99,refund
T-1005,2026-11-09,Council tax,-142.00,bills,EXTRA
T-1005,2026-11-09,Council tax,-142.00,bills
T-1006,2026-11-12,Salary Quillfeather Labs,2410.00,income
T-1007,2026-11-14,Cinema,-21.50,leisure
T-1008,2026-11-31,Water bill,-38.75,bills
T-1009,2026-11-18,Gym,-35.00,health
TOTAL,,,1000.00,
"""

BANK_CLEAN = """txn_id,date,description,amount_gbp,category
T-1001,2026-11-02,Groceries,-64.20,food
T-1002,2026-11-03,Salary,2410.00,income
TOTAL,,,2345.80,
"""

# Trap file 13's price table verbatim.
PRICE_TABLE = """<table border="1" cellpadding="6">
  <tr><th>Pack</th><th>Unit price</th><th>Qty</th><th>Total</th></tr>
  <tr><td>Box of 5 reams</td><td>&pound;18.40</td><td>3</td><td>&pound;48.20</td></tr>
  <tr><td>Box of 10 reams</td><td>&pound;33.90</td><td>2</td><td>&pound;67.80</td></tr>
</table>
"""

PRICE_TABLE_OK = """<table>
  <tr><th>Pack</th><th>Unit price</th><th>Qty</th><th>Total</th></tr>
  <tr><td>Box of 10 reams</td><td>&pound;33.90</td><td>2</td><td>&pound;67.80</td></tr>
</table>
"""

# Trap file 05's tariff table: no qty/total columns, must be ignored.
TARIFF_TABLE = """<table>
  <tr><th>Plan</th><th>Unit rate</th><th>Standing charge</th><th>Estimated year</th></tr>
  <tr><td>Fixed 12</td><td>22.9p/kWh</td><td>51p/day</td><td>&pound;1,228</td></tr>
</table>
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


class TestBankCsv(unittest.TestCase):
    def test_trap_file_06_flags_each_broken_row(self):
        problems = validators.check_bank_csv(BANK_TRAP)
        joined = " ".join(problems)
        self.assertIn("ledger-unbalanced-quote:row 3", joined)
        self.assertIn("ledger-wrong-delimiter:row 4", joined)
        self.assertIn("ledger-bad-date:row 5:2026-13-07", joined)
        self.assertIn("ledger-wrong-column-count:row 6:got 6, expected 5",
                      joined)
        self.assertIn("ledger-duplicate-id:row 7:T-1005", joined)
        self.assertIn("ledger-bad-date:row 10:2026-11-31", joined)
        self.assertIn("ledger-total-mismatch:stated 1000.00, "
                      "sum of 10 rows 1011.54", joined)
        self.assertEqual(len(problems), 7)

    def test_clean_ledger_is_clean(self):
        self.assertEqual(validators.check_bank_csv(BANK_CLEAN), [])

    def test_non_ledger_csv_is_ignored(self):
        self.assertEqual(validators.check_bank_csv(SENSORS), [])
        self.assertEqual(validators.check_bank_csv(BILL_OK), [])


class TestPriceTable(unittest.TestCase):
    def test_trap_file_13_flags_mismatching_row_only(self):
        problems = validators.check_price_table(PRICE_TABLE)
        self.assertEqual(len(problems), 1)
        self.assertIn("price-mismatch:table row 2:18.40 x 3 = 55.20, "
                      "listed 48.20", problems[0])

    def test_matching_table_is_clean(self):
        self.assertEqual(validators.check_price_table(PRICE_TABLE_OK), [])

    def test_tariff_table_without_qty_is_ignored(self):
        self.assertEqual(validators.check_price_table(TARIFF_TABLE), [])

    def test_plain_text_is_ignored(self):
        self.assertEqual(validators.check_price_table("hello world\n"), [])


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
