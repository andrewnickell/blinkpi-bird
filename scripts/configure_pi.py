"""Install the integrated capture helpers and services on a Raspberry Pi.

Called by install-pi.sh --capture after dependency installation. Rendering is
separate from host mutation so service definitions can be tested off-device.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path


def render(root: Path, user: str):
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*\$?", user):
        raise ValueError("Use a standard Linux account name")
    if not root.is_absolute() or not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(root)):
        raise ValueError("The Pi checkout needs an absolute path without spaces or shell characters")
    data = root / "data" / "capture"
    helper = "/usr/local/libexec/blinkpi-bird-usb"
    units = {
        "blinkpi-bird-gadget.service": f"""[Unit]
Description=BlinkPi Bird USB capture device
After=systemd-modules-load.service
Before=blinkpi-bird.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/sbin/modprobe g_mass_storage file={data}/usb.img stall=0 removable=1 ro=0
ExecStop=/sbin/modprobe -r g_mass_storage

[Install]
WantedBy=multi-user.target
""",
        "blinkpi-bird.service": f"""[Unit]
Description=BlinkPi Bird capture and birdwatching application
After=network-online.target blinkpi-bird-gadget.service
Wants=network-online.target blinkpi-bird-gadget.service

[Service]
Type=simple
User={user}
WorkingDirectory={root}
ExecStart={root}/.venv/bin/blinkpi-bird serve --home {root} --host 0.0.0.0 --port 8088
Restart=on-failure
RestartSec=5
Environment=PYTHONUNBUFFERED=1
UMask=0077
# The fixed root-owned USB helper is the only sudo command granted to this account.

[Install]
WantedBy=multi-user.target
""",
        "blinkpi-bird-cleanup.service": f"""[Unit]
Description=BlinkPi Bird archived USB buffer cleanup
After=blinkpi-bird-gadget.service

[Service]
Type=oneshot
ExecStart={helper} cleanup
TimeoutStartSec=15min
""",
        "blinkpi-bird-cleanup.timer": """[Unit]
Description=BlinkPi Bird nightly USB buffer maintenance

[Timer]
OnCalendar=*-*-* 03:00:00
RandomizedDelaySec=5min
Persistent=true
Unit=blinkpi-bird-cleanup.service

[Install]
WantedBy=timers.target
""",
    }
    sudoers = f"""# BlinkPi Bird: fixed root-owned USB helper actions only. No arbitrary paths.
{user} ALL=(root) NOPASSWD: {helper} mount, {helper} unmount, {helper} refresh
"""
    return units, sudoers


def boot_values(cmdline, config):
    words = cmdline.strip().split()
    matches = [i for i, word in enumerate(words) if word.startswith("modules-load=")]
    if matches:
        index = matches[0]
        modules = words[index].partition("=")[2].split(",")
        if "dwc2" not in modules:
            words[index] += ",dwc2"
    else:
        words.append("modules-load=dwc2")
    if re.search(r"^\s*dtoverlay=dwc2.*dr_mode=host", config, re.M):
        raise ValueError("Remove the existing dwc2 host-mode overlay before enabling USB capture")
    if not re.search(r"^\s*dtoverlay=dwc2,dr_mode=peripheral\s*$", config, re.M):
        config = re.sub(r"^\s*dtoverlay=dwc2(?:,[^\n]*)?\n?", "", config, flags=re.M)
        config = config.rstrip() + "\n\n# BlinkPi Bird integrated USB capture\n[all]\ndtoverlay=dwc2,dr_mode=peripheral\n"
    return " ".join(words) + "\n", config


def install(root, user, size_gb):
    import pwd
    if os.geteuid() != 0:
        raise RuntimeError("Run this configuration step via the installer’s sudo command")
    model = Path("/proc/device-tree/model").read_text().rstrip("\0")
    if not ("Raspberry Pi 4 Model B" in model or "Raspberry Pi Zero 2" in model):
        raise RuntimeError("This USB installer currently targets Pi 4 Model B and Pi Zero 2 W")
    account = pwd.getpwnam(user)
    if account.pw_uid == 0:
        raise ValueError("Use a non-root application account")
    units, sudoers = render(root, user)
    for old in ("blink-gadget.service", "blink-sync.timer", "blink-sync.service", "blink-wipe.timer", "bub-web.service"):
        result = subprocess.run(["systemctl", "is-active", "--quiet", old])
        if result.returncode == 0:
            raise RuntimeError(f"Stop the older {old} before installing the integrated application; both must not own the USB image")
    cmdline_path = Path("/boot/firmware/cmdline.txt")
    config_path = Path("/boot/firmware/config.txt")
    if not cmdline_path.exists():
        cmdline_path, config_path = Path("/boot/cmdline.txt"), Path("/boot/config.txt")
    cmdline, config = boot_values(cmdline_path.read_text(), config_path.read_text())
    helper_source = root / "scripts" / "usb_helper.py"
    if not helper_source.is_file() or not (root / ".venv/bin/blinkpi-bird").is_file():
        raise RuntimeError("Install the application dependencies before configuring capture")
    data = root / "data" / "capture"
    data.mkdir(parents=True, exist_ok=True)
    mount = data / "mount"
    mount.mkdir(exist_ok=True)
    image = data / "usb.img"
    for path in (root, root / "data", data, mount, image):
        if path.resolve() != path.absolute():
            raise ValueError(f"Capture path must not contain symlinks: {path}")
    if not image.exists():
        with image.open("xb") as target:
            target.truncate(size_gb * 1024 ** 3)
    for path in (data, mount, image):
        os.chown(path, account.pw_uid, account.pw_gid)
    # Reserve the cross-process lock as the app user before enabling maintenance.
    lock = data / "capture.lock"
    if lock.is_symlink():
        raise ValueError("Invalid capture lock")
    lock.touch(exist_ok=True)
    os.chown(lock, account.pw_uid, account.pw_gid)
    host_config = Path("/etc/blinkpi-bird")
    host_config.mkdir(mode=0o755, exist_ok=True)
    (host_config / "capture.json").write_text(json.dumps({"root": str(root), "user": user}) + "\n")
    helper = Path("/usr/local/libexec/blinkpi-bird-usb")
    helper.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(helper_source, helper)
    helper.chmod(0o755)
    rules = Path("/etc/sudoers.d/blinkpi-bird")
    staged_rules = rules.with_suffix(".tmp")
    staged_rules.write_text(sudoers)
    staged_rules.chmod(0o440)
    subprocess.run(["visudo", "-cf", str(staged_rules)], check=True)
    staged_rules.replace(rules)
    for path, content in ((cmdline_path, cmdline), (config_path, config)):
        if path.read_text() != content:
            shutil.copy2(path, path.with_name(path.name + f".blinkpi-bird-{time.time_ns()}.bak"))
            path.write_text(content)
    for name, content in units.items():
        Path("/etc/systemd/system", name).write_text(content)
    marker = data / "installed.json"
    marker.write_text(json.dumps({"root": str(root), "user": user, "image_bytes": image.stat().st_size}) + "\n")
    os.chown(marker, account.pw_uid, account.pw_gid)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "blinkpi-bird-gadget.service", "blinkpi-bird.service", "blinkpi-bird-cleanup.timer"], check=True)
    print("Integrated USB capture configured. Reboot, connect the Pi’s gadget port to Sync Module 2, and format local USB storage from the Blink app.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--size-gb", type=int, choices=range(2, 33), default=4)
    args = parser.parse_args()
    install(args.home.resolve(), args.user, args.size_gb)
