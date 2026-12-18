#!/usr/bin/env bash
# Run from the repository on Raspberry Pi OS Bookworm 64-bit (Python 3.11).
set -euo pipefail
cd "$(dirname "$0")/.."
capture=false
audio=false
tailscale_setup=false
for option in "$@"; do
  case "$option" in
    --capture) capture=true ;;
    --audio) audio=true ;;
    --tailscale) tailscale_setup=true ;;
    *) echo 'Usage: bash scripts/install-pi.sh [--capture] [--audio] [--tailscale]' >&2; exit 1 ;;
  esac
done
if [[ $EUID == 0 ]]; then
  echo 'Run as your normal Pi account; the installer uses sudo for host configuration.' >&2
  exit 1
fi
if [[ $(uname -m) != aarch64 ]]; then
  echo 'Use Raspberry Pi OS 64-bit for this installer.' >&2
  exit 1
fi
sudo apt-get update
sudo apt-get install -y python3-venv python3-dev ffmpeg
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
# LiteRT provides ARM64 CPU wheels; pip fails clearly if this Python is unsupported.
.venv/bin/python -m pip install -e '.[live,inference]'
.venv/bin/python scripts/download_model.py
if $audio; then
  .venv/bin/python scripts/download_audio_model.py
  .venv/bin/python -c 'from bird.config import Settings; from pathlib import Path; Settings(Path(".")).save({"audio_enabled": True})'
fi
.venv/bin/python -c 'from bird.config import Settings; from pathlib import Path; Settings(Path("."))'
echo 'Installed. Start: .venv/bin/blinkpi-bird serve --host 0.0.0.0'
echo 'Optional Blink live sign-in: .venv/bin/blinkpi-bird login'
if $capture; then
  sudo .venv/bin/python scripts/configure_pi.py --home "$PWD" --user "$(id -un)"
  .venv/bin/python -c 'from bird.config import Settings; from pathlib import Path; Settings(Path(".")).save({"capture_enabled": True})'
else
  echo 'For built-in USB capture and automatic boot services, rerun with --capture.'
fi
if $tailscale_setup; then
  if ! command -v tailscale >/dev/null; then
    sudo apt-get install -y curl
    curl -fsSL https://tailscale.com/install.sh | sh
  fi
  sudo systemctl enable --now tailscaled
  if ! tailscale status --json | .venv/bin/python -c 'import json,sys; sys.exit(json.load(sys.stdin).get("BackendState") != "Running")'; then
    sudo tailscale up
  fi
  echo 'Open Settings > System > Tailscale in Fieldnotes to check the connection and copy your journal link.'
fi
