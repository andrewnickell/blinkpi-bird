"""Single-thread BirdNET inference and one-window-at-a-time, load-aware scheduling."""
import json
import logging
import subprocess
import time
from pathlib import Path

import numpy as np
import psutil

from .classifier import Classifier

log = logging.getLogger(__name__)
RATE = 48000
WINDOW = 3
SAMPLES = RATE * WINDOW


class ResourceProbe:
    def __init__(self):
        self.previous = None

    def sample(self):
        times = psutil.cpu_times()
        total = sum(getattr(times, field) for field in times._fields if field not in {"guest", "guest_nice"})
        idle = times.idle + getattr(times, "iowait", 0)
        cpu = None
        if self.previous and total > self.previous[0]:
            cpu = max(0, min(100, 100 * (1 - (idle - self.previous[1]) / (total - self.previous[0]))))
        self.previous = (total, idle)
        temperature = None
        thermal = Path("/sys/class/thermal/thermal_zone0/temp")
        if thermal.exists():
            try:
                temperature = float(thermal.read_text()) / 1000
            except (OSError, ValueError):
                pass
        return {"cpu_percent": round(cpu, 1) if cpu is not None else None,
                "available_mb": round(psutil.virtual_memory().available / 1024 ** 2),
                "temperature_c": temperature}


class BirdNET:
    def __init__(self):
        self.interpreter = None
        self.key = None
        self.labels = []
        self.names = {}

    def unload(self):
        self.interpreter, self.key = None, None

    def load(self, model, labels, names):
        key = tuple((str(path), path.stat().st_mtime_ns) for path in (model, labels, names))
        if key == self.key:
            return
        # Prefer the app's current runtime; no TensorFlow dependency or delegates beyond CPU.
        try:
            from ai_edge_litert.interpreter import Interpreter
        except ImportError:
            from tflite_runtime.interpreter import Interpreter
        interpreter = Interpreter(model_path=str(model), num_threads=1)
        interpreter.allocate_tensors()
        inp = interpreter.get_input_details()[0]
        out = interpreter.get_output_details()[0]
        labels_list = labels.read_text(encoding="utf-8").splitlines()
        if list(inp["shape"]) != [1, SAMPLES] or inp["dtype"] != np.float32:
            raise ValueError("Expected BirdNET 2.4 float32 waveform input [1,144000]")
        if list(out["shape"]) != [1, len(labels_list)] or len(labels_list) != 6522:
            raise ValueError("BirdNET labels do not match the pinned 6522-class model")
        names_map = json.loads(names.read_text(encoding="utf-8"))
        if not isinstance(names_map, dict):
            raise ValueError("BirdNET common names must be a name mapping")
        self.interpreter, self.key, self.labels, self.names = interpreter, key, labels_list, names_map

    def predict(self, waveform, threshold):
        samples = np.asarray(waveform, dtype=np.float32)
        if samples.ndim != 1 or len(samples) > SAMPLES or not np.isfinite(samples).all():
            raise ValueError("Expected a finite, mono waveform of at most three seconds")
        samples = np.pad(samples, (0, SAMPLES - len(samples)))
        interpreter = self.interpreter
        inp, out = interpreter.get_input_details()[0], interpreter.get_output_details()[0]
        interpreter.set_tensor(inp["index"], samples[None, :])
        interpreter.invoke()
        logits = interpreter.get_tensor(out["index"])[0]
        # This exact upstream model emits logits, not probabilities. Match sensitivity=1.
        scores = 1 / (1 + np.exp(-np.clip(logits, -80, 80)))
        detections = []
        for index in np.argsort(scores)[-5:][::-1]:
            score = float(scores[index])
            if score < threshold:
                continue
            scientific = self.labels[int(index)]
            common = self.names.get(scientific)
            detections.append({"scientific_name": scientific,
                               "species": f"{scientific} ({common})" if common else scientific,
                               "confidence": round(score, 5)})
        return detections


