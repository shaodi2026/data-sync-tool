"""Sync logs and reconciliation reports."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import (
    ReconciliationReport,
    Record,
    SyncResult,
    dataset_hash,
    index_by_pk,
    record_hash,
)

_MAX_LISTED_PKS = 20


def build_reconciliation(
    source: list[Record],
    target: list[Record],
    pk_field: str = "id",
) -> ReconciliationReport:
    """Check whether ``target`` faithfully mirrors ``source``.

    Compares record counts, the whole-dataset hash, and per-key content:
    keys missing from the target, extra keys in the target, and keys whose
    content hash differs are all reported explicitly.
    """
    source_index = index_by_pk(source, pk_field)
    target_index = index_by_pk(target, pk_field)
    source_keys = set(source_index)
    target_keys = set(target_index)
    missing = sorted(source_keys - target_keys)
    extra = sorted(target_keys - source_keys)
    mismatched = sorted(
        key
        for key in source_keys & target_keys
        if record_hash(source_index[key]) != record_hash(target_index[key])
    )
    source_hash = dataset_hash(source, pk_field)
    target_hash = dataset_hash(target, pk_field)
    return ReconciliationReport(
        source_count=len(source),
        target_count=len(target),
        counts_match=len(source) == len(target),
        source_hash=source_hash,
        target_hash=target_hash,
        hashes_match=source_hash == target_hash,
        missing_in_target=missing,
        extra_in_target=extra,
        mismatched=mismatched,
    )


def _bool_text(value: bool) -> str:
    return "true" if value else "false"


def _pk_list_text(pks: list[str]) -> str:
    shown = pks[:_MAX_LISTED_PKS]
    text = json.dumps(shown, ensure_ascii=False)
    if len(pks) > _MAX_LISTED_PKS:
        text += f" (+{len(pks) - _MAX_LISTED_PKS} more)"
    return text


def format_reconciliation(report: ReconciliationReport) -> str:
    """Render a reconciliation report as deterministic plain text."""
    lines = [
        "reconciliation:",
        f"  source_count={report.source_count} target_count={report.target_count} "
        f"counts_match={_bool_text(report.counts_match)}",
        f"  hashes_match={_bool_text(report.hashes_match)}",
        f"  missing_in_target={_pk_list_text(report.missing_in_target)}",
        f"  extra_in_target={_pk_list_text(report.extra_in_target)}",
        f"  mismatched={_pk_list_text(report.mismatched)}",
        f"  consistent={_bool_text(report.consistent)}",
    ]
    return "\n".join(lines)


def format_sync_report(result: SyncResult, sync_id: str = "sync-1") -> str:
    """Render the human-readable summary of one sync run.

    The output contains no timestamps or machine-specific paths, so it can
    be diffed and quoted verbatim in documentation.
    """
    stats = result.stats
    lines = [
        f"sync_id={sync_id} strategy={result.strategy}",
        f"source_count={stats.source_count} target_before={stats.target_before_count} "
        f"target_after={stats.target_after_count}",
        f"added={stats.added} updated={stats.updated} deleted={stats.deleted} "
        f"unchanged={stats.unchanged} conflicts={stats.conflicts} "
        f"source_won={stats.conflicts_source_won} "
        f"target_won={stats.conflicts_target_won} "
        f"manual_pending={stats.conflicts_manual_pending}",
        f"added_pks={_pk_list_text(result.added_pks)}",
        f"updated_pks={_pk_list_text(result.updated_pks)}",
        f"deleted_pks={_pk_list_text(result.deleted_pks)}",
    ]
    for conflict in result.conflicts:
        lines.append(
            f"conflict pk={conflict.pk} winner={conflict.winner} "
            f"reason={conflict.reason}"
        )
    lines.append(format_reconciliation(result.reconciliation))
    return "\n".join(lines)


def build_sync_log_entry(
    result: SyncResult,
    sync_id: str = "sync-1",
    timestamp_iso: str | None = None,
) -> dict[str, Any]:
    """Build one JSON-serializable sync-log entry for a completed run."""
    entry = result.summary_dict()
    entry["sync_id"] = sync_id
    if timestamp_iso is not None:
        entry["timestamp"] = timestamp_iso
    return entry


def append_sync_log(path: str | Path, entry: dict[str, Any]) -> None:
    """Append one entry as a JSON line to the sync log file (created if needed)."""
    log_path = Path(path)
    if log_path.parent and str(log_path.parent) not in ("", "."):
        log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
