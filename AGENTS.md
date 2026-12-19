# AGENTS.md — start here

blinkybird is a local-first birdwatching journal for a Raspberry Pi 4. It captures clips from Blink cameras, identifies birds locally (image model + BirdNET audio), and serves a private web app (FastAPI + vanilla JS) that is also an installable phone app. It began as a gift for the maintainer's father, so the experience matters as much as the engineering. The repo is `andrewnickell/blinkpi-bird`. The product was renamed "blinkybird"; the repo, service names, and `blinkpi-bird` launcher keep the old name on purpose.

**This file is the index.** Long-form project memory lives in [`docs/memory/`](docs/memory/README.md). Read only what your task needs; do not read everything.

## Which file answers which question

| If you need to… | Read |
|---|---|
| Understand the product, audience and hard constraints (Pi 4 budget, privacy, no cloud) | [docs/memory/product-context.md](docs/memory/product-context.md) |
| Know how clips flow through the system, which threads run, where data lives on disk | [docs/memory/architecture.md](docs/memory/architecture.md) |
| Find the Python module / API route for a change | [docs/memory/backend-map.md](docs/memory/backend-map.md) |
| Change the UI: script order, globals, element ids, CSS files, dark mode | [docs/memory/frontend-map.md](docs/memory/frontend-map.md) |
| Touch the database, config fields, backups, or files on disk | [docs/memory/data-model.md](docs/memory/data-model.md) |
| Check whether a feature exists, where it lives, and how well it is verified | [docs/memory/feature-status.md](docs/memory/feature-status.md) |
| Avoid known traps (viewer allow-list, CSP, CSRF header, global JS names, Windows quirks) | [docs/memory/conventions-and-gotchas.md](docs/memory/conventions-and-gotchas.md) |
| Run the app, run tests, drive the browser for verification | [docs/memory/running-and-testing.md](docs/memory/running-and-testing.md) |
| Learn why something is built a certain way before changing it | [docs/memory/decisions.md](docs/memory/decisions.md) |
| Pick the next task / see untested areas and ideas not built | [docs/memory/open-work.md](docs/memory/open-work.md) |
| See what happened in earlier sessions | [docs/memory/session-log.md](docs/memory/session-log.md) |

User-facing docs (do not duplicate them in memory; link to them): [README.md](README.md) (feature behavior), [FAMILY.md](FAMILY.md) (accounts), [WEB_PUSH.md](WEB_PUSH.md) (background alerts), [ROADMAP.md](ROADMAP.md) (BirdNET on the Pi 4 analysis), [UPSTREAM.md](UPSTREAM.md) (embedded BlinkPi fork), [THIRD_PARTY.md](THIRD_PARTY.md) (model and photo licenses).

## Quick start

```bash
# Windows, from the repo root (system Python has no pytest; use the venv)
.venv/Scripts/python.exe -m pytest -q                      # ~40 s; 159 pass, 22 skip
.venv/Scripts/blinkybird.exe --demo --port 8088 --home <scratch dir>
```

Use a scratch `--home`: `--demo` writes `demo_mode: true` into that home's `config.local.json`. Details in [running-and-testing.md](docs/memory/running-and-testing.md).

## Non-negotiable rules

1. **Pi 4 budget.** Everything shares one inference worker. New features must reuse saved results (read-only views) or run through the existing queue with its CPU/memory/temperature guards. Never add a second model worker or continuous decoding.
2. **Local and private.** No cloud services, analytics, or third-party calls from the running app. Reference websites open only on user request. Coordinates, credentials, family and push data stay out of journal backups.
3. **Every state-changing request** needs the `X-Bird-Client: journal` header (the front-end `api()` adds it). Every new API route must be classified for family viewers — see the allow-list gotcha.
4. **No inline script or style.** The CSP is `default-src 'self'`; put code in `bird/static/*.js` and styles in `*.css`.
5. **Classic scripts share one global scope.** A duplicate top-level `const`/`let`/`class` name across `bird/static/*.js` is a SyntaxError that kills that whole file. Grep before adding names.
6. **Do not claim hardware behavior is verified.** The Pi, USB capture, Blink live view, battery readings, web push delivery and Tailscale have not been tested on real devices. Say so in summaries and in `feature-status.md`.
7. **Demo and real journals are separate.** Demo data lives under `data/demo`; never write sample data into the real journal.
8. **Commit and push only when asked.** Commit messages end with the co-author line given by the harness.

## Memory protocol (keep docs/memory alive)

Update memory in the same change as the code, not later.

- Added/moved a module, route, table, setting, script or CSS file → update `backend-map.md`, `frontend-map.md` or `data-model.md`.
- Finished, verified, or discovered a limitation of a feature → update `feature-status.md` (status + how it was verified).
- Made a non-obvious choice or rejected an alternative → append to `decisions.md` (date, choice, why).
- Hit a trap that cost time → add it to `conventions-and-gotchas.md`.
- End of a work session → append a short entry to `session-log.md` (what changed, what is unverified, what to do next) and refresh `open-work.md`.
- Keep entries factual and short. Delete facts that stop being true; do not leave contradictions. Record the date (absolute, e.g. 2026-12-18) on anything time-sensitive.
- Do not paste code or long output into memory; point to `file:line` or a function name instead.
