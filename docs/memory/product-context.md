# Product context

## Origin and purpose
- A gift for the maintainer's father, who loves the birds that gather on his property and already owns a birdsong-detection box. The maintainer is 3D-printing a Blink-camera smart feeder (MakerWorld "Smart bird feeder for Blink security cameras"), mounting a ~$20 Blink camera in it, and running this app on a Raspberry Pi 4. It forks and extends [OVR92/BlinkPi](https://github.com/OVR92/BlinkPi) (embedded in `blink_usb_bridge/`, see [UPSTREAM.md](../../UPSTREAM.md)).
- Goal: identify species **locally** (no cloud inference), keep a lovely journal of visits, and make checking it a morning habit: briefing, life list, field guide, weekly highlights, photo frame.
- The recipient is not technical. Setup must be guided, defaults safe, and the UI calm and legible (large touch targets, dark/light, phone-first).

## Hardware and deployment plan
- Raspberry Pi 4 (the budget everything is designed against). The Pi presents itself as USB mass storage to a Blink Sync Module 2, which records motion clips to it; the app loop-mounts the same backing image read-only, validates new clips and imports them into the journal (BlinkPi's approach) — see [architecture.md](architecture.md). Not yet tested on real hardware.
- Optional Blink **live view** via `blinkpy` + FFmpeg, one camera at a time, on demand, sessions up to ~90 s.
- Remote access through Tailscale (private HTTPS via Tailscale Serve). Never expose port 8088 publicly; no Funnel.
- Service runs under systemd (`deploy/blinkpi-bird.service`, installer `scripts/install-pi.sh`). The app can check Git for updates and install a reviewed fast-forward update with rollback.

## Hard constraints
- **Compute:** one inference worker shared by image and audio. Video has priority; BirdNET audio runs 3-second windows, one at a time, and defers on high CPU/low memory/high temperature or during live view/USB capture. Do not promise 24/7 simultaneous audio+video until benchmarked on the real Pi (see [ROADMAP.md](../../ROADMAP.md)).
- **Privacy:** local data only; credentials, location, accounts and push subscriptions never enter backups.
- **Licensing:** BirdNET models are non-commercial / share-alike; demo photos are USFWS public domain; reference birdsong is CC BY-NC-SA. See [THIRD_PARTY.md](../../THIRD_PARTY.md). Keep the app non-commercial unless that is revisited.
- **Honesty about AI:** confidence scores are model scores, not probabilities. Image IDs need agreement across frames; audio needs agreeing windows. Seen vs Heard is always labeled; a calling bird is not proof it is in frame.

## Naming
- Product name: **blinkybird** (UI, PWA name, photo watermark, CLI `blinkybird`). Legacy: GitHub repo `blinkpi-bird`, systemd unit `blinkpi-bird.service`, console script `blinkpi-bird`, backup format, `BIRD_HOME`. Kept for compatibility with existing installs.
- Earlier working names in history: "Fieldnotes" (UI redesign era), "BlinkPi Bird".

## Tone for UI copy
Warm, plain, specific ("Good afternoon", "The feeder is ready", "Photos will appear after your cameras record a few visits"). Avoid jargon (say "visit", not "event"; "recording", not "clip" in user-facing text where practical — the code uses both).
