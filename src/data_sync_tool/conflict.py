"""Conflict resolution strategies for records that differ on both sides."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .models import ConflictStrategy, Record


@dataclass
class ConflictDecision:
    winner: str  # "source", "target" or "manual"
    reason: str


def parse_timestamp(value: Any) -> float | None:
    """Parse a timestamp into epoch seconds, or return ``None``.

    Accepts epoch numbers (int/float or numeric strings) and ISO-8601
    strings such as ``2026-01-03T10:00:00``, ``2026-01-03 10:00:00``,
    ``2026-01-03`` and values ending in ``Z``. Naive datetimes are treated
    as UTC. Anything unparseable returns ``None``.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    iso = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def resolve_conflict(
    source: Record,
    target: Record,
    strategy: ConflictStrategy | str,
    updated_at_field: str = "updated_at",
) -> ConflictDecision:
    """Decide the winner for one differing record pair.

    - ``source_wins``: the source record overwrites the target.
    - ``target_wins``: the target record is kept.
    - ``latest_wins``: the record with the newer ``updated_at`` wins. A
      missing/unparseable timestamp counts as older than any real one; if
      both are missing, or the timestamps tie, the source wins.
    - ``manual``: nothing is overwritten; the conflict is recorded as
      pending manual handling.
    """
    resolved = ConflictStrategy.from_str(strategy)
    if resolved is ConflictStrategy.SOURCE_WINS:
        return ConflictDecision("source", "strategy=source_wins")
    if resolved is ConflictStrategy.TARGET_WINS:
        return ConflictDecision("target", "strategy=target_wins")
    if resolved is ConflictStrategy.MANUAL:
        return ConflictDecision("manual", "strategy=manual: pending manual handling")

    source_ts = parse_timestamp(source.get(updated_at_field))
    target_ts = parse_timestamp(target.get(updated_at_field))
    if source_ts is None and target_ts is None:
        return ConflictDecision(
            "source", "latest_wins: both timestamps missing, fallback source"
        )
    if source_ts is None:
        return ConflictDecision("target", "latest_wins: source timestamp missing")
    if target_ts is None:
        return ConflictDecision("source", "latest_wins: target timestamp missing")
    if source_ts > target_ts:
        return ConflictDecision("source", "latest_wins: source newer")
    if target_ts > source_ts:
        return ConflictDecision("target", "latest_wins: target newer")
    return ConflictDecision("source", "latest_wins: tie, source wins")
