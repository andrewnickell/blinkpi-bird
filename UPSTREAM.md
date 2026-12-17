# BlinkPi inside BlinkPi Bird

This project includes and extends the actual [OVR92/BlinkPi](https://github.com/OVR92/BlinkPi) capture engine. It is not an HTTP client wrapping a separately installed BlinkPi instance.

Imported revision: `0e5d5e2f082eeb51470df0165c87ab0b5ad4acf5`.

The source files are first-class Python modules in `blink_usb_bridge/`. Each imported file was verified against its Git blob hash. `licenses/blinkpi-source.json` records the original paths and hashes before local modifications. The original MIT license and copyright notice are preserved in `licenses/BlinkPi-MIT.txt`, including built packages.

Local changes:

- `sync.run` accepts injected destinations and privileged operations, skips redundant upstream thumbnails when requested, and reports failed archival destinations as failed passes.
- `Destination.push_clip` passes parsed camera/UTC metadata to the journal while preserving the existing SMB/rclone destination interface.
- `sm2.partition_offset` handles short image headers without crashing.
- `__init__` documents the integrated application instead of legacy entry points.
- `bird.capture` supplies the journal destination, imports clips directly into the archive/queue, writes an archival receipt after the journal transaction commits, serializes image operations, and exposes capture status.
- The project’s dashboard replaces upstream `web.py`/`web_index.html`; there is one port and one visitor book.
- The integrated installer configures the USB gadget, an app service, and a root-owned fixed-action helper. It does not grant generic mount or shell access to the web app.
- Integrated nightly maintenance preserves the USB skeleton and deletes only old source clips with a receipt and a verified identical archive. Root maintenance does not open the application’s SQLite database.

Upstream `wipe.py` and `prune.py` remain available as source references, but their old CLI commands and services are not installed. In particular, the upstream best-effort wipe is not activated. Archive cleanup and backup-destination management are separate future features; SMB/rclone source modules are retained, but the application currently targets its local bird journal.

No GitHub fork or remote repository has been created or published by this change. This is an embedded source fork in the current project.
