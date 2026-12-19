# Backend map (`bird/`)

Python 3.11+ package, FastAPI. Entry: `bird/cli.py:main` (`blinkybird serve|login|_serve`). App factory: `bird/app.py:create_app(root, start_worker)`. Line counts are approximate (2026-12-18).

## Modules

| Module | Role | Notes |
|---|---|---|
| `app.py` (~660) | App factory, all core routes, middleware, media, settings, demo, updates, backups API, live API | Biggest file; `create_app` closes over `settings`, `store`, `pipeline`, `library()`, `active_store()`, `demo`, `live` |
| `config.py` | `Config` dataclass + `validate()`, `Settings` (atomic save to `config.local.json`), `analyze_camera(camera, channel)` | Add new settings here **and** in the settings UI and `PUT /api/settings` model |
| `store.py` | SQLite `Store`: schema, additive migrations, revision triggers, `serialize`, `enqueue_audio` | See [data-model.md](data-model.md) |
| `pipeline.py` | `Pipeline`: ingest, inbox scan, clip processing, worker loop, maintenance flag | The single worker |
| `capture.py` | `Capture`, `JournalDestination`, USB ops via fixed root helper | Bridges `blink_usb_bridge` into `Pipeline.ingest` |
| `classifier.py` | TFLite image classifier, crop, multi-frame evidence | Never invents a prediction |
| `audio.py` | `AudioQueue`, BirdNET model wrapper, resource guards, 3-s windows | Single thread; yields between windows |
| `identification.py` | Combines visual/audio/manual evidence into a title + confidence grade | Grades: manual, high (≥.90), likely, review, reference |
| `wildlife.py` | Optional second-pass non-bird detector (e.g. squirrel) | Runs only if bird model has no accepted match; kept out of bird totals |
| `regional.py` | BirdNET range model: flags unlikely species by location+week | Needs lat/long; cached by location+week |
| `library.py` | `Library`: in-memory chronological index; discoveries, summary, species, profile, query, recap | Rebuilt when `journal_meta.revision` changes. `_camera_rows(camera)` is the shared accessor |
| `insights.py` | Weekly highlights, activity heatmap, life list, camera-scoped summaries | Read-only |
| `journal.py` | `GET /api/briefing`, `/api/frame-photos`, `/api/annual.pdf` (ReportLab) | Read-only over the archive; `install_journal(app, library, settings, demo)` |
| `guide.py` | `GET/PUT /api/guide`: watchlist (`favorite`) and notes per species, monthly activity | `CATALOG` is built from `static/field-guide.json` at import |
| `family.py` | Optional owner/viewer accounts, sessions, login throttle, `guard` middleware, `python -m bird.family` CLI | Allow-list `READS` for viewers — see gotchas |
| `push.py` | `PushService`: VAPID keys, subscriptions, alert rules, quiet hours, worker thread | Files under `data/webpush/` |
| `schedule.py` | `ScheduledBackups`: designated-folder rotating backups, `GET/PUT /api/backup-schedule` | Skips when drive missing |
| `backups.py` | `BackupManager`: ZIP export, validated preview, non-destructive merge restore | Excludes credentials, models, USB images, location, accounts, push |
| `storage.py` | `ClipStorage`: video budget, cleanup preview/apply | Protects favorites, pending jobs, clips still on USB buffer |
| `live.py` | `LiveView`: on-demand Blink live frames via blinkpy+FFmpeg; camera list; `telemetry` (battery/online) | One session at a time; ~90 s |
| `tailscale.py` | Reads local Tailscale state for Settings → System | Does not expose peers |
| `setup.py` | Pi health readings and backlog estimates (`system_health`) | `WorkerTimings` |
| `demo.py` | Isolated demo journal, sample cameras, audio demo | |
| `reference.py` | Pinned BirdNET-Pi reference recording (hash-verified download on explicit action) | |
| `updates.py`, `update_runner.py` | Git update check; approved fast-forward install with rollback | Installer is copied outside Git before the app shuts down |
| `blink_usb_bridge/` | Embedded upstream BlinkPi engine (`sync`, `sm2`, `destinations`, `prune`, `wipe`, `config`) | `prune`/`wipe` not installed |

## API routes

Viewer = may a signed-in family *viewer* call it (see `READS`/`RECORDING` in `family.py`). Everything not listed there is owner-only when accounts are on.

**Status & settings** (`app.py`): `GET /api/status` (viewer), `GET /api/tailscale`, `GET/PUT /api/settings`, `GET /api/capture/health` (viewer), `GET /api/system/health`, `GET /api/storage`, `POST /api/storage/cleanup`, `POST /api/audio/queue`, `POST /api/demo`, `POST /api/demo/audio/sample`.

**Updates** (`app.py`): `GET /api/updates`, `POST /api/updates/check`, `GET /api/updates/review`, `POST /api/updates/install`.

**Journal data** (`app.py`, viewer): `GET /api/visits`, `GET /api/visits/{id}`, `GET /api/library` (search/filter/sort/page, `grouped`), `GET /api/discoveries`, `GET /api/recap`, `GET /api/insights`, `GET /api/species`, `GET /api/summary`, `GET /api/bird-profile`, `GET /media/{id}/clip|thumb`.

**Journal edits** (owner): `POST /api/import`, `PATCH /api/visits/{id}` (species/no_bird/heard), `PATCH /api/visits/{id}/favorite`, `POST /api/visits/{id}/retry`, `POST /api/visits/{id}/audio/retry`, `POST /api/reclassify`, `POST /api/capture/sync`.

**Backups** (`app.py` + `schedule.py`, owner): `GET/POST /api/backups`, `GET /api/backups/{id}/download`, `POST /api/backups/preview`, `POST /api/backups/restore`, `DELETE /api/backups/uploads/{id}`, `GET/PUT /api/backup-schedule`.

**Live** (`app.py`): `POST /api/live/cameras|start|stop` (owner), `GET /api/live/frame` (viewer).

**Extras**: `GET /api/briefing`, `GET /api/frame-photos`, `GET /api/annual.pdf`, `GET /api/guide` (viewers; note text only for owner), `PUT /api/guide` (owner).

**Accounts** (`family.py`): `POST /api/family/login|logout`, `GET/POST/PUT /api/family/viewers`, `DELETE /api/family/viewers/{name}`.

**Push** (`push.py`, owner): `GET /api/push/key`, `POST /api/push/status|subscribe|unsubscribe|test`.

**Pages**: `GET /` (injects role), `GET /sw.js`, static under `/static/*`.

## Common cross-cutting helpers
- `library()._camera_rows(camera)` — chronological rows with parsed observations for a camera ("" = all).
- `_name_key(name)` / `_common(name)` in `library.py` — normalize species keys / strip scientific name from "Latin (Common)" labels. Use them everywhere species are compared.
- `_bounds(day_from, day_to, offset_minutes, zone_name)` — local-day bounds; prefer `zone_name` (IANA) so DST is correct.
- `settings.config.analyze_camera(camera, "video"|"audio")` — gate any new analysis by the per-camera profile.
