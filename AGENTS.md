# AGENTS.md

Media-Organizer: Python 3 scripts that maintain a Windows media library
(TV + movies). Plan/apply style, quarantine instead of delete, LLM-assisted
review queue for files the rules can't resolve.

## Layout

- `src/` — all code: `config.py` (every setting, committed — no secrets),
  `config_local.example.py` (key template), `config_local.py` (gitignored
  local keys), `common.py` (shared library), and 7 runnable scripts
  (scan, dedupe, organize TV/movies, cleanup, review queue, apply
  decisions).
- `README.md` + `.gitignore` at the root (GitHub-ready; `data/` and
  `config_local.py` are excluded).
- `docs/` — `USER_GUIDE.md` (goal-based workflows), `SCRIPTS.md`,
  `REVIEW_QUEUE.md` (decisions.json format), `DATABASE.md`,
  `ARCHITECTURE.md`, `PREREQUISITES.md`, `HISTORY.md`.
- `tests/run_e2e.py` — end-to-end verification (see Commands).
- `Starter Files/` — the user's earlier TV-organizer work. Reference only;
  do not modify.
- `data/` — generated at runtime (SQLite inventory, logs, reports, review
  queue, decisions). Safe to delete; scripts rebuild it.

## Commands

- Run scripts as `python src\<script>.py` (works from any CWD; all paths
  are anchored to the project root inside `config.py`).
- Plan mode is the default (no file changes). `--apply` executes, but is
  refused while `DRY_RUN = True` in `src/config.py` (exit code 3).
  Exit codes: 0 ok, 2 ffprobe missing, 3 apply refused.
- Syntax check: `python -m py_compile src\*.py`.
- End-to-end test: `python tests\run_e2e.py` — builds a small fixture of
  real MKVs in a temp dir (needs `ffmpeg` on PATH), runs the full pipeline
  with fake TVDB/TMDB clients, 28 checks, exit 0/1. Never touches the real
  library or `data/`. Run it after changing any script in `src/`.
- Windows/pwsh environment. `ffprobe` must be on PATH (winget
  `Gyan.FFmpeg`; if a fresh install isn't found, restart the terminal).

## Rules that must be followed

- All settings live in `src/config.py` — edit config, never the scripts.
- All file moves go through `common.safe_move()` (NTFS limits: 255 chars
  per name, 260 full path; over-long source paths stage through
  `TMP_WORK_DIR`). Do not add direct os/shutil moves in scripts.
- Never delete files. Destructive outcomes move to
  `Quarantine\<Movies|TV|UNKNOWN>\<Reason>\`. The only deletion is an
  explicit `"action": "delete"` with `"confirm": true` in
  `data/decisions.json`.
- The SQLite inventory (`data/media_inventory.db`) is the source of truth.
  Status lifecycle: SCANNED → PARSED → NEEDS_REVIEW → MOVED /
  QUARANTINED / RESOLVED (FAILED = retryable). Keep scripts idempotent and
  resumable; never reprocess files already MOVED/QUARANTINED/RESOLVED.
- Every run (plan and apply) writes a timestamped log to `data/logs/` and
  an `actions_log` audit row per action.
- Append milestones/decisions to `docs/HISTORY.md` when the project
  changes.

## Environment quirks

- API keys are NEVER stored in `src/config.py` (it is committed to
  GitHub). They load in order: environment variable →
  `src/config_local.py` (gitignored; template is
  `src/config_local.example.py`) → placeholder. Without keys the
  organizers queue their files ("No TVDB API key" / "No TMDB API key")
  and exit cleanly — by design, not an error.
- LLM fallback: LM Studio at `http://localhost:1234/v1`
  (OpenAI-compatible); model ID in config. Parse results are cached in the
  `llm_cache` table — each filename is sent at most once.
- Source drives: `H:\Overflow\Video`, `Q:\Video` (~9,000 files / 21 TB).
  First scan is slow; re-runs are incremental (size + mtime).
- Python 3.14; deps in `requirements.txt` (requests, guessit, openai).
