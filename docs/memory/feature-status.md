# Feature status ledger

Legend — **Verified** levels: `unit` = Python tests; `browser` = driven in a real browser against the demo (desktop and/or phone width); `hardware` = real Pi/Blink/phone. Nothing is verified at `hardware` level yet. "Uncommitted" = in the working tree but not in any git commit as of 2026-12-18 (HEAD `114af30`).

Update this table whenever a feature changes. Keep "Gaps" honest.

## Capture and identification
| Feature | Where | Status | Verified | Gaps |
|---|---|---|---|---|
| USB capture from Blink Sync Module 2 | `capture.py`, `blink_usb_bridge/`, `scripts/install-pi.sh`, `scripts/usb_helper.py` | Built | unit (fake destinations) | Never run on a Pi/Blink |
| Manual clip import / inbox | `app.py /api/import`, `pipeline.scan_inbox` | Built | unit | — |
| Image species ID (TFLite, multi-frame agreement) | `pipeline.py`, `classifier.py`, `identification.py` | Built | unit, demo | Model accuracy on real feeder footage unknown |
| Per-camera profiles (role, mode, crop) | `config.py`, `app.py`, `app.js` | Built | unit, browser | — |
| Visual crop editor (draw on camera frame) | `app.js` (`drawCrop`…) | Built | browser | — |
| Smart thumbnails (sharpest frame + evidence) | `pipeline.thumbnail_index` | Built | unit | — |
| Local BirdNET audio ID (clip audio) | `audio.py` | Built | unit, real-model check in CI (`verify_audio.py`) | Pi performance unmeasured; Blink clips' audio quality unknown |
| Regional/seasonal sanity check | `regional.py` | Built | API checked (PA, AU coords) | Optional; needs lat/long |
| Wildlife (squirrel etc.) second pass | `wildlife.py` | Built, optional | unit; browser | Only runs when bird model has no accepted match |
| Manual corrections, No bird, undo | `app.py PATCH`, `app.js` | Built | unit, browser | — |
| Quick review (confirm / change / no bird) | `app.js`, viewer | Built | browser | — |

## Journal and discovery
| Feature | Where | Status | Verified | Gaps |
|---|---|---|---|---|
| Visitor book (search, filters, collapsible, pages of 60) | `library.py query`, `app.js` | Built | unit, browser | — |
| Group repeat visits (optional checkbox) | `library.py` (`grouped`), `app.js` `.run-count`, `viewer.js` | Built, **uncommitted** | browser | unit (`test_grouped_runs_…`). Rule: same camera + species, gaps ≤120 s, not needing review |
| Daily recap, discoveries (first seen/heard) | `library.py`, `app.js` | Built | unit, browser | — |
| Backyard life list, milestones | `insights.py`, `insights.js` | Built | unit, browser | — |
| Activity heatmap, weekly highlights | `insights.py/.js` | Built | unit, browser | — |
| Calendar browsing with sighting dots | `viewer.js` | Built | browser (incl. DST test) | — |
| Camera picker (top-right, All cameras) | `app.js` `scoped()` | Built | browser (2 sample cameras) | Real multi-camera account untested |
| Morning briefing + On this day | `journal.py briefing`, `extras.js` | Built, **uncommitted** | browser (demo) | Python tests for `briefing()` and the endpoint; "since last visit" uses localStorage after 2 h away (JS untested) |
| Photo frame slideshow | `journal.py /api/frame-photos`, `extras.js` | Built, **uncommitted** | unit (`/api/frame-photos`), browser (demo) | Fullscreen/wake-lock best effort |
| Kiosk mode | `extras.js/.css` | Built, **uncommitted** | browser toggle only | Visual pass on a real tablet/TV not done |
| Keyboard shortcuts (`/`, `?`, viewer keys) | `extras.js`, `viewer.js` | Built | viewer swipe/keys exercised in earlier browser checks; `/` and `?` not exercised | — |
| Recording timeline of heard moments | `extras.js renderTimeline` | Built, **uncommitted** | Marks positioned via CSSOM (inline `style=` is blocked by CSP — fixed 2026-12-18); checked with a faked visit object, computed `left/width` set; not seen with a real detection | Needs a visit with detections and `duration`; dialog must be open to see it |
| Hover previews | `extras.js` | Built, **uncommitted** | Not exercised (needs real mouse hover) | Loads video from the Pi on hover (450 ms delay, one at a time, skipped during live view) |
| Picture-in-picture (live + recording) | `extras.js` | Built, **uncommitted** | Only button show/hide logic | PiP window itself untested; live uses canvas→captureStream |
| Annual PDF report | `journal.py annual` (ReportLab), `extras.js` | Built, **uncommitted** | unit (PDF bytes, headers, validation), demo returned a 2 MB PDF | PDF layout not visually reviewed |
| Share/download best still as JPEG with watermark | `viewer.js` (canvas → `toBlob`) | Built | browser (earlier session) | — |
| Full-screen viewer, swipe, arrows | `viewer.js` | Built | browser (desktop + phone) | — |

