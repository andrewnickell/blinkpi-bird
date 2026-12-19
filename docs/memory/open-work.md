# Open work

Refresh at the end of every session. Ordered roughly by value to the project goal (a reliable, delightful backyard journal for the recipient). Snapshot 2026-12-18.

## 1. Commit and publish the working tree
Uncommitted since `114af30`: `family.py`, `push.py`, `schedule.py`, `journal.py`, `guide.py`, `static/{extras,guide,family,push}.{js,css}`, `field-guide.json`, `login.html`, `FAMILY.md`, `WEB_PUSH.md`, `tests/test_{family,push}.py`, edits to `app.py`, `backups.py`, `demo.py`, `library.py`, `live.py`, `store.py`, `app.js`, `index.html`, `sw.js`, `viewer.js`, `pyproject.toml`, plus this memory system. The user decides when to commit/push (they have done so after each batch before). `pyproject.toml` gained runtime dependencies `reportlab`, `pywebpush`, `tzdata`; `scripts/install-pi.sh` runs `pip install -e '.[live,inference]'`, so they install automatically (not yet tried on a Pi; reportlab/pywebpush wheels on Raspberry Pi OS 64-bit should be checked).

## 2. Real-hardware verification (nothing here has run on a Pi)
- USB capture from a Blink Sync Module 2 end to end; nightly maintenance helper.
- Real clip processing time on a Pi 4 (image + BirdNET together), memory, temperature/throttling; confirm the audio deferral rules; benchmark before enabling audio by default or considering multi-bird detection.
- Whether Blink clips contain usable audio.
- Blink live view with a real account; `LiveView.telemetry` (battery/online) actually populated by `blinkpy` — attribute names were assumed.
- Tailscale Serve HTTPS + family login across the proxy (`X-Forwarded-Proto`).
- Web push delivery on Chrome (Android), Safari (installed iOS app), desktop.
- PWA install on iPhone/Android; photo frame/kiosk on a tablet or TV; hover/PiP behavior.

## 3. Test gaps
Done 2026-12-18: guide, journal (briefing/frame/annual), scheduled backups, grouped visits, viewer route allow-list (see [running-and-testing.md](running-and-testing.md)); CI now syntax-checks every JS file.
Remaining:
- JavaScript behavior has no automated tests. Consider a small Playwright smoke (briefing, photo frame, kiosk, guide dialog, backup schedule panel) based on `tests/check_ui.py`.
- Hover previews, PiP and the recording timeline with real detections are only manually checked.
- Video-pipeline and audio tests skip on this Windows machine (no FFmpeg); rely on CI or install FFmpeg locally.

## 4. Known rough edges / follow-ups
- Kiosk mode only hides chrome and enlarges text; no auto-rotating content and no idle timeout. The photo frame covers the "TV display" need but they are separate buttons.
- Briefing "since you last visited" is per-browser; it shows "today" for fresh browsers.
- Scheduled backups: no UI to pick the drive/folder (by design); the steps are in README ("Family, alerts and automatic backups") and the panel text. A guided "test this drive" button could help the recipient's helper.
- Field guide: 30 species only; unseen birds outside the catalog have no guide text. Consider growing to ~60–100 common North American feeder species using the same schema and Cornell/FeederWatch sources, with a one-time review of each fact. Keep facts short and source-linked.
- `app.py` is ~660 lines and still the home of most routes; moving groups into modules (like `journal.py`) would help, but only with test coverage first.
- The hover preview fetches video metadata/playback from the Pi; consider a dedicated tiny preview rendition if it proves heavy on real hardware.
- Picture-in-picture for live view is a canvas workaround; Safari support unverified.
- Appearance control lacks a keyboard shortcut; shortcuts dialog lists only the keys that exist.

## 5. Unbuilt ideas (from the user-approved suggestion lists)
Custom illustrated logo; bird identification quiz from the user's own photos/calls; feeder maintenance log (refills, cleaning, seed→species); seasonal migration tracker across years; multiple birds per clip (deferred — Pi benchmark first); share-card with branding beyond the JPEG; import of the existing birdsong box's detections as a separate "heard nearby" source (see [ROADMAP.md](../../ROADMAP.md) option 1).

## 6. Next-session starter checklist
1. `git status` and read [session-log.md](session-log.md)'s last entry.
2. Run `.venv/Scripts/python.exe -m pytest -q`.
3. Pick from section 3 (tests) before adding features; update [feature-status.md](feature-status.md) as items move.
