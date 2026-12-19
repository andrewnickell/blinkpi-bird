# Architecture

One Python process (FastAPI via uvicorn) serves the API, media and static front-end, and runs a few daemon threads. `blinkybird serve` is a **supervisor**: it spawns `python -m bird.cli _serve` as a child and, if an update request file exists after the child exits cleanly, runs the standalone installer and restarts. (`bird/cli.py`)

## Clip lifecycle

```
Blink camera ─▶ Sync Module USB ─▶ blink_usb_bridge.sync (capture.py: Capture.sync_once, JournalDestination)
                                                    │  push_clip(local_path, filename, clip metadata)
 manual import (POST /api/import) / data/inbox ─────┤
                                                    ▼
                                      Pipeline._ingest  → copy to data/clips/<id>.mp4, row in visits (status 'queued')
                                                    ▼
                         Pipeline.work thread: work_once
                           1. queued visit?  → Pipeline.process
                                 ffprobe duration; ffmpeg grabs 4 frames (15/40/65/85%) or 1 if image analysis is off
                                 sharpest frame → data/thumbs/<id>.jpg
                                 camera profile 'archive' → status 'archived' (no model)
                                 else classifier (TFLite, crop = camera crop or global crop) → predictions + evidence
                                 optional wildlife second pass (only when bird model has no accepted match)
                                 status: ready | no_bird | needs_model | error
                           2. else audio queue step (AudioQueue.step): BirdNET, one 3-s window per step, load-aware
                                                    ▼
                    Library (in-memory index rebuilt when journal_meta.revision changes) → API → browser
```

- `id` is a 64-hex content hash. Media URLs: `/media/<id>/clip` and `/media/<id>/thumb`.
- Status values: `queued`, `processing`, `ready`, `no_bird`, `archived`, `needs_model`, `error`. `processing` is reset to `queued` at startup.
- Video work always preempts audio (`audio.reason = "video_priority"`, audio model unloaded). Live view and USB capture also pause audio.
- Naming: a visit takes its title from the accepted visual result (needs ≥2 agreeing frames above the threshold); otherwise an accepted audio detection (labeled Heard); a manual correction always wins. See `identification.py`.

## Threads and background services (all daemon threads)

| Thread | Defined in | Does |
|---|---|---|
| `Pipeline.watch` | `pipeline.py` | Scans `data/inbox`, wakes the worker, triggers capture sync on the poll interval and storage cleanup if enabled |
| `Pipeline.work` | `pipeline.py` | The single inference worker loop (video first, then audio) |
| `UpdateService` | `updates.py` | Low-frequency `git fetch` check; never installs without explicit approval |
| `webpush` | `push.py` | Every 30 s checks the real journal for new alert-worthy visits when subscriptions exist |
| `scheduled-backups` | `schedule.py` | Rotating ZIP backups to a folder on a mounted volume; skips if the drive is absent |
| LiveView | `live.py` | asyncio, on demand; FFmpeg frames served from `/api/live/frame` |

Lifespan wiring is in `create_app` (`bird/app.py`): `register_family`, `schedule.register`, `push.register`, `install_guide`, `install_journal`, then middleware.

## Request path (middleware order in `app.py`)
1. `Family.guard` (`family.py`) — sets `request.state.role` to `open`, `owner`, or `viewer`; blocks unauthenticated and non-private-transport requests when accounts are enabled.
2. For POST/PUT/PATCH/DELETE: require header `X-Bird-Client: journal` and a same-origin `Origin`; return 409 during backup-restore maintenance.
3. Handler runs. Response gets `Cache-Control: private, no-store` (except `/static/`), `X-Content-Type-Options`, `Referrer-Policy`, and the CSP.
4. `GET /` injects `data-role="<role>"` into `<body>`; the front-end reads it (`isFamilyViewer`, CSS `body[data-role=viewer]`).

## Two journals
`active_store()` returns the demo store when `config.demo_mode` is on, else the real store. `demo.py` builds an isolated journal under `data/demo` with USFWS photos turned into short clips by FFmpeg, plus an optional real BirdNET reference recording. Capture and real clip processing pause in demo mode.

## On-disk layout (under `--home`, default `.`)
```
config.local.json            settings (git-ignored)
data/birds.sqlite3           journal DB (WAL)
data/clips/ thumbs/ inbox/ capture/   media, thumbnails, drop folder, USB working area
data/blink-auth.json         Blink token (0600) — never backed up
data/family.sqlite3          accounts/sessions — never backed up
data/webpush/vapid.pem, devices.json  push keys/subscriptions — never backed up
data/backups/                journal ZIP exports
data/updates/                update requests/installer
data/demo/                   isolated demo journal
models/                      birds.tflite, labels.txt, birdnet-2.4.tflite, birdnet-labels.txt, birdnet-names.json, birdnet-range.tflite, wildlife.tflite (git-ignored; fetched by scripts/)
```

## Front-end in one paragraph
Static multi-script SPA (no bundler). `index.html` contains every page and dialog; `app.js` owns state and rendering and calls `refresh()` on an interval; other scripts attach features by element id. Details and load order in [frontend-map.md](frontend-map.md). The service worker (`sw.js`) only serves an offline notice for navigation and handles push events; it deliberately caches nothing.

## Integrated BlinkPi
`blink_usb_bridge/` is the upstream capture engine as first-class modules (SMB/rclone destination code retained, not used). The installer sets up a USB gadget, the app service, and a root-owned fixed-action helper (`scripts/usb_helper.py`) so the web app never gets generic mount/shell access. See [UPSTREAM.md](../../UPSTREAM.md).
