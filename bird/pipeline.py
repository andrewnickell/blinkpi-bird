import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from PIL import Image

from .classifier import Classifier
from . import wildlife
from .capture import Capture
from .audio import AudioQueue
from .storage import ClipStorage
from .setup import WorkerTimings

log = logging.getLogger(__name__)
MAX_CLIP_BYTES = 200 * 1024 * 1024


def now():
    return datetime.now(timezone.utc).isoformat()


def thumbnail_index(sharpness, evidence, species):
    """Prefer sharp frames supporting the winner, with confidence weighted more heavily."""
    votes = evidence.get("frames", [])
    matches = [i for i, vote in enumerate(votes[:len(sharpness)])
               if species and vote.get("species") == species]
    if not matches:
        return max(range(len(sharpness)), key=sharpness.__getitem__)
    peak = max(sharpness[i] for i in matches) or 1
    return max(matches, key=lambda i: .7 * votes[i]["confidence"] + .3 * sharpness[i] / peak)


class Pipeline:
    def __init__(self, settings, store):
        self.settings, self.store = settings, store
        self.classifier = Classifier()
        self.stop = threading.Event()
        self.threads = []
        self.capture = Capture(self)
        self.audio = AudioQueue(self)
        self.storage = ClipStorage(settings, store, self.capture)
        self.last_cleanup = 0
        self.demo_audio = None
        self.worker_demo_mode = None
        self.import_error = None
        self.wake = threading.Event()
        self.activity_lock = threading.RLock()
        self.maintenance = threading.Event()
        self.stable = {}
        self.timings = WorkerTimings()

    def start(self):
        for target in (self.watch, self.work):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self.threads.append(thread)

    def close(self):
        self.stop.set()
        self.wake.set()
        for thread in self.threads:
            thread.join(timeout=3)

    def ingest(self, path: Path, source: str, camera="Feeder", seen_at=None):
        with self.activity_lock:
            return self._ingest(path, source, camera, seen_at)

    def _ingest(self, path, source, camera, seen_at):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        identity = digest.hexdigest()
        dest = self.settings.data / "clips" / f"{identity}.mp4"
        previous = self.store.rows("SELECT camera, media_pruned FROM visits WHERE id=?", (identity,))
        if previous and previous[0]["media_pruned"] and source.startswith("blinkpi:"):
            return identity
        if not dest.exists():
            # Same-directory staging makes publication atomic, even across filesystems.
            with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=".partial", delete=False) as temp:
                staging = Path(temp.name)
            try:
                shutil.copyfile(path, staging)
                os.replace(staging, dest)
            finally:
                staging.unlink(missing_ok=True)
        timestamp = seen_at or datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
        self.store.add((identity, source, camera, timestamp, now()))
        if previous and previous[0]["media_pruned"]:
            self.store.execute("UPDATE visits SET media_pruned=0 WHERE id=?", (identity,))
        if previous:
            camera = previous[0]["camera"]
        self.store.mark_import(source)
        if self.settings.config.analyze_camera(camera, "audio"):
            self.store.enqueue_audio(identity, self.settings.config.audio_queue_limit)
        return identity

    def scan_inbox(self):
        present = {}
        for path in (self.settings.data / "inbox").rglob("*.mp4"):
            if path.is_symlink():
                continue
            stat = path.stat()
            signature = (stat.st_size, stat.st_mtime_ns)
            present[str(path)] = signature
            source = f"inbox:{path.relative_to(self.settings.data / 'inbox')}:{signature}"
            if self.stable.get(str(path)) != signature or self.store.known(source):
                continue
            if stat.st_size > MAX_CLIP_BYTES:
                continue
            try:
                self.probe(path)
            except (ValueError, subprocess.SubprocessError):
                continue
            match = re.match(r"(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})_(.+)", path.stem)
            # Destination filenames contain local wall time, so use file mtime unless
            # BlinkPi's API provides an explicit timestamp with timezone.
            self.ingest(path, source, match[2] if match else "Feeder")
        self.stable = present

    def watch(self):
        while not self.stop.is_set():
            try:
                with self.activity_lock:
                    if not self.maintenance.is_set() and not self.settings.config.demo_mode:
                        self.scan_inbox()
                        self.capture.sync_once()
                        if self.settings.config.auto_cleanup and time.monotonic() - self.last_cleanup >= 300:
                            self.last_cleanup = time.monotonic()
                            self.storage.cleanup()
                self.import_error = None
            except Exception as exc:
                self.import_error = str(exc)
                log.warning("Clip import: %s", exc)
            self.wake.wait(self.settings.config.poll_seconds)
            self.wake.clear()

    @staticmethod
    def probe(path):
        result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)], capture_output=True, timeout=30, check=True)
        duration = float(json.loads(result.stdout)["format"]["duration"])
        if not 0 < duration <= 600:
            raise ValueError("Expected a video between 0 and 600 seconds")
        return duration

    def process(self, row):
        identity = row["id"]
        self.store.execute("UPDATE visits SET status='processing',error=NULL WHERE id=?", (identity,))
        try:
            path = self.settings.data / "clips" / f"{identity}.mp4"
            duration = self.probe(path)
            cfg = self.settings.config
            camera = row.get("camera", "Feeder")
            analyze_video = cfg.analyze_camera(camera, "video")
            fractions = (0.15, 0.4, 0.65, 0.85) if analyze_video else (0.4,)
            frames = []
            for fraction in fractions:
                result = subprocess.run(["ffmpeg", "-v", "error", "-threads", "2", "-ss", str(duration * fraction), "-i", str(path), "-frames:v", "1", "-vf", "scale=960:-2", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"], capture_output=True, timeout=45, check=True)
                frames.append(Image.open(io.BytesIO(result.stdout)).convert("RGB"))
            # Select the sharpest sampled frame for the journal thumbnail.
            def sharpness(image):
                import numpy as np
                values = np.asarray(image.convert("L"), dtype=np.float32)
                return float(np.var(values[:, 1:] - values[:, :-1]))
            clarity = [sharpness(frame) for frame in frames]
            initial = thumbnail_index(clarity, {}, None)
            thumbnail = self.settings.data / "thumbs" / f"{identity}.jpg"
            frames[initial].save(thumbnail, quality=85)
            self.store.execute("UPDATE visits SET duration=?,thumb=1 WHERE id=?", (duration, identity))
            if not analyze_video:
                self.store.execute("UPDATE visits SET status='archived' WHERE id=?", (identity,))
                return
            model, labels = self.settings.resolve(cfg.model_path), self.settings.resolve(cfg.labels_path)
            if not model.exists() or not labels.exists() or not self.classifier.runtime_available():
                self.store.execute("UPDATE visits SET status='needs_model',error=? WHERE id=?", ("Install the bird model and a compatible TFLite runtime to classify this clip.", identity))
                return
            self.classifier.load(model, labels)
            self.classifier.last_evidence = {}
            crop = cfg.camera_profiles.get(camera, {}).get("crop") or cfg.crop
            predictions = self.classifier.predict(frames, crop)
            evidence = getattr(self.classifier, 'last_evidence', {}) or {}
            predictions, evidence = wildlife.classify(self.settings, frames, crop, predictions, evidence)
            top = predictions[0]
            background = top["species"].lower() in {"background", "unknown", "__background__"}
            best = thumbnail_index(clarity, evidence, None if background else top["species"])
            if best != initial:
                frames[best].save(thumbnail, quality=85)
            confident = top["confidence"] >= cfg.confidence_threshold
            species = top["species"] if confident and not background else None
            status = "no_bird" if confident and background else "ready"
            self.store.execute("UPDATE visits SET status=?,species=?,confidence=?,predictions=?,evidence=? WHERE id=?", (status, species, top["confidence"], json.dumps(predictions), json.dumps(evidence), identity))
        except Exception as exc:
            log.exception("Processing clip %s", identity)
            self.store.execute("UPDATE visits SET status='error',error=? WHERE id=?", (str(exc)[:1000], identity))

    def work_once(self):
        with self.activity_lock:
            if self.maintenance.is_set():
                return 'idle'
            started = time.monotonic()
            action = self._work_once()
            self.timings.record(action, time.monotonic() - started)
            return action

    def _work_once(self):
        if self.worker_demo_mode != self.settings.config.demo_mode:
            self.audio.model.unload()
            self.worker_demo_mode = self.settings.config.demo_mode
        if self.settings.config.demo_mode:
            self.audio.reason = "demo_mode"
            return "audio" if self.demo_audio and self.demo_audio.step() else "idle"
        rows = self.store.rows("SELECT * FROM visits WHERE status='queued' ORDER BY imported_at LIMIT 1")
        if rows:
            self.audio.reason = "video_priority"
            self.audio.model.unload()
            self.process(rows[0])
            return "video"
        return "audio" if self.audio.step() else "idle"

    def work(self):
        while not self.stop.is_set():
            try:
                action = self.work_once()
                self.stop.wait(.25 if action == "audio" else 1 if action == "idle" else 0)
            except Exception:
                log.exception("Worker failure")
                self.stop.wait(3)
