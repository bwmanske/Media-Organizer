# Database

The inventory is a single SQLite file: `data\media_inventory.db`.
It is created automatically on first run. It is safe to delete (the
scripts rebuild it), but you lose the LLM parse cache and the audit trail.

## Tables

### `media_files`

One row per media file seen on disk.

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK | Inventory id (used by decisions files). |
| `drive_root` | TEXT | The `SOURCE_DRIVES` root the file was found under. |
| `file_path` | TEXT UNIQUE | Current location on disk. Updated on every successful move (organize, quarantine, rename), so the inventory always reflects reality. |
| `file_size` | INTEGER | Bytes. |
| `file_mtime` | REAL | Last-modified time (used for incremental scans). |
| `media_type` | TEXT | `TV`, `MOVIE`, or `UNKNOWN`. |
| `parsed_title` | TEXT | Title extracted from the filename (or LLM). |
| `season` / `episode` / `year` | INTEGER | Parsed S/E/year (null when absent). |
| `video_height` / `bitrate` / `duration` | INTEGER/REAL | From ffprobe. |
| `video_codec` | TEXT | From ffprobe. |
| `audio_langs` / `sub_langs` | TEXT | Comma-separated ISO language codes. |
| `quality_score` | REAL | Duplicate-ranking score (see config weights). |
| `quick_hash` | TEXT | SHA-256 of first+last 1 MB (duplicate signal). |
| `parse_source` | TEXT | `RULE` (guessit), `LLM`, `LLM-CACHE`, or `NONE`. |
| `parse_confidence` | REAL | 0.0–1.0 confidence in the parsed title. |
| `tvdb_id` / `tmdb_id` | INTEGER | Metadata IDs once resolved. |
| `official_name` / `official_year` | TEXT/INTEGER | Official title/year from TheTVDB/TMDB. |
| `episode_name` | TEXT | English episode name (TV). |
| `status` | TEXT | Lifecycle state (below). |
| `target_path` | TEXT | Destination after a move; JSON context while queued. |
| `quarantine_reason` | TEXT | Reason when quarantined. |
| `review_reason` | TEXT | Reason when in the review queue. |
| `updated_at` | TEXT | Last update (ISO timestamp). |

### `llm_cache`

| Column | Type | Meaning |
|---|---|---|
| `filename` | TEXT PK | Basename the LLM parsed. |
| `result_json` | TEXT | The LLM's JSON answer (`{}` when it failed). |
| `created_at` | TEXT | When it was cached. |

Each filename is sent to the LLM at most once, ever.

### `actions_log`

Append-only audit trail of every action (move, quarantine, delete,
failure) with timestamp, script, mode (`DRY_RUN`/`APPLY`), file path,
detail, and success flag.

## Status lifecycle

```
SCANNED ──> PARSED ──> MOVED
   │           │  ▲
   │           │  └── (apply_decisions: rename/move)
   │           ├──> NEEDS_REVIEW ──> RESOLVED   (keep / delete)
   │           │                  └──> QUARANTINED (quarantine decision)
   ├──> NEEDS_REVIEW   (unparseable / low-confidence name)
   ├──> QUARANTINED    (ffprobe error / File Corrupt / junk)
   └──> FAILED         (a move or operation failed; safe to retry)
```

| Status | Set by | Meaning |
|---|---|---|
| `SCANNED` | scan_inventory | On disk, ffprobe done; may carry a `quarantine_reason` (ffprobe error / File Corrupt / Not a recognized file format). |
| `PARSED` | scan_inventory, apply_decisions | Name resolved, type known; eligible for dedupe/organize. |
| `NEEDS_REVIEW` | scan_inventory, organizers, apply_decisions | In the review queue; `review_reason` explains why. |
| `PLANNED` | (reserved) | Included in an applied plan. |
| `MOVED` | organizers, apply_decisions | At its organized location; `target_path` records where. |
| `QUARANTINED` | find_duplicates, cleanup, apply_decisions | In the quarantine folder; `quarantine_reason` + `target_path`. |
| `RESOLVED` | apply_decisions | Closed out by a `keep`/`delete` decision. |
| `FAILED` | any apply script | An operation failed; the file is untouched on disk — fix the cause and re-run. |

## Useful queries

```sql
-- Everything still waiting on a human/LLM:
SELECT id, file_path, review_reason FROM media_files
WHERE status = 'NEEDS_REVIEW';

-- What was quarantined and why:
SELECT quarantine_reason, COUNT(*) FROM media_files
WHERE status = 'QUARANTINED' GROUP BY quarantine_reason;

-- Files that failed an operation:
SELECT id, file_path FROM media_files WHERE status = 'FAILED';

-- Full audit trail for one file:
SELECT timestamp, script, mode, action, detail, success
FROM actions_log WHERE file_path = 'H:\Overflow\Video\...' ORDER BY id;
```
