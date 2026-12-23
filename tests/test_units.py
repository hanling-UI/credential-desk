"""Fast business-rule checks without HTTP or a database."""

import unittest

from app import issue_one
from database import fold, local


class DateTests(unittest.TestCase):
    def test_sydney_clock_repeats_at_end_of_dst(self):
        self.assertEqual(local("2026-04-04T15:59:00Z", "Australia/Sydney"), "2026-04-05 02:59")
        self.assertEqual(local("2026-04-04T16:00:00Z", "Australia/Sydney"), "2026-04-05 02:00")

    def test_sydney_spring_gap_does_not_affect_perth(self):
        stamp = "2026-10-03T16:00:00Z"
        self.assertEqual(local("2026-10-03T15:59:00Z", "Australia/Sydney"), "2026-10-04 01:59")
        self.assertEqual(local(stamp, "Australia/Sydney"), "2026-10-04 03:00")
        self.assertEqual(local(stamp, "Australia/Perth"), "2026-10-04 00:00")


class SearchTests(unittest.TestCase):
    def test_composed_and_decomposed_names(self):
        self.assertEqual(fold("Élodie"), fold("E\u0301LODIE"))
        self.assertNotEqual(fold("Élodie"), fold("Elodie"))

    def test_fold_preserves_literal_symbols(self):
        self.assertEqual(fold("李_% Straße"), "李_% strasse")


class EligibilityTests(unittest.TestCase):
    def test_incomplete_skips_without_writing(self):
        outcome = issue_one(None, None, 1, {"complete": 0, "existing": None}, None)
        self.assertEqual(outcome, {"status": "skipped", "reason": "Incomplete"})

    def test_existing_skips_even_if_revoked(self):
        outcome = issue_one(None, None, 1, {"complete": 1, "existing": 8, "status": "REVOKED"}, None)
        self.assertEqual(outcome, {"status": "skipped", "reason": "Already certified"})
