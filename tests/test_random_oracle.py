"""Randomized tests checked against an independent brute-force reference.

The reference implementation below deliberately uses plain nested loops and
direct dict comparison instead of the package's hashing/indexing code, so a
bug in the package cannot silently reproduce itself in the oracle.
"""

import random
import unittest

from data_sync_tool import SyncEngine, build_reconciliation, compute_diff

TIMESTAMPS = [
    "2026-01-01T00:00:00",
    "2026-01-02T00:00:00",
    "2026-01-03T00:00:00",
]
NAMES = ["alpha", "beta", "gamma"]


def ref_normalize(record):
    return {key: str(value) for key, value in record.items()}


def ref_find(records, pk):
    for record in records:
        if str(record["id"]) == pk:
            return record
    return None


def ref_diff(source, target):
    added, updated, deleted, unchanged = set(), set(), set(), set()
    for record in source:
        pk = str(record["id"])
        match = ref_find(target, pk)
        if match is None:
            added.add(pk)
        elif ref_normalize(match) != ref_normalize(record):
            updated.add(pk)
        else:
            unchanged.add(pk)
    for record in target:
        pk = str(record["id"])
        if ref_find(source, pk) is None:
            deleted.add(pk)
    return added, updated, deleted, unchanged


def ref_final(source, target, strategy):
    """Brute-force final target as {pk: normalized record}, delete_missing=True."""
    final = {}
    for record in target:
        final[str(record["id"])] = ref_normalize(record)
    for record in source:
        pk = str(record["id"])
        existing = ref_find(target, pk)
        if existing is None:
            final[pk] = ref_normalize(record)
        elif ref_normalize(existing) != ref_normalize(record):
            if strategy == "source_wins":
                final[pk] = ref_normalize(record)
            elif strategy == "latest_wins":
                # All generated timestamps share one ISO format, so string
                # comparison matches chronological order; ties go to source.
                if record["updated_at"] >= existing["updated_at"]:
                    final[pk] = ref_normalize(record)
            elif strategy in ("target_wins", "manual"):
                pass  # keep target version
    source_pks = {str(record["id"]) for record in source}
    return {pk: rec for pk, rec in final.items() if pk in source_pks}


def random_dataset(rng, pool):
    chosen = rng.sample(pool, rng.randint(0, len(pool)))
    records = []
    for pk in chosen:
        records.append(
            {
                "id": pk,
                "name": rng.choice(NAMES),
                "qty": rng.randint(0, 3),
                "updated_at": rng.choice(TIMESTAMPS),
            }
        )
    return records


class RandomOracleTests(unittest.TestCase):
    POOL = [str(i) for i in range(1, 13)]

    def test_random_diff_matches_reference(self):
        for seed in range(40):
            rng = random.Random(seed)
            source = random_dataset(rng, self.POOL)
            target = random_dataset(rng, self.POOL)
            with self.subTest(seed=seed):
                diff = compute_diff(source, target)
                added, updated, deleted, unchanged = ref_diff(source, target)
                self.assertEqual(set(diff.added_pks), added)
                self.assertEqual(set(diff.updated_pks), updated)
                self.assertEqual(set(diff.deleted_pks), deleted)
                self.assertEqual(set(diff.unchanged_pks), unchanged)

    def test_random_sync_final_matches_reference_all_strategies(self):
        for seed in range(40):
            rng = random.Random(1000 + seed)
            source = random_dataset(rng, self.POOL)
            target = random_dataset(rng, self.POOL)
            for strategy in ("source_wins", "target_wins", "latest_wins", "manual"):
                with self.subTest(seed=seed, strategy=strategy):
                    result = SyncEngine(strategy=strategy).sync(source, target)
                    actual = {
                        str(r["id"]): ref_normalize(r) for r in result.target_records
                    }
                    self.assertEqual(actual, ref_final(source, target, strategy))
                    # Stats must agree with the reference classification.
                    added, updated, deleted, unchanged = ref_diff(source, target)
                    self.assertEqual(result.stats.added, len(added))
                    self.assertEqual(result.stats.deleted, len(deleted))
                    self.assertEqual(result.stats.unchanged, len(unchanged))
                    self.assertEqual(result.stats.conflicts, len(updated))
                    self.assertEqual(
                        result.stats.conflicts_source_won
                        + result.stats.conflicts_target_won
                        + result.stats.conflicts_manual_pending,
                        len(updated),
                    )

    def test_random_source_wins_reconciliation_is_consistent(self):
        for seed in range(25):
            rng = random.Random(2000 + seed)
            source = random_dataset(rng, self.POOL)
            target = random_dataset(rng, self.POOL)
            with self.subTest(seed=seed):
                result = SyncEngine(strategy="source_wins").sync(source, target)
                self.assertTrue(result.reconciliation.consistent)
                self.assertTrue(result.reconciliation.hashes_match)
                # A second sync must be a no-op.
                again = SyncEngine(strategy="source_wins").sync(
                    source, result.target_records
                )
                self.assertEqual(again.stats.added, 0)
                self.assertEqual(again.stats.updated, 0)
                self.assertEqual(again.stats.deleted, 0)

    def test_random_reconciliation_matches_reference(self):
        for seed in range(25):
            rng = random.Random(3000 + seed)
            source = random_dataset(rng, self.POOL)
            target = random_dataset(rng, self.POOL)
            with self.subTest(seed=seed):
                report = build_reconciliation(source, target)
                added, updated, deleted, _ = ref_diff(source, target)
                self.assertEqual(set(report.missing_in_target), added)
                self.assertEqual(set(report.extra_in_target), deleted)
                self.assertEqual(set(report.mismatched), updated)
                self.assertEqual(report.counts_match, len(source) == len(target))
                self.assertEqual(
                    report.consistent, not (added or updated or deleted)
                )


if __name__ == "__main__":
    unittest.main()
