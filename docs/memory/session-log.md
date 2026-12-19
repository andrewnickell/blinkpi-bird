# Session log

Append-only, newest last. Each entry: what changed, what is unverified, next steps. Keep entries short; details belong in the topical files.

## 2026-12-17 — Foundation (commits `63e2111` … `15c2c06`)
Initial commit; integrated BlinkPi capture engine with demo mode and prompted updates (`134c176`); local BirdNET audio analysis with video-priority scheduling (`e532c68`); real birdsong demo clip (`5881cc5`); auto-naming with confidence badges and editable labels (`cb69437`); evidence checks, discoveries, recaps, library filters, backups (`15c2c06`). Idea origin: gift for the user's father, 3D-printed Blink feeder + Pi 4 + this app (see [product-context.md](product-context.md)).

## 2026-12-17 — Cameras and review (`66e9a74`, `94059c6`, `945e93f`)
Live camera picker + collapsible filters; per-camera profiles, capture health, storage budget with cleanup preview, quick review (confirm/change/no bird); "Fieldnotes" UI redesign inspired by a user-supplied reference: top-right camera selector with All cameras, side-by-side panels, mobile bottom nav, two demo cameras with USFWS photos.

## 2026-12-18 — Profiles, Tailscale, life list, rename, viewer (`50aad15`, `300398b`, `bce64d0`, `5246951`, `114af30`)
Bird profiles, regional range check, smart thumbnails, visual crop editor, camera dashboard, tabbed Settings (`50aad15`). Tailscale status panel (`300398b`). Heatmap, weekly highlights, backyard life list, wildlife detection, shareable JPEG, Pi health monitor, dark mode, PWA install, calendar, swipe viewer, first-run wizard (`bce64d0`). Renamed to **blinkybird** keeping legacy names (`5246951`). Sidebar sun/monitor/moon control and redesigned recording dialog (`114af30`). Work was done in an earlier assistant session (Codex); two runs ended on usage limits and were resumed.

## 2026-12-18 — Companion features, field guide, extras (uncommitted)
Started by the previous assistant, finished in a Claude Code session:
- Done in the previous session: backend + HTML for family accounts, web push, scheduled backups, field guide (`guide.py`, `field-guide.json`, `guide.js`), journal views (`journal.py`), grouped visits, camera telemetry.
- Found on resume: `index.html` referenced `extras.js`, `extras.css`, `guide.css` that did not exist, and `app.js` called `refreshExtras`, `renderTimeline`, `cameraIndicators` — the page would have thrown on load. Wrote those three files (briefing, On this day, photo frame, kiosk, shortcuts, timeline, camera status chips, hover preview, picture-in-picture, annual PDF button; field-guide styling). Guarded the `refreshExtras` call in `app.js`.
- Verified in a browser on the demo: briefing text, frame opens/advances/closes, kiosk toggle, 30 guide cards, species page, camera chips (demo placeholder), annual PDF endpoint (200 PDF). 142 tests passed, 22 skipped (no FFmpeg here).
- Memory pass: found and fixed a CSP bug (inline `style=` on timeline marks) while documenting; created `AGENTS.md`, `CLAUDE.md`, and `docs/memory/*`.
- **Unverified:** everything on real hardware; hover previews, PiP, timeline with real audio detections, kiosk on a real display; no tests for guide/journal/schedule or any JS.
- **Next:** see [open-work.md](open-work.md) — commit decision, test gaps, README updates for the new features, hardware checks.

## 2026-12-18 — Cleanup of known gaps (uncommitted)
- Added 17 tests (159 pass, 22 skip): `test_guide.py`, `test_journal.py`, `test_schedule.py`, a `grouped=True` library test, and a route-enumeration test that pins which GET routes family viewers can reach.
- Found dead UI: the Automatic backups panel in Settings → Storage had markup but no script. Wrote `static/schedule.js` (loaded after `push.js`); verified in the browser (panel loads, missing-drive error shown, plan saved against a marked folder).
- CI now runs `node --check` on all `bird/static/*.js`. README gained "Every morning, and every visitor" and "Family, alerts and automatic backups" sections (including the `backup-target.txt` + `.blinkybird` setup) and no longer says there is no login.
- Memory docs updated to match. Still unverified: all real-hardware behavior; JS has no automated tests. Next: commit decision, then the remaining items in [open-work.md](open-work.md).
