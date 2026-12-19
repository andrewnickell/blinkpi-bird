# Front-end map (`bird/static/`)

No bundler, no framework, no TypeScript. Plain classic scripts + CSS served from `/static/`. Everything is in `index.html` (all pages and dialogs); scripts attach behavior by element id. `login.html` is a standalone page used when family accounts require sign-in.

## Load order (index.html `<head>`)
1. `appearance.js` (not deferred) — sets `<html data-theme="light|dark">` before first paint; localStorage `blinkybird-appearance` = `light|dark|system`; wires `[data-appearance]` buttons.
2. Deferred, executed in this order: `family.js` → `app.js` → `guide.js` → `push.js` → `schedule.js` → `extras.js` → `insights.js` → `setup.js` → `viewer.js`.
3. Stylesheets: `style.css` → `journal.css` → `insights.css` → `setup.css` → `viewer.css` → `family.css` → `guide.css` → `push.css` → `extras.css`. Later files override earlier ones. `viewer.css` also contains the dark-theme variable swap and the calendar/viewer styles.

Scripts depend on earlier ones for globals (e.g. `extras.js` uses `state`, `api`, `scoped`, `openVisit` from `app.js`). `app.js` calls `window.refreshExtras?.()` so it tolerates `extras.js` not yet being loaded.

## Global scope warning
All files are classic scripts sharing one global lexical scope. A top-level `const`/`let`/`class` with the same name in two files throws `SyntaxError` and the **whole second file fails to run**. `function` declarations silently overwrite each other. Wrap new feature code in an IIFE or `const feature = (() => {...})()` when practical, and grep `bird/static/*.js` before adding top-level names.

## Files

| File | Owns |
|---|---|
| `app.js` (~1060 lines) | `$`, `state`, `api()`, `action()`, `toast()`, `escape()`, `common()`, `date()/time()`, rendering of Latest/visitor book/collection/status, camera scope (`scoped()`, `scopeRevision`), live view panel, visit dialog (`openVisit`, corrections, audio evidence), camera profiles & crop editor, storage/backup/update settings, recap, notifications, camera dashboard (`renderCameraGrid`), species profile (`openProfile`), main `refresh()` on a 2.5 s interval |
| `viewer.js` | Recording viewer: playlist/prev-next/swipe/keyboard (←/→/Space/F/E/D/Esc), fullscreen expand, calendar in Recap (`drawMonth`), install button |
| `guide.js` | `fieldGuide` IIFE: loads `field-guide.json`, species browse/search in Collection, species page rendering (`render`, `portrait`), watchlist star, notes save |
| `extras.js` | Morning briefing & On-this-day (`refreshExtras`), recording timeline (`renderTimeline`), camera battery/online chips (`cameraIndicators`), photo frame, kiosk mode, shortcuts (`/`, `?`), annual PDF download, hover previews, picture-in-picture |
| `insights.js` | `loadInsights`: weekly highlights, activity heatmap, life list; follows camera + date |
| `setup.js` | First-run wizard, Pi health panel; localStorage `fieldnotes-setup` |
| `push.js` | Background alerts panel (service worker subscription, quiet hours) |
| `schedule.js` | Automatic-backups panel in Settings → Storage (`GET/PUT /api/backup-schedule`); owner only |
| `family.js` | `isFamilyViewer`, sign-out, family access panel, owner/viewer identity chip |
| `appearance.js` | Light/dark/system |
| `sw.js` | Offline notice for `/` navigation; `push` and `notificationclick` handlers. Caches nothing on purpose |
| `field-guide.json` | 30-species offline guide: `name, latin, colors ("body wing cap" hex), marks, fact, food, source` |
| `bird.svg`, `branch.svg`, `icon-192.png`, `icon-512.png`, `manifest.webmanifest`, `demo-*.jpg` | Brand, PWA, demo photos |

## Pages and navigation
Sections with `class="page"`: `#journal`, `#collection`, `#recap`, `#cameras`, `#settings`. Sidebar buttons `.nav[data-page=…]` switch pages (`go()` in `app.js`); `state.page` holds the current one. Settings has tabs via `#settings-nav` (Cameras, Identification, Storage, Notifications, System). Mobile (<850 px) turns the rail into a bottom nav.

Camera scope: the top-right `#filter-camera` select applies to journal, species, recap, insights and extras via `scoped(path)` (appends `camera=`). Changing it bumps `scopeRevision`; async renderers capture the revision and bail if it changed — copy that pattern for any new fetch.

## Element conventions
- Dialogs are native `<dialog>`: `#visit-dialog`, `#bird-profile`, `#frame-view`, `#keys-dialog`, `#restore-dialog`, `#update-dialog`, `#cleanup-dialog`, `#setup-guide`.
- Owner-only UI is marked `data-owner-only`; `body[data-role=viewer]` CSS in `family.css` hides it (plus settings nav, upload, demo actions). Hiding is cosmetic — the server enforces it.
- Cards: `visitCard(v)` → `<button class="visit-card" data-visit="id">`; call `wireVisits(container)` after inserting.
- Live window: `#live-window` holds either `<img id="live-frame">` (polled every 500 ms) or `<video id="demo-video">` in demo.
- localStorage keys: `blinkybird-appearance`, `blinkybird-kiosk`, `blinkybird-last-open`, `bird-notifications`, `fieldnotes-setup`. Always wrap in try/catch (private windows).

## Theming
- Light variables on `:root` (`style.css`, `journal.css`): `--paper --surface --raised --ink --pine --secondary --muted --line --control --moss --warning --danger`.
- Dark: `viewer.css` redefines them on `body` when `:root[data-theme=dark]`, including `--confidence-*-ink/-bg` for badges. New components should use variables only — no hard-coded colors — and need no separate dark rules. Verify both themes.
- Confidence badge grades: `high`, `likely`, `review`, `manual`, `reference`.

## Responsive and accessibility rules in use
- Breakpoints: 1100, 850 (bottom nav), 650 (tight).
- Touch targets ≥44 px for buttons. Honor `prefers-reduced-motion` (hover previews are skipped).
- Dynamic regions use `aria-live`; icon-only buttons need `aria-label`.

## Adding a front-end feature (checklist)
1. Markup in `index.html` (ids, `data-owner-only` where relevant); styles in the closest CSS file using variables.
2. New script? Add `<script src defer>` in the right order **and** CI already runs `node --check` on every `bird/static/*.js`.
3. New GET API route readable by viewers? Add to `READS` in `family.py`.
4. Use `api()` (adds `X-Bird-Client`, reloads on 401) and `escape()` every interpolated value.
5. Test desktop + phone width, light + dark, owner + viewer.
