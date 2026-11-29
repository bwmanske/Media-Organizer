# Scripts Reference

What each script does and how it works. All scripts live in `src/`, share
`config.py` (settings) and `common.py` (library), and follow the same
conventions:

- **Plan mode is the default.** Running a script with no flags changes
  nothing; it writes a report and a log.
- **`--apply`** executes the planned changes. It is **refused** while
  `DRY_RUN = True` in `src\config.py` (exit code 3).
- **Every run** (plan or apply) writes a timestamped log to
  `data\logs\<script>-<date_time>.log` and prints a JSON summary to the
  console.
- **Exit codes:** 0 = success, 2 = ffprobe missing, 3 = `--apply` refused
  by `DRY_RUN`.

---

## `config.py` — settings (not a runnable script)

Single source of truth for all settings: source drives, destination roots,
quarantine dir, temp staging dir, `DRY_RUN` master switch, LLM
endpoint/model, scoring weights, junk-file patterns, NTFS path limits,
quarantine reasons, and naming templates. Every other module imports it.
Edit it, never the scripts.

**API keys are not stored here** (this file is committed to GitHub). They
are loaded, in order: environment variable → `src\config_local.py`
(gitignored; copy `src\config_local.example.py` to create it) → placeholder
(organizers queue their files for review).

## `common.py` — shared library (not a runnable script)

