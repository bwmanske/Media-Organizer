"""
TV Series Media Scanner, Deduplicator & TheTVDB Organizer (Starter Script)

=============================================================================
ACTION REQUIRED BY USER BEFORE RUNNING:
=============================================================================
1. INSTALL PYTHON PACKAGES:
   Run in terminal: pip install requests guessit openai

2. INSTALL FFPROBE (Part of FFmpeg):
   Ensure `ffprobe.exe` is installed and added to your Windows System PATH.
   (Quick install via Windows Terminal: `winget install Gyan.FFmpeg`)

3. CONFIGURE SETTINGS BELOW (Lines 35-55):
   - Add your actual Windows drive paths to `SOURCE_DRIVES`.
   - Set your consolidated target root folder in `DESTINATION_ROOT`.
   - Paste your TheTVDB v4 API Key into `TVDB_API_KEY`.
   - Verify `LOCAL_LLM_URL` matches your local LM Studio / Ollama server.

4. SAFETY FIRST (DRY RUN):
   `DRY_RUN` is set to `True` by default. This script will NOT move, rename,
   or delete any files until you inspect the generated SQLite database and
   CSV report, and explicitly switch `DRY_RUN = False`.
=============================================================================
"""

import os
import re
import json
import sqlite3
import subprocess
import csv
from pathlib import Path
import requests
from guessit import guessit
from openai import OpenAI

# =============================================================================
# [USER CONFIGURATION] - EDIT THESE VALUES BEFORE RUNNING
# =============================================================================
SOURCE_DRIVES = [
    r"D:\TV_Shows",
    r"E:\Media\Series",
    # Add additional Windows drive paths here
]

DESTINATION_ROOT = r"F:\Consolidated_TV"
DB_PATH = "media_inventory.db"
DRY_RUN_REPORT = "dry_run_plan.csv"

# Get a free v4 API key from https://thetvdb.com
TVDB_API_KEY = "YOUR_THETVDB_V4_API_KEY_HERE"
TVDB_PIN = ""  # Optional: Only required if using a user-supported subscription key

# Local LLM Configuration (LM Studio default endpoint)
USE_LOCAL_LLM_FALLBACK = True
LOCAL_LLM_URL = "http://localhost:1234/v1"
LOCAL_LLM_MODEL = "local-model"  # LM Studio uses whatever model is currently loaded

# Supported video extensions
VIDEO_EXTENSIONS = {".mkv", ".mp4", ".avi", ".m4v", ".ts", ".wmv"}

# Safety toggle: Keep True to preview all actions without modifying files
DRY_RUN = True
# =============================================================================


