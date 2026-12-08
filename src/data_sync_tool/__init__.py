"""data-sync-tool: incremental CSV/JSON sync with conflicts and checkpoints."""

from .checkpoint import CheckpointManager, CheckpointState
from .conflict import ConflictDecision, parse_timestamp, resolve_conflict
from .diff import compute_diff
from .models import (
    ConflictRecord,
    ConflictStrategy,
    DiffResult,
    ReconciliationReport,
    SyncResult,
    SyncStats,
    UpdatedPair,
    dataset_hash,
    index_by_pk,
    normalize_record,
    normalize_value,
    record_hash,
)
from .report import (
    append_sync_log,
    build_reconciliation,
    build_sync_log_entry,
    format_reconciliation,
    format_sync_report,
)
from .sync import (
    BatchSyncResult,
    SyncEngine,
    load_records,
    save_records,
    sync_files,
    sync_files_batched,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "BatchSyncResult",
    "CheckpointManager",
    "CheckpointState",
    "ConflictDecision",
    "ConflictRecord",
    "ConflictStrategy",
    "DiffResult",
    "ReconciliationReport",
    "SyncEngine",
    "SyncResult",
    "SyncStats",
    "UpdatedPair",
    "append_sync_log",
    "build_reconciliation",
    "build_sync_log_entry",
    "compute_diff",
    "dataset_hash",
    "format_reconciliation",
    "format_sync_report",
    "index_by_pk",
    "load_records",
    "normalize_record",
    "normalize_value",
    "parse_timestamp",
    "record_hash",
    "resolve_conflict",
    "save_records",
    "sync_files",
    "sync_files_batched",
]
