# Conventions and gotchas

Add an entry whenever something costs time. Newest traps near the top of each section.

## Security-shaped traps (easy to break, hard to notice)
1. **Family viewer allow-list.** When accounts are enabled, any route not in `READS` (exact path set) or `RECORDING` (regex for `/api/visits/<64hex>` and `/media/<64hex>/clip|thumb`) in `bird/family.py` is **owner-only**, and non-GET methods are always owner-only. A new read-only endpoint that viewers should see (briefing, frame-photos, guide, annual PDF were added this way) must be added to `READS`, or the viewer UI will 403. `tests/test_family.py::test_viewer_reaches_exactly_the_approved_get_routes` enforces this: it lists every GET route and fails until `VIEWER_READS` in the test and `READS` agree. Do the reverse check too: never add a mutation or a settings/secret-bearing read to `READS`. `status` hides the inbox path from viewers; mirror that style for any new field that leaks host details. `GET /api/guide` returns `note` only to non-viewers.
2. **CSRF/same-origin.** POST/PUT/PATCH/DELETE require `X-Bird-Client: journal` and a matching `Origin`. Use the front-end `api()` helper; raw `fetch` for mutations will 403 (GET downloads like the annual PDF still send the header for consistency).
3. **Static asset regex.** With accounts on, `/static/<name>.<ext>` is public only if the filename matches `[A-Za-z0-9_-]+` and the extension is one of `css js svg png jpg webmanifest json` (`PUBLIC_ASSET`). Any other `/static/` path returns 404. A new file type (e.g. `.webp`, `.woff2`) or a name containing a dot must be added to the regex or it will break only for signed-in setups.
4. **Private transport.** With accounts on, non-localhost requests must arrive over HTTPS (trusting forwarded headers from a local proxy such as Tailscale Serve). Plain-HTTP LAN access stops working by design.
5. **CSP.** `default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; style-src 'self'; script-src 'self'`. No inline `<script>`/`<style>`, and **inline `style="..."` attributes in generated markup are blocked** (they are silently ignored). Position or size elements with CSS classes, `<meter>`/`<progress>`, or assign through the CSSOM after insertion (`el.style.left = ...`), as `renderTimeline` in `extras.js` does (it originally used `style=` strings and would have rendered unpositioned; caught during the memory-writing pass on 2026-12-18). Fetches are same-origin only (`connect-src` falls back to `default-src`).
6. **Secrets stay out of backups and logs.** Never include `data/blink-auth.json`, `family.sqlite3`, `webpush/*`, lat/long in a backup, response, or log line. New persisted private files: create with 0600/0700 like `push.py:_save`.

## Front-end traps
- **Global name collisions** across classic scripts ⇒ SyntaxError that disables a whole file (see [frontend-map.md](frontend-map.md)).
- **Escape everything** interpolated into `innerHTML` with `escape()`. Species names, camera names, and notes are user-controlled.
- **Scope races.** Async renderers must capture `scopeRevision` (camera picker) and bail if it changed; `refresh()` runs every 2.5 s and overlaps with user actions.
- **Don't re-render on a timer if nothing changed**: `refresh()` compares a signature (`state.signature`, `renderedBook`, `dataset.signature`) to avoid flicker and lost focus. Follow that pattern.
- Viewer role: owner-only controls need `data-owner-only`; scripts that call owner-only APIs must early-return when `isFamilyViewer`.
- `dialog.requestFullscreen()` and `navigator.wakeLock` fail silently on some browsers; they are wrapped in try/catch on purpose.
- localStorage can throw (private windows) — wrap reads and writes.
- Service worker caches nothing; after editing JS/CSS a hard reload may still be needed if the browser cached static files.

## Backend traps
- **Library index staleness.** `Library` rebuilds when `journal_meta.revision` changes, which only `visits`, `audio_jobs`, `clip_labels` triggers bump. Writes to other tables (`field_guide`) must be read straight from SQL, not through `Library`.
- **Single worker.** `Pipeline.activity_lock` serializes watch/work/maintenance. Long operations (restore, cleanup) set `pipeline.maintenance`; the middleware then returns 409 for mutations. Don't take `activity_lock` in request handlers casually.
- **Audio model memory.** The BirdNET model is unloaded whenever a video job starts and in demo transitions; don't cache it elsewhere.
- **Demo vs real.** Use `active_store()` for anything that must follow demo mode; `library()` already handles which journal is active. Don't read `settings.data / "clips"` directly for media — use `demo.directory if demo_mode else settings.data` as `app.media` does.
- **Time.** Store UTC; compute local days with an IANA `zone_name` (DST-safe). `offset_minutes` alone is wrong across DST boundaries; it is a fallback.
- **Config removal.** `Config(**raw)` rejects unknown keys. Dropping a field requires popping it in `Settings.__init__` first.
- **Python versions.** CI uses 3.11; this machine's venv is 3.14. Keep syntax 3.11-compatible.
- **Models are not in git** (`models/*` ignored). Tests that need them or FFmpeg skip themselves.

## Windows development environment (this machine)
- Use `.venv/Scripts/python.exe` (system Python 3.14 has no pytest). Console scripts: `.venv/Scripts/blinkybird.exe`.
- FFmpeg was **not on the Git Bash PATH** (2026-12-18), so 22 tests (video pipeline, audio, demo encoding) skip locally; CI (Ubuntu) runs them. Treat real video-pipeline changes as unverified until CI or a machine with FFmpeg runs them.
- Files on disk have CRLF in several working copies while `.gitattributes` is `* text=auto eol=lf`; git prints "CRLF will be replaced by LF" warnings. Harmless. Multi-line `Edit` matches can fail on CRLF files — prefer single-line anchors, or `sed`/Python for bulk edits.
- `rg bird/*.py` fails in PowerShell (`os error 123`): pass a directory with `-g '*.py'` instead.
- Port 8088 is the default; the user's demo normally runs there. Don't kill a server you did not start.
- `blinkybird --demo` **mutates** `config.local.json` in `--home` (sets `demo_mode: true`). Always point `--home` at a scratch directory for tests so the repo's real config isn't changed.

## House style
- Python: small modules, one responsibility; docstring on every module (first line is quoted in [backend-map.md](backend-map.md)); `HTTPException` with a human-readable message — the UI shows it verbatim in a toast.
- Error text and UI copy are written for a non-technical user: say what happened and what to do.
- Read-only features reuse saved results; never add model inference to a request handler.
- Prefer additive DB migrations; never delete user data without a preview and explicit confirmation (see storage cleanup and backup restore flows).
- Tests: add a pytest for every new endpoint that decides access (owner/viewer) or touches time zones.
- UI markup without a script is dead: the Automatic backups panel shipped in `index.html` with no JS until 2026-12-18 (`schedule.js`). After adding markup, grep that its ids are used.
