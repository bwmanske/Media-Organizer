# User Guide

How to use the Media-Organizer scripts, organized by goal.

## Ground rules

1. **Plan first, apply second.** Every script defaults to plan mode (no
   changes). Inspect the report in `data\reports\` and the log in
   `data\logs\`, then re-run with `--apply`.
2. **`DRY_RUN` is the master switch.** While `DRY_RUN = True` in
   `src\config.py`, `--apply` is refused. Set it to `False` only after you
   have reviewed at least one plan.
3. **Nothing is deleted.** Files only ever move — to their organized
   location or to the quarantine folder. The single exception is an
   explicit `delete` decision with `"confirm": true` in
   `data\decisions.json`.
4. **Every run is logged** (plan and apply alike) to
   `data\logs\<script>-<timestamp>.log`.
5. **When in doubt, quarantine.** You can always move a file back out of
   `Quarantine\` by hand.

## One-time setup

```powershell
cd C:\Users\brad\Documents\OpenCode\Media-Organizer
winget install Gyan.FFmpeg            # then restart the terminal
pip install -r requirements.txt
```

Then edit `src\config.py`:
- `SOURCE_DRIVES` — the folders to manage (currently `H:\Overflow\Video`,
  `Q:\Video`).
- `TV_DESTINATION_ROOT`, `MOVIE_DESTINATION_ROOT`, `QUARANTINE_DIR`,
  `TMP_WORK_DIR` — where things go.
- `LOCAL_LLM_MODEL` — your LM Studio model ID (optional).

API keys go in `src\config_local.py` (a gitignored local file — copy
`src\config_local.example.py` to `src\config_local.py` and fill it in), or
as `TVDB_API_KEY` / `TMDB_API_KEY` environment variables. They are never
stored in `src\config.py` itself. Free keys: see `docs\PREREQUISITES.md`.

Full checklist: **`docs\PREREQUISITES.md`**.

---

## Goal: "Scan my media" (do this first, and after adding new drives)

```powershell
python src\scan_inventory.py
```

- First run inspects every file (ffprobe + hash + name parsing) — with
  ~9,000 files this takes a while. Re-runs are incremental (only new or
  changed files).
- Check the JSON summary and the log. Files with unresolvable names are now
  in the review queue (see the goal below).

## Goal: "Clean up duplicates"

```powershell
python src\scan_inventory.py          # 1. make sure the inventory is current
python src\find_duplicates.py         # 2. plan: report of duplicate groups
#    -> review data\reports\find_duplicates_duplicates_*.csv
python src\find_duplicates.py --apply # 3. quarantine the losing copies
```

- The best copy (resolution, bitrate, English audio/subs) is kept in place;
  losers land in `Quarantine\<Movies|TV>\Duplicate\`.
- Repeat after organizing, if you want a second pass on the consolidated
  library.

## Goal: "Remove unnecessary files"

```powershell
python src\cleanup_unnecessary.py         # 1. plan: report of junk files
#    -> review data\reports\cleanup_unnecessary_junk_*.csv
python src\cleanup_unnecessary.py --apply # 2. quarantine the junk
```

- Catches temp/partial/backup files, samples/trailers/previews, OS junk
  (`Thumbs.db`, ...), and empty/corrupt media stubs.
- Junk lands in `Quarantine\<Type>\Unnecessary file\`.

## Goal: "Organize TV Shows"

```powershell
python src\scan_inventory.py            # 1. current inventory
python src\find_duplicates.py --apply   # 2. (recommended) dedupe first
python src\organize_tv.py               # 3. plan: per-season report
#    -> review data\reports\organize_tv_tv_plan_*.csv
python src\organize_tv.py --apply       # 4. move complete seasons
```

- Complete seasons become
  `H:\TV\<Show> (<premiere year>) S<NN> E<NN>\<Show> SxxExx - <Episode>.mkv`.
- If a season's files already sit in a directory named after the show, the
  directory's year/season/episode count is verified; a wrong name is
  renamed in place and same-show files are consolidated into it.
- Incomplete seasons are **left in place** and listed in the report with
  their missing episodes — use that list to track down what you lack.

## Goal: "Move movies to another directory"

```powershell
python src\scan_inventory.py            # 1. current inventory
python src\find_duplicates.py --apply   # 2. (recommended) dedupe first
python src\organize_movies.py           # 3. plan
#    -> review data\reports\organize_movies_movie_plan_*.csv
python src\organize_movies.py --apply   # 4. move movies
```

- Movies become `H:\Movies\<Title> (<year>)\<Title> (<year>).<ext>`.
- Change `MOVIE_DESTINATION_ROOT` in `src\config.py` to point anywhere else.

## Goal: "Handle the files I can't resolve" (review queue)

```powershell
python src\review_queue.py              # 1. (re)generate the queue
python src\review_queue.py --show       #    or just look at it
#    -> data\review_queue.md  (human-readable)
#    -> data\review_queue.json (machine-readable)
```

Two ways to resolve:

**A. By hand.** Edit `data\decisions.json` (create it — format in
`docs\REVIEW_QUEUE.md`), then:
```powershell
python src\apply_decisions.py            # plan
python src\apply_decisions.py --apply    # execute
```

**B. With an LLM.** Give the LLM `data\review_queue.json` and ask it to
write `data\decisions.json` with one decision per entry (it may use
`keep`, `rename`, `move`, `quarantine`, or `delete` with
`"confirm": true`). Then run `apply_decisions.py` as above. After a
`rename`/`move` decision the file is re-marked `PARSED`, so the next
`organize_tv.py` / `organize_movies.py` run will place it properly.

## Goal: "Full cleanup pass" (recommended order for a new drive)

```powershell
python src\scan_inventory.py             # 1. catalog everything
python src\cleanup_unnecessary.py --apply# 2. remove junk first (small, safe)
python src\find_duplicates.py --apply    # 3. dedupe
python src\organize_tv.py --apply        # 4. organize complete TV seasons
python src\organize_movies.py --apply    # 5. organize movies
python src\review_queue.py               # 6. see what's left for you/LLM
python src\apply_decisions.py --apply    # 7. apply resolutions
python src\scan_inventory.py             # 8. final incremental scan
```

Run each step in plan mode first if you are unsure. After step 2, empty
source folders are removed automatically (when `DRY_RUN = False` and
`REMOVE_EMPTY_SOURCE_DIRS = True`).

## Adding a new drive later

1. Add the path to `SOURCE_DRIVES` in `src\config.py`.
2. Run the "Full cleanup pass" — the scan is incremental, so only the new
   drive's files are processed.

## Where things end up

| Location | Contents |
|---|---|
| `H:\TV\<Show> (<year>) S<NN> E<NN>\` | Complete TV seasons |
| `H:\Movies\<Title> (<year>)\` | Movies |
| `H:\Quarantine\<Movies\|TV\|UNKNOWN>\<Reason>\` | Everything the scripts set aside (duplicates, corrupt files, junk, unresolved) |
| `data\media_inventory.db` | The inventory (SQLite) |
| `data\logs\` | One timestamped log per run |
| `data\reports\` | Plan reports (CSV + JSON) |
| `data\review_queue.json` / `.md` | The unresolved-files queue |
| `data\decisions.json` | Your/LLM's resolutions (input to apply_decisions) |
