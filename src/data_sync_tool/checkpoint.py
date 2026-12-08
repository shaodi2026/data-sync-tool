"""Checkpoint state for resumable batched syncs.

A checkpoint is a small JSON file recording which batches of a sync run
have already been applied. Writes are atomic (write to a temp file, then
``os.replace``) so a crash mid-write cannot corrupt the marker.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class CheckpointState:
    sync_id: str
    source_hash: str
    batch_size: int
    total_batches: int
    completed_batches: list[int] = field(default_factory=list)
    status: str = "in_progress"  # "in_progress" or "completed"
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    updated_at: str = ""

    def mark_batch(self, batch_index: int) -> None:
        if batch_index not in self.completed_batches:
            self.completed_batches.append(batch_index)
            self.completed_batches.sort()

    def remaining_batches(self) -> list[int]:
        done = set(self.completed_batches)
        return [i for i in range(self.total_batches) if i not in done]

    @property
    def is_complete(self) -> bool:
        return self.status == "completed" or not self.remaining_batches()

    def to_dict(self) -> dict[str, Any]:
        return {
            "sync_id": self.sync_id,
            "source_hash": self.source_hash,
            "batch_size": self.batch_size,
            "total_batches": self.total_batches,
            "completed_batches": list(self.completed_batches),
            "status": self.status,
            "conflicts": list(self.conflicts),
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CheckpointState":
        required = {"sync_id", "source_hash", "batch_size", "total_batches"}
        missing = required - set(data)
        if missing:
            raise ValueError(f"checkpoint is missing fields: {sorted(missing)}")
        return cls(
            sync_id=str(data["sync_id"]),
            source_hash=str(data["source_hash"]),
            batch_size=int(data["batch_size"]),
            total_batches=int(data["total_batches"]),
            completed_batches=[int(i) for i in data.get("completed_batches", [])],
            status=str(data.get("status", "in_progress")),
            conflicts=list(data.get("conflicts", [])),
            updated_at=str(data.get("updated_at", "")),
        )

    def save(self, path: str | Path) -> None:
        self.updated_at = datetime.now(timezone.utc).isoformat()
        target = Path(path)
        if target.parent and str(target.parent) not in ("", "."):
            target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, target)

    @classmethod
    def load(cls, path: str | Path) -> "CheckpointState | None":
        target = Path(path)
        if not target.exists():
            return None
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"checkpoint file {target} is not valid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"checkpoint file {target} must contain a JSON object")
        return cls.from_dict(data)


class CheckpointManager:
    """Load/save/clear the checkpoint stored at one path."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load(self) -> CheckpointState | None:
        return CheckpointState.load(self.path)

    def save(self, state: CheckpointState) -> None:
        state.save(self.path)

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()
