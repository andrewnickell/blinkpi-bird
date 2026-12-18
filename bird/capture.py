"""The BlinkPi capture engine, integrated directly into the bird application."""
import getpass
import json
import logging
import platform
import subprocess
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from blink_usb_bridge import config as bridge_config
from blink_usb_bridge import sync
from blink_usb_bridge.destinations import Destination

log = logging.getLogger(__name__)


class CaptureBusy(RuntimeError):
    pass


class USBOperations:
    """Call a root-owned helper with fixed actions, never caller-supplied paths."""
    helper = "/usr/local/libexec/blinkpi-bird-usb"

    def call(self, action):
        result = subprocess.run(["sudo", "-n", self.helper, action], capture_output=True, text=True, timeout=45)
        if result.returncode:
            raise RuntimeError(result.stderr.strip()[-600:] or f"USB {action} failed. Check the capture installation.")

    def refresh(self):
        self.call("refresh")

    def mount_ro(self):
        self.call("mount")
        return True

    def unmount(self):
        self.call("unmount")


@contextmanager
def capture_lock(directory):
    """Serialize the app and maintenance processes before touching the image."""
    with (directory / "capture.lock").open("a+b") as lock:
        if platform.system() == "Linux":
            import fcntl
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise CaptureBusy("USB maintenance or another capture pass is running") from exc
        try:
            yield
        finally:
            if platform.system() == "Linux":
                fcntl.flock(lock, fcntl.LOCK_UN)


class JournalDestination(Destination):
    name = "bird_journal"

    def __init__(self, pipeline):
        self.pipeline = pipeline
        self.count = 0

    def available(self):
        return self.pipeline.settings.data.is_dir()

    def push(self, local_path, target_filename, camera):
        raise RuntimeError("The journal requires the parsed clip metadata; use push_clip")

    def push_clip(self, local_path, target_filename, clip):
        try:
            if local_path.stat().st_size > 200 * 1024 * 1024:
                raise ValueError("Clip exceeds the 200 MB processing limit")
            identity = self.pipeline.ingest(local_path, "blinkpi:" + clip.rel_path.replace("\\", "/"),
                                            clip.camera, clip.timestamp_utc.isoformat())
            # A receipt is published only after the archive and journal transaction
            # commit. Root maintenance can verify it without opening SQLite as root.
            receipt = self.pipeline.settings.data / "capture" / "receipts" / f"{identity}.json"
            temporary = receipt.with_suffix(".tmp")
            temporary.write_text(json.dumps({"id": identity}), encoding="utf-8")
            temporary.replace(receipt)
            self.count += 1
            return True
        except Exception:
            log.exception("Could not archive BlinkPi clip %s", clip.rel_path)
            return False


class Capture:
    def __init__(self, pipeline):
        self.pipeline = pipeline
        self.settings = pipeline.settings
        self.directory = self.settings.data / "capture"
        self.buffer_paths = None
        self.image = self.directory / "usb.img"
        self.mount = self.directory / "mount"
        self.marker = self.directory / "installed.json"
        (self.directory / "receipts").mkdir(exist_ok=True)
        self.error = None
        self.last_sync = None
        self.imported = 0
        self.running = False
        self.mutex = threading.Lock()

    def platform_supported(self):
        return platform.system() == "Linux" and Path("/sys/class/udc").is_dir()

    def status(self):
        installed = self.marker.is_file() and self.image.is_file()
        enabled = self.settings.config.capture_enabled
        state = ("unsupported" if not self.platform_supported() else "not_installed" if not installed
                 else "paused" if not enabled else "syncing" if self.running
                 else "error" if self.error else "ready" if self.last_sync else "waiting")
        return {"engine": "BlinkPi", "mode": "integrated", "state": state,
                "enabled": enabled, "installed": installed,
                "platform_supported": self.platform_supported(), "error": self.error,
                "last_sync": self.last_sync, "imported": self.imported,
                "image_bytes": self.image.stat().st_size if self.image.is_file() else 0}

    def config(self):
        # The image/mount locations are fixed by installation, never supplied by an HTTP request.
        path = self.directory / "bridge.json"
        path.write_text(json.dumps({"pi_user": getpass.getuser(), "project_dir": str(self.directory),
            "backing_image_path": str(self.image), "mount_point": str(self.mount),
            "timezone": "UTC", "poll_interval_seconds": self.settings.config.poll_seconds,
            "validation": {"min_bytes": 65536, "settle_seconds": .5, "ffprobe_timeout_seconds": 15},
            "wipe": {"retention_days": self.settings.config.usb_retention_days}}), encoding="utf-8")
        return bridge_config.load(path)

    def sync_once(self):
        self.buffer_paths = None
        if not self.settings.config.capture_enabled:
            return
        if not self.platform_supported():
            self.error = "USB capture runs on a Raspberry Pi with Linux gadget support. Imports work on this computer."
            return
        if not self.marker.exists() or not self.image.is_file():
            self.error = "Run the integrated Pi installer with --capture, then reboot and format USB storage in Blink."
            return
        if not self.mutex.acquire(blocking=False):
            return
        try:
            with capture_lock(self.directory):
                self.running = True
                destination = JournalDestination(self.pipeline)
                paths = set()
                result = sync.run(self.config(), destinations=[destination], make_thumbnails=False,
                                  operations=USBOperations(), scan_paths=paths)
                if result:
                    raise RuntimeError("BlinkPi could not read or archive the USB clips. Check the service log and Blink USB formatting.")
                self.last_sync = datetime.now(timezone.utc).isoformat()
                self.buffer_paths = paths
                self.imported += destination.count
                self.error = None
        except CaptureBusy:
            return  # Maintenance owns the image; try the next cycle.
        except Exception as exc:
            self.error = str(exc)
            log.exception("Integrated BlinkPi capture failed")
        finally:
            self.running = False
            self.mutex.release()