## Field guide
| Feature | Where | Status | Verified | Gaps |
|---|---|---|---|---|
| Offline guide, 30 species | `static/field-guide.json`, `guide.js` | Built, **uncommitted** | browser (30 cards, profile renders) | Facts not independently re-checked against sources; unseen species not in the 30 get no guide text |
| Species page: portrait, marks/food/source link, season chart, calls, notes | `guide.js`, `guide.css`, `guide.py` | Built, **uncommitted** | browser (Oriole/Goldfinch), unit (`test_guide.py`) | — |
| Watchlist (star) and notes | `guide.py`, `guide.js` | Built, **uncommitted** | unit: independent note/star saves, catalog vs journal species, viewer gets no notes, 403 on PUT | Browser save flow not exercised |
| Bird profiles (history, photos, matching calls) | `app.js openProfile`, `library.profile` | Built | unit, browser | — |

## Access, alerts, ops
| Feature | Where | Status | Verified | Gaps |
|---|---|---|---|---|
| Tailscale status panel (link, copy, setup help) | `tailscale.py`, `app.js checkTailscale` | Built | unit (simulated states) | Real Tailscale untested |
| Family accounts (owner + read-only viewers) | `family.py`, `family.js/.css`, `login.html`, [FAMILY.md](../../FAMILY.md) | Built, **uncommitted** | unit (`test_family.py`, 3 tests) | Viewer allow-list is hand-maintained but guarded by a route-enumeration test; real HTTPS proxy untested |
| Background web-push alerts | `push.py`, `push.js`, `sw.js`, [WEB_PUSH.md](../../WEB_PUSH.md) | Built, **uncommitted** | unit (`test_push.py`) | Real delivery (Chrome/Safari) untested |
| Scheduled backups to a mounted drive | `schedule.py`, `schedule.js`, Settings → Storage | Built, **uncommitted** | unit (`test_schedule.py`); browser: panel loads, unconfigured drive gives the clear error, saving a plan with a marked folder persists | Never run against a real mounted drive; panel had **no JS wiring** until 2026-12-18; target folder is set by hand on the Pi (documented in README) |
| Manual journal backup/restore | `backups.py` | Built | unit (12 tests), browser | — |
| Storage budget + cleanup preview | `storage.py`, settings UI | Built | unit | — |
| Capture health + Pi health monitor | `app.py`, `setup.py`, `setup.js` | Built | unit, browser | Temperature/throttle only meaningful on Pi |
| Camera battery/online chips | `live.py telemetry`, `extras.js` | Built, **uncommitted** | Demo placeholder only | Depends on blinkpy exposing `battery`/`online`; only populated after a live-session/camera list call |
| Update check + approved install with rollback | `updates.py`, `update_runner.py` | Built | unit | Not run on a Pi |
| Setup wizard (3 steps) | `setup.js` | Built | browser | — |
| PWA install, manifest, icons | `manifest.webmanifest`, `sw.js` | Built | files verified | Install flow on iOS/Android untested |
| Light/dark/system sidebar control | `appearance.js` | Built | browser | — |
| Redesigned recording dialog | `index.html`, `viewer.css` | Built | browser | — |
| Demo mode (2 cameras, USFWS photos, real birdsong reference) | `demo.py`, `reference.py` | Built | unit, browser | — |

## Ideas from the suggestion lists that are **not** built
Custom illustrated logo; bird identification quiz; feeder maintenance log (refills, cleaning, seed preference); seasonal migration tracker across years; multiple-bird-per-clip detection (deliberately deferred — needs Pi benchmark); share-sighting card beyond the JPEG download. See [open-work.md](open-work.md).
