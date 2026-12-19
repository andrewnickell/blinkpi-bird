# blinkybird

A standalone extension of BlinkPi for Raspberry Pi 4: built-in USB capture, a feeder journal, clip playback, local species identification, a species collection, corrections, and optional Blink live view. The actual BlinkPi capture source is included in this project. You install and open one application; no separate BlinkPi server or address is needed.

Source: [andrewnickell/blinkpi-bird](https://github.com/andrewnickell/blinkpi-bird).

## Find visits and remember discoveries

Open **Cameras** for the latest saved frame, last clip time, processing status, and live-view control for each camera. In **Settings → Cameras**, select a camera with a saved frame, enable its custom crop, draw around the perch, apply the profile, and save. The next classification uses that crop. Thumbnails favor clear frames supporting the top image prediction.

In **Species collection**, choose Seen or Heard and open a bird to browse its visit history, photos, and matching calls. The sample species also include short field notes with Cornell Lab links.

For optional seasonal checks, run `python scripts/download_audio_model.py` in the app environment, then enter approximate latitude and longitude under **Settings → Identification**. The local BirdNET 2.4 range model checks the leading image guess and audio detections when a clip opens. A range score below 0.03 prompts a closer look. The app uses the recording date, caches the result by location and week, and keeps coordinates out of journal ZIP exports. Clear both coordinates to disable the feature.

The visitor book searches the entire archive, with filters for video, audio, both, bird species, camera, inclusive dates in your browser's local time, favorites, and visits needing review. Sort by newest, oldest, or confidence; results use pages of 60. Video includes camera clips even before identification; audio includes recordings with sound detections and the reference birdsong clip. One visit can match both.

Under **Settings → Per-camera analysis**, use the camera name from the visitor book, set its role, and choose image, sound, both, or archive only. A custom image crop overrides the global crop for that camera. Sound still uses the global audio switch and the shared Pi queue. Apply the camera profile and save settings. Use the existing retry and queue controls to analyze older clips under the new profile. **Capture health** shows the latest clip and the number of pending jobs by camera, plus the last successful USB check.

The video storage budget starts at 10 GB. **Preview cleanup** shows what can be reclaimed at the saved budget, and **Remove videos** confirms that selection. Automatic cleanup is an optional setting. Oldest eligible MP4s are removed first. Favorites, pending jobs, and Blink videos still present on the USB buffer are protected. Journal entries, still frames, and saved evidence remain available. A backup with media can restore a removed video.

Open a clip to save it as a favorite, correct its name, or see the evidence supporting its title. New visual results need at least two agreeing frames above your threshold. New audio results need two agreeing three-second windows, or one window scoring at least 95%. Older results keep their names until you analyze them again to collect agreement evidence. When accepted image and sound results differ, the clip explains both: the calling bird may be outside the frame. Confidence scores are model scores, not calibrated probabilities.

First discoveries appear on visit cards and in **Daily recap**, with separate **Seen** and **Heard** labels. Choose a day for visit counts, its bird list, new discoveries, and up to five highlights. These features reuse saved results without running another model. Optional browser notifications announce newly discovered species while the page is open, after you grant permission; HTTPS or localhost is required. Opening an existing journal establishes a baseline instead of notifying about its whole history.

Under Settings, **Journal backups** exports a ZIP containing the database, manual names, favorites, audio evidence, and optionally archived videos/previews. Download it to another device for protection against SD-card failure. Restoring validates the archive, shows a preview, and requires explicit confirmation. It merges missing records and media while preserving existing visits, names, favorites, files, and local settings. Demo archives restore only into demo journals; real archives restore only into real journals. Camera credentials, model files, USB images, and the camera buffer are excluded. Sanitized preferences are included for reference, not automatically applied. Backups are limited to 8 GB; use records-only export for larger archives. Keep storage space available for archive validation and restoration.

## Your backyard through the seasons

- **Species → Backyard life list** records first encounters, the tenth species, the hundredth identified sighting, the most frequent visitor this month and the first returning species in spring. Set latitude under Identification for Southern Hemisphere seasons.
- **Daily recap → Browse sightings by date** marks recorded visits with dots. Choose a date to see the week ending that day, including new arrivals, regular visitors and favorite photos. The activity map covers the full history of identified birds. All three views follow the camera picker.
- **Open a visit** to download its best still as a JPEG with the bird's name, local date and blinkybird signature. Swipe sideways, use arrow keys or tap Previous and Next within the current results. Full screen expands the viewer to the window when browser fullscreen is unavailable.
- **Appearance** is in the sidebar or beside the logo on phones. Choose the sun for light mode, the moon for dark mode or the monitor to follow the device. Each browser remembers its choice.
- **Settings → System** includes a three-step setup guide and a Pi health panel. Sign in to Blink from the Pi terminal. Backlog estimates use recent processing times since startup and exclude pauses.
- **Install on your phone** by opening the private HTTPS journal in a browser, then choosing Install app or Add to Home Screen. On iPhone, use Safari's Share menu. The Pi must be reachable to view visits. The app does not cache recordings for offline use.
- **Optional wildlife detection** uses a second local model only when the bird model has no accepted visual match. Run `python scripts/download_wildlife_model.py` in the project environment, then enable it under **Settings → Identification**. Choose **Other wildlife** in the evidence filter. See [model details and limitations](THIRD_PARTY.md).

## Every morning, and every visitor

- **Morning briefing and On this day.** The top of the journal greets you and summarizes today's visits, the busiest species and any first sightings. After you have been away for more than two hours it counts since your last visit (this is remembered by the browser, not the Pi). Sightings from earlier years on today's date appear as **On this day**. Both follow the camera picker.
- **Backyard field guide.** Open **Species collection → Browse the field guide** to read about 30 common feeder birds before they visit: how to recognize them, food and feeder tips, a source link, and an illustration. Birds you record also show your best photo, matching calls, a month-by-month activity chart and your own notes. Star a bird to add it to your watchlist. The guide is stored on the Pi (`bird/static/field-guide.json`) and opens reference websites only when you click them. Only recorded encounters count toward your life list.
- **Group repeat visits** (checkbox above the visitor book) combines back-to-back recordings of the same bird on one camera, up to two minutes apart. Open one to play them in order.
- **Recording timeline.** When BirdNET heard a bird, marks under the video show when. Select a mark to jump there.
- **Hover previews** (mouse only) play a silent clip when you rest the pointer on a card. They pause during live view. **Picture in picture** keeps the live feed floating while you browse (browser support varies); double-click a recording to pop it out too.
- **Photo frame** shows a slideshow of favorite photos (or recent photos, if you have none), and asks the screen to stay awake. **Kiosk mode** hides navigation and enlarges text for a spare tablet or TV; it is remembered by that browser. Press `?` for keyboard shortcuts and `/` to search.
- **A year in the garden** (Recap) downloads a printable PDF of your birds, busiest months and favorite photos for the selected cameras.
- **Camera battery and connection** appear on the Cameras page after Blink reports them (for example after the camera list is loaded). The demo shows a placeholder.

## Family, alerts and automatic backups

- **Family access** lets other people view the journal without changing anything; see [FAMILY.md](FAMILY.md). **Background bird alerts** send notifications with the journal closed; see [WEB_PUSH.md](WEB_PUSH.md).
- **Scheduled backups** write rotating ZIPs to a drive you attach to the Pi. The web page cannot choose a folder, so set it up once on the Pi: mount the drive, create an empty file named `.blinkybird` in the folder you want to use, and save that folder's absolute path as the only line of `data/backup-target.txt` (for example `/media/pi/backup`). Then enable the schedule under **Settings → Storage**, choosing the hour, how many days apart, how many copies to keep, and whether to include videos. Only copies made by the schedule are ever rotated out. If the drive is missing the run is skipped and retried an hour later.

## Explore without a camera

Choose **Try demo mode** in the empty journal, or **Enter demo mode** in the collapsed *Practice mode* section at the very bottom of Settings. You can also start with `blinkybird serve --demo`.

Demo mode includes six photo visits across two sample cameras. Use the top-right camera selector to switch between Feeder, Garden, and All cameras. The latest visit, counts, visitor book, species collection, and daily recap follow that selection. Discoveries still mark the first sighting or sound across the whole backyard. Live playback uses one feed at a time. FFmpeg turns the bundled USFWS photographs into short still clips with sample scores. Photo credits are in [THIRD_PARTY.md](THIRD_PARTY.md).

The demo has a separate database and media under `data/demo`. It never writes sample sightings into your real journal or opens a Blink session. USB collection and real clip processing pause while demo mode is enabled. **Exit demo** returns to your real journal; **Reset demo journal** only resets practice data and its audio jobs. Demo mode applies to the whole app, including other browsers connected to it.

### Try actual bird sounds without a camera

In demo mode choose **Try real birdsong**, then **Run BirdNET on this clip** in the opened visit. The app adds a 30-second real reference recording from BirdNET-Pi, converted to AAC in an MP4 with an original waveform cover. There is no camera footage and no seeded sound identification. The result is calculated locally by the actual BirdNET model, with timestamp buttons to replay the supporting sound.

The first request downloads about 3 MB of pinned, hash-verified reference audio, then caches the prepared clip. The source and CC BY-NC-SA 4.0 license are linked beside its results. The clip and its queue remain in the demo database. The demo reuses the same single-thread model and processing worker as real clips, with the same CPU/memory/temperature guards; it does not run a second inference worker. It pauses when demo mode is exited or feeder playback is open. The real-capture audio preference can stay off while you explicitly run this reference test.

The acoustic model/runtime must already be installed; if needed, run `python scripts/download_audio_model.py` and install the inference extra. You can rename the reference clip after detection; its label stays separate from visual sightings. Resetting the demo clears its computed sound results and manual clip label.

## Clip names and confidence at a glance

Clips take the accepted bird's name automatically, using the confidence thresholds in Settings. A confident visual prediction supplies the name first. If the visual result is unaccepted, an audio detection above the audio threshold can supply a name explicitly labelled **Heard**. That does not add an unseen bird to the visual species collection. The real birdsong demo therefore changes from “Birdsong listening test” to its detected species after a successful run.

- **Green / High confidence:** accepted model score of 90% or higher.
- **Amber / Likely:** an accepted score below 90%, above your selected naming threshold.
- **Grey / Needs review:** no accepted identification yet; the title stays generic.
- **Blue / Identified by you:** a manual name, which always wins over model results.

Badges include source, text, and numerical model scores, not just color. Illustrated demo badges are marked “Demo.” Scores are model outputs, not calibrated probabilities. Open any clip to change the bird; **Use model result** clears your correction and restores the current automatic name. Sound-reference corrections change only its clip label. Threshold adjustments apply to stored prediction scores without rerunning inference, and review counts/visual collection use the same threshold.

## Git updates, with approval

The app checks its own Git `origin` branch every six hours when **Automatically check Git for updates** is enabled. **Check for updates** runs a check immediately. Checks fetch repository metadata; they never merge or install code.

When an update is available, review the commit list and choose **Install update & restart**. **Not now** leaves your checkout unchanged. Approval is tied to the exact reviewed commit. Installation refuses dirty worktrees, diverged/local history, a changed target, active live view, or active clip processing. It never force-pulls over edits.

Start with `blinkybird serve` to enable supervised updates. On approval the app shuts down, backs up its journal database and settings under `data/updates/backups`, fast-forwards to the approved commit, installs Python dependencies for the features already present, checks imports/dependencies, and restarts. If installation fails after the code changes, it attempts to restore the previous code and dependencies. The saved result appears in Settings. Database/schema changes are not automatically rolled back; the backup is available for manual recovery.

Git must be installed, `origin` must be configured, and the checked-out branch must exist on the remote. A regular clone of this public repository needs no sign-in to fetch updates. Checks are optional; installation always needs approval. Updates track this app’s own repository, not upstream BlinkPi, so your added features are preserved. Changes to the installed root USB helper or system services require rerunning `bash scripts/install-pi.sh --capture`; the web updater never silently changes host configuration.

## Components tied together

| Component | Job | Integration |
| --- | --- | --- |
| [BlinkPi](https://github.com/OVR92/BlinkPi) | Capture USB motion clips from Sync Module 2 | Included `blink_usb_bridge` source runs in the app; journal destination archives and queues clips directly |
| [Coral MobileNet V2 iNaturalist Birds](https://github.com/google-coral/test_data) | Quantized CPU classification; 964 birds plus background | Uncompiled uint8 TFLite model, 224×224; no accelerator needed |
| [LiteRT](https://github.com/google-ai-edge/LiteRT) | Run the model on ARM64 | Python CPU interpreter with two threads |
| [blinkpy](https://github.com/fronzbot/blinkpy) | Optional Blink sign-in and live sessions | Version 0.26.0 `liveview()` / `iter_mpegts()` |
| [FFmpeg](https://ffmpeg.org/) | Clip frames and live video decoding | Local subprocesses with timeouts |
| FastAPI + SQLite + HTML/CSS/JS | Dashboard, archive, durable processing queue | One Python server |

**Local AI does not make Blink offline.** Capture and live view still require Blink’s services. Archived clips and classification remain local. Live view is an experimental hardware integration, not a continuous RTSP feed.

## Birdsong from captured clips

Optional audio identification uses **only the audio track already in each archived Blink MP4**. It never opens a microphone or runs continuous listening. The BirdNET-Pi application stack is not installed; we run its pinned BirdNET 2.4 FP16 acoustic model directly through the existing LiteRT CPU runtime, with one inference thread.

For a new Pi install, use `bash scripts/install-pi.sh --capture --audio`. On an existing install:

```bash
.venv/bin/python -m pip install -e '.[inference]'
.venv/bin/python scripts/download_audio_model.py
```

Restart the app, then enable **Identify bird sounds in captured clips** in Settings. Existing recent clips are queued automatically when audio is first enabled. **Analyze existing clips** explicitly queues another pass; the per-visit audio retry button queues just that visit. The default backlog limit is 100 pending clips. Excess new jobs are marked “queue full,” retain their videos, and can be retried later.

Video and audio share **one processing worker**. Queued video jobs always run first. Audio runs in three-second windows, saves progress after each window, and yields before continuing. A new video therefore preempts the remaining audio work after the current window finishes. No image inference and acoustic inference run concurrently in this worker. Audio also waits during USB capture or live view and unloads its model when video needs priority or memory is low.

Default guards, adjustable under Audio resource limits:

- Defer at **60% total CPU usage** or higher.
- Defer below **256 MB available memory**.
- Defer at **75°C Pi temperature** or higher, when the sensor is available.
- Analyze up to the **first 30 seconds** per clip and require **0.8 model confidence** for a sound suggestion.

CPU measurements warm up before the first job. These are cooperative guards, not a hard resource reservation: an inference already running cannot be interrupted mid-window, and temperature monitoring is unavailable on some development computers. Pi speed and combined capture workload still need hardware testing. The FP16 model file is about 26 MB; runtime memory use is larger. Models are loaded lazily, never for missing/silent audio, and unloaded after idle periods.

Clips without an audio track, insufficient audio, and failed videos receive explicit states without blocking image processing. Completed sound results appear under **Heard nearby · audio evidence** in the visit dialog, with a timestamp button to play the strongest supporting window. They never overwrite the species seen in the image or enter the visual species collection. A calling bird can be outside the frame. Confidence is a model score, not a calibrated probability; location/season filtering is not applied yet.

The SQLite audio queue resumes at its saved window after a restart. Real-clip audio is off by default and pauses in demo mode. Only the explicitly requested birdsong reference can run through the separate demo queue; the six photo clips have no sounds or fabricated acoustic results. The weights have noncommercial/share-alike terms; see [THIRD_PARTY.md](THIRD_PARTY.md).

To verify the actual decoder, queue, and model without a Blink camera:

```bash
.venv/bin/python scripts/verify_audio.py
```

This downloads a pinned upstream Eurasian Magpie test recording, puts it into an MP4, and processes it through an isolated journal under `data/audio-validation`. It respects the real load guards and saves `result.json`; no reference visits enter your real journal. This is a functional check, not a Raspberry Pi performance benchmark.

## Install on Pi 4

Use **Raspberry Pi OS 64-bit**, with a supported Python version. Bookworm/Python 3.11 is the initial target; newer ARM64 Python releases may also work. Keep the Pi indoors with cooling and suitable power.

From this checkout on the Pi:

```bash
git clone https://github.com/andrewnickell/blinkpi-bird.git
cd blinkpi-bird
bash scripts/install-pi.sh --capture
sudo reboot
```

Open `http://<pi-address>:8088` on your phone or computer after reboot. The integrated installer installs the app, FFmpeg, LiteRT, verified model assets, USB gadget configuration, boot services, a 4 GB sparse USB image, and nightly USB-buffer maintenance. It backs up changed boot files, preserves existing images, and enables automatic collection. It currently targets Pi 4 Model B and Pi Zero 2 W. Use a checkout path without spaces.

The Pi 4 uses its USB-C gadget port, not its USB-A host ports. Provide adequate separate Pi power with a suitable gadget/power arrangement; do not rely on the Sync Module to power a Pi 4. Connect the gadget port to **Sync Module 2 with USB**, then open the Blink app and format its new local USB storage. BlinkPi requires a compatible camera and no active Blink subscription/trial for near-real-time local capture. Sync Module Core and SD-only modules cannot use this approach.

USB gadget enumeration, Pi 4 cabling, camera behavior, and Pi inference speed still need physical validation. If LiteRT has no matching wheel, check `uname -m` is `aarch64` and use a supported Python.

To install the dashboard/classifier without changing USB or boot configuration, omit `--capture`, then start `.venv/bin/blinkybird serve --host 0.0.0.0` manually. Manual imports work on other computers too.

1. Choose **Import a clip** to add a feeder MP4. Processing starts automatically.
2. Open the visit to play it, inspect predictions, and correct the species.
3. In **Settings & connection**, name the garden and adjust confidence/crop settings.
4. Set a crop around the perch using normalized `[left, top, right, bottom]` coordinates. `[0, 0, 1, 1]` uses the entire frame.
5. Choose **Classify clips again** after changing the crop or model. Manual names are preserved.

The pipeline samples four frames and averages their model scores. This version uses a fixed crop, not an automatic bird bounding-box detector. The model can confidently make mistakes; scores are not calibrated probabilities. One clip counts as one visit, even if multiple birds appear. Background predictions do not enter the species collection.

## Built-in BlinkPi capture

The source fork in `blink_usb_bridge/` retains BlinkPi’s USB filesystem parser, read-only sync engine, clip validation, and per-destination retry state. It sends each complete clip directly to `bird.capture.JournalDestination`. Archiving and the SQLite queue commit before that clip is marked synced. There is no HTTP hop or second viewer.

In **Settings & connection**, the built-in capture card shows installation, collection, errors, and the last successful scan. Enable/pause automatic collection, change its interval, or request a scan with **Check for new clips**. Pausing collection stops USB imports; it does not disarm the camera.

The app process owns the capture loop and classifier queue. Root-only USB operations run through an installed, root-owned helper accepting fixed actions; the web app is not root. The root helper’s image and mount paths are fixed in `/etc/blinkpi-bird/capture.json`, not chosen by web requests. Image access is serialized across capture and maintenance.

Nightly maintenance temporarily detaches the gadget and removes only source clips older than your retention setting, with an archival receipt and an identical SHA-256-verified copy in `data/clips`. Receipts are published after the archive and journal transaction commit. Unarchived or corrupt copies are preserved. The SM2 filesystem skeleton and your journal archive are kept; no reformatting occurs. A failed unmount prevents reattaching a writable image. Root maintenance does not open the journal’s SQLite database.

If moving from a separate BlinkPi installation, stop its gadget, sync, and wipe services before installing this app’s capture setup. The installer refuses an active older installation to avoid two processes owning USB storage. Existing separate-server addresses from the initial prototype are retired. See [UPSTREAM.md](UPSTREAM.md) for source provenance and local modifications.

Alternatively, copy finished MP4 files into `data/inbox`. Imports wait for unchanged size/mtime across two scans and ffprobe validation. `.partial` files are ignored. Content hashes prevent duplicate visits.

Built-in capture preserves BlinkPi’s exact UTC timestamps and camera names. Inbox imports use file modification time because destination filenames have ambiguous local wall time. Uploads use import time. Dates display in the viewer’s timezone.

## Optional live view

On the Pi, sign in locally:

```bash
.venv/bin/blinkybird login
```

The library prompts for Blink credentials and any two-factor code in the terminal. The saved `data/blink-auth.json` contains sensitive account/session information, may contain credentials, is ignored by Git, and is owner-only on Linux. Protect the Pi and backups.

Restart the app after login. Choose **Load Blink cameras** on the live panel, pick a camera, and select **Open live view**. To change what the panel opens by default, set **Default live camera** in Settings. The live panel choice applies to the current page. One cloud session is shared among viewers and stops after 90 seconds. To switch cameras, stop the current session and wait until 60 seconds have passed since it started. Closing a tab may leave the session running until its limit.

Actual camera support and latency still need testing. The unofficial Blink API can change. Local classification does not use this cloud connection.

The previous `blinkpi-bird` command remains available for existing installations. The service names and backup format are unchanged.

## Start at boot

`scripts/install-pi.sh --capture` configures boot services automatically. They are:

- `blinkpi-bird.service`: the integrated capture, dashboard, and classification app.
- `blinkpi-bird-gadget.service`: the kernel USB gadget.
- `blinkpi-bird-cleanup.timer`: verified USB-buffer cleanup at roughly 03:00 local time.

For a dashboard-only installation, edit `deploy/blinkpi-bird.service`, replacing `USER` and paths with your account and checkout, then:

```bash
sudo cp deploy/blinkpi-bird.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now blinkpi-bird
journalctl -u blinkpi-bird -f
```

Use one app process; multiple workers are unsupported. For dashboard-only use, `--home /absolute/path` or `BIRD_HOME` moves the journal/config root. Integrated capture must use the home fixed at host installation; reinstall capture configuration if moving the checkout. Copy models there or set absolute model paths in `config.local.json`.

## Development and verification

```bash
python -m venv .venv
source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e '.[test,live,inference]'
python scripts/download_model.py
# Install ffmpeg and ffprobe separately; both must be on PATH.
blinkybird serve
```

Open `http://127.0.0.1:8088`. Without model/runtime, clips still import and play, with an explicit model-setup state. Invalid videos retain an error and can be retried. Imports are limited to 200 MB; processing accepts videos up to ten minutes.

```bash
python -m pytest -q
for script in bird/static/*.js; do node --check "$script"; done
# Optional isolated browser check:
python -m pip install playwright
python -m playwright install chromium
python tests/check_ui.py
```

Tests cover the actual BlinkPi sync engine against a simulated mounted SM2 filesystem, direct archival/queueing, exact metadata, deduplication, failed-archive retries, capture controls, verified cleanup, service/privilege rendering, real FFmpeg extraction, restart recovery, corrections, and model inference. Browser checks cover the unified dashboard and desktop/mobile layout. Kernel USB mounting and Blink camera/cloud behavior still require hardware validation.

Additional tests use real temporary Git remotes to verify fetch-only checks, exact approval, dirty/diverged-checkout refusal, fast-forward installation, database backups, and rollback on installation failure. Demo tests verify isolation and playback without camera credentials. GitHub Actions runs the integration suite on pushes and pull requests.

## Private access with Tailscale

Open **Settings → System → Tailscale** on an existing installation. Follow the setup steps on the machine running blinkybird. For a new Pi, add `--tailscale` to the installer options you already want, for example `bash scripts/install-pi.sh --capture --audio --tailscale`. This uses the [official Linux installer](https://tailscale.com/docs/install/linux) if needed, starts the service and prompts for sign-in on the Pi.

Connect your phone to the same Tailscale network. Choose **Check connection**, copy the journal address, then try it on your phone over cellular. blinkybird checks the local client when you open System or refresh the connection. It cannot verify your phone's access rules.

The Pi service normally listens on all interfaces, including the LAN. To keep blinkybird bound to loopback, use the private [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve) HTTPS command shown in Settings with a free endpoint. blinkybird prefers a matching private HTTPS address when available. Keep Funnel and router port forwarding off. Restrict access to trusted devices because anyone who can reach the journal can change settings and view recordings.

## Data and access

Back up `data/clips`, `data/thumbs`, `data/birds.sqlite3`, `data/capture/receipts`, and `config.local.json`. `data/capture/usb.img` is the camera’s temporary USB buffer, not the archive. No journal archive deletion is enabled: monitor disk space. The visitor book shows the newest 200 clips; totals and the species collection include all stored visits.

The server defaults to loopback. `--host 0.0.0.0` exposes it to the LAN. Accounts are optional and off until you create an owner (see [FAMILY.md](FAMILY.md)); without them, anyone who can reach the port has full access, so use a trusted private network and do not port-forward. Mutation requests require `X-Bird-Client: journal` and browser requests must be same-origin; these are cross-site request protections, not authentication.

See [THIRD_PARTY.md](THIRD_PARTY.md) for model provenance and component licenses.

See [ROADMAP.md](ROADMAP.md) for the suggested Pi-friendly next steps. Clip-based audio recognition is available; ambient microphone monitoring is not installed.
