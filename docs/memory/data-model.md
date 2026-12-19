# Data model

## SQLite journal (`data/birds.sqlite3`, demo: `data/demo/…`) — `bird/store.py`
WAL mode. Schema is created idempotently; later columns are added by an additive `ALTER TABLE` loop (never destructive). To add a column: append to that loop, never rewrite the table.

| Table | Purpose | Key columns |
|---|---|---|
| `visits` | One row per clip/visit | `id` (64-hex content hash, PK), `source`, `camera`, `seen_at`, `imported_at`, `status`, `species`, `confidence`, `predictions` (JSON), `correction` (manual name), `reviewed`, `error`, `duration`, `thumb`, `favorite`, `dismissed`, `media_pruned`, `evidence` (JSON per-frame scores/sharpness) |
| `imports` | De-dupe key for imported sources | `source` |
| `clip_labels` | Manual label on a clip (e.g. reference clip) | `visit_id`, `species` |
| `audio_jobs` | One BirdNET job per visit | `visit_id`, `status`, `next_window`, `duration`, `analyzed_seconds`, `detections` (JSON), `evidence`, `model`, `error` |
| `field_guide` | Per-species watchlist + notes | `species` = `_name_key(name)`, `note`, `favorite` |
| `journal_meta` | Single row with `revision` | bumped by triggers on INSERT/UPDATE/DELETE of `visits`, `audio_jobs`, `clip_labels`; `Library` rebuilds its index when it changes |

Notes:
- Seen vs Heard are derived, not stored as separate tables: `Library._observations` merges visual predictions (+ evidence), audio detections, and manual names into `observations` with `source` = `visual|audio|manual`.
- `status` values: `queued, processing, ready, no_bird, archived, needs_model, error`. Startup resets `processing`→`queued`.
- Species labels are stored as "Latin (Common)" or common text; compare with `_name_key`, show with `_common`.
- A change that writes to a table outside the three revision-trigger tables (e.g. `field_guide`) does **not** bump `revision` — the Library index is not affected, so read those tables directly (as `guide.py` does).
- Timestamps are ISO-8601 UTC text; convert to local with an IANA `zone_name` (preferred) or `offset_minutes`.

## Other SQLite
`data/family.sqlite3` — `users` (name, salted PBKDF2-SHA256 600k verifier), `sessions` (token digest, expiry, 7-day TTL). Created by `python -m bird.family` (owner) and the owner UI (viewers). Not in backups.

## Settings (`config.local.json`, git-ignored) — `bird/config.py:Config`
Validated on load and save; saved atomically. Unknown keys raise at load (`Config(**raw)`), so removing a field needs a migration like the `blinkpi_url` pop.

| Group | Fields |
|---|---|
| Identity & mode | `name` (1–80 chars), `demo_mode`, `auto_update_check` |
| Capture | `capture_enabled`, `usb_retention_days` (1–90), `poll_seconds` (10–3600) |
| Image ID | `confidence_threshold`, `crop` `[l,t,r,b]` 0–1, `camera_profiles` (≤100) |
| Camera profile | `{role (≤60 chars), mode: inherit|video|audio|both|archive, crop?}` keyed by camera name |
| Location | `latitude`, `longitude` (both or neither; never in backups) |
| Storage | `storage_budget_gb` (0.1–10000), `auto_cleanup` |
| Models | `model_path`, `labels_path`, `audio_model_path`, `audio_labels_path`, `audio_names_path` |
| Blink | `blink_auth_path`, `live_camera` |
| Audio | `audio_enabled`, `audio_confidence_threshold`, `audio_max_seconds`, `audio_queue_limit`, `audio_max_cpu_percent`, `audio_min_free_mb`, `audio_max_temperature` |
| Wildlife | `wildlife_enabled` |

Adding a setting: dataclass field + `validate()` + `PUT /api/settings` model/handler in `app.py` + settings form markup + `loadSettings` in `app.js` + (if safe) `SAFE_SETTINGS` in `backups.py`.

## Files owned by features (all under `data/`)
| Path | Owner | Backed up? |
|---|---|---|
| `clips/<id>.mp4`, `thumbs/<id>.jpg` | pipeline | Optional (media toggle) |
| `inbox/` | manual drop folder | No |
| `capture/` | USB bridge working area and archival receipts | Backups include `receipts/<id>.json` members (check `backups.py` for the exact source) |
| `blink-auth.json` | `blinkybird login` (0600) | **Never** |
| `family.sqlite3` | accounts | **Never** |
| `webpush/vapid.pem`, `webpush/devices.json` | push (dir 0700, files 0600) | **Never** |
| `backup-schedule.json`, `backup-target.txt` | scheduled backups | No |
| `backups/*.zip` | manual backups | n/a |
| `updates/` | update request/installer | No |
| `demo/` | demo journal (own DB, clips, thumbs) | Demo scope only |

Scheduled backups write only to the folder named in `data/backup-target.txt` (absolute path, must exist and contain a `.blinkybird` marker file). The UI cannot set the target; the owner creates it on the Pi. If the drive is absent the run is skipped and the error is shown.

## Backup format — `bird/backups.py`
ZIP, manifest `format: "blinkpi-bird-journal"` + `version`. Members allowed by a strict regex: `database.sqlite3`, `settings.json` (SAFE_SETTINGS only), `clips/<64hex>.mp4`, `thumbs/<64hex>.jpg`, `receipts/<64hex>.json`. Restore = validate → preview → explicit confirm → **merge missing** records/media (never overwrites existing visits, names, favorites, files or settings). Demo archives restore only into demo; real into real. 8 GB cap (records-only for larger). The `format` string and version must not change casually — existing backups depend on them.

## Static data
`bird/static/field-guide.json` — 30 species, sources: Cornell All About Birds (and The Wildlife Trusts for Eurasian Magpie). `colors` is `"body wing cap"` hex triplet used by the stylized illustration in `guide.js`. `guide.py` imports its names as `CATALOG` (so unseen catalog birds can have watchlist entries). To add species: append an object with all fields; keep `name` the common name.
