"""Sync engine: in-memory sync, file sync, and resumable batched file sync."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .checkpoint import CheckpointManager, CheckpointState
from .conflict import resolve_conflict
from .diff import compute_diff
from .models import (
    ConflictRecord,
    ConflictStrategy,
    Record,
    SyncResult,
    SyncStats,
    dataset_hash,
    index_by_pk,
    pk_str,
    record_hash,
)
from .report import build_reconciliation


# ---------------------------------------------------------------------------
# File IO
# ---------------------------------------------------------------------------

def load_records(path: str | Path) -> list[Record]:
    """Load records from a ``.json`` or ``.csv`` file.

    JSON files must contain a list of objects (or an object with a
    ``"records"`` list). CSV files must have a header row; every value is
    read as a string.
    """
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    if suffix == ".json":
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("records"), list):
            data = data["records"]
        if not isinstance(data, list) or not all(
            isinstance(item, dict) for item in data
        ):
            raise ValueError(f"{file_path}: JSON data must be a list of objects")
        return [dict(item) for item in data]
    if suffix == ".csv":
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                return []
            rows: list[Record] = []
            for row in reader:
                if None in row:
                    raise ValueError(
                        f"{file_path}: CSV row has more fields than the header"
                    )
                rows.append({key: (value or "") for key, value in row.items()})
            return rows
    raise ValueError(
        f"unsupported data format {suffix!r} for {file_path}; expected .json or .csv"
    )


def save_records(
    path: str | Path,
    records: list[Record],
    pk_field: str = "id",
    fieldnames: list[str] | None = None,
) -> None:
    """Save records to a ``.json`` or ``.csv`` file, sorted by primary key."""
    file_path = Path(path)
    suffix = file_path.suffix.lower()
    ordered = sorted(records, key=lambda record: pk_str(record, pk_field)) if records else []
    if file_path.parent and str(file_path.parent) not in ("", "."):
        file_path.parent.mkdir(parents=True, exist_ok=True)
    if suffix == ".json":
        file_path.write_text(
            json.dumps(ordered, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        return
    if suffix == ".csv":
        columns = list(fieldnames) if fieldnames else []
        for record in ordered:
            for key in record:
                if key not in columns:
                    columns.append(key)
        if not columns:
            columns = [pk_field]
        with file_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
            writer.writeheader()
            for record in ordered:
                writer.writerow({key: record.get(key, "") for key in columns})
        return
    raise ValueError(
        f"unsupported data format {suffix!r} for {file_path}; expected .json or .csv"
    )


# ---------------------------------------------------------------------------
# In-memory sync engine
# ---------------------------------------------------------------------------

class SyncEngine:
    """Incrementally sync a target dataset so it follows a source dataset."""

    def __init__(
        self,
        pk_field: str = "id",
        updated_at_field: str = "updated_at",
        strategy: ConflictStrategy | str = ConflictStrategy.SOURCE_WINS,
        delete_missing: bool = True,
    ) -> None:
        self.pk_field = pk_field
        self.updated_at_field = updated_at_field
        self.strategy = ConflictStrategy.from_str(strategy)
        self.delete_missing = delete_missing

    def sync(self, source: list[Record], target: list[Record]) -> SyncResult:
        """Return the synced target plus stats, conflicts and reconciliation.

        Added records are copied in. Records present on both sides with
        different content are conflicts, resolved by the configured
        strategy. Target-only records are deleted unless
        ``delete_missing`` is false. The input lists are not mutated.
        """
        diff = compute_diff(source, target, self.pk_field)
        new_index: dict[str, Record] = {
            key: dict(record)
            for key, record in index_by_pk(target, self.pk_field).items()
        }

        added_pks: list[str] = []
        for record in diff.added:
            key = pk_str(record, self.pk_field)
            new_index[key] = dict(record)
            added_pks.append(key)

        conflicts: list[ConflictRecord] = []
        manual_pending: list[ConflictRecord] = []
        updated_pks: list[str] = []
        for pair in diff.updated:
            decision = resolve_conflict(
                pair.source, pair.target, self.strategy, self.updated_at_field
            )
            conflict = ConflictRecord(
                pk=pair.pk,
                source=dict(pair.source),
                target=dict(pair.target),
                strategy=self.strategy.value,
                winner=decision.winner,
                reason=decision.reason,
            )
            conflicts.append(conflict)
            if decision.winner == "source":
                new_index[pair.pk] = dict(pair.source)
                updated_pks.append(pair.pk)
            elif decision.winner == "manual":
                manual_pending.append(conflict)
            # winner == "target": keep the target record as-is.

        deleted_pks: list[str] = []
        skipped_deletes = 0
        for record in diff.deleted:
            key = pk_str(record, self.pk_field)
            if self.delete_missing:
                new_index.pop(key, None)
                deleted_pks.append(key)
            else:
                skipped_deletes += 1

        target_records = [new_index[key] for key in sorted(new_index)]
        stats = SyncStats(
            source_count=len(source),
            target_before_count=len(target),
            target_after_count=len(target_records),
            added=len(added_pks),
            updated=len(updated_pks),
            deleted=len(deleted_pks),
            unchanged=len(diff.unchanged),
            conflicts=len(conflicts),
            conflicts_source_won=sum(1 for c in conflicts if c.winner == "source"),
            conflicts_target_won=sum(1 for c in conflicts if c.winner == "target"),
            conflicts_manual_pending=len(manual_pending),
            skipped_deletes=skipped_deletes,
        )
        reconciliation = build_reconciliation(source, target_records, self.pk_field)
        return SyncResult(
            target_records=target_records,
            stats=stats,
            diff=diff,
            conflicts=conflicts,
            manual_pending=manual_pending,
            reconciliation=reconciliation,
            strategy=self.strategy.value,
            pk_field=self.pk_field,
            added_pks=added_pks,
            updated_pks=updated_pks,
            deleted_pks=deleted_pks,
            unchanged_pks=diff.unchanged_pks,
        )


def sync_files(
    source_path: str | Path,
    target_path: str | Path,
    output_path: str | Path | None = None,
    *,
    pk_field: str = "id",
    updated_at_field: str = "updated_at",
    strategy: ConflictStrategy | str = ConflictStrategy.SOURCE_WINS,
    delete_missing: bool = True,
) -> SyncResult:
    """Sync a target file from a source file in one pass.

    A missing target file is treated as an empty dataset and created. The
    result is written to ``output_path`` if given, else back to
    ``target_path`` (in that file's format).
    """
    source = load_records(source_path)
    target_file = Path(target_path)
    target = load_records(target_file) if target_file.exists() else []
    engine = SyncEngine(
        pk_field=pk_field,
        updated_at_field=updated_at_field,
        strategy=strategy,
        delete_missing=delete_missing,
    )
    result = engine.sync(source, target)
    save_records(output_path or target_path, result.target_records, pk_field)
    return result


# ---------------------------------------------------------------------------
# Resumable batched file sync
# ---------------------------------------------------------------------------

@dataclass
class BatchSyncResult:
    completed: bool
    sync_id: str
    total_batches: int
    completed_batches: list[int]
    resumed: bool
    restarted_due_to_source_change: bool
    result: SyncResult | None
    checkpoint_path: str

    @property
    def batches_done(self) -> int:
        return len(self.completed_batches)


def _save_work_file(work_path: Path, original_target: list[Record], current: list[Record]) -> None:
    payload = {"original_target": original_target, "current": current}
    work_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _load_work_file(work_path: Path) -> tuple[list[Record], list[Record]]:
    data = json.loads(work_path.read_text(encoding="utf-8"))
    return list(data["original_target"]), list(data["current"])


def sync_files_batched(
    source_path: str | Path,
    target_path: str | Path,
    checkpoint_path: str | Path,
    *,
    pk_field: str = "id",
    updated_at_field: str = "updated_at",
    strategy: ConflictStrategy | str = ConflictStrategy.SOURCE_WINS,
    delete_missing: bool = True,
    batch_size: int = 100,
    max_batches: int | None = None,
    sync_id: str = "sync-1",
    work_path: str | Path | None = None,
    output_path: str | Path | None = None,
) -> BatchSyncResult:
    """Sync files in batches, persisting a checkpoint after every batch.

    The source (sorted by primary key) is split into batches of
    ``batch_size``. After each batch, the intermediate target snapshot and
    the checkpoint (completed batch indexes) are written to disk, so an
    interrupted run can resume exactly where it stopped: call this function
    again with the same arguments and completed batches are skipped.

    ``max_batches`` limits how many batches one call processes; it exists
    so callers (and tests) can stop a run at a batch boundary and resume
    later. When all batches are done, deletions are applied, the final
    target file is written, and the checkpoint is marked ``completed``.
    A later call with a completed checkpoint starts a fresh run. If the
    source data changed since the checkpoint was written, the run restarts
    from scratch and ``restarted_due_to_source_change`` is set.
    """
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    if max_batches is not None and max_batches < 1:
        raise ValueError("max_batches must be at least 1 when given")
    resolved_strategy = ConflictStrategy.from_str(strategy)

    source = load_records(source_path)
    sorted_source = sorted(source, key=lambda record: pk_str(record, pk_field))
    batches = [
        sorted_source[start : start + batch_size]
        for start in range(0, len(sorted_source), batch_size)
    ]
    total_batches = len(batches)
    source_hash = dataset_hash(source, pk_field)

    checkpoint_file = Path(checkpoint_path)
    work_file = (
        Path(work_path)
        if work_path is not None
        else checkpoint_file.with_name(checkpoint_file.name + ".work.json")
    )
    manager = CheckpointManager(checkpoint_file)
    state = manager.load()

    resumed = False
    restarted = False
    can_resume = (
        state is not None
        and state.status == "in_progress"
        and state.sync_id == sync_id
        and state.batch_size == batch_size
        and state.total_batches == total_batches
    )
    if can_resume and state is not None and state.source_hash != source_hash:
        can_resume = False
        restarted = True

    if can_resume and state is not None:
        if not work_file.exists():
            raise RuntimeError(
                f"checkpoint {checkpoint_file} exists but its work file "
                f"{work_file} is missing; cannot resume safely"
            )
        original_target, current = _load_work_file(work_file)
        resumed = True
    else:
        target_file = Path(target_path)
        original_target = load_records(target_file) if target_file.exists() else []
        current = [dict(record) for record in original_target]
        state = CheckpointState(
            sync_id=sync_id,
            source_hash=source_hash,
            batch_size=batch_size,
            total_batches=total_batches,
        )
        _save_work_file(work_file, original_target, current)
        manager.save(state)

    current_index: dict[str, Record] = {
        key: dict(record) for key, record in index_by_pk(current, pk_field).items()
    }

    batches_this_call = 0
    for batch_index, batch in enumerate(batches):
        if batch_index in state.completed_batches:
            continue
        if max_batches is not None and batches_this_call >= max_batches:
            break
        for record in batch:
            key = pk_str(record, pk_field)
            existing = current_index.get(key)
            if existing is None:
                current_index[key] = dict(record)
            elif record_hash(existing) != record_hash(record):
                decision = resolve_conflict(
                    record, existing, resolved_strategy, updated_at_field
                )
                state.conflicts.append(
                    {
                        "pk": key,
                        "batch": batch_index,
                        "winner": decision.winner,
                        "reason": decision.reason,
                    }
                )
                if decision.winner == "source":
                    current_index[key] = dict(record)
        state.mark_batch(batch_index)
        batches_this_call += 1
        current = [current_index[key] for key in sorted(current_index)]
        _save_work_file(work_file, original_target, current)
        manager.save(state)

    if len(state.completed_batches) < total_batches:
        return BatchSyncResult(
            completed=False,
            sync_id=sync_id,
            total_batches=total_batches,
            completed_batches=list(state.completed_batches),
            resumed=resumed,
            restarted_due_to_source_change=restarted,
            result=None,
            checkpoint_path=str(checkpoint_file),
        )

    # All batches applied: finalize deletions and write the target file.
    source_index = index_by_pk(source, pk_field)
    if delete_missing:
        for key in [k for k in current_index if k not in source_index]:
            del current_index[key]
    final_records = [current_index[key] for key in sorted(current_index)]

    engine = SyncEngine(
        pk_field=pk_field,
        updated_at_field=updated_at_field,
        strategy=resolved_strategy,
        delete_missing=delete_missing,
    )
    result = engine.sync(source, original_target)
    # Internal consistency guard: batched application must match one-shot sync.
    batched_hashes = {pk_str(r, pk_field): record_hash(r) for r in final_records}
    oneshot_hashes = {pk_str(r, pk_field): record_hash(r) for r in result.target_records}
    if batched_hashes != oneshot_hashes:
        raise RuntimeError("batched sync result diverged from one-shot sync result")

    save_records(output_path or target_path, final_records, pk_field)
    state.status = "completed"
    manager.save(state)
    if work_file.exists():
        work_file.unlink()
    return BatchSyncResult(
        completed=True,
        sync_id=sync_id,
        total_batches=total_batches,
        completed_batches=list(state.completed_batches),
        resumed=resumed,
        restarted_due_to_source_change=restarted,
        result=result,
        checkpoint_path=str(checkpoint_file),
    )
