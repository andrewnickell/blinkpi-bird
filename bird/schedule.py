"""Rotating backups to an owner-designated directory on a mounted volume."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import threading

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .backups import BACKUP_ID, BackupManager


class Schedule(BaseModel):
    enabled: bool = False
    hour: int = Field(default=2, ge=0, le=23)
    interval: int = Field(default=1, ge=1, le=30)
    keep: int = Field(default=7, ge=1, le=90)
    media: bool = True


class ScheduledBackups:
    def __init__(self, settings, store, pipeline):
        self.settings, self.store, self.pipeline = settings, store, pipeline
        self.path = settings.data / "backup-schedule.json"
        self.target = settings.data / "backup-target.txt"
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.running = False
        self.worker = threading.Thread(target=self.run, daemon=True, name="scheduled-backups")
        self.data = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.plan = Schedule(**self.data.get("plan", {}))

    def folder(self):
        if self.target.is_file():
            dest = Path(self.target.read_text(encoding="utf-8").strip())
            if dest.is_absolute() and dest.is_dir() and (dest / ".blinkybird").is_file():
                return dest.resolve()
        raise ValueError("Backup drive unavailable. Check the mount and .blinkybird marker.")

    def save(self):
        self.data["plan"] = self.plan.model_dump()
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data), encoding="utf-8")
        tmp.replace(self.path)

    def status(self):
        return dict(plan=self.plan.model_dump(), configured=self.target.is_file(), running=self.running,
                    last=self.data.get("last"), error=self.data.get("error"))

    def register(self, app):
        @app.get("/api/backup-schedule")
        def read():
            return self.status()

        @app.put("/api/backup-schedule")
        def configure(plan: Schedule):
            if plan.enabled:
                try:
                    self.folder()
                except (ValueError, OSError) as exc:
                    raise HTTPException(422, "Set up the backup drive on the Pi first.") from exc
            with self.lock:
                if self.running:
                    raise HTTPException(409, "Wait for the current backup to finish.")
                self.plan = plan
                self.data.pop("error", None)
                self.data.pop("retry", None)
                self.save()
                return self.status()

    def tick(self, now):
        with self.lock:
            if not self.plan.enabled or self.running or self.settings.config.demo_mode:
                return
            last = datetime.fromisoformat(self.data["last"]) if self.data.get("last") else None
            if now.hour < self.plan.hour or (last and (now.date()-last.date()).days < self.plan.interval):
                return
            if self.data.get("retry") and now < datetime.fromisoformat(self.data["retry"]):
                return
            self.running = True
        try:
            dest = self.folder()
            manager = BackupManager(self.settings, self.store)
            # Stage on the destination. Never fill the SD card with scheduled copies.
            manager.directory = dest
            with self.pipeline.activity_lock:
                if self.settings.config.demo_mode or self.pipeline.maintenance.is_set():
                    return
                result = manager.create(self.plan.media)
            self.data.update(last=now.isoformat(), retry=None, error=None)
            owned = self.data.setdefault("archives", {})
            ids = owned.setdefault(str(dest), [])
            ids.append(result["id"])
            while len(ids) > self.plan.keep:
                old = ids[0]
                if BACKUP_ID.fullmatch(old):
                    (dest / (old + ".zip")).unlink(missing_ok=True)
                ids.pop(0)
        except (ValueError, OSError) as exc:
            self.data.update(error=str(exc), retry=(now + timedelta(hours=1)).isoformat())
        finally:
            with self.lock:
                self.running = False
                self.save()

    def run(self):
        import logging
        while not self.stop.wait(60):
            try:
                self.tick(datetime.now())
            except Exception:
                logging.getLogger(__name__).exception("Scheduled backup failed")
