import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from data_sync_tool import (
    ConflictStrategy,
    SyncEngine,
    append_sync_log,
    build_sync_log_entry,
    format_sync_report,
    load_records,
    sync_files,
)
from data_sync_tool.cli import main as cli_main

SOURCE = [
    {"id": "1", "name": "Alice", "city": "Hangzhou", "updated_at": "2026-01-03T10:00:00"},
    {"id": "2", "name": "Bob", "city": "Shanghai", "updated_at": "2026-01-01T10:00:00"},
    {"id": "3", "name": "Carol", "city": "Beijing", "updated_at": "2026-01-02T10:00:00"},
]
TARGET = [
    {"id": "1", "name": "Alice", "city": "Suzhou", "updated_at": "2026-01-01T10:00:00"},
    {"id": "2", "name": "Bob", "city": "Nanjing", "updated_at": "2026-01-05T10:00:00"},
    {"id": "4", "name": "Dave", "city": "Xian", "updated_at": "2026-01-01T10:00:00"},
]


def by_id(records):
    return {record["id"]: record for record in records}


class SyncEngineTests(unittest.TestCase):
    def test_source_wins_mirrors_source_and_reconciles(self):
        result = SyncEngine(strategy=ConflictStrategy.SOURCE_WINS).sync(SOURCE, TARGET)
        self.assertEqual(by_id(result.target_records), by_id(SOURCE))
        self.assertEqual(result.added_pks, ["3"])
        self.assertEqual(result.updated_pks, ["1", "2"])
        self.assertEqual(result.deleted_pks, ["4"])
        self.assertEqual(result.stats.conflicts, 2)
        self.assertEqual(result.stats.conflicts_source_won, 2)
        self.assertTrue(result.reconciliation.consistent)
        self.assertTrue(result.reconciliation.hashes_match)

    def test_latest_wins_keeps_newer_target_and_reports_mismatch(self):
        result = SyncEngine(strategy="latest_wins").sync(SOURCE, TARGET)
        final = by_id(result.target_records)
        self.assertEqual(final["1"]["city"], "Hangzhou")  # source newer
        self.assertEqual(final["2"]["city"], "Nanjing")  # target newer, kept
        self.assertEqual(result.updated_pks, ["1"])
        self.assertEqual(result.stats.conflicts_target_won, 1)
        self.assertFalse(result.reconciliation.consistent)
        self.assertEqual(result.reconciliation.mismatched, ["2"])
        self.assertEqual(result.reconciliation.missing_in_target, [])
        self.assertEqual(result.reconciliation.extra_in_target, [])

    def test_target_wins_keeps_all_target_versions(self):
        result = SyncEngine(strategy="target_wins").sync(SOURCE, TARGET)
        final = by_id(result.target_records)
        self.assertEqual(final["1"]["city"], "Suzhou")
        self.assertEqual(final["2"]["city"], "Nanjing")
        self.assertEqual(result.updated_pks, [])
        self.assertEqual(result.added_pks, ["3"])
        self.assertEqual(result.deleted_pks, ["4"])
        self.assertEqual(result.reconciliation.mismatched, ["1", "2"])

    def test_manual_records_pending_and_does_not_overwrite(self):
        result = SyncEngine(strategy="manual").sync(SOURCE, TARGET)
        final = by_id(result.target_records)
        self.assertEqual(final["1"]["city"], "Suzhou")
        self.assertEqual([c.pk for c in result.manual_pending], ["1", "2"])
        self.assertEqual(result.stats.conflicts_manual_pending, 2)
        self.assertEqual(result.manual_pending[0].source["city"], "Hangzhou")
        self.assertEqual(result.manual_pending[0].target["city"], "Suzhou")

    def test_delete_missing_false_keeps_extras(self):
        result = SyncEngine(strategy="source_wins", delete_missing=False).sync(
            SOURCE, TARGET
        )
        self.assertIn("4", by_id(result.target_records))
        self.assertEqual(result.deleted_pks, [])
        self.assertEqual(result.stats.skipped_deletes, 1)
        self.assertEqual(result.reconciliation.extra_in_target, ["4"])
        self.assertFalse(result.reconciliation.counts_match)

    def test_inputs_are_not_mutated(self):
        source_copy = json.loads(json.dumps(SOURCE))
        target_copy = json.loads(json.dumps(TARGET))
        SyncEngine(strategy="source_wins").sync(SOURCE, TARGET)
        self.assertEqual(SOURCE, source_copy)
        self.assertEqual(TARGET, target_copy)

    def test_sync_is_idempotent(self):
        engine = SyncEngine(strategy="source_wins")
        first = engine.sync(SOURCE, TARGET)
        second = engine.sync(SOURCE, first.target_records)
        self.assertEqual(second.stats.added, 0)
        self.assertEqual(second.stats.updated, 0)
        self.assertEqual(second.stats.deleted, 0)
        self.assertEqual(second.stats.unchanged, 3)

    def test_report_and_log_entry(self):
        result = SyncEngine(strategy="latest_wins").sync(SOURCE, TARGET)
        text = format_sync_report(result, sync_id="run-9")
        self.assertIn("sync_id=run-9 strategy=latest_wins", text)
        self.assertIn("added=1 updated=1 deleted=1", text)
        self.assertIn("conflict pk=2 winner=target", text)
        self.assertIn("consistent=false", text)
        entry = build_sync_log_entry(result, sync_id="run-9", timestamp_iso="2026-01-06T00:00:00Z")
        self.assertEqual(entry["sync_id"], "run-9")
        self.assertEqual(entry["stats"]["added"], 1)
        self.assertEqual(entry["reconciliation"]["mismatched"], ["2"])


class FileSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_json_sync_creates_missing_target(self):
        source_path = self.base / "source.json"
        target_path = self.base / "target.json"
        source_path.write_text(json.dumps(SOURCE), encoding="utf-8")
        result = sync_files(source_path, target_path)
        self.assertEqual(result.stats.added, 3)
        self.assertEqual(by_id(load_records(target_path)), by_id(SOURCE))

    def test_csv_sync_round_trip(self):
        source_path = self.base / "source.csv"
        target_path = self.base / "target.csv"
        source_path.write_text(
            "id,name,city,updated_at\n"
            "1,Alice,Hangzhou,2026-01-03T10:00:00\n"
            "3,Carol,Beijing,2026-01-02T10:00:00\n",
            encoding="utf-8",
        )
        target_path.write_text(
            "id,name,city,updated_at\n"
            "1,Alice,Suzhou,2026-01-01T10:00:00\n"
            "4,Dave,Xian,2026-01-01T10:00:00\n",
            encoding="utf-8",
        )
        result = sync_files(source_path, target_path)
        self.assertEqual(result.added_pks, ["3"])
        self.assertEqual(result.updated_pks, ["1"])
        self.assertEqual(result.deleted_pks, ["4"])
        final = by_id(load_records(target_path))
        self.assertEqual(final["1"]["city"], "Hangzhou")
        self.assertEqual(sorted(final), ["1", "3"])

    def test_output_path_and_cross_format(self):
        source_path = self.base / "source.json"
        target_path = self.base / "target.csv"
        output_path = self.base / "out.csv"
        source_path.write_text(json.dumps(SOURCE), encoding="utf-8")
        target_path.write_text(
            "id,name,city,updated_at\n1,Alice,Suzhou,2026-01-01T10:00:00\n",
            encoding="utf-8",
        )
        sync_files(source_path, target_path, output_path)
        self.assertEqual(sorted(by_id(load_records(output_path))), ["1", "2", "3"])
        # target file untouched because output went elsewhere
        self.assertEqual(sorted(by_id(load_records(target_path))), ["1"])

    def test_unsupported_extension_raises(self):
        bad = self.base / "data.txt"
        bad.write_text("id\n1\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            sync_files(bad, self.base / "target.json")

    def test_append_sync_log_writes_jsonl(self):
        log_path = self.base / "logs" / "sync.jsonl"
        result = SyncEngine(strategy="source_wins").sync(SOURCE, TARGET)
        append_sync_log(log_path, build_sync_log_entry(result, sync_id="a"))
        append_sync_log(log_path, build_sync_log_entry(result, sync_id="b"))
        lines = log_path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[0])["sync_id"], "a")
        self.assertEqual(json.loads(lines[1])["sync_id"], "b")

    def test_cli_sync(self):
        source_path = self.base / "source.json"
        target_path = self.base / "target.json"
        source_path.write_text(json.dumps(SOURCE), encoding="utf-8")
        target_path.write_text(json.dumps(TARGET), encoding="utf-8")
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = cli_main(
                [
                    "sync",
                    "--source", str(source_path),
                    "--target", str(target_path),
                    "--strategy", "latest_wins",
                    "--sync-id", "cli-1",
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn("sync_id=cli-1 strategy=latest_wins", stdout.getvalue())
        self.assertEqual(by_id(load_records(target_path))["2"]["city"], "Nanjing")


if __name__ == "__main__":
    unittest.main()
