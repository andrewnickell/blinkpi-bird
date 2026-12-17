"""Low-frequency Git checks and explicit approval of an exact fast-forward update."""
import importlib.metadata
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


class UpdateManager:
    def __init__(self, settings, repository=None):
        self.settings = settings
        self.root = Path(repository or Path(__file__).resolve().parents[1]).resolve()
        self.directory = settings.data / "updates"
        self.directory.mkdir(exist_ok=True)
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.thread = None
        self.token = None
        self.snapshot = {"state": "unchecked", "current": None, "target": None, "commits": [], "error": None,
                         "checked_at": None, "branch": None, "can_install": False}
        self.refresh_local()

    def git(self, *args, check=True):
        environment = os.environ | {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
        result = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=45, env=environment)
        if check and result.returncode:
            raise RuntimeError("Git operation failed. Check the repository, connection, and Git credentials on this computer.")
        return result

    def refresh_local(self):
        try:
            self.snapshot["current"] = self.git("rev-parse", "HEAD").stdout.strip()
            branch = self.git("symbolic-ref", "--short", "HEAD").stdout.strip()
            if not branch or branch.startswith("-"):
                raise RuntimeError("Use a checked-out branch for updates")
            self.git("check-ref-format", f"refs/heads/{branch}")
            self.git("remote", "get-url", "origin")
            self.snapshot["branch"] = branch
        except (RuntimeError, FileNotFoundError, subprocess.SubprocessError):
            self.snapshot.update(state="unconfigured", error="Updates require a Git checkout on a branch with an origin remote.")

    def status(self):
        values = dict(self.snapshot)
        values["automatic_checks"] = self.settings.config.auto_update_check
        values["supervised"] = os.environ.get("BIRD_SUPERVISED") == "1"
        values["can_install"] = bool(values["state"] == "available" and values["supervised"] and not values.get("dirty"))
        result = self.directory / "result.json"
        if result.exists():
            try:
                values["last_install"] = json.loads(result.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                pass
        return values

    def start(self):
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=2)

    def loop(self):
        last_check = float("-inf")
        while not self.stop.is_set():
            if self.settings.config.auto_update_check and time.monotonic() - last_check >= 6 * 3600:
                self.check()
                last_check = time.monotonic()
            self.stop.wait(30)

    def request_check(self):
        if self.snapshot["state"] in {"checking", "installing"}:
            return
        self.snapshot["state"] = "checking"
        threading.Thread(target=self.check, daemon=True).start()

    def check(self):
        if not self.lock.acquire(blocking=False):
            return
        try:
            self.snapshot.update(state="checking", error=None, commits=[], target=None)
            self.token = None
            self.refresh_local()
            if self.snapshot["state"] == "unconfigured":
                return
            branch = self.snapshot["branch"]
            self.git("fetch", "--no-tags", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}")
            current = self.git("rev-parse", "HEAD").stdout.strip()
            target = self.git("rev-parse", f"refs/remotes/origin/{branch}").stdout.strip()
            dirty = bool(self.git("status", "--porcelain").stdout.strip())
            self.snapshot.update(current=current, target=target, dirty=dirty,
                                 checked_at=datetime.now(timezone.utc).isoformat())
            if current == target:
                self.snapshot["state"] = "current"
            elif self.git("merge-base", "--is-ancestor", current, target, check=False).returncode:
                self.snapshot.update(state="diverged", error="This checkout has local commits or diverged history. Update it manually to preserve your work.")
            else:
                raw = self.git("log", "-20", "--format=%h%x09%s", f"{current}..{target}").stdout
                self.snapshot["commits"] = [{"sha": line.partition("\t")[0], "subject": line.partition("\t")[2]} for line in raw.splitlines()]
                self.snapshot["state"] = "available"
                self.token = secrets.token_urlsafe(24)
        except (RuntimeError, FileNotFoundError, subprocess.SubprocessError) as exc:
            self.snapshot.update(state="error", error=str(exc) if isinstance(exc, RuntimeError) else "Git check failed or timed out. Try again when the connection is available.")
        finally:
            self.lock.release()

    def approval(self):
        if self.snapshot["state"] != "available" or not self.token:
            raise ValueError("Check for an available update first")
        return {"target": self.snapshot["target"], "token": self.token, "commits": self.snapshot["commits"]}

    def prepare_install(self, target, token, confirmed):
        with self.lock:
            if not confirmed or not self.token or not secrets.compare_digest(token, self.token) or target != self.snapshot["target"]:
                raise ValueError("Review and approve the exact update before installing")
            if os.environ.get("BIRD_SUPERVISED") != "1":
                raise ValueError("Start with blinkpi-bird serve to enable supervised updates and restart")
            if self.snapshot["state"] != "available" or not re.fullmatch(r"[0-9a-f]{40,64}", target):
                raise ValueError("The available update changed. Check again")
            if self.git("status", "--porcelain").stdout.strip():
                raise ValueError("Commit or move local code changes before updating. Journal data is ignored by Git.")
            current = self.git("rev-parse", "HEAD").stdout.strip()
            remote = self.git("rev-parse", f"refs/remotes/origin/{self.snapshot['branch']}").stdout.strip()
            if current != self.snapshot["current"] or remote != target:
                raise ValueError("The checkout changed. Check for updates again")
            extras = []
            for distribution, extra in (("blinkpy", "live"), ("ai-edge-litert", "inference")):
                try:
                    importlib.metadata.version(distribution)
                    extras.append(extra)
                except importlib.metadata.PackageNotFoundError:
                    pass
            # Copy the installer before Git replaces application files.
            shutil.copyfile(Path(__file__).with_name("update_runner.py"), self.directory / "installer.py")
            plan = {"root": str(self.root), "home": str(self.settings.root), "before": current,
                    "target": target, "branch": self.snapshot["branch"], "extras": extras}
            temporary = self.directory / "request.tmp"
            temporary.write_text(json.dumps(plan), encoding="utf-8")
            temporary.replace(self.directory / "request.json")
            self.snapshot["state"] = "installing"
            self.token = None
            return {"accepted": True, "target": target}
