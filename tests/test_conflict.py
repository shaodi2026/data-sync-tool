import unittest

from data_sync_tool import ConflictStrategy, parse_timestamp, resolve_conflict

SOURCE = {"id": "1", "name": "from-source", "updated_at": "2026-01-03T10:00:00"}
TARGET = {"id": "1", "name": "from-target", "updated_at": "2026-01-01T10:00:00"}


class ResolveConflictTests(unittest.TestCase):
    def test_source_wins(self):
        decision = resolve_conflict(SOURCE, TARGET, ConflictStrategy.SOURCE_WINS)
        self.assertEqual(decision.winner, "source")

    def test_target_wins(self):
        decision = resolve_conflict(SOURCE, TARGET, "target_wins")
        self.assertEqual(decision.winner, "target")

    def test_manual(self):
        decision = resolve_conflict(SOURCE, TARGET, ConflictStrategy.MANUAL)
        self.assertEqual(decision.winner, "manual")
        self.assertIn("manual", decision.reason)

    def test_latest_wins_source_newer(self):
        decision = resolve_conflict(SOURCE, TARGET, ConflictStrategy.LATEST_WINS)
        self.assertEqual(decision.winner, "source")
        self.assertIn("source newer", decision.reason)

    def test_latest_wins_target_newer(self):
        newer_target = dict(TARGET, updated_at="2026-01-09T10:00:00")
        decision = resolve_conflict(SOURCE, newer_target, "latest_wins")
        self.assertEqual(decision.winner, "target")
        self.assertIn("target newer", decision.reason)

    def test_latest_wins_tie_goes_to_source(self):
        tied_target = dict(TARGET, updated_at=SOURCE["updated_at"])
        decision = resolve_conflict(SOURCE, tied_target, "latest_wins")
        self.assertEqual(decision.winner, "source")
        self.assertIn("tie", decision.reason)

    def test_latest_wins_missing_timestamps(self):
        no_ts_source = {"id": "1", "name": "x"}
        no_ts_target = {"id": "1", "name": "y"}
        both_missing = resolve_conflict(no_ts_source, no_ts_target, "latest_wins")
        self.assertEqual(both_missing.winner, "source")
        self.assertIn("fallback", both_missing.reason)
        source_missing = resolve_conflict(no_ts_source, TARGET, "latest_wins")
        self.assertEqual(source_missing.winner, "target")
        target_missing = resolve_conflict(SOURCE, no_ts_target, "latest_wins")
        self.assertEqual(target_missing.winner, "source")

    def test_latest_wins_custom_timestamp_field_and_epoch(self):
        source = {"id": "1", "modified": 2000}
        target = {"id": "1", "modified": 1000}
        decision = resolve_conflict(source, target, "latest_wins", "modified")
        self.assertEqual(decision.winner, "source")

    def test_unknown_strategy_raises(self):
        with self.assertRaises(ValueError):
            resolve_conflict(SOURCE, TARGET, "newest_wins")


class ParseTimestampTests(unittest.TestCase):
    def test_iso_variants(self):
        self.assertIsNotNone(parse_timestamp("2026-01-03T10:00:00"))
        self.assertIsNotNone(parse_timestamp("2026-01-03 10:00:00"))
        self.assertIsNotNone(parse_timestamp("2026-01-03"))
        self.assertIsNotNone(parse_timestamp("2026-01-03T10:00:00Z"))
        self.assertLess(
            parse_timestamp("2026-01-01T00:00:00Z"),
            parse_timestamp("2026-01-02T00:00:00Z"),
        )

    def test_epoch_and_invalid(self):
        self.assertEqual(parse_timestamp(1700000000), 1700000000.0)
        self.assertEqual(parse_timestamp("1700000000"), 1700000000.0)
        self.assertIsNone(parse_timestamp(None))
        self.assertIsNone(parse_timestamp(""))
        self.assertIsNone(parse_timestamp("not-a-date"))
        self.assertIsNone(parse_timestamp(True))


if __name__ == "__main__":
    unittest.main()
