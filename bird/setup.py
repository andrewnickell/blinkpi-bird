"""Read host resources on demand and estimate work on the single inference worker."""
import math
import shutil
import statistics
import threading
from collections import deque

import psutil

from .audio import ResourceProbe, WINDOW


class WorkerTimings:
    def __init__(self):
        self.lock = threading.Lock()
        self.history = {kind: deque(maxlen=20) for kind in ("video", "audio")}

    def record(self, kind, seconds):
        if kind in self.history:
            with self.lock:
                self.history[kind].append(seconds)

    def estimate(self, videos, windows):
        seconds = 0
        with self.lock:
            for kind, count in (("video", videos), ("audio", windows)):
                if count:
                    if not self.history[kind]:
                        return None
                    seconds += count * statistics.median(self.history[kind])
        # The worker yields for 250 ms after each BirdNET pass.
        return math.ceil(seconds + max(0, windows - 1) * .25)


def system_health(pipeline, store, live):
    cfg = pipeline.settings.config
    memory = psutil.virtual_memory()
    disk = shutil.disk_usage(pipeline.settings.data)
    temperature = ResourceProbe().sample()["temperature_c"]
    videos = store.rows("SELECT COUNT(*) AS n FROM visits WHERE status IN ('queued','processing')")[0]["n"]
    jobs = store.rows("""
        SELECT COALESCE(a.duration, v.duration) AS duration, a.next_window
        FROM audio_jobs a JOIN visits v ON v.id=a.visit_id
        WHERE a.status IN ('queued','processing')
    """)
    windows = 0
    for job in jobs:
        duration = min(job["duration"] or cfg.audio_max_seconds, cfg.audio_max_seconds)
        windows += max(1, math.floor(duration / WINDOW + .5) - job["next_window"])
    audio = pipeline.demo_audio if cfg.demo_mode else pipeline.audio
    reason = audio.reason if jobs else None
    paused = reason if reason not in ("idle", "video_priority", "analyzing", "measuring_load") else None
    if pipeline.maintenance.is_set():
        paused = "maintenance"
    return {
        "temperature_c": temperature, "temperature_limit": cfg.audio_max_temperature,
        "available_mb": round(memory.available / 1024**2), "total_mb": round(memory.total / 1024**2),
        "free_bytes": disk.free, "total_bytes": disk.total,
        "video_pending": videos, "audio_pending": len(jobs), "paused": paused,
        "seconds_remaining": None if paused else pipeline.timings.estimate(videos, windows),
        "demo": cfg.demo_mode, "blink_configured": live.status()["configured"],
    }
