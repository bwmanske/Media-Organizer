# Review Queue

The review queue is the hand-off point between the scripts and a human or
an LLM. Files land here whenever the scripts cannot resolve them with
confidence.

## When files get queued

| Reason | Source |
|---|---|
| `Unparseable filename` | guessit and the LLM both failed |
| `Low-confidence parse` | LLM answered but confidence < 0.5, or missing S/E/year |
| `No TVDB API key` / `No TMDB API key` | organizer ran without credentials |
| `No metadata match` | title not found on TheTVDB/TMDB |
| `Ambiguous metadata match` | top API candidate doesn't clearly match the parsed title (candidates are in the context) |
| `Unresolved` | default reason for quarantine decisions |

## Files

| File | Purpose |
|---|---|
| `data\review_queue.json` | Machine-readable queue — feed this to an LLM. |
| `data\review_queue.md` | Human-readable queue. |
| `data\decisions.json` | Your (or the LLM's) resolutions — input to `apply_decisions.py`. |

Regenerate the queue any time with:

```powershell
python src\review_queue.py
```

## Queue entry format (`review_queue.json`)

```json
{
  "generated_at": "2026-11-26T14:03:11",
  "count": 1,
  "entries": [
    {
      "id": 42,
      "file_path": "H:\\Overflow\\Video\\weird folder\\xkcd 2019 1080p.mkv",
      "file_size": 734003200,
      "media_type": "UNKNOWN",
      "parsed": {
        "title": "xkcd",
        "season": null,
        "episode": null,
        "year": 2019,
        "source": "LLM",
        "confidence": 0.4
      },
      "reason": "Low-confidence parse",
      "context": {
        "ffprobe": {
          "height": 1080, "bitrate": 4600000, "duration": 1271.4,
          "video_codec": "h264", "audio": ["eng"], "subs": []
        }
      },
      "suggested_action": ["rename", "move", "quarantine", "delete", "keep"],
      "added_at": "2026-11-26T14:03:11"
    }
  ]
}
```

## Decisions format (`decisions.json`)

```json
{
  "decisions": [
    {
      "id": 42,
      "action": "move",
      "new_title": "X-Kcd Documentary",
      "year": 2019,
      "media_type": "MOVIE",
      "target_path": "H:\\Movies\\X-Kcd Documentary (2019)\\X-Kcd Documentary (2019).mkv",
      "note": "LLM identified it as a documentary"
    }
  ]
}
```

### Fields

| Field | Required | Applies to | Meaning |
|---|---|---|---|
| `id` | yes | all | Inventory id from the queue entry. |
| `action` | yes | all | `keep` \| `rename` \| `move` \| `quarantine` \| `delete`. |
| `new_title` | no | rename/move | Corrected title (stored in the inventory). |
| `season` / `episode` / `year` | no | rename/move | Corrected S/E/year. |
| `media_type` | no | rename/move/quarantine | `TV` \| `MOVIE` \| `UNKNOWN`. |
| `target_path` | no | rename/move | Full destination path. For `rename` without it, the file is renamed in place using a name derived from the corrected fields. |
| `quarantine_reason` | no | quarantine | Must be one of `QUARANTINE_REASONS` in config (default `Unresolved`). |
| `confirm` | **yes for delete** | delete | Must be `true` or the decision is skipped. |
| `note` | no | all | Free text, stored in the log. |

### Action semantics

- **`keep`** — the file stays exactly where it is; marked `RESOLVED`.
- **`rename`** — parsed fields updated in the inventory; file renamed in
  place (or to the basename of `target_path`).
- **`move`** — parsed fields updated; file moved to `target_path`.
- **`quarantine`** — file moved to `Quarantine\<Type>\<reason>\`.
- **`delete`** — permanent deletion. Requires `"confirm": true`.

After `rename`/`move`, the file is marked `PARSED`, so the next
`organize_tv.py` / `organize_movies.py` run places it in the library
properly.

## Workflow with an LLM

1. `python src\review_queue.py` — regenerate the queue.
2. Give the LLM `data\review_queue.json` (and this document) and ask it to
   write `data\decisions.json` with one decision per entry. Useful prompt:
   > Here is a JSON review queue of media files that could not be
   > organized automatically. For each entry, decide one of keep / rename /
   > move / quarantine / delete (delete only with "confirm": true and only
   > when the file is clearly junk). Write the result as decisions.json
   > following the documented format.
3. `python src\apply_decisions.py` — plan mode shows what will happen.
4. `python src\apply_decisions.py --apply` — execute (with
   `DRY_RUN = False` in config).
5. Re-run the organizers so renamed/moved files get placed.

## Workflow by hand

Same, except you edit `data\decisions.json` yourself (a few entries at a
time is fine — the file is processed in order and each decision is
independent).
