"""Command-line interface: ``data-sync-tool sync --source ... --target ...``."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from .models import ConflictStrategy
from .report import append_sync_log, build_sync_log_entry, format_sync_report
from .sync import sync_files, sync_files_batched


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="data-sync-tool",
        description="Incrementally sync CSV/JSON datasets with conflict "
        "strategies, reconciliation reports and resumable checkpoints.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    sync = subparsers.add_parser("sync", help="sync a target file from a source file")
    sync.add_argument("--source", required=True, help="source .csv/.json file")
    sync.add_argument("--target", required=True, help="target .csv/.json file")
    sync.add_argument("--output", default=None, help="write result here instead of --target")
    sync.add_argument("--pk", default="id", help="primary key field (default: id)")
    sync.add_argument(
        "--updated-at", default="updated_at", help="timestamp field for latest_wins"
    )
    sync.add_argument(
        "--strategy",
        default=ConflictStrategy.SOURCE_WINS.value,
        choices=[member.value for member in ConflictStrategy],
        help="conflict strategy (default: source_wins)",
    )
    sync.add_argument(
        "--no-delete",
        action="store_true",
        help="keep target records that are absent from the source",
    )
    sync.add_argument("--sync-id", default="sync-1", help="identifier recorded in the log")
    sync.add_argument("--log", default=None, help="append a JSONL entry to this log file")
    sync.add_argument(
        "--checkpoint",
        default=None,
        help="checkpoint file; enables resumable batched sync",
    )
    sync.add_argument("--batch-size", type=int, default=100, help="records per batch")
    sync.add_argument(
        "--max-batches",
        type=int,
        default=None,
        help="process at most this many batches in this call (then resume later)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command != "sync":
        return 2
    try:
        if args.checkpoint:
            batch = sync_files_batched(
                args.source,
                args.target,
                args.checkpoint,
                pk_field=args.pk,
                updated_at_field=args.updated_at,
                strategy=args.strategy,
                delete_missing=not args.no_delete,
                batch_size=args.batch_size,
                max_batches=args.max_batches,
                sync_id=args.sync_id,
                output_path=args.output,
            )
            print(
                f"completed={str(batch.completed).lower()} "
                f"batches_done={batch.batches_done}/{batch.total_batches} "
                f"resumed={str(batch.resumed).lower()}"
            )
            result = batch.result
            if result is None:
                print("sync not finished; run again to resume from the checkpoint")
                return 0
        else:
            result = sync_files(
                args.source,
                args.target,
                args.output,
                pk_field=args.pk,
                updated_at_field=args.updated_at,
                strategy=args.strategy,
                delete_missing=not args.no_delete,
            )
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_sync_report(result, sync_id=args.sync_id))
    if args.log:
        entry = build_sync_log_entry(
            result,
            sync_id=args.sync_id,
            timestamp_iso=datetime.now(timezone.utc).isoformat(),
        )
        append_sync_log(args.log, entry)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
