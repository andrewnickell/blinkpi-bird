# Project memory

Durable context for people and AI agents working on blinkybird, split into small topical files so a session can load only what it needs. [AGENTS.md](../../AGENTS.md) is the entry point and holds the "which file answers what" table and the update protocol.

| File | Holds | Changes how often |
|---|---|---|
| [product-context.md](product-context.md) | Who it is for, goals, hardware plan, constraints | Rarely |
| [architecture.md](architecture.md) | Data flow, threads, processes, on-disk layout | When structure changes |
| [backend-map.md](backend-map.md) | Every Python module and API route | When modules/routes change |
| [frontend-map.md](frontend-map.md) | Scripts, globals, element ids, CSS, theming | When UI structure changes |
| [data-model.md](data-model.md) | SQLite tables, config fields, files, backup scope | When schema/config changes |
| [feature-status.md](feature-status.md) | Ledger of every feature: where, status, verification | Every feature change |
| [conventions-and-gotchas.md](conventions-and-gotchas.md) | Traps and house rules | When something bites |
| [running-and-testing.md](running-and-testing.md) | Commands, test layout, browser verification | Rarely |
| [decisions.md](decisions.md) | Why things are the way they are | Append-only |
| [open-work.md](open-work.md) | Unverified areas, gaps, unbuilt ideas, next steps | Every session |
| [session-log.md](session-log.md) | Chronological history of work sessions | Append-only |

Snapshot: written 2026-12-18 from the working tree at HEAD `114af30` plus uncommitted work (family accounts, web push, scheduled backups, field guide, journal extras). If `git status` shows these as committed, this snapshot is still accurate; the code is the source of truth when memory and code disagree — fix the memory.
