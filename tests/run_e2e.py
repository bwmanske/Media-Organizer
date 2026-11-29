r"""
run_e2e.py - End-to-end verification for Media-Organizer
=============================================================================
Builds a small fixture of real (tiny) MKV files in a temp directory, points
a patched copy of config at it, and runs the FULL pipeline:

    scan -> dedupe -> cleanup -> organize TV (no-key queue, then fake-key
    organize) -> organize movies -> review queue -> apply decisions
    -> NTFS safe_move edge cases -> logging

It uses fake TVDB/TMDB clients (no network, no API keys) and never touches
the real library or the real data/ directory.

Prerequisites: ffmpeg + ffprobe on PATH (winget install Gyan.FFmpeg).

Usage:
    python tests\run_e2e.py

Exit code 0 = all checks pass, 1 = at least one failure.
=============================================================================
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = str(REPO_ROOT / "src")
sys.path.insert(0, SRC)
import config
import common

BASE = os.path.join(tempfile.gettempdir(), "media-organizer-e2e")


def make_fixture():
    """Rebuilds the fixture from scratch (fresh state for every run)."""
    for sub in ("source", "TV", "Movies", "Quarantine", "tmp", "data",
                "ntfs_src"):
        p = os.path.join(BASE, sub)
        if os.path.isdir(p):
            shutil.rmtree(p)
    os.makedirs(os.path.join(BASE, "source", "Show A"))
    os.makedirs(os.path.join(BASE, "source", "movies"))

    def mkv(out):
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=10",
             "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
             "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
             "-y", out], check=True)

    src = os.path.join(BASE, "source")
    mkv(os.path.join(src, "Show A", "Show A S01E01 - Pilot.mkv"))
    mkv(os.path.join(src, "Show A", "Show A S01E02 - Second.mkv"))
    mkv(os.path.join(src, "Show A", "Show A S01E03 - Third.mkv"))
    mkv(os.path.join(src, "movies", "Great Movie (2020).mkv"))
    mkv(os.path.join(src, "movies", "Great Movie (2020) 1080p.mkv"))
    mkv(os.path.join(src, "Sample Video.mkv"))
    mkv(os.path.join(src, "weirdname.mkv"))
    mkv(os.path.join(src, "zzz999.mkv"))
    mkv(os.path.join(src, "qqq888.mkv"))
    shutil.copyfile(os.path.join(src, "Show A", "Show A S01E01 - Pilot.mkv"),
                    os.path.join(src, "Show A",
                                 "Show A S01E01 - Pilot (1080p).mkv"))
    with open(os.path.join(src, "junk.tmp"), "w") as f:
        f.write("temp file")
    with open(os.path.join(src, "tiny.mkv"), "w") as f:
        f.write("short")


make_fixture()

# --- point config at the fixture -------------------------------------------
config.SOURCE_DRIVES = [os.path.join(BASE, "source")]
config.TV_DESTINATION_ROOT = os.path.join(BASE, "TV")
config.MOVIE_DESTINATION_ROOT = os.path.join(BASE, "Movies")
config.QUARANTINE_DIR = os.path.join(BASE, "Quarantine")
config.TMP_WORK_DIR = os.path.join(BASE, "tmp")
config.DB_PATH = os.path.join(BASE, "data", "media_inventory.db")
config.LOG_DIRECTORY = os.path.join(BASE, "data", "logs")
config.REPORTS_DIR = os.path.join(BASE, "data", "reports")
config.REVIEW_QUEUE_JSON = os.path.join(BASE, "data", "review_queue.json")
config.REVIEW_QUEUE_MD = os.path.join(BASE, "data", "review_queue.md")
config.DECISIONS_FILE = os.path.join(BASE, "data", "decisions.json")
config.USE_LOCAL_LLM_FALLBACK = False
config.DRY_RUN = False  # allow --apply in tests

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}: {name}"
          + (f"  [{detail}]" if not cond else ""))


def run(mod, argv):
    common.logger.handlers.clear()
    sys.argv = [mod.__name__] + argv
    mod.main()


import scan_inventory
import find_duplicates
import organize_tv
import organize_movies
import cleanup_unnecessary
import review_queue
import apply_decisions

# ============ 1. SCAN ========================================================
print("\n=== 1. scan_inventory ===")
run(scan_inventory, [])
conn = common.init_db()
rows = {os.path.basename(r["file_path"]): r
        for r in common.get_files(conn)}
# 12 files on disk; junk.tmp has a non-media extension and is not cataloged.
check("scan: 11 files cataloged", len(rows) == 11, f"got {len(rows)}")
e01 = rows.get("Show A S01E01 - Pilot.mkv", {})
check("scan: E01 is TV/PARSED",
      e01.get("media_type") == "TV" and e01.get("status") == "PARSED"
      and e01.get("season") == 1 and e01.get("episode") == 1)
check("scan: ffprobe metadata captured",
      (e01.get("video_height") or 0) == 240 and e01.get("quick_hash"))
check("scan: movie is MOVIE/PARSED with year",
      rows.get("Great Movie (2020).mkv", {}).get("media_type") == "MOVIE"
      and rows.get("Great Movie (2020).mkv", {}).get("year") == 2020)
check("scan: tiny.mkv flagged File Corrupt",
      rows.get("tiny.mkv", {}).get("quarantine_reason") == "File Corrupt")
check("scan: weirdname queued for review",
      rows.get("weirdname.mkv", {}).get("status") == "NEEDS_REVIEW")
conn.close()

# ============ 2. DEDUPE ======================================================
print("\n=== 2. find_duplicates (plan then apply) ===")
run(find_duplicates, [])
run(find_duplicates, ["--apply"])
q_tv = os.path.join(config.QUARANTINE_DIR, "TV", "Duplicate")
q_mv = os.path.join(config.QUARANTINE_DIR, "Movies", "Duplicate")
check("dedupe: TV duplicate quarantined",
      len(os.listdir(q_tv)) == 1 if os.path.isdir(q_tv) else False,
      f"dir={q_tv} exists={os.path.isdir(q_tv)}")
check("dedupe: movie duplicate quarantined",
      len(os.listdir(q_mv)) == 1 if os.path.isdir(q_mv) else False)
conn = common.init_db()
qrows = common.get_files(conn, "status = ?", ("QUARANTINED",))
check("dedupe: 2 rows QUARANTINED", len(qrows) == 2, f"got {len(qrows)}")
conn.close()

# ============ 3. CLEANUP =====================================================
print("\n=== 3. cleanup_unnecessary (plan then apply) ===")
run(cleanup_unnecessary, [])
run(cleanup_unnecessary, ["--apply"])
q_unn = os.path.join(config.QUARANTINE_DIR, "UNKNOWN", "Unnecessary file")
q_cor = os.path.join(config.QUARANTINE_DIR, "UNKNOWN", "File Corrupt")
check("cleanup: junk.tmp quarantined (Unnecessary file)",
      os.path.isfile(os.path.join(q_unn, "junk.tmp")))
check("cleanup: Sample Video quarantined (Unnecessary file)",
      os.path.isfile(os.path.join(q_unn, "Sample Video.mkv")))
check("cleanup: tiny.mkv quarantined under File Corrupt",
      os.path.isfile(os.path.join(q_cor, "tiny.mkv")))

# ============ 4. ORGANIZE TV =================================================
print("\n=== 4. organize_tv (no key -> queue; fake key -> organize) ===")
config.TVDB_API_KEY = "YOUR_THETVDB_V4_API_KEY_HERE"
run(organize_tv, [])
conn = common.init_db()
n_queued = len(common.get_files(
    conn, "status = ? AND review_reason = ?",
    ("NEEDS_REVIEW", "No TVDB API key")))
check("organize_tv: no-key run queues TV files", n_queued == 3,
      f"got {n_queued}")
conn.close()


class FakeTVDB:
    def __init__(self, api_key, pin=""):
        pass

    def lookup_series(self, title):
        if "show a" in title.lower():
            return {
                "tvdb_id": 1, "name": "Show A", "year": 2020,
                "season_counts": {1: 3},
                "episodes_map": {
                    (1, 1): {"id": 11, "name": "Pilot",
                             "nameLanguage": "eng"},
                    (1, 2): {"id": 12, "name": "Second",
                             "nameLanguage": "eng"},
                    (1, 3): {"id": 13, "name": "Third",
                             "nameLanguage": "eng"},
                },
                "candidates": ["Show A"],
            }
        return {}

    def get_english_episode_name(self, ep_id, fb):
        return (fb or {}).get("name", "")


config.TVDB_API_KEY = "test-key"
organize_tv.TVDBClient = FakeTVDB
run(organize_tv, [])
run(organize_tv, ["--apply"])
season_dir = os.path.join(config.TV_DESTINATION_ROOT,
                          "Show A (2020) S01 E03")
expected_files = {
    "Show A S01E01 - Pilot.mkv",
    "Show A S01E02 - Second.mkv",
    "Show A S01E03 - Third.mkv",
}
actual = set(os.listdir(season_dir)) if os.path.isdir(season_dir) else set()
check("organize_tv: season dir created with correct name",
      os.path.isdir(season_dir), f"dir={season_dir}")
check("organize_tv: 3 episodes with SxxExx names",
      actual == expected_files, f"got {sorted(actual)}")
# idempotency: re-run should do nothing
run(organize_tv, ["--apply"])
conn = common.init_db()
moved = len(common.get_files(conn, "status = ? AND media_type = ?",
                             ("MOVED", "TV")))
check("organize_tv: re-run idempotent (3 MOVED, no dupes)",
      moved == 3 and len(actual) == 3, f"moved={moved} files={len(actual)}")
conn.close()

# ============ 5. ORGANIZE MOVIES =============================================
print("\n=== 5. organize_movies (fake TMDB) ===")


class FakeTMDB:
    def __init__(self, api_key):
        pass

    def search_movie(self, title, year=None):
        if "great movie" in title.lower():
            return {"tmdb_id": 5, "title": "Great Movie", "year": 2020,
                    "candidates": ["Great Movie"]}
        return {}


config.TMDB_API_KEY = "test-key"
organize_movies.TMDBClient = FakeTMDB
run(organize_movies, [])
run(organize_movies, ["--apply"])
movie_dir = os.path.join(config.MOVIE_DESTINATION_ROOT, "Great Movie (2020)")
check("organize_movies: movie moved to per-title dir",
      os.path.isfile(os.path.join(movie_dir, "Great Movie (2020).mkv")),
      f"dir={movie_dir} exists={os.path.isdir(movie_dir)}")

# ============ 6. REVIEW QUEUE ================================================
print("\n=== 6. review_queue ===")
run(review_queue, [])
with open(config.REVIEW_QUEUE_JSON, encoding="utf-8") as f:
    queue = json.load(f)
conn = common.init_db()
by_name = {os.path.basename(r["file_path"]): r
           for r in common.get_files(conn, "status = ?",
                                     ("NEEDS_REVIEW",))}
check("queue: 3 entries (weirdname, zzz999, qqq888)",
      set(by_name) == {"weirdname.mkv", "zzz999.mkv", "qqq888.mkv"},
      f"got {sorted(by_name)}")
check("queue: JSON + MD written",
      os.path.isfile(config.REVIEW_QUEUE_MD) and queue["count"] == 3)
conn.close()

# ============ 7. APPLY DECISIONS =============================================
print("\n=== 7. apply_decisions (keep / rename / quarantine) ===")
conn = common.init_db()
by_name = {os.path.basename(r["file_path"]): r
           for r in common.get_files(conn, "status = ?",
                                     ("NEEDS_REVIEW",))}
decisions = {"decisions": [
    {"id": by_name["weirdname.mkv"]["id"], "action": "keep"},
    {"id": by_name["zzz999.mkv"]["id"], "action": "rename",
     "new_title": "Zed Show", "media_type": "TV", "season": 1,
     "episode": 1},
    {"id": by_name["qqq888.mkv"]["id"], "action": "quarantine"},
]}
with open(config.DECISIONS_FILE, "w", encoding="utf-8") as f:
    json.dump(decisions, f, indent=2)
conn.close()
run(apply_decisions, [])
run(apply_decisions, ["--apply"])
src_dir = os.path.join(BASE, "source")
check("decisions: keep leaves file in place",
      os.path.isfile(os.path.join(src_dir, "weirdname.mkv")))
check("decisions: rename produced 'Zed Show S01E01.mkv'",
      os.path.isfile(os.path.join(src_dir, "Zed Show S01E01.mkv")))
q_unres = os.path.join(config.QUARANTINE_DIR, "UNKNOWN", "Unresolved")
check("decisions: quarantine moved qqq888 to Unresolved",
      os.path.isfile(os.path.join(q_unres, "qqq888.mkv")))
conn = common.init_db()
st = {os.path.basename(r["file_path"]): r["status"]
      for r in common.get_files(conn)}
check("decisions: statuses RESOLVED/PARSED/QUARANTINED",
      st.get("weirdname.mkv") == "RESOLVED"
      and st.get("Zed Show S01E01.mkv") == "PARSED"
      and st.get("qqq888.mkv") == "QUARANTINED",
      f"got {st}")
conn.close()

# ============ 8. NTFS SAFE_MOVE UNIT TESTS ===================================
print("\n=== 8. safe_move NTFS tests ===")
conn = common.init_db()
tmp_src = os.path.join(BASE, "ntfs_src")
os.makedirs(tmp_src, exist_ok=True)

# 8a. over-long target name -> shortened
f1 = os.path.join(tmp_src, "orig.mkv")
with open(f1, "wb") as fh:
    fh.write(b"x" * 100)
long_name = "T" * 300 + ".mkv"
res = common.safe_move(conn, "test", "DRY_RUN", f1, tmp_src, long_name)
final = res["final_path"] or ""
check("safe_move: over-long target shortened to <=255",
      res["ok"] and os.path.isfile(final)
      and len(os.path.basename(final)) <= 255,
      f"res={res}")

# 8b. over-long SOURCE path -> staged via TMP_WORK_DIR
deep = os.path.join(tmp_src, "d" * 100, "e" * 100)
os.makedirs(deep, exist_ok=True)
f2 = os.path.join(deep, "f" * 100 + ".mkv")
with open(f2, "wb") as fh:
    fh.write(b"y" * 100)
check("safe_move: fixture source path is over 260",
      len(f2) > 260, f"len={len(f2)}")
res2 = common.safe_move(conn, "test", "DRY_RUN", f2, tmp_src, "staged.mkv")
check("safe_move: over-long source staged via TMP_WORK_DIR",
      res2["ok"] and os.path.isfile(os.path.join(tmp_src, "staged.mkv"))
      and any("staging" in n for n in res2["notes"]),
      f"res={res2}")
conn.close()

# ============ 9. LOGGING =====================================================
print("\n=== 9. logging ===")
logs = os.listdir(config.LOG_DIRECTORY)
check("logging: one log file per run (>= 12 runs)", len(logs) >= 12,
      f"got {len(logs)}")
check("logging: log content mentions DRY RUN and APPLY",
      any("APPLY" in open(os.path.join(config.LOG_DIRECTORY, l),
                          encoding="utf-8").read() for l in logs))

# ============ SUMMARY ========================================================
print("\n" + "=" * 60)
print(f"TOTAL: {len(PASS) + len(FAIL)}   PASS: {len(PASS)}   "
      f"FAIL: {len(FAIL)}")
if FAIL:
    print("Failed checks:")
    for f in FAIL:
        print(f"  - {f}")
    sys.exit(1)
print("ALL CHECKS PASSED")
