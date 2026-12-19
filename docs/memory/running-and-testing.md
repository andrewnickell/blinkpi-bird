# Running and testing

## Setup
```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[test,inference,live]"      # Windows; use .venv/bin/python on Linux/Pi
python scripts/download_model.py            # bird image model -> models/birds.tflite, labels.txt
python scripts/download_audio_model.py      # BirdNET 2.4 + range model + labels (optional features)
python scripts/download_wildlife_model.py   # optional wildlife second pass
```
Models are git-ignored. FFmpeg/ffprobe must be on PATH for real clip processing, demo encoding and many tests. Pi install: `scripts/install-pi.sh` (see README); `scripts/configure_pi.py` helps guided setup.

## Run
```bash
.venv/Scripts/blinkybird.exe serve --port 8088 --home <home>        # real journal
.venv/Scripts/blinkybird.exe --demo --port 8088 --home <scratch>    # isolated sample journal
.venv/Scripts/blinkybird.exe login                                   # Blink sign-in (Pi terminal; stores data/blink-auth.json)
.venv/Scripts/python.exe -m bird.family [--home <dir>]               # create/reset the owner passphrase
```
- `--demo` sets `demo_mode: true` in that home's `config.local.json`. Use a scratch `--home` unless you intend to change the repo's config. Stop it by killing the process you started (it spawns a supervisor + child).
- Default host `127.0.0.1`; the Pi service uses `--host 0.0.0.0` behind Tailscale Serve.
- Open http://127.0.0.1:8088. Demo exits via **Exit demo** or `POST /api/demo`.

## Tests (`tests/`, pytest)
Run all: `.venv/Scripts/python.exe -m pytest -q` (~40 s). Last full run 2026-12-18: **159 passed, 22 skipped**. Show skip reasons with `-rs`.

| File | Covers |
|---|---|
| `test_app.py` | Settings, status, import, corrections, security headers, core routes |
| `test_library.py`, `test_library_api.py` | Filters, search, discoveries, recap, date handling, query validation |
| `test_pipeline.py` | Ingest/processing/thumbnails (needs FFmpeg) |
| `test_capture.py` | USB capture flow with fakes, receipts |
| `test_identification.py`, `test_evidence.py` | Naming, agreement rules, evidence |
| `test_audio.py`, `test_demo_audio.py` | BirdNET queue/scheduling (needs FFmpeg + models for some) |
| `test_wildlife.py` | Wildlife second pass |
| `test_backups.py` | Export, preview, restore, safety |
| `test_family.py` | Accounts, throttling, viewer restrictions; `test_viewer_reaches_exactly_the_approved_get_routes` fails if any GET route's viewer access drifts from `VIEWER_READS` |
| `test_guide.py` | Watchlist/notes round-trip, catalog vs journal species, monthly counts, viewers get no notes |
| `test_journal.py` | Briefing (today/since/memories), frame photos, annual PDF |
| `test_schedule.py` | Drive marker rules, hour/interval, retention (only own archives), missing-drive retry, schedule API |
| `test_push.py` | Subscriptions, alert rules, quiet hours |
| `test_insights.py`, `test_setup.py`, `test_tailscale.py`, `test_updates.py`, `test_live.py`, `test_demo.py` | As named |
| `check_ui.py` | Not a pytest file: Playwright smoke script against an isolated journal (needs `playwright install chromium`, models, audio assets); screenshots to `data/ui-check` |

**No tests exist for** any JavaScript (only `node --check` syntax in CI). See [open-work.md](open-work.md).

Skips on this machine (2026-12-18): FFmpeg missing from PATH (video pipeline, audio, demo encoding) and the reference-audio assets (`scripts/verify_audio.py`).

## CI (`.github/workflows/ci.yml`, Ubuntu, Python 3.11)
Installs FFmpeg + `.[test,inference]`, downloads models, runs `scripts/verify_audio.py` (real BirdNET against a pinned reference recording), `pytest -q`, `node --check` on every `bird/static/*.js`, `bash -n scripts/install-pi.sh`.

## Verifying UI changes
1. Start the demo on a scratch home (above).
2. Drive it with the T3 preview tools (`preview_open` → `preview_evaluate`/`preview_act`/`preview_snapshot save=true`) or Playwright. Check: desktop (≥1280) and phone width (~390), light and dark (`[data-appearance=dark]`), owner and, if relevant, viewer (`document.body.dataset.role`).
3. Look for CSP violations and uncaught errors in the console; inline `style=` attributes silently fail.
4. Demo clips have no sound; for audio UI use **Try real birdsong → Run BirdNET on this clip** (needs the audio model + FFmpeg + network once for the reference file) or fake the data object in `preview_evaluate`.
5. Dialog content has zero layout size while the `<dialog>` is closed — measure only after opening.
6. Close any preview tab you opened.

## Release/commit conventions
Commits are made only when the user asks. Earlier sessions committed and pushed to `origin/main` (`andrewnickell/blinkpi-bird`) after each feature batch with descriptive messages. Recent history: see `git log --oneline` (HEAD at snapshot: `114af30`).
