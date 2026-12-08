# Changelog

All notable changes to this project are documented here.

## [0.1.0] - 2026-12-09

### Added

- Incremental diff by primary key with content-hash update detection
  (`compute_diff`): added / updated / deleted / unchanged classification.
- Conflict strategies: `source_wins`, `target_wins`, `latest_wins`
  (by `updated_at`, ties and missing timestamps fall back to source) and
  `manual` (conflicts recorded as pending manual handling).
- `SyncEngine` for in-memory sync and `sync_files` for CSV/JSON file sync,
  including cross-format sync and missing-target creation.
- Sync reports (`format_sync_report`), JSONL sync-log entries
  (`build_sync_log_entry` / `append_sync_log`) and reconciliation checks
  (`build_reconciliation`): counts, dataset hashes, missing / extra /
  mismatched keys.
- Resumable batched file sync (`sync_files_batched`) with an atomic JSON
  checkpoint recording completed batches; interrupted runs resume from the
  checkpoint, and a changed source restarts the run.
- Command-line interface (`data-sync-tool sync`) with strategy, checkpoint,
  batch-size and log options.
- Runnable demo (`examples/demo.py`) and a randomized test suite validated
  against an independent brute-force reference implementation.
