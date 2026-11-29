import unittest
from datetime import datetime, timedelta, timezone

from paperwatch import brief, sources


class RelativeDeadlines(unittest.TestCase):
    def _rows(self, now):
        return [(d["id"], d["title"], d["due"], d.get("kind", ""))
                for d in sources.load_deadlines(now=now)]

    def test_one_due_soon_now(self):
        due = brief.due_soon(self._rows(datetime.now(timezone.utc)))
        self.assertEqual([r[0] for r in due], ["dl-essay-draft"])

    def test_still_due_soon_a_week_later(self):
        later = datetime.now(timezone.utc) + timedelta(days=7)
        rows = self._rows(later)
        self.assertTrue(any(r[0] == "dl-essay-draft" for r in rows))
        essay = [r for r in rows if r[0] == "dl-essay-draft"][0]
        due = datetime.fromisoformat(essay[2])
        self.assertAlmostEqual((due - later).total_seconds() / 3600, 20, delta=0.1)


if __name__ == "__main__":
    unittest.main()
