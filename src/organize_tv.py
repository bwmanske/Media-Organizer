r"""
organize_tv.py - Organize TV episodes into complete-season directories
=============================================================================
For every TV file in the inventory that is still on disk:
  1. Looks up the show on TheTVDB v4 (official name, premiere year,
     episode counts per season, English episode names).
  2. Groups files by (official show, season).
  3. When a season is COMPLETE (every episode TheTVDB reports for that
     season is present), the episodes are moved into:
         <TV_DESTINATION_ROOT>\<Show> (<premiere year>) S<NN> E<NN>\
     with each file named:
         <Show> S<NN>E<NN> - <Episode Name>.<ext>
     If the files are already in a directory whose name carries the correct
     show name, the year / season / episode count in that directory name is
     verified; a wrong directory is renamed in place, and all files of the
     same show+season are consolidated into it.
  4. Incomplete seasons are left in place (config.ORGANIZE_PARTIAL_SEASONS
     can change this) and listed in the report with their missing episodes.
  5. Shows that cannot be matched on TheTVDB go to the review queue.

Usage:
    python src\organize_tv.py            # plan mode: writes a report
    python src\organize_tv.py --apply    # performs the moves
=============================================================================
"""

import json
import os
import re
import time

import common
import config
from common import logger

SCRIPT = "organize_tv"

# Matches "<Show> (<year>) S<NN> E<NN>" directory names.
SEASON_DIR_RE = re.compile(
    r"^(?P<show>.+?)\s*\((?P<year>\d{4})\)\s*S(?P<season>\d{1,3})"
    r"\s+E(?P<eps>\d{1,4})$")


class TVDBClient:
    """Handles authentication and metadata lookups on TheTVDB v4."""

    def __init__(self, api_key: str, pin: str = ""):
        import requests
        self._requests = requests
        self.base_url = "https://thetvdb.com"
        self.token = self._login(api_key, pin)
        self.headers = {"Authorization": f"Bearer {self.token}"}
        self.series_cache = {}
        self.eng_ep_cache = {}

    def _login(self, api_key: str, pin: str) -> str:
        if api_key in ("", "YOUR_THETVDB_V4_API_KEY_HERE"):
            raise ValueError("TVDB_API_KEY is not set in config.py")
        payload = {"apikey": api_key}
        if pin:
            payload["pin"] = pin
        resp = self._requests.post(f"{self.base_url}/login", json=payload,
                                   timeout=15)
        resp.raise_for_status()
        return resp.json()["data"]["token"]

    def _get(self, path: str, params: dict = None) -> dict:
        time.sleep(0.2)  # stay well under the API rate limit
        resp = self._requests.get(f"{self.base_url}{path}",
                                  headers=self.headers, params=params,
                                  timeout=15)
        resp.raise_for_status()
        return resp.json()

    def lookup_series(self, title: str) -> dict:
        """
        Searches TheTVDB for a series. Returns:
          {tvdb_id, name, year, season_counts {season: n},
           episodes_map {(season, episode): raw episode dict},
           candidates [top 5 names]}
        or {} when nothing is found.
        """
        if title in self.series_cache:
            return self.series_cache[title]

        data = self._get("/search", {"query": title, "type": "series"})
        results = data.get("data", [])
        if not results:
            self.series_cache[title] = {}
            return {}

        best = results[0]
        tvdb_id = best.get("tvdb_id")
        official_name = best.get("name", title)
        year = best.get("year")

        ext = self._get(f"/series/{tvdb_id}/extended", {"meta": "episodes"})
        season_counts = {}
        episodes_map = {}
        for ep in (ext.get("data") or {}).get("episodes", []):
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
            "candidates": [r.get("name") for r in results[:5]],
        }
        self.series_cache[title] = info
        return info

    def get_english_episode_name(self, episode_id: int,
                                 fallback_data: dict) -> str:
        """
        Fetches the verified English episode name. Returns "" when no valid
        English title exists.
        """
        if episode_id in self.eng_ep_cache:
            return self.eng_ep_cache[episode_id]

        eng_name = ""
        try:
            data = self._get(f"/episodes/{episode_id}/translations/eng")
            eng_name = (data.get("data") or {}).get("name") or ""
        except Exception:  # noqa: BLE001 - 404s are expected for some eps
            eng_name = ""

        if not eng_name and (fallback_data or {}).get("nameLanguage") == "eng":
            eng_name = (fallback_data or {}).get("name") or ""

        eng_name = (eng_name or "").strip()
        if eng_name.upper() in {"TBA", "TBD", "TO BE ANNOUNCED"}:
            eng_name = ""
        self.eng_ep_cache[episode_id] = eng_name
        return eng_name


def parse_season_dir_name(dirname: str):
    """
    Parses a '<Show> (<year>) S<NN> E<NN>' directory name.
    Returns {show, year, season, eps} or None.
    """
    m = SEASON_DIR_RE.match(dirname)
    if not m:
        return None
    return {"show": m.group("show"), "year": int(m.group("year")),
            "season": int(m.group("season")), "eps": int(m.group("eps"))}