class AudioQueue:
    def __init__(self, pipeline, store=None, directory=None, is_demo=False):
        self.pipeline = pipeline
        self.settings, self.store = pipeline.settings, store or pipeline.store
        self.directory = directory or self.settings.data
        self.is_demo = is_demo
        self.model = BirdNET()
        self.probe = ResourceProbe()
        self.live_busy = lambda: False
        self.reason = "disabled"
        self.resources = {}
        self.running = False
        self.last_work = 0

    def paths(self):
        cfg = self.settings.config
        return tuple(self.settings.resolve(path) for path in (cfg.audio_model_path, cfg.audio_labels_path, cfg.audio_names_path))

    def status(self):
        counts = {row["status"]: row["count"] for row in self.store.rows("SELECT status,COUNT(*) AS count FROM audio_jobs GROUP BY status")}
        return {"enabled": self.settings.config.audio_enabled or self.is_demo, "model_installed": all(path.is_file() for path in self.paths()),
                "running": self.running, "reason": self.reason, "is_demo": self.is_demo,
                "counts": counts, "resources": self.resources,
                "max_seconds": self.settings.config.audio_max_seconds, "model": "BirdNET 2.4 FP16"}

    def defer_reason(self):
        cfg = self.settings.config
        if not cfg.audio_enabled and not self.is_demo:
            return "disabled"
        if self.settings.config.demo_mode != self.is_demo:
            return "demo_mode" if not self.is_demo else "not_demo_mode"
        if self.pipeline.stop.is_set():
            return "stopping"
        if self.live_busy():
            return "live_view"
        if self.pipeline.capture.running:
            return "capturing"
        if self.store.rows("SELECT id FROM visits WHERE status IN ('queued','processing') LIMIT 1"):
            return "video_priority"
        self.resources = self.probe.sample()
        if self.resources["cpu_percent"] is None:
            return "measuring_load"
        if self.resources["cpu_percent"] >= cfg.audio_max_cpu_percent:
            return "cpu_busy"
        if self.resources["available_mb"] < cfg.audio_min_free_mb:
            return "low_memory"
        temperature = self.resources["temperature_c"]
        if temperature is not None and temperature >= cfg.audio_max_temperature:
            return "too_warm"
        return None

    def backfill(self, retry=False):
        count = 0
        remaining = self.settings.config.audio_queue_limit
        for row in self.store.rows("SELECT id, camera FROM visits WHERE source NOT LIKE 'demo:%' AND media_pruned=0 ORDER BY seen_at DESC"):
            if not self.settings.config.analyze_camera(row["camera"], "audio"):
                continue
            count += self.store.enqueue_audio(row["id"], self.settings.config.audio_queue_limit, retry=retry)
            remaining -= 1
            if not remaining:
                break
        return count

    def step(self):
        self.reason = self.defer_reason()
        if self.reason:
            if self.reason in {"disabled", "demo_mode", "low_memory", "video_priority", "live_view"}:
                self.model.unload()
            return False
        rows = self.store.rows("""SELECT a.*,v.status AS video_status,v.camera FROM audio_jobs a JOIN visits v ON v.id=a.visit_id
            WHERE a.status='queued' ORDER BY v.imported_at LIMIT 1""")
        if not rows:
            self.reason = "idle"
            if time.monotonic() - self.last_work > 60:
                self.model.unload()
            return False
        row = rows[0]
        identity = row["visit_id"]
        if not self.is_demo and not self.settings.config.analyze_camera(row["camera"], "audio"):
            self.finish(identity, "camera_disabled")
            return True
        self.running, self.reason = True, "analyzing"
        self.store.execute("UPDATE audio_jobs SET status='processing',error=NULL WHERE visit_id=?", (identity,))
        try:
            self.pipeline.classifier.unload()
            self.process_window(row)
        except Exception as exc:
            log.exception("Audio analysis failed for %s", identity)
            self.store.execute("UPDATE audio_jobs SET status='error',error=? WHERE visit_id=?", (str(exc)[:500], identity))
        finally:
            self.running = False
            self.last_work = time.monotonic()
        return True

    def process_window(self, row):
        identity = row["visit_id"]
        if row["video_status"] == "error":
            self.finish(identity, "video_error")
            return
        path = self.directory / "clips" / f"{identity}.mp4"
        duration = row["duration"]
        if duration is None:
            result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                "stream=index:format=duration", "-of", "json", str(path)], capture_output=True, check=True, timeout=15)
            metadata = json.loads(result.stdout)
            if not metadata.get("streams"):
                self.finish(identity, "no_audio")
                return
            duration = min(float(metadata["format"]["duration"]), self.settings.config.audio_max_seconds)
            if not np.isfinite(duration) or duration <= 0:
                raise ValueError("Invalid clip audio duration")
            self.store.execute("UPDATE audio_jobs SET duration=? WHERE visit_id=?", (duration, identity))
        start = row["next_window"] * WINDOW
        remaining = min(duration, self.settings.config.audio_max_seconds) - start
        if remaining < 1.5:
            self.finish(identity, "ready" if row["next_window"] else "too_short")
            return
        if not all(path.is_file() for path in self.paths()) or not Classifier.runtime_available():
            self.finish(identity, "needs_model")
            return
        decoded = subprocess.run(["ffmpeg", "-v", "error", "-threads", "1", "-ss", str(start), "-i", str(path),
            "-map", "0:a:0", "-vn", "-t", str(min(WINDOW, remaining)), "-ac", "1", "-ar", str(RATE),
            "-c:a", "pcm_f32le", "-f", "f32le", "-threads", "1", "pipe:1"],
            capture_output=True, check=True, timeout=20)
        waveform = np.frombuffer(decoded.stdout, dtype="<f4")[:SAMPLES]
        if len(waveform) < RATE * 1.5:
            self.finish(identity, "ready" if row["next_window"] else "too_short")
            return
        detections = json.loads(row["detections"])
        evidence = {} if row['next_window'] == 0 else json.loads(row.get('evidence') or '{}')
        evidence.update(version=1, kind='audio')
        evidence.setdefault('species', {})
        if np.max(np.abs(waveform)) >= 1e-5:
            # Decode is bounded. Recheck video/live/load immediately before invoking the model.
            reason = self.defer_reason()
            if reason:
                self.reason = reason
                self.finish(identity, "queued")
                return
            self.model.load(*self.paths())
            for detection in self.model.predict(waveform, self.settings.config.audio_confidence_threshold):
                detection.update(start_seconds=start, end_seconds=round(start + len(waveform) / RATE, 3))
                detections.append(detection)
                supporting = evidence['species'].setdefault(detection['scientific_name'], {'support': 0, 'windows': [], 'max_confidence': 0})
                # A retry/resume of the same window never counts as independent evidence.
                windows = {window['start_seconds']: window for window in supporting['windows']}
                windows[start] = {'start_seconds': start, 'confidence': detection['confidence']}
                supporting['windows'] = list(windows.values())
                supporting['support'] = len(windows)
                supporting['max_confidence'] = max(window['confidence'] for window in windows.values())
        # Keep the strongest supporting window for each heard species, with a bounded payload.
        best = {}
        for detection in detections:
            key = detection["scientific_name"]
            if key not in best or detection["confidence"] > best[key]["confidence"]:
                best[key] = detection
        detections = sorted(best.values(), key=lambda value: value["confidence"], reverse=True)[:20]
        retained = {detection['scientific_name'] for detection in detections}
        evidence['species'] = {name: value for name, value in evidence['species'].items() if name in retained}
        next_window = row["next_window"] + 1
        evidence['analyzed_windows'] = next_window
        status = "queued" if min(duration, self.settings.config.audio_max_seconds) - next_window * WINDOW >= 1.5 else "ready"
        self.store.execute("""UPDATE audio_jobs SET status=?,next_window=?,analyzed_seconds=analyzed_seconds+?,detections=?,evidence=?,
            updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE visit_id=?""",
            (status, next_window, len(waveform) / RATE, json.dumps(detections), json.dumps(evidence), identity))

    def finish(self, identity, status):
        self.store.execute("UPDATE audio_jobs SET status=?,updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE visit_id=?", (status, identity))
