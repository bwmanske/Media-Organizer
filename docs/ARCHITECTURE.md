# Architecture

## Overview

```
                 +------------------+
   H:\Overflow\  |  scan_inventory  |   ffprobe + guessit + LLM
   Video, Q:\    |       .py        |------------------+
   Video  ------->  catalog into    |                  |
                 +------------------+                  v
                       |                    +------------------+
                       v                    |   common.py      |
                 +------------------+        |  (shared library)|
   review queue <---- NEEDS_REVIEW --+       +------------------+
   (json + md)          |            |              ^
        |               v            |              |
        v          +-----------+     |   all scripts use:
+------------------+ |  SQLite   |   |   - safe_move (NTFS-safe)
| LLM or human     | | inventory |   |   - quarantine
| writes           | +-----------+   |   - review queue
| decisions.json   |       |         |   - plan reports
+------------------+       v         |   - logging
        |            +-----------+   |
        +----------->| organizers  |<+
                     | dedupe, tv, |
                     | movies,     |
                     | cleanup     |
                     +-------------+
                          |
                          v
              H:\TV, H:\Movies, H:\Quarantine
```

## Design principles

1. **Plan/apply split.** Every mutating script has two modes. Plan mode
   (default) only reads the disk and writes reports; apply mode executes.
   `config.DRY_RUN` is a master switch that refuses `--apply` until the
   user has reviewed at least one plan.
2. **The inventory is the source of truth.** All scripts read and write the
   same SQLite database (`data\media_inventory.db`). File status flows
   through a lifecycle (see `DATABASE.md`), which makes runs resumable and
   idempotent: a file that is already `MOVED` is never touched again.
3. **One move primitive.** All file moves go through
   `common.safe_move()`, which enforces NTFS/Win32 path limits, stages
   over-long source paths through `TMP_WORK_DIR`, avoids clobbering, and
   logs every workaround and failure. No script moves files directly.
4. **Quarantine, never delete.** Destructive outcomes (duplicates, corrupt
   files, junk, unresolved files) move files to
   `Quarantine\<Type>\<Reason>\`. The only permanent deletion is an
   explicit, confirmed `delete` decision.
5. **Two-layer LLM assistance.**
   - *In-script:* `parse_filename()` tries guessit first, then the local
     LM Studio server (OpenAI-compatible API, strict-JSON prompt, results
     cached in the `llm_cache` table).
   - *Review queue:* anything still unresolved (or low-confidence, or
     missing metadata/API keys) is queued with full context. A human or an
     LLM resolves it by writing `decisions.json`, which
     `apply_decisions.py` executes.
6. **Everything is logged.** Every run — plan or apply — writes a
   timestamped log of every decision, move, workaround, and error, plus an
   `actions_log` audit table in the database.

## Data flow for one file

```
on disk
  |  scan_inventory.py
  v
SCANNED --(ffprobe ok, name parsed)--> PARSED
  |  --(ffprobe fail)--> SCANNED + quarantine_reason="ffprobe error"
  |  --(no video stream / tiny)--> SCANNED + quarantine_reason="File Corrupt"
  |  --(name unresolvable)--> NEEDS_REVIEW  --> review queue
  v
PARSED
  |  find_duplicates.py --apply      (loser)  --> QUARANTINED (Duplicate)
  |  organize_tv.py / organize_movies.py --apply --> MOVED
  |  cleanup_unnecessary.py --apply  (junk)   --> QUARANTINED (Unnecessary file)
  v
MOVED / QUARANTINED
  |  apply_decisions.py (from review queue)
  v
RESOLVED (keep / delete)  or  PARSED (rename / move -> organizers pick up)
```

## NTFS path-length strategy

- Limits: 255 chars per name component, 260 chars full path
  (`MAX_NAME_LENGTH`, `MAX_PATH_LENGTH` in config).
- Before a move, the target path is validated. If too long, the filename
  is shortened (extension preserved). If it is *still* too long, the move
  is refused, logged, and the file is left in place (it will appear in
  reports; queue it if needed).
- If the **source** path is too long for the Win32 API, the file is staged
  to `TMP_WORK_DIR` (a short path), renamed there, then moved to its final
  destination. Long paths are addressed with the `\\?\` extended-length
  prefix where needed.
- Every one of these operations is logged with the before/after names.

## Error handling

- ffprobe missing → scripts exit with code 2 and install instructions.
- ffprobe per-file failure → file flagged `ffprobe error` / `File Corrupt`
  for quarantine review; the scan continues.
- LLM unreachable → warning; ambiguous names go straight to the review
  queue.
- API key missing → the affected organizer queues its files
  ("No TVDB API key" / "No TMDB API key") and exits cleanly.
- API lookup failure / no match / ambiguous match → review queue with the
  candidate list in the context.
- Move failure → file marked `FAILED`, logged; nothing is lost.

## Extending

- **New media type** (e.g. music): add a `MEDIA_*` constant, a classifier
  branch in `parse_filename()`, and an organizer script following the
  `organize_movies.py` pattern.
- **New quarantine reason**: add it to `QUARANTINE_REASONS` in config.
- **New junk rule**: extend the `JUNK_*` settings in config.
- **Different naming**: edit the `*_TEMPLATE` settings in config.
