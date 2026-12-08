"""Incremental diff: classify records by primary key and content hash."""

from __future__ import annotations

from .models import DiffResult, Record, UpdatedPair, index_by_pk, record_hash


def compute_diff(
    source: list[Record],
    target: list[Record],
    pk_field: str = "id",
) -> DiffResult:
    """Compare ``source`` against ``target`` by primary key.

    - ``added``: primary key only in source.
    - ``updated``: primary key on both sides but the content hash differs.
    - ``deleted``: primary key only in target.
    - ``unchanged``: primary key on both sides with identical content hash.

    All lists are sorted by the normalized primary-key string so results are
    deterministic. Duplicate or missing primary keys raise ``ValueError``.
    """
    source_index = index_by_pk(source, pk_field)
    target_index = index_by_pk(target, pk_field)

    added: list[Record] = []
    updated: list[UpdatedPair] = []
    unchanged: list[Record] = []
    deleted: list[Record] = []

    for key in sorted(source_index):
        source_record = source_index[key]
        target_record = target_index.get(key)
        if target_record is None:
            added.append(source_record)
        elif record_hash(source_record) != record_hash(target_record):
            updated.append(
                UpdatedPair(pk=key, source=source_record, target=target_record)
            )
        else:
            unchanged.append(source_record)

    for key in sorted(target_index):
        if key not in source_index:
            deleted.append(target_index[key])

    return DiffResult(
        pk_field=pk_field,
        added=added,
        updated=updated,
        deleted=deleted,
        unchanged=unchanged,
    )
