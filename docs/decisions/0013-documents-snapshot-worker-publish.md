# 0013 — Documents: frozen snapshot, worker generation, link-once publishing, verified downloads

- Status: accepted
- Date: 2026-12-19

## Context
prd.md US-10: participants generate and download a trip document that shows the trip as of a
stated moment, with each item's booking status; generation may fail and be retried; a document
must never be shown as ready when its file is incomplete. CLAUDE.md: documents are append-only,
a file is never overwritten, and `ready` is recorded only after the file is fully written,
hashed and atomically published, in the same transaction that records path and hash. The worker
(ADR 0011) already runs leased background work; no new service or queue is wanted.

## Decision
- **Snapshot at request time.** An editor's request reads the trip and itinerary views in one
  REPEATABLE READ transaction and stores them as a JSON snapshot on an insert-only `documents`
  row. The file is rendered only from that snapshot, deterministically. Its SHA-256 ignores the
  read time; a trip's queued, running or ready document with the same hash is returned (200)
  instead of queuing another (202). A per-trip advisory lock serializes requests.
- **Status is history.** `document_events` (insert-only, like booking history, ADR 0009) holds
  queued/running/ready/failed; the latest event is the status. Only `document_work` (the lease
  and retry schedule) is mutable.
- **Worker generation in three steps.** Count the attempt and record `running` under the work
  row's lock; render and publish with no transaction open; record `ready` with path, hash and
  size and delete the work row under the same lock. Failures retry with backoff, then `failed`.
  An expired lease means the attempt died; interrupted attempts count towards the limit.
- **Publish once.** Write to `.tmp/`, fsync, re-hash on disk, then `os.link` to
  `<trip>/<document>.<attempt>.html`, unlink the temporary name and fsync the directories. A
  hard link refuses an existing name, so no file can be replaced; each attempt has its own name.
- **Verified downloads and a periodic check.** Downloads (any participant) read the file once,
  compare those bytes to the recorded hash and size, and serve only them: attachment, nosniff,
  `default-src 'none'` CSP, no-store. A mismatch or missing file gives 409 and a `failed` event.
  The worker re-checks ready files periodically and removes files no document points to (only
  once their document is finished) and stale temporary files. In compose, one `documents`
  volume: worker read-write, api read-only.

## Alternatives considered
- **Render on download from live data**: no files to manage, but the document would show
  whatever the trip is now, not a stated moment, and two downloads could differ.
- **`os.replace` (rename) to publish**: also atomic, but silently replaces an existing file; a
  bug or a duplicate attempt could overwrite a published document. `link` fails instead.
- **Generate in the request**: simpler, but a slow or failing renderer ties up a request, and a
  crash mid-write needs the same recovery the worker already provides.
- **A status column updated in place**: fewer rows, but loses the history of attempts and
  errors, and conflicts with the append-only rule used for bookings.
- **Object storage (S3-style)**: durable and shared, but a new dependency for a local
  take-home; the publish/verify contract stays the same if storage is swapped later.

## Consequences
- Guarantees: `ready` always has a complete, hashed file at a name used once; a crash at any
  point leaves `running` (retried), never `ready`; files are never overwritten; a served file
  matches its recorded hash; identical concurrent requests create one document; refused callers
  change nothing (permission matrix).
- Limitations: one local volume, no replication or backup (loss is detected, then regenerate);
  regenerating uses the trip's current state, not the old snapshot; the periodic check scans all
  documents (fine at this scale, no pagination); HTML only, no PDF; durability across power loss
  relies on fsync and is not tested.
- Verified by: tests/documents/test_render.py, test_document_requests.py, test_generation.py,
  test_downloads.py, test_file_reconciler.py, tests/security/test_permission_matrix.py.
