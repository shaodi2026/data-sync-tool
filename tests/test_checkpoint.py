import json
import tempfile
import unittest
from pathlib import Path

from data_sync_tool import (
    CheckpointManager,
    SyncEngine,
    load_records,
    sync_files_batched,
)

SOURCE = [
    {"id": str(i), "name": f"item-{i}", "updated_at": "2026-01-02T00:00:00"}
    for i in range(1, 8)
]
TARGET = [
    {"id": "1", "name": "old-1", "updated_at": "2026-01-01T00:00:00"},
    {"id": "9", "name": "extra", "updated_at": "2026-01-01T00:00:00"},
]


class BatchedSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.source_path = self.base / "source.json"
        self.target_path = self.base / "target.json"
        self.checkpoint_path = self.base / "checkpoint.json"
        self.source_path.write_text(json.dumps(SOURCE), encoding="utf-8")
        self.target_path.write_text(json.dumps(TARGET), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_interrupt_then_resume_matches_one_shot(self):
        first = sync_files_batched(
            self.source_path, self.target_path, self.checkpoint_path,
            batch_size=2, max_batches=2, sync_id="run-1",
        )
        self.assertFalse(first.completed)
        self.assertEqual(first.total_batches, 4)  # 7 records / batch of 2
        self.assertEqual(first.completed_batches, [0, 1])
        self.assertIsNone(first.result)
        # target file not finalized yet
        self.assertEqual(
            {r["id"] for r in load_records(self.target_path)}, {"1", "9"}
        )

        state = CheckpointManager(self.checkpoint_path).load()
        self.assertIsNotNone(state)
        self.assertEqual(state.status, "in_progress")
        self.assertEqual(state.completed_batches, [0, 1])
        self.assertEqual(state.remaining_batches(), [2, 3])
        work_file = self.base / "checkpoint.json.work.json"
        self.assertTrue(work_file.exists())

        second = sync_files_batched(
            self.source_path, self.target_path, self.checkpoint_path,
            batch_size=2, sync_id="run-1",
        )
        self.assertTrue(second.completed)
        self.assertTrue(second.resumed)
        self.assertFalse(second.restarted_due_to_source_change)
        self.assertEqual(second.completed_batches, [0, 1, 2, 3])
        self.assertFalse(work_file.exists())

        expected = SyncEngine(strategy="source_wins").sync(SOURCE, TARGET)
        self.assertEqual(
            {r["id"]: r for r in load_records(self.target_path)},
            {r["id"]: r for r in expected.target_records},
        )
        self.assertEqual(second.result.stats.to_dict(), expected.stats.to_dict())
        self.assertTrue(second.result.reconciliation.consistent)

        final_state = CheckpointManager(self.checkpoint_path).load()
        self.assertEqual(final_state.status, "completed")

    def test_multiple_interruptions_resume_progressively(self):
        done_counts = []
        for _ in range(4):
            outcome = sync_files_batched(
                self.source_path, self.target_path, self.checkpoint_path,
                batch_size=2, max_batches=1, sync_id="run-2",
            )
            done_counts.append(outcome.batches_done)
        self.assertEqual(done_counts, [1, 2, 3, 4])
        self.assertTrue(outcome.completed)
        self.assertEqual(
            {r["id"] for r in load_records(self.target_path)},
            {str(i) for i in range(1, 8)},
        )

    def test_source_change_restarts_run(self):
        sync_files_batched(
            self.source_path, self.target_path, self.checkpoint_path,
            batch_size=2, max_batches=1, sync_id="run-3",
        )
        changed_source = [dict(r, name="changed") if r["id"] == "5" else r for r in SOURCE]
        self.source_path.write_text(json.dumps(changed_source), encoding="utf-8")
        outcome = sync_files_batched(
            self.source_path, self.target_path, self.checkpoint_path,
            batch_size=2, sync_id="run-3",
        )
        self.assertTrue(outcome.completed)
        self.assertTrue(outcome.restarted_due_to_source_change)
        self.assertFalse(outcome.resumed)
        final = {r["id"]: r for r in load_records(self.target_path)}
        self.assertEqual(final["5"]["name"], "changed")

    def test_rerun_after_completion_starts_fresh_and_stays_correct(self):
        first = sync_files_batched(
            self.source_path, self.target_path, self.checkpoint_path,
            batch_size=3, sync_id="run-4",
        )
        self.assertTrue(first.completed)
        again = sync_files_batched(
            self.source_path, self.target_path, self.checkpoint_path,
            batch_size=3, sync_id="run-4",
        )
        self.assertTrue(again.completed)
        self.assertFalse(again.resumed)
        self.assertEqual(again.result.stats.added, 0)
        self.assertEqual(again.result.stats.updated, 0)
        self.assertEqual(again.result.stats.deleted, 0)
        self.assertTrue(again.result.reconciliation.consistent)

    def test_empty_source_deletes_everything(self):
        self.source_path.write_text("[]", encoding="utf-8")
        outcome = sync_files_batched(
            self.source_path, self.target_path, self.checkpoint_path,
            batch_size=2, sync_id="run-5",
        )
        self.assertTrue(outcome.completed)
        self.assertEqual(outcome.total_batches, 0)
        self.assertEqual(load_records(self.target_path), [])
        self.assertEqual(outcome.result.stats.deleted, 2)

    def test_invalid_batch_arguments_raise(self):
        with self.assertRaises(ValueError):
            sync_files_batched(
                self.source_path, self.target_path, self.checkpoint_path,
                batch_size=0,
            )
        with self.assertRaises(ValueError):
            sync_files_batched(
                self.source_path, self.target_path, self.checkpoint_path,
                max_batches=0,
            )

    def test_missing_work_file_blocks_resume(self):
        sync_files_batched(
            self.source_path, self.target_path, self.checkpoint_path,
            batch_size=2, max_batches=1, sync_id="run-6",
        )
        (self.base / "checkpoint.json.work.json").unlink()
        with self.assertRaises(RuntimeError):
            sync_files_batched(
                self.source_path, self.target_path, self.checkpoint_path,
                batch_size=2, sync_id="run-6",
            )

    def test_checkpoint_state_round_trip(self):
        manager = CheckpointManager(self.checkpoint_path)
        self.assertIsNone(manager.load())
        sync_files_batched(
            self.source_path, self.target_path, self.checkpoint_path,
            batch_size=2, max_batches=1, sync_id="run-7",
        )
        state = manager.load()
        self.assertEqual(state.sync_id, "run-7")
        self.assertEqual(state.batch_size, 2)
        self.assertTrue(state.source_hash)
        # the conflict on id=1 (old-1 -> item-1) was recorded in batch 0
        self.assertEqual([c["pk"] for c in state.conflicts], ["1"])
        manager.clear()
        self.assertIsNone(manager.load())


if __name__ == "__main__":
    unittest.main()