def init_db(db_path: str) -> sqlite3.Connection:
    """Creates the SQLite manifest to track files, metadata, and duplicates."""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS media_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_path TEXT UNIQUE,
            file_size INTEGER,
            parsed_title TEXT,
            season INTEGER,
            episode INTEGER,
            video_height INTEGER,
            bitrate INTEGER,
            audio_langs TEXT,
            sub_langs TEXT,
            quality_score REAL,
            tvdb_id INTEGER,
            official_name TEXT,
            official_year TEXT,
            season_total_episodes INTEGER,
            status TEXT DEFAULT 'SCANNED',
            target_path TEXT
        )
    """)
    conn.commit()
    return conn


def get_ffprobe_metadata(file_path: str) -> dict:
    """
    Runs ffprobe to inspect video height, bitrate, audio, and subtitle streams.
    Requires ffprobe.exe to be installed and in your Windows PATH.
    """
    cmd = [
        "ffprobe",
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        file_path
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        data = json.loads(result.stdout)
    except FileNotFoundError:
        raise RuntimeError(
            "CRITICAL: 'ffprobe' was not found. Install FFmpeg and add it to your Windows PATH."
        )
    except Exception as e:
        print(f"[WARN] ffprobe failed on {file_path}: {e}")
        return {"height": 0, "bitrate": 0, "audio": [], "subs": []}

    height = 0
    bitrate = int(data.get("format", {}).get("bit_rate", 0))
    audio_langs = set()
    sub_langs = set()

    for stream in data.get("streams", []):
        codec_type = stream.get("codec_type")
        lang = stream.get("tags", {}).get("language", "und").lower()

        if codec_type == "video":
            height = max(height, int(stream.get("height", 0)))
        elif codec_type == "audio":
            audio_langs.add(lang)
        elif codec_type == "subtitle":
            sub_langs.add(lang)

    return {
        "height": height,
        "bitrate": bitrate,
        "audio": sorted(list(audio_langs)),
        "subs": sorted(list(sub_langs)),
    }


def calculate_quality_score(meta: dict) -> float:
    """
    [CUSTOMIZE THIS] Ranks duplicate files across drives.
    Higher score wins and is kept during consolidation.
    """
    score = 0.0
    # 1. Prioritize resolution (e.g., 1080p > 720p)
    score += meta["height"] * 10
    # 2. Tie-break with bitrate (converted to Mbps)
    score += (meta["bitrate"] / 1_000_000) * 5
    # 3. Bonus for English audio or subtitles
    if "eng" in meta["audio"] or "en" in meta["audio"]:
        score += 50
    if "eng" in meta["subs"] or "en" in meta["subs"]:
        score += 25
    return round(score, 2)


def parse_filename_with_llm(filename: str) -> dict:
    """Uses local LLM via OpenAI-compatible API when guessit fails to parse messy names."""
    client = OpenAI(base_url=LOCAL_LLM_URL, api_key="not-needed")
    prompt = (
        f"Extract the TV series title, season number, and episode number from this filename: '{filename}'. "
        "Respond ONLY with valid JSON using keys: 'title' (string), 'season' (int), 'episode' (int)."
    )
    try:
        response = client.chat.completions.create(
            model=LOCAL_LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
        )
        raw_text = response.choices[0].message.content.strip()
        # Strip markdown code fences if the model includes them
        raw_text = re.sub(r"^```json|```$", "", raw_text, flags=re.MULTILINE).strip()
        return json.loads(raw_text)
    except Exception as e:
        print(f"[WARN] Local LLM fallback failed for '{filename}': {e}")
        return {}


def parse_episode_info(file_path: str) -> tuple:
    """Attempts fast rule-based parsing first, falling back to Local LLM if needed."""
    filename = os.path.basename(file_path)
    guess = guessit(filename)

    title = guess.get("title")
    season = guess.get("season")
    episode = guess.get("episode")

    # Handle multi-episode files (e.g., E01E02) by taking the first episode number
    if isinstance(episode, list):
        episode = episode[0]

    if (not title or season is None or episode is None) and USE_LOCAL_LLM_FALLBACK:
        print(f"[LLM] Parsing ambiguous file: {filename}")
        llm_res = parse_filename_with_llm(filename)
        title = title or llm_res.get("title")
        season = season if season is not None else llm_res.get("season")
        episode = episode if episode is not None else llm_res.get("episode")

    return title, season, episode


class TVDBClient:
    """Handles authentication and metadata lookups against TheTVDB v4 API."""

    def __init__(self, api_key: str, pin: str = ""):
        self.base_url = "https://thetvdb.com"
        self.token = self._login(api_key, pin)
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.series_cache = {}

    def _login(self, api_key: str, pin: str) -> str:
        if api_key == "YOUR_THETVDB_V4_API_KEY_HERE":
            raise ValueError("ACTION REQUIRED: Set your valid TVDB_API_KEY in the script configuration.")
        payload = {"apikey": api_key}
        if pin:
            payload["pin"] = pin
        resp = requests.post(f"{self.base_url}/login", json=payload, timeout=15)
        resp.raise_for_status()
        return resp.json()["data"]["token"]

    def lookup_series(self, title: str) -> dict:
        """Searches TheTVDB for official series name, year, and season episode counts."""
        if title in self.series_cache:
            return self.series_cache[title]

        resp = requests.get(
            f"{self.base_url}/search",
            headers=self.headers,
            params={"query": title, "type": "series"},
            timeout=15,
        )
        resp.raise_for_status()
        results = resp.json().get("data", [])
        if not results:
            return {}

        best_match = results[0]
        tvdb_id = best_match.get("tvdb_id")
        official_name = best_match.get("name", title)
        year = str(best_match.get("year", "0000"))

        # Fetch extended series info to get episode counts per season
        ext_resp = requests.get(
            f"{self.base_url}/series/{tvdb_id}/extended",
            headers=self.headers,
            params={"meta": "episodes"},
            timeout=15,
        )
        season_counts = {}
        if ext_resp.status_code == 200:
            episodes = ext_resp.json().get("data", {}).get("episodes", [])
            for ep in episodes:
                s_num = ep.get("seasonNumber")
                if s_num and s_num > 0:  # Exclude Specials (Season 0)
                    season_counts[s_num] = season_counts.get(s_num, 0) + 1

        info = {
            "tvdb_id": tvdb_id,
            "name": official_name,
            "year": year,
            "season_counts": season_counts,
        }
        self.series_cache[title] = info
        return info


def sanitize_windows_name(name: str) -> str:
    """Removes characters illegal in Windows folder/file names."""
    return re.sub(r'[<>:"/\\|?*]', "", name).strip()


def scan_drives(conn: sqlite3.Connection):
