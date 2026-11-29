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
import shutil
import hashlib
import logging
import sqlite3
import subprocess
import csv
from datetime import datetime
import requests
from guessit import guessit
from openai import OpenAI

import config


def setup_logger() -> str:
    """Configures dual logging to both console and a timestamped .log file."""
    os.makedirs(config.LOG_DIRECTORY, exist_ok=True)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    log_filename = f"TV organizer-{timestamp}.log"
    log_path = os.path.join(config.LOG_DIRECTORY, log_filename)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.FileHandler(log_path, encoding="utf-8"),
            logging.StreamHandler()
        ]
    )
    return log_path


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
            episode_name_eng TEXT,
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
        logging.warning(f"ffprobe failed on {file_path}: {e}")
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
        logging.warning(f"Local LLM fallback failed for '{filename}': {e}")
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
        logging.info(f"[LLM] Parsing ambiguous file: {filename}")
        llm_res = parse_filename_with_llm(filename)
        title = title or llm_res.get("title")
        season = season if season is not None else llm_res.get("season")
        episode = episode if episode is not None else llm_res.get("episode")

    return title, season, episode


class TVDBClient:
    """Handles authentication and metadata/English translation lookups on TheTVDB v4."""

    def __init__(self, api_key: str, pin: str = ""):
        self.base_url = "https://thetvdb.com"
        self.token = self._login(api_key, pin)
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.series_cache = {}
        self.eng_ep_cache = {}

    def _login(self, api_key: str, pin: str) -> str:
        if api_key == "YOUR_THETVDB_V4_API_KEY_HERE":
            raise ValueError("ACTION REQUIRED: Set your valid TVDB_API_KEY in config.py.")
        payload = {"apikey": api_key}
        if pin:
            payload["pin"] = pin
        resp = requests.post(f"{self.base_url}/login", json=payload, timeout=15)
        resp.raise_for_status()
        return resp.json()["data"]["token"]

    def get_english_episode_name(self, episode_id: int, fallback_data: dict) -> str:
        """
        Fetches the verified English episode name from TheTVDB v4 translation endpoint.
        Returns empty string "" if no valid English title exists.
        """
        if episode_id in self.eng_ep_cache:
            return self.eng_ep_cache[episode_id]

        eng_name = ""
        try:
            resp = requests.get(
                f"{self.base_url}/episodes/{episode_id}/translations/eng",
                headers=self.headers,
                timeout=15,
            )
            if resp.status_code == 200:
                eng_name = (resp.json().get("data") or {}).get("name") or ""
        except Exception as e:
            logging.warning(f"Failed fetching English translation for episode ID {episode_id}: {e}")

        # Fallback check if primary episode record itself is explicitly tagged 'eng'
        if not eng_name and fallback_data.get("nameLanguage") == "eng":
            eng_name = fallback_data.get("name") or ""

        eng_name = eng_name.strip()
        # Filter out generic placeholder titles
        if eng_name.upper() in {"TBA", "TBD", "TO BE ANNOUNCED"}:
            eng_name = ""

        self.eng_ep_cache[episode_id] = eng_name
        return eng_name

    def lookup_series(self, title: str) -> dict:
        """Searches TheTVDB for official series name, year, and season episode metadata."""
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
        episodes_map = {}  # (season, episode) -> raw episode dict

        if ext_resp.status_code == 200:
            episodes = ext_resp.json().get("data", {}).get("episodes", [])
            for ep in episodes:
                s_num = ep.get("seasonNumber")
                e_num = ep.get("number")
                if s_num and s_num > 0 and e_num is not None:
                    season_counts[s_num] = season_counts.get(s_num, 0) + 1
                    episodes_map[(s_num, e_num)] = ep

        info = {
            "tvdb_id": tvdb_id,
            "name": official_name,
            "year": year,
            "season_counts": season_counts,
            "episodes_map": episodes_map,
        }
        self.series_cache[title] = info
        return info


