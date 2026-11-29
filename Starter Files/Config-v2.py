"""
config.py - User Configuration for TV Series Media Organizer
=============================================================================
ACTION REQUIRED BEFORE RUNNING:
Review every setting below and update paths, API keys, and flags to match
your environment before running `tv_organizer.py`.
=============================================================================
"""

# ---------------------------------------------------------------------------
# 1. DRIVE & FOLDER PATHS
# ---------------------------------------------------------------------------
# List of root directories across your Windows drives to scan for TV episodes.
SOURCE_DRIVES = [
    r"D:\TV_Shows",
    r"E:\Media\Series",
]

# Used ONLY when UPDATE_IN_PLACE = False.
# Specifies the single master root folder where deduplicated files from all
# drives will be consolidated. Ignored when UPDATE_IN_PLACE = True.
DESTINATION_ROOT = r"F:\Consolidated_TV"

# Directory where timestamped log files ("TV organizer-<date_time>.log") are saved.
# "." saves them in the same folder as this script.
LOG_DIRECTORY = "."

# ---------------------------------------------------------------------------
# 2. EXECUTION & SAFETY FLAGS
# ---------------------------------------------------------------------------
# When True:
#   - Cross-drive comparison and consolidation are disabled.
#   - Duplicates are only evaluated against other copies on the SAME drive root.
#   - Organized season folders are created directly inside each file's respective
#     SOURCE_DRIVES root folder.
# When False:
#   - Compares episodes across ALL drives in SOURCE_DRIVES to pick the single best
#     copy and moves them into DESTINATION_ROOT.
UPDATE_IN_PLACE = True

# Master safety switch.
# When True: Scans files, queries TheTVDB, and writes `DRY_RUN_REPORT` without
# creating folders, moving files, or deleting anything.
# Set to False ONLY after inspecting the CSV report.
DRY_RUN = True

# When True (and DRY_RUN = False), deletes empty subdirectories left behind after
# episode files are moved into their new organized folders. Never deletes the
# root paths listed in SOURCE_DRIVES.
REMOVE_EMPTY_SOURCE_DIRS = True

# ---------------------------------------------------------------------------
# 3. OUTPUT & DATABASE FILES
# ---------------------------------------------------------------------------
# Local SQLite database used to cache file metadata, ffprobe results, and API lookups.
DB_PATH = "media_inventory.db"

# CSV file generated at the end of a run showing every planned or executed action.
DRY_RUN_REPORT = "dry_run_plan.csv"

# ---------------------------------------------------------------------------
# 4. THETVDB V4 API CREDENTIALS
# ---------------------------------------------------------------------------
# Required: Free project API key from https://thetvdb.com
TVDB_API_KEY = "YOUR_THETVDB_V4_API_KEY_HERE"

# Optional: User subscription PIN (leave blank "" if using a standard project API key).
TVDB_PIN = ""

# ---------------------------------------------------------------------------
# 5. LOCAL LLM FALLBACK SETTINGS
# ---------------------------------------------------------------------------
# When True, sends messy/unparseable filenames to a local OpenAI-compatible
# server (like LM Studio or Ollama) to extract Series Name, Season, and Episode.
USE_LOCAL_LLM_FALLBACK = True

# Local API endpoint URL (LM Studio default is http://localhost:1234/v1).
LOCAL_LLM_URL = "http://localhost:1234/v1"

# Model identifier expected by your local server ("local-model" works for LM Studio).
LOCAL_LLM_MODEL = "local-model"

# ---------------------------------------------------------------------------
# 6. MEDIA FILE & QUALITY SCORING RULES
# ---------------------------------------------------------------------------
# File extensions treated as video episodes during drive scans (lowercase).
VIDEO_EXTENSIONS = {".mkv", ".mp4", ".avi", ".m4v", ".ts", ".wmv"}

# Weights used to rank duplicate files (higher total score wins):
SCORE_WEIGHT_HEIGHT = 10.0         # Multiplied by vertical resolution (e.g., 1080 * 10)
SCORE_WEIGHT_BITRATE_MBPS = 5.0    # Multiplied by overall bitrate in Mbps
SCORE_BONUS_PREFERRED_AUDIO = 50.0 # Added if preferred audio language is present
SCORE_BONUS_PREFERRED_SUBS = 25.0  # Added if preferred subtitle language is present

# ISO 639-2/639-1 language codes rewarded by the bonuses above.
PREFERRED_LANGUAGES = {"eng", "en"}
