"""Core data models and hashing helpers for data-sync-tool.

Records are plain ``dict`` objects. Two records are considered equal when
their normalized forms are equal: every value is converted to a canonical
string (``None`` -> ``""``, booleans -> ``"true"``/``"false"``, integral
floats -> integer strings, everything else -> ``str(value)``). This makes a
CSV row (all strings) comparable with a JSON object (typed values) so the
same logical record hashes identically across formats.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Iterable

Record = dict[str, Any]


class ConflictStrategy(str, Enum):
    """How to resolve a record that exists on both sides with different content."""

    SOURCE_WINS = "source_wins"
    TARGET_WINS = "target_wins"
    LATEST_WINS = "latest_wins"
    MANUAL = "manual"

    @classmethod
    def from_str(cls, value: "ConflictStrategy | str") -> "ConflictStrategy":
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value))
        except ValueError:
            options = ", ".join(member.value for member in cls)
            raise ValueError(
                f"unknown conflict strategy {value!r}; expected one of: {options}"
            ) from None


def normalize_value(value: Any) -> str:
    """Convert a single field value to its canonical string form."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)
    return str(value)


def normalize_record(record: Record) -> dict[str, str]:
    """Return the canonical string form of a record (keys as strings)."""
    return {str(key): normalize_value(value) for key, value in record.items()}


def record_hash(record: Record, exclude_fields: Iterable[str] = ()) -> str:
    """SHA-256 of the canonical JSON form of a record."""
    excluded = set(exclude_fields)
    normalized = {
        key: value
        for key, value in normalize_record(record).items()
        if key not in excluded
    }
    payload = json.dumps(
        normalized, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def pk_str(record: Record, pk_field: str = "id") -> str:
    """Return the normalized primary-key string of a record, validating it."""
    if not isinstance(record, dict):
        raise ValueError(f"record must be an object/dict, got {type(record).__name__}")
    if pk_field not in record:
        raise ValueError(f"record is missing primary key field {pk_field!r}: {record!r}")
    key = normalize_value(record[pk_field])
    if key == "":
        raise ValueError(f"record has an empty primary key {pk_field!r}: {record!r}")
    return key


def index_by_pk(records: Iterable[Record], pk_field: str = "id") -> dict[str, Record]:
    """Index records by normalized primary key; duplicates are an error."""
    index: dict[str, Record] = {}
    for record in records:
        key = pk_str(record, pk_field)
        if key in index:
            raise ValueError(f"duplicate primary key {key!r} for field {pk_field!r}")
        index[key] = record
    return index


def dataset_hash(records: Iterable[Record], pk_field: str = "id") -> str:
    """SHA-256 over the sorted ``(pk, record_hash)`` pairs of a dataset."""
    index = index_by_pk(records, pk_field)
    pairs = [[key, record_hash(index[key])] for key in sorted(index)]
    payload = json.dumps(pairs, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class UpdatedPair:
    """A primary key present on both sides whose content differs."""

    pk: str
    source: Record
    target: Record


@dataclass
class DiffResult:
    """Incremental difference between a source and a target dataset."""

    pk_field: str
    added: list[Record] = field(default_factory=list)
    updated: list[UpdatedPair] = field(default_factory=list)
    deleted: list[Record] = field(default_factory=list)
    unchanged: list[Record] = field(default_factory=list)

    @property
    def added_pks(self) -> list[str]:
        return [pk_str(record, self.pk_field) for record in self.added]

    @property
    def updated_pks(self) -> list[str]:
        return [pair.pk for pair in self.updated]

    @property
    def deleted_pks(self) -> list[str]:
        return [pk_str(record, self.pk_field) for record in self.deleted]

    @property
    def unchanged_pks(self) -> list[str]:
        return [pk_str(record, self.pk_field) for record in self.unchanged]


@dataclass
class ConflictRecord:
    """One content conflict and how the configured strategy resolved it."""

    pk: str
    source: Record
    target: Record
    strategy: str
    winner: str  # "source", "target" or "manual"
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "pk": self.pk,
            "strategy": self.strategy,
            "winner": self.winner,
            "reason": self.reason,
            "source": self.source,
            "target": self.target,
        }


@dataclass
class SyncStats:
    source_count: int = 0
    target_before_count: int = 0
    target_after_count: int = 0
    added: int = 0
    updated: int = 0
    deleted: int = 0
    unchanged: int = 0
    conflicts: int = 0
    conflicts_source_won: int = 0
    conflicts_target_won: int = 0
    conflicts_manual_pending: int = 0
    skipped_deletes: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "source_count": self.source_count,
            "target_before_count": self.target_before_count,
            "target_after_count": self.target_after_count,
            "added": self.added,
            "updated": self.updated,
            "deleted": self.deleted,
            "unchanged": self.unchanged,
            "conflicts": self.conflicts,
            "conflicts_source_won": self.conflicts_source_won,
            "conflicts_target_won": self.conflicts_target_won,
            "conflicts_manual_pending": self.conflicts_manual_pending,
            "skipped_deletes": self.skipped_deletes,
        }


@dataclass
class ReconciliationReport:
    """Post-sync consistency check between source and target datasets."""

    source_count: int
    target_count: int
    counts_match: bool
    source_hash: str
    target_hash: str
    hashes_match: bool
    missing_in_target: list[str] = field(default_factory=list)
    extra_in_target: list[str] = field(default_factory=list)
    mismatched: list[str] = field(default_factory=list)

    @property
    def consistent(self) -> bool:
        return (
            self.counts_match
            and self.hashes_match
            and not self.missing_in_target
            and not self.extra_in_target
            and not self.mismatched
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_count": self.source_count,
            "target_count": self.target_count,
            "counts_match": self.counts_match,
            "source_hash": self.source_hash,
            "target_hash": self.target_hash,
            "hashes_match": self.hashes_match,
            "missing_in_target": list(self.missing_in_target),
            "extra_in_target": list(self.extra_in_target),
            "mismatched": list(self.mismatched),
            "consistent": self.consistent,
        }


@dataclass
class SyncResult:
    """Full outcome of one sync run."""

    target_records: list[Record]
    stats: SyncStats
    diff: DiffResult
    conflicts: list[ConflictRecord]
    manual_pending: list[ConflictRecord]
    reconciliation: ReconciliationReport
    strategy: str
    pk_field: str
    added_pks: list[str] = field(default_factory=list)
    updated_pks: list[str] = field(default_factory=list)
    deleted_pks: list[str] = field(default_factory=list)
    unchanged_pks: list[str] = field(default_factory=list)

    def summary_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "pk_field": self.pk_field,
            "stats": self.stats.to_dict(),
            "added_pks": list(self.added_pks),
            "updated_pks": list(self.updated_pks),
            "deleted_pks": list(self.deleted_pks),
            "unchanged_pks": list(self.unchanged_pks),
            "conflicts": [
                {"pk": c.pk, "winner": c.winner, "reason": c.reason}
                for c in self.conflicts
            ],
            "manual_pending_pks": [c.pk for c in self.manual_pending],
            "reconciliation": self.reconciliation.to_dict(),
        }