def season_dir_name(show: str, year: int, season: int, ep_count: int) -> str:
    return common.sanitize_windows_name(
        config.TV_SEASON_DIR_TEMPLATE.format(show=show, year=year,
                                             season=season,
                                             ep_count=ep_count))


def episode_file_name(show: str, season: int, episode: int,
                      episode_name: str, ext: str) -> str:
    name = config.TV_EPISODE_FILE_TEMPLATE.format(
        show=show, season=season, episode=episode,
        episode_name=episode_name or config.UNKNOWN_EPISODE_NAME, ext=ext)
    return common.sanitize_windows_name(name)


def main():
    log_path = common.setup_logger("organize_tv")
    args, mode = common.parse_args(
        "Organize complete TV seasons into '<Show> (Year) Sxx Exx' "
        "directories.")
    conn = common.init_db()
    common.banner(SCRIPT, mode, log_path)

    # Files queued only because the API key was missing are retried once a
    # key is available.
    rows = common.get_files(
        conn, "media_type = ? AND (status IN (?, ?) OR (status = ? AND"
        " review_reason = ?))",
        (common.MEDIA_TV, common.STATUS_PARSED, common.STATUS_PLANNED,
         common.STATUS_NEEDS_REVIEW, "No TVDB API key"))
    rows = [r for r in rows if os.path.exists(r["file_path"])]
    logger.info(f"Considering {len(rows)} TV files on disk.")
    if not rows:
        logger.info("Nothing to do.")
        conn.close()
        return

    # --- TheTVDB availability -------------------------------------------
    if config.TVDB_API_KEY in ("", "YOUR_THETVDB_V4_API_KEY_HERE"):
        logger.warning("TVDB_API_KEY is not set in config.py. All TV files "
                       "are being placed in the review queue.")
        for r in rows:
            common.queue_for_review(conn, r["id"], "No TVDB API key",
                                    {"parsed_title": r["parsed_title"]})
        common.generate_review_queue(conn)
        logger.info("Review queue updated. Set the key and re-run.")
        conn.close()
        return

    try:
        tvdb = TVDBClient(config.TVDB_API_KEY, config.TVDB_PIN)
    except Exception as e:  # noqa: BLE001
        logger.error(f"TheTVDB login failed: {e}")
        conn.close()
        return

    # --- Resolve every unique title --------------------------------------
    series_by_title = {}
    for r in rows:
        title = r["official_name"] or r["parsed_title"]
        if not title or title in series_by_title:
            continue
        try:
            info = tvdb.lookup_series(title)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"TheTVDB lookup failed for {title!r}: {e}")
            info = {}
        if not info:
            logger.warning(f"[TVDB] No match for {title!r}")
            for row in rows:
                if (row["official_name"] or row["parsed_title"]) == title:
                    common.queue_for_review(
                        conn, row["id"], "No metadata match",
                        {"parsed_title": title})
            series_by_title[title] = None
            continue
        if not common.titles_match(title, info["name"]):
            logger.warning(f"[TVDB] Ambiguous match for {title!r}: "
                           f"candidates {info['candidates']}")
            for row in rows:
                if (row["official_name"] or row["parsed_title"]) == title:
                    common.queue_for_review(
                        conn, row["id"], "Ambiguous metadata match",
                        {"parsed_title": title,
                         "candidates": info["candidates"]})
            series_by_title[title] = None
            continue
        series_by_title[title] = info
        logger.info(f"[TVDB] {title!r} -> {info['name']} ({info['year']}) "
                    f"tvdb_id={info['tvdb_id']}")

    # --- Group files by (official show, season) ---------------------------
    groups = {}
    group_info = {}
    for r in rows:
        title = r["official_name"] or r["parsed_title"]
        info = series_by_title.get(title)
        if info is None or r["season"] is None or r["episode"] is None:
            continue
        key = (info["name"], info["year"], r["season"])
        groups.setdefault(key, []).append(r)
        group_info[key] = info

    plan_rows = []
    moves = 0
    for (show, year, season), files in sorted(groups.items()):
        info = group_info[(show, year, season)]
        expected = info["season_counts"].get(season)
        have = sorted({f["episode"] for f in files
                       if f["episode"] is not None})
        missing = ([e for e in range(1, (expected or 0) + 1)
                    if e not in have] if expected else None)
        complete = (expected is not None and missing == [])

        if not complete and not config.ORGANIZE_PARTIAL_SEASONS:
            plan_rows.append({
                "show": show, "year": year, "season": season,
                "status": "INCOMPLETE - left in place",
                "have": len(have), "expected": expected,
                "missing_episodes": ",".join(map(str, missing or [])),
                "files": " | ".join(f["file_path"] for f in files),
            })
            logger.info(f"[PLAN] {show} S{season:02d}: incomplete "
                        f"({len(have)}/{expected}), left in place. "
                        f"Missing: {missing}")
            continue

        # Determine the target season directory.
        # 1) Prefer a directory that already has the exact correct name.
        # 2) Else a directory with the right show name but wrong year /
        #    season / episode count -> rename it in place.
        # 3) Else create it under TV_DESTINATION_ROOT.
        correct_name = season_dir_name(show, year, season, expected or 0)
        target_dir = None
        for f in files:
            parent = os.path.dirname(f["file_path"])
            if os.path.basename(parent) == correct_name:
                target_dir = parent
                logger.info(f"[PLAN] {show} S{season:02d}: existing "
                            f"directory verified correct: {target_dir}")
                break
        if target_dir is None:
            for f in files:
                parent = os.path.dirname(f["file_path"])
                parsed_dir = parse_season_dir_name(os.path.basename(parent))
                if not (parsed_dir
                        and common.titles_match(parsed_dir["show"], show)):
                    continue
                if (parsed_dir["year"] == year
                        and parsed_dir["season"] == season
                        and parsed_dir["eps"] == (expected or 0)):
                    target_dir = parent
                    logger.info(f"[PLAN] {show} S{season:02d}: existing "
                                f"directory verified correct: {target_dir}")
                else:
                    target_dir = os.path.join(os.path.dirname(parent),
                                              correct_name)
                    plan_rows.append({
                        "show": show, "year": year, "season": season,
                        "status": "RENAME DIRECTORY",
                        "have": len(have), "expected": expected,
                        "missing_episodes": "",
                        "files": (f"{os.path.basename(parent)} -> "
                                  f"{correct_name}"),
                    })
                    logger.info(f"[PLAN] {show} S{season:02d}: directory "
                                f"name wrong ({os.path.basename(parent)!r}),"
                                f" will rename to {correct_name!r}")
                break
        if target_dir is None:
            target_dir = os.path.join(config.TV_DESTINATION_ROOT,
                                      correct_name)

        # In apply mode, perform the in-place directory rename first.
        if mode == "APPLY" and not os.path.isdir(target_dir):
            for f in files:
                parent = os.path.dirname(f["file_path"])
                if os.path.basename(parent) == correct_name:
                    break
                parsed_dir = parse_season_dir_name(os.path.basename(parent))
                if not (parsed_dir
                        and common.titles_match(parsed_dir["show"], show)):
                    continue
                try:
                    os.rename(common._long_path(parent),
                              common._long_path(target_dir))
                    logger.info(f"[APPLY] Renamed directory: {parent} -> "
                                f"{target_dir}")
                except OSError as e:
                    logger.error(f"[APPLY] Directory rename failed: "
                                 f"{parent} -> {target_dir} :: {e}")
                break

        # Plan the file moves.
        for f in files:
            ep = f["episode"]
            ep_data = info["episodes_map"].get((season, ep), {})
            ep_name = f["episode_name"] or tvdb.get_english_episode_name(
                ep_data.get("id"), ep_data)
            ext = os.path.splitext(f["file_path"])[1]
            new_name = episode_file_name(show, season, ep, ep_name, ext)
            dst = os.path.join(target_dir, new_name)
            already = (os.path.dirname(f["file_path"]) == target_dir
                       and os.path.basename(f["file_path"]) == new_name)
            plan_rows.append({
                "show": show, "year": year, "season": season,
                "status": "ALREADY ORGANIZED" if already else "MOVE",
                "have": len(have), "expected": expected,
                "missing_episodes": "",
                "files": f"{f['file_path']} -> {dst}",
            })
            if not already:
                moves += 1
                if mode == "APPLY":
                    result = common.safe_move(
                        conn, SCRIPT, mode, f["file_path"], target_dir,
                        new_name, file_id=f["id"])
                    if result["ok"]:
                        common.update_file(
                            conn, f["id"], status=common.STATUS_MOVED,
                            file_path=result["final_path"],
                            target_path=result["final_path"],
                            official_name=show, official_year=year,
                            episode_name=ep_name, tvdb_id=info["tvdb_id"])
                    else:
                        common.update_file(conn, f["id"],
                                           status=common.STATUS_FAILED)
            else:
                common.update_file(
                    conn, f["id"], status=common.STATUS_MOVED,
                    target_path=f["file_path"], official_name=show,
                    official_year=year, episode_name=ep_name,
                    tvdb_id=info["tvdb_id"])

    if plan_rows:
        csv_path, json_path = common.write_plan(
            SCRIPT, "tv_plan", plan_rows,
            ["show", "year", "season", "status", "have", "expected",
             "missing_episodes", "files"])
        logger.info(f"Plan written: {csv_path}")
        logger.info(f"               {json_path}")

    if mode == "DRY_RUN":
        logger.info(f"DRY RUN: {moves} move(s) planned, nothing was moved. "
                    "Re-run with --apply (and DRY_RUN = False in config.py).")
    else:
        logger.info(f"Applied: {moves} move(s) executed.")
        common.remove_empty_dirs()

    print(json.dumps({"tv_files": len(rows), "groups": len(groups),
                      "moves": moves, "mode": mode,
                      "log_file": log_path}, indent=2))
    conn.close()


if __name__ == "__main__":
    main()
