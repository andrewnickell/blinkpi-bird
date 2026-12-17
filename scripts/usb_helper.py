#!/usr/bin/python3
"""Root-owned Pi USB operations; installed at /usr/local/libexec/blinkpi-bird-usb.

Only the three fixed capture actions are granted to the app account. Cleanup is
called by a root systemd timer. All paths come from root-owned installation data.
This helper deliberately uses only the standard library.
"""
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

CONFIG = Path("/etc/blinkpi-bird/capture.json")
GADGET = "blinkpi-bird-gadget.service"


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


class Device:
    def __init__(self, root):
        self.root = Path(root)
        self.data = self.root / "data"
        self.directory = self.data / "capture"
        self.image = self.directory / "usb.img"
        self.mount = self.directory / "mount"
        for path in (self.root, self.data, self.directory, self.image, self.mount):
            if path.resolve() != path.absolute():
                raise ValueError(f"USB installation path must not contain symlinks: {path}")

    def command(self, *args):
        subprocess.run(args, check=True, timeout=45, capture_output=True)

    def offset(self):
        with self.image.open("rb") as image:
            image.seek(454)
            data = image.read(4)
        sector = struct.unpack("<I", data)[0] if len(data) == 4 else 0
        offset = sector * 512 if sector else 16384
        if offset >= self.image.stat().st_size:
            raise ValueError("USB image has an invalid partition offset")
        return offset

    def mount_image(self, readonly=True):
        if os.path.ismount(self.mount):
            # Do not adopt an unknown/stale mount, especially a failed RW cleanup.
            raise RuntimeError("USB mount is already in use; stop capture and inspect it before continuing")
        mode = "ro" if readonly else "rw"
        options = f"{mode},loop,offset={self.offset()},noatime,nodev,nosuid,noexec"
        self.command("mount", "-t", "exfat", "-o", options, str(self.image), str(self.mount))

    def unmount(self):
        if os.path.ismount(self.mount):
            self.command("umount", str(self.mount))

    def prune_archived(self, days):
        """Remove only old SM2 clips whose exact bytes and journal entry are archived."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        deleted = 0
        for path in self.mount.glob("blink/*/*/*.mp4"):
            if path.is_symlink() or path.resolve() != path.absolute():
                continue
            relative = path.relative_to(self.mount).parts
            if not re.fullmatch(r"\d{2}-\d{2}", relative[1]) or not re.fullmatch(r"\d{2}-\d{2}-\d{2}", relative[2]):
                continue
            match = re.fullmatch(r"(\d{2}-\d{2}-\d{2})_.+_\d+\.mp4", path.name)
            if not match:
                continue
            try:
                seen = datetime.strptime(relative[2] + " " + match[1], "%y-%m-%d %H-%M-%S").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if seen >= cutoff or path.stat().st_size > 200 * 1024 * 1024:
                continue
            identity = digest(path)
            archive = self.data / "clips" / f"{identity}.mp4"
            if archive.resolve() != archive.absolute() or not archive.is_file():
                continue
            receipt = self.directory / "receipts" / f"{identity}.json"
            if not receipt.is_file() or receipt.resolve() != receipt.absolute():
                continue
            if receipt.stat().st_size > 1024 or json.loads(receipt.read_text()).get("id") != identity:
                continue
            if digest(archive) != identity:
                continue
            path.unlink()
            deleted += 1
        # Only remove empty date/month folders; never recurse into the SM2 skeleton.
        for pattern in ("blink/??-??/??-??-??", "blink/??-??"):
            for folder in self.mount.glob(pattern):
                if folder.is_dir() and folder.resolve() == folder.absolute():
                    try:
                        folder.rmdir()
                    except OSError:
                        pass
        return deleted

    def cleanup(self):
        import fcntl
        lock_path = self.directory / "capture.lock"
        if lock_path.is_symlink():
            raise ValueError("Invalid capture lock")
        # The app creates the lock; root must not leave a root-owned lock behind.
        if not lock_path.exists():
            raise RuntimeError("Run the application once before USB cleanup")
        with lock_path.open("r+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            settings_path = self.root / "config.local.json"
            values = json.loads(settings_path.read_text()) if settings_path.exists() else {}
            days = int(values.get("usb_retention_days", 7))
            if not 1 <= days <= 90:
                raise ValueError("Invalid USB retention setting")
            if os.path.ismount(self.mount):
                raise RuntimeError("USB image was left mounted; inspect it before cleanup")
            self.command("systemctl", "stop", GADGET)
            time.sleep(2)
            try:
                self.mount_image(readonly=False)
                print(f"Removed {self.prune_archived(days)} archived clips from the USB buffer")
                self.command("sync")
            finally:
                # A failed unmount intentionally prevents reattaching a writable image.
                if os.path.ismount(self.mount):
                    self.unmount()
                self.command("systemctl", "start", GADGET)


def main():
    if os.geteuid() != 0:
        raise RuntimeError("USB helper requires root")
    if len(sys.argv) != 2 or sys.argv[1] not in {"mount", "unmount", "refresh", "cleanup"}:
        raise ValueError("Expected one fixed USB action")
    device = Device(json.loads(CONFIG.read_text())["root"])
    action = sys.argv[1]
    if action == "mount":
        device.mount_image()
    elif action == "unmount":
        device.unmount()
    elif action == "refresh":
        device.command("sync")
        Path("/proc/sys/vm/drop_caches").write_text("3")
    else:
        device.cleanup()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