| Component | What it does |
|---|---|
| `setup_logger()` | Console + timestamped file logging for every run. |
| `init_db()` / `get_files()` / `update_file()` / `log_action()` | SQLite inventory access + audit trail (`actions_log` table). |
| `get_ffprobe_metadata()` | ffprobe JSON → height, bitrate, duration, codec, audio/subtitle languages. `ok=False` when ffprobe fails or the file has no usable video stream. |
| `quick_hash()` | SHA-256 of the first + last 1 MB — fast duplicate signal for a multi-TB library. |
| `calculate_quality_score()` | Resolution × weight + bitrate × weight + preferred-language bonuses (weights in config). |
| `LLMClient` | OpenAI-compatible client for the local LM Studio server. `parse_filename()` asks for strict JSON `{media_type, title, season, episode, year, confidence}`. Results are cached in the `llm_cache` table so each filename is sent at most once. |
| `parse_filename()` | Three stages: guessit (rule-based) → LLM fallback → `needs_review=True`. TV = season+episode present; MOVIE = year present, no S/E; else UNKNOWN. |
| `check_path_lengths()` / `shorten_name()` / `sanitize_windows_name()` | NTFS limit enforcement (255 per component, 260 full path — both configurable). |
| `safe_move()` | The only move primitive used by all scripts. Validates the target, shortens over-long names, stages over-long **source** paths through `TMP_WORK_DIR`, avoids clobbering existing destinations, and logs every workaround, failure, and "still too long" result (run log + `actions_log`). |
| `move_to_quarantine()` | `safe_move` into `Quarantine\<Type>\<Reason>\` + DB status update. |
| `queue_for_review()` / `generate_review_queue()` | Review-queue bookkeeping; writes `review_queue.json` + `review_queue.md`. |
| `write_plan()` | Timestamped CSV + JSON plan reports in `data\reports\`. |
| `parse_args()` / `require_ffprobe()` / `banner()` | Standard CLI handling and startup checks. |

## `scan_inventory.py` — catalog the library

**Purpose:** build/refresh the SQLite inventory of every media file.

**How it works:**
1. Walks each `SOURCE_DRIVES` root.
2. Files with a known video extension are inspected with ffprobe, hashed
   (quick hash), scored, and their filename is parsed
   (guessit → LLM → review queue).
3. Files with an *unrecognized media-like* extension (`.rmvb`, `.vob`, ...)
   are cataloged as `UNKNOWN` with quarantine reason
   "Not a recognized file format" (no ffprobe run).
4. Status assignment: ffprobe failure → `SCANNED` + quarantine reason
   `ffprobe error`; no video stream / zero duration / tiny file →
   `File Corrupt`; unparseable name → `NEEDS_REVIEW`; otherwise `PARSED`.
5. **Resumable:** files already in the DB with unchanged size + mtime are
   skipped, so re-runs after the first full scan are fast. `--refresh`
   forces re-inspection of everything.

**Usage:**
```powershell
python src\scan_inventory.py            # incremental scan (default)
python src\scan_inventory.py --refresh  # re-inspect every file
```

## `find_duplicates.py` — deduplicate

**Purpose:** find duplicate media and quarantine the lower-quality copies.

**How it works:**
1. Considers files with status `PARSED`/`PLANNED` that still exist on disk.
2. **Pass 1 — identical content:** same size + same quick hash.
3. **Pass 2 — same episode/movie:** TV grouped by
   (title, season, episode), movies by (title, year); official
   TheTVDB/TMDB names are used when already resolved.
4. Within each group the highest quality score wins (resolution, bitrate,
   preferred audio/subs; ties broken by file size, then path). The winner
   is kept; the rest are quarantined to `Quarantine\<Type>\Duplicate\`.

**Usage:**
```powershell
python src\find_duplicates.py            # plan: writes data\reports\find_duplicates_duplicates_*.csv/.json
python src\find_duplicates.py --apply    # quarantines the losers
```

## `organize_tv.py` — organize TV shows

**Purpose:** move complete TV seasons into
`<TV_DESTINATION_ROOT>\<Show> (<premiere year>) S<NN> E<NN>\`.

**How it works:**
1. Loads TV files with status `PARSED`/`PLANNED` on disk.
2. Without a `TVDB_API_KEY`, all TV files are queued for review
   ("No TVDB API key") and the script exits cleanly.
3. Each unique title is looked up on TheTVDB v4 (official name, premiere
   year, per-season episode counts, episode map). No match or an ambiguous
   match (title similarity check) → review queue.
4. Files are grouped by (official show, season). A season is **complete**
   when every episode TheTVDB reports for it is present.
5. Complete seasons (or all seasons when `ORGANIZE_PARTIAL_SEASONS = True`):
   - Target directory resolution order:
     1. an existing directory with the **exact correct name** (verified in
        place — year, season, and episode count are checked);
     2. an existing directory with the right show name but wrong
        year/season/episode count → **renamed in place** (logged);
     3. otherwise created under `TV_DESTINATION_ROOT`.
   - Each episode is moved as
     `<Show> S<NN>E<NN> - <English Episode Name>.<ext>` (episode names from
     TheTVDB, English translation endpoint, cached in the DB).
   - All files of the same show+season are consolidated into that directory.
6. Incomplete seasons are left in place and listed in the report with their
   missing episode numbers.

**Usage:**
```powershell
python src\organize_tv.py            # plan: writes data\reports\organize_tv_tv_plan_*.csv/.json
python src\organize_tv.py --apply    # performs the moves
```

## `organize_movies.py` — organize movies

**Purpose:** move movies into
`<MOVIE_DESTINATION_ROOT>\<Title> (<year>)\<Title> (<year>).<ext>`.

**How it works:**
1. Loads movie files with status `PARSED`/`PLANNED` on disk.
2. Without a `TMDB_API_KEY`, all movie files are queued for review
   ("No TMDB API key") and the script exits cleanly.
3. Each unique (title, year) is searched on TMDB; no match or ambiguous
   match → review queue.
4. Files are grouped by (official title, year). If a group still has
   multiple copies, the best-quality copy is kept and the rest are
   quarantined as `Duplicate` (normally `find_duplicates.py` handles this
   first).
5. The keeper is moved to its per-title directory; files already in the
   right place are marked `MOVED` without touching the disk.

**Usage:**
```powershell
python src\organize_movies.py            # plan
python src\organize_movies.py --apply    # performs the moves
```

## `cleanup_unnecessary.py` — remove junk

**Purpose:** find and quarantine unnecessary files.

**How it works:** walks every source root and flags files that match, in
order:
1. junk extensions (`.tmp`, `.part`, `.bak`, ...),
2. OS/application junk names (`Thumbs.db`, `desktop.ini`, ...),
3. junk name patterns (`sample`, `trailer`, `preview`, ...),
4. media files smaller than `MIN_VALID_FILE_SIZE` (empty/corrupt stubs).

Flagged files are quarantined to `Quarantine\<Type>\Unnecessary file\`
(type comes from the inventory when the file is known, else `UNKNOWN`).

**Usage:**
```powershell
python src\cleanup_unnecessary.py            # plan
python src\cleanup_unnecessary.py --apply    # quarantines the junk
```

## `review_queue.py` — the LLM/user hand-off

**Purpose:** produce and display the list of files that need a human or LLM
decision.

**How it works:** reads all `NEEDS_REVIEW` rows and writes
`data\review_queue.json` (machine-readable — feed this to an LLM) and
`data\review_queue.md` (human-readable). Each entry carries the inventory
`id`, path, size, parsed fields, the reason it was queued, and ffprobe
context.

**Usage:**
```powershell
python src\review_queue.py            # regenerate the queue files
python src\review_queue.py --show     # print the queue to the console
```

## `apply_decisions.py` — execute resolutions

**Purpose:** apply a `data\decisions.json` file (written by you or an LLM)
to the queued files.

**How it works:** for each decision, looks up the inventory row by `id` and
executes the action:
- `keep` — mark `RESOLVED`, file untouched;
- `rename` / `move` — update parsed fields (title/season/episode/year/type)
  in the DB, then move via `safe_move` (NTFS-safe); the file becomes
  `PARSED` so the organizers pick it up next run;
- `quarantine` — move to `Quarantine\<Type>\<reason>\`;
- `delete` — permanent deletion, **only** with `"confirm": true`.

**Usage:**
```powershell
python src\apply_decisions.py            # plan: shows what would happen
python src\apply_decisions.py --apply    # executes the decisions
```
