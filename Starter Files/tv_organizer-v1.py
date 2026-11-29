"""
tv_organizer.py - TV Series Media Scanner, Deduplicator & TheTVDB Organizer

=============================================================================
PREREQUISITES CHECKLIST:
1. Install Python packages: `pip install requests guessit openai`
2. Install FFmpeg (`winget install Gyan.FFmpeg`) so `ffprobe` is in Windows PATH.
3. Configure all paths, API keys, and flags inside `config.py`.
=============================================================================
"""

import os
import re
import json
import sqlite3
import subprocess
import csv
import requests
from guessit import guessit
from openai import OpenAI

# Import user configuration
import config


def init_db(db_path: str) -> sqlite3.Connection:
    """Creates the SQLite manifest to track files, drive roots, metadata, and plans."""
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS media_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            drive_root TEXT,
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
    """Runs ffprobe to inspect video height, bitrate, audio, and subtitle streams."""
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
    """Scores a media file using weights defined in config.py."""
    score = 0.0
    score += meta["height"] * config.SCORE_WEIGHT_HEIGHT
    score += (meta["bitrate"] / 1_000_000) * config.SCORE_WEIGHT_BITRATE_MBPS

    if any(lang in config.PREFERRED_LANGUAGES for lang in meta["audio"]):
        score += config.SCORE_BONUS_PREFERRED_AUDIO
    if any(lang in config.PREFERRED_LANGUAGES for lang in meta["subs"]):
        score += config.SCORE_BONUS_PREFERRED_SUBS

    return round(score, 2)


def parse_filename_with_llm(filename: str) -> dict:
    """Uses local LLM via OpenAI-compatible API when guessit fails on messy names."""
    client = OpenAI(base_url=config.LOCAL_LLM_URL, api_key="not-needed")
    prompt = (
        f"Extract the TV series title, season number, and episode number from this filename: '{filename}'. "
        "Respond ONLY with valid JSON using keys: 'title' (string), 'season' (int), 'episode' (int)."
    )
    try:
        response = client.chat.completions.create(
            model=config.LOCAL_LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
        )
        raw_text = response.choices[0].message.content.strip()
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

    if isinstance(episode, list):
        episode = episode[0]

    if (not title or season is None or episode is None) and config.USE_LOCAL_LLM_FALLBACK:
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
            raise ValueError("ACTION REQUIRED: Set your valid TVDB_API_KEY in config.py.")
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
                if s_num and s_num > 0:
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


def format_episode_count(total_eps: int) -> str:
    """
    Formats episode count with a minimum of 2 digits, scaling automatically
    for 3-digit (or larger) episode counts (e.g., 8 -> '08', 120 -> '120').
    """
    width = max(2, len(str(total_eps)))
    return f"{total_eps:0{width}d}"


def scan_drives(conn: sqlite3.Connection):
    """Walks all configured Windows drives and catalogs video files into SQLite."""
    cursor = conn.cursor()
    for root_dir in config.SOURCE_DRIVES:
        if not os.path.exists(root_dir):
            print(f"[WARN] Drive/Path not found, skipping: {root_dir}")
            continue

        print(f"[SCAN] Crawling {root_dir}...")
        for dirpath, _, filenames in os.walk(root_dir):
            for fname in filenames:
                ext = os.path.splitext(fname)[1].lower()
                if ext not in config.VIDEO_EXTENSIONS:
                    continue

                full_path = os.path.join(dirpath, fname)
                cursor.execute("SELECT id FROM media_files WHERE file_path = ?", (full_path,))
                if cursor.fetchone():
                    continue

                file_size = os.path.getsize(full_path)
                meta = get_ffprobe_metadata(full_path)
                score = calculate_quality_score(meta)
                title, season, episode = parse_episode_info(full_path)

                cursor.execute("""
                    INSERT INTO media_files (
                        drive_root, file_path, file_size, parsed_title, season, episode,
                        video_height, bitrate, audio_langs, sub_langs, quality_score
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    root_dir,
                    full_path,
                    file_size,
                    title,
                    season,
                    episode,
                    meta["height"],
                    meta["bitrate"],
                    ",".join(meta["audio"]),
                    ",".join(meta["subs"]),
                    score,
                ))
        conn.commit()


def plan_organization(conn: sqlite3.Connection, tvdb: TVDBClient):
    """
