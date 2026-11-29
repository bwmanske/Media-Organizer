# Prerequisites

Everything that must be in place before the Media-Organizer scripts will run.
Status below was checked live on **2026-11-29** on this machine.

## Checklist

| # | Item | Status (2026-11-29) | Action |
|---|------|---------------------|--------|
| 1 | Python 3 (3.10+) | ✅ Installed — Python 3.14.5 | None |
| 2 | FFmpeg / `ffprobe` on PATH | ✅ Installed — ffprobe 9.1 (winget `Gyan.FFmpeg`) | None |
| 3 | Python packages `requests`, `guessit`, `openai` | ✅ Installed via `requirements.txt` | None |
| 4 | LM Studio (local LLM) | ✅ Running at `http://localhost:1234/v1` | Set `LOCAL_LLM_MODEL` in `src\config.py` to a real model ID, e.g. `qwen/qwen3.8-27b` (see `http://localhost:1234/v1/models`). The LLM is optional — without it, ambiguous filenames go straight to the review queue. |
| 5 | TheTVDB v4 API key | ⚠️ **Not set** | Free key from <https://thetvdb.com> → put it in `src\config_local.py` (copy `src\config_local.example.py` first) or set the `TVDB_API_KEY` environment variable. Keys are never stored in `src\config.py` (it is committed to GitHub). Required for `organize_tv.py`. |
| 6 | TMDB API key | ⚠️ **Not set** | Free key from <https://www.themoviedb.org/settings/api> → put it in `src\config_local.py` or set the `TMDB_API_KEY` environment variable. Required for `organize_movies.py`. |
| 7 | Source drives | ✅ Both exist | `H:\Overflow\Video` (7,974 video files / 17.5 TB) and `Q:\Video` (1,099 files / 3.8 TB) are already in `SOURCE_DRIVES`. |
| 8 | Destination & quarantine folders | ⚠️ **Review** | `TV_DESTINATION_ROOT`, `MOVIE_DESTINATION_ROOT`, `QUARANTINE_DIR`, `TMP_WORK_DIR` in `src\config.py` have defaults — verify they are where you want them. |

## Install commands (Windows)

```powershell
# 1. FFmpeg (provides ffprobe)
winget install Gyan.FFmpeg
# -> close and reopen your terminal so PATH is refreshed

# 2. Python packages
cd C:\Users\brad\Documents\OpenCode\Media-Organizer
pip install -r requirements.txt
```

## Verify

```powershell
ffprobe -version          # should print the FFmpeg version
python -c "import requests, guessit, openai; print('packages OK')"
```

## Notes

- **API keys are optional for plan mode.** `scan_inventory.py`,
  `find_duplicates.py`, and `cleanup_unnecessary.py` work without any API
  key. `organize_tv.py` / `organize_movies.py` will queue their files for
  review (reason "No TVDB API key" / "No TMDB API key") until the key is set.
- **The LLM is optional.** With `USE_LOCAL_LLM_FALLBACK = False` (or the
  server off), unparseable filenames skip straight to the review queue.
- **Nothing is ever deleted** by the scripts. The only permanent deletion is
  an explicit `"action": "delete"` with `"confirm": true` in a decisions file
  applied by `apply_decisions.py`.
- **First scan is slow.** ~9,000 files × ffprobe + hashing takes a while.
  The scan is resumable — re-running only processes new or changed files.
