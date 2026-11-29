# Project History

Chronological log of decisions and milestones. Newest entries at the bottom.

---

## 2026-11-26 — Project created

- Project purpose defined: Python 3 scripts that broadly maintain a media
  library (TV + movies), handling common cases automatically and handing
  uncommon cases (naming or metadata) to an LLM or the user via a review
  queue.
- Reviewed the prior work in `Starter Files/` (tv_organizer v1/v2/starter +
  Config v1/v2). Proven patterns carried forward: TheTVDB v4 client,
  ffprobe inspection, guessit parsing, LM Studio LLM fallback, quality
  scoring, SQLite inventory, dry-run safety. Starter files left untouched as
  reference.
- **Decisions made:**
  - Scope: **TV + movies** (music/photos can be added later).
  - LLM integration: **both layers** — in-script LM Studio fallback for
    messy names, plus a review queue (JSON + Markdown) that a human or an
    LLM resolves via a decisions file.
  - Duplicates: losing copies go to a **quarantine folder**, never deleted.
  - Quarantine layout: `Quarantine\<Movies|TV|UNKNOWN>\<Reason>\` with
    reasons like `Duplicate`, `File Corrupt`, `ffprobe error`,
    `Not a recognized file format`, `Unnecessary file`, `Unresolved`,
    `Name too long`.
  - First source drives: `H:\Overflow\Video` and `Q:\Video` (first of many).
  - TV organization: complete seasons move to
    `<Show> (<premiere year>) S<NN> E<NN>\` with files named
    `<Show> SxxExx - <Episode Name>.<ext>`. Existing directories with the
    correct show name are verified (year/season/episode count) and renamed
    in place when wrong; same-show files are consolidated into them.
    Incomplete seasons are left in place and reported.
  - NTFS safety: enforce 255 chars per name component and 260 chars full
    path; over-long names are shortened; over-long source paths are staged
    through `C:\tmp\media-organizer`; every workaround/failure is logged.
  - Logging: every run (dry-run **and** real) writes a timestamped log of
    everything done.
  - Documentation lives in `docs/` (this file, SCRIPTS.md, USER_GUIDE.md,
    ARCHITECTURE.md, DATABASE.md, REVIEW_QUEUE.md, PREREQUISITES.md).
- **Environment check (live):** Python 3.14.5 ✅ · FFmpeg ❌ (install via
  winget) · pip packages ❌ (install via requirements.txt) · LM Studio ✅
  (models incl. `qwen/qwen3.8-27b`) · TheTVDB key ⚠️ not set · TMDB key ⚠️
  not set · both source drives ✅.
- **Built:** `src/config.py`, `src/common.py`, `src/scan_inventory.py`,
  `src/find_duplicates.py`, `src/organize_tv.py`, `src/organize_movies.py`,
  `src/cleanup_unnecessary.py`, `src/review_queue.py`,
  `src/apply_decisions.py`, `requirements.txt`, and all docs.

---

## 2026-11-29 — End-to-end verification & bug fixes

- **Environment completed:** FFmpeg 9.1 installed via winget (`Gyan.FFmpeg`),
  `ffprobe` confirmed on PATH; `requests`/`guessit`/`openai` installed via
  `requirements.txt`. Prerequisites checklist now fully green except the two
  API keys (still placeholders, by design).
- **End-to-end test:** built a small fixture (real MKVs generated with
  ffmpeg) and ran the full pipeline — scan → dedupe → cleanup → organize TV
  (no-key queue, then fake-key organize) → organize movies → review queue →
  apply decisions → NTFS `safe_move` edge cases → logging. **28/28 checks
  pass.** Verified: complete-season dir naming, `SxxExx` episode naming,
  duplicate quarantine, junk/corrupt quarantine, idempotent re-runs, and the
  over-long-name / over-long-source-path NTFS workarounds.
- **Bugs found & fixed during verification:**
  - All 7 runnable scripts used `logger` without importing it
    (`NameError` on first run). Added `from common import logger`.
  - `organize_movies.py` formatted `MOVIE_FILE_TEMPLATE` without the `{ext}`
    key it contains (`KeyError`). Now passes `ext`.
  - `file_path` was left stale after moves/renames, so the inventory (the
    source of truth) no longer matched disk and organizers would miss
    renamed files. `file_path` is now updated on every successful move in
    `move_to_quarantine`, `apply_decisions`, `organize_tv`, and
    `organize_movies`.
  - Log filenames used second-resolution timestamps, so two runs of the same
    script within one second overwrote each other's log. Timestamps now
    include microseconds.
  - `cleanup_unnecessary.py` now looks up the inventory id *before* the move
    (the path changes) and passes it to `move_to_quarantine`, and marks a
    file `FAILED` when its quarantine move fails.
- **Safety verified:** `--apply` is refused with exit code 3 while
  `DRY_RUN = True`; plan mode runs cleanly against the real config.

---

## 2026-11-29 — GitHub preparation (secret-safe key placement)

- **Decision:** the project will be published publicly on GitHub, so API
  keys must never live in `src/config.py`.
- **Key placement:** keys now load, in order: ① environment variable
  (`TVDB_API_KEY` / `TMDB_API_KEY` / `TVDB_PIN`) → ②
  `src/config_local.py` (gitignored local file) → ③ placeholder (the
  organizers queue their files for review, as before). Implemented via
  `_load_secret()` in `src/config.py`.
- **New files:** `src/config_local.example.py` (committed template),
  `.gitignore` (excludes `src/config_local.py`, `data/`, `__pycache__/`,
  OS junk), `README.md` (GitHub-facing overview, setup, key instructions,
  doc links).
- **Security check:** scanned the whole repo (including `Starter Files/`)
  for real keys — only placeholders and the local-LLM dummy
  `"not-needed"` exist, so the tree is safe to publish.
- **Docs updated:** `PREREQUISITES.md`, `USER_GUIDE.md`, `SCRIPTS.md`,
  `AGENTS.md` now describe the new key placement.
