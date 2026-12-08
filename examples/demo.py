"""Runnable demo for data-sync-tool.

Run from the repository root:

    PYTHONPATH=src python3 examples/demo.py

The output is deterministic (no timestamps, no machine-specific paths) and
is quoted verbatim in README.md.
"""

import json
import tempfile
from pathlib import Path

from data_sync_tool import (
    ConflictStrategy,
    SyncEngine,
    format_sync_report,
    load_records,
    sync_files_batched,
)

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


def main() -> None:
    print("=== incremental sync (latest_wins) ===")
    result = SyncEngine(strategy=ConflictStrategy.LATEST_WINS).sync(SOURCE, TARGET)
    print(format_sync_report(result, sync_id="demo-1"))
    print("target_after:")
    for record in result.target_records:
        print(json.dumps(record, ensure_ascii=False, sort_keys=True))

    print()
    print("=== same data with source_wins ===")
    result2 = SyncEngine(strategy=ConflictStrategy.SOURCE_WINS).sync(SOURCE, TARGET)
    print(format_sync_report(result2, sync_id="demo-2"))

    print()
    print("=== checkpoint resume ===")
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        source_path = base / "source.json"
        target_path = base / "target.json"
        checkpoint_path = base / "checkpoint.json"
        batch_source = [
            {"id": str(i), "name": f"item-{i}", "updated_at": "2026-01-01T00:00:00"}
            for i in range(1, 6)
        ]
        source_path.write_text(
            json.dumps(batch_source, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        target_path.write_text("[]", encoding="utf-8")

        first = sync_files_batched(
            source_path, target_path, checkpoint_path,
            batch_size=2, max_batches=1, sync_id="demo-batch",
        )
        print(
            f"first_run completed={str(first.completed).lower()} "
            f"batches_done={first.batches_done}/{first.total_batches} "
            f"resumed={str(first.resumed).lower()}"
        )
        second = sync_files_batched(
            source_path, target_path, checkpoint_path,
            batch_size=2, sync_id="demo-batch",
        )
        print(
            f"second_run completed={str(second.completed).lower()} "
            f"batches_done={second.batches_done}/{second.total_batches} "
            f"resumed={str(second.resumed).lower()}"
        )
        final = load_records(target_path)
        print(f"final_count={len(final)} final_ids={[r['id'] for r in final]}")
        print(
            "reconciliation_consistent="
            f"{str(second.result.reconciliation.consistent).lower()}"
        )


if __name__ == "__main__":
    main()
