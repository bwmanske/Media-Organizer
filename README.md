# Media-Organizer

Python 3 scripts that maintain a large Windows media library (TV + movies):
they scan, deduplicate, and organize your files automatically, quarantine
everything they can't handle safely, and hand the genuinely ambiguous files
to you — or an LLM — through a review queue.

**Nothing is ever deleted.** Files only move: to their organized location,
or to a quarantine folder you can always browse and restore from.

## How it works

- **Plan/apply style.** Every script defaults to *plan mode* (reads the
  disk, writes a report, changes nothing). You review the report, then
  re-run with `--apply`. A master `DRY_RUN` switch in the config refuses
  `--apply` until you've reviewed at least one plan.
- **The inventory is the source of truth.** A SQLite database tracks every
  file (ffprobe metadata, quality score, quick hash, parsed name, status),
  so runs are resumable and idempotent — already-organized files are never
  touched again.
- **Quarantine, never delete.** Duplicates, corrupt files, junk, and
  unresolvable files move to `Quarantine\<Movies|TV|UNKNOWN>\<Reason>\`.
  The only permanent deletion is an explicit, confirmed `delete` decision
  you write yourself.
- **Two-layer LLM assistance.**
  1. *In-script:* filenames that rule-based parsing (guessit) can't
     resolve are sent to a local OpenAI-compatible server (LM Studio /
     Ollama). Results are cached, so each filename is sent at most once.
  2. *Review queue:* anything still unresolved is written to
     `data/review_queue.json` + `.md` with full context. A human or an LLM
     resolves it by writing a `decisions.json`, which
     `apply_decisions.py` executes.
- **NTFS-safe moves.** All moves go through one primitive that enforces
  the 255-char name / 260-char path limits, shortens over-long names,
  stages over-long source paths through a temp dir, and logs every
  workaround and failure.
- **Everything is logged.** Every run — plan or apply — writes a
  timestamped log plus an audit row per action.

## Scripts

| Script | Purpose |
|---|---|
| `scan_inventory.py` | Catalog every media file (ffprobe + hash + name parsing). Incremental on re-runs. |
| `find_duplicates.py` | Find duplicates (identical content, or same episode/movie) and quarantine the lower-quality copies. |
| `organize_tv.py` | Move complete seasons to `<Show> (year) Sxx Exx\` with `SxxExx - Episode Name` files (TheTVDB v4). Incomplete seasons are left in place and reported. |
| `organize_movies.py` | Move movies to `<Title> (year)\<Title> (year).ext` (TMDB). |
| `cleanup_unnecessary.py` | Quarantine junk: temp/partial files, samples/trailers, OS junk, empty/corrupt stubs. |
| `review_queue.py` | Generate/display the queue of files that need a human or LLM decision. |
| `apply_decisions.py` | Execute a `decisions.json` (keep / rename / move / quarantine / delete). |

## Quick start

```powershell
# 1. Install prerequisites (Windows)
winget install Gyan.FFmpeg          # provides ffprobe; restart your terminal
pip install -r requirements.txt

# 2. Configure
#    - edit src\config.py: source drives, destination roots, quarantine dir
#    - add your API keys (see below)

# 3. Scan, then work through the goals in docs\USER_GUIDE.md
python src\scan_inventory.py
python src\find_duplicates.py       # plan mode: review the report first
python src\find_duplicates.py --apply
```

Full goal-based workflows ("Clean up duplicates", "Organize TV Shows",
"Move movies to another directory", "Full cleanup pass") are in
[`docs/USER_GUIDE.md`](docs/USER_GUIDE.md).

## API keys

Keys are **never stored in the repository**. They are loaded, in order:

1. **Environment variables** — `TVDB_API_KEY`, `TMDB_API_KEY`
   (and optional `TVDB_PIN`).
2. **`src/config_local.py`** — a gitignored local file. Create it from the
   template:
   ```powershell
   copy src\config_local.example.py src\config_local.py
   ```
   then fill in your keys.
3. **Placeholder** — without keys, the organizers simply queue their files
   for review ("No TVDB API key" / "No TMDB API key") and exit cleanly.
   Scanning, dedupe, and cleanup work without any key.

Free keys: [TheTVDB v4](https://thetvdb.com) and
[TMDB](https://www.themoviedb.org/settings/api).

The local LLM is optional: point `LOCAL_LLM_URL` / `LOCAL_LLM_MODEL` in
`src/config.py` at any OpenAI-compatible server (LM Studio default:
`http://localhost:1234/v1`). Without it, ambiguous filenames go straight
to the review queue.

## Repository layout

```
src/            all code: config.py (settings), common.py (shared library),
                7 runnable scripts, config_local.example.py (key template)
docs/           USER_GUIDE, SCRIPTS, ARCHITECTURE, DATABASE,
                REVIEW_QUEUE, PREREQUISITES, HISTORY
tests/          run_e2e.py - end-to-end verification (28 checks)
Starter Files/  earlier TV-organizer work this project grew from (reference)
data/           generated at runtime (gitignored): inventory DB, logs,
                reports, review queue, decisions
```

## Verification

```powershell
python -m py_compile src\*.py   # syntax check
python tests\run_e2e.py         # full pipeline against a temp fixture
```

The e2e test builds a small fixture of real MKV files, runs the entire
pipeline with fake TVDB/TMDB clients (no network, no keys), and verifies
organization, dedupe, quarantine, the review queue, decisions, and the
NTFS path-length workarounds. It never touches your real library.

## Requirements

- Windows (NTFS path limits are enforced by design)
- Python 3.10+ (developed on 3.14)
- FFmpeg on PATH (`winget install Gyan.FFmpeg`)
- `requests`, `guessit`, `openai` (see `requirements.txt`)
- Optional: TheTVDB v4 key, TMDB key, local LLM server

## Documentation

- [`docs/USER_GUIDE.md`](docs/USER_GUIDE.md) — goal-based workflows
- [`docs/SCRIPTS.md`](docs/SCRIPTS.md) — what each script does and how
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — design and data flow
- [`docs/DATABASE.md`](docs/DATABASE.md) — inventory schema and status lifecycle
- [`docs/REVIEW_QUEUE.md`](docs/REVIEW_QUEUE.md) — queue + decisions format (for humans and LLMs)
- [`docs/PREREQUISITES.md`](docs/PREREQUISITES.md) — setup checklist
- [`docs/HISTORY.md`](docs/HISTORY.md) — project history and decisions
