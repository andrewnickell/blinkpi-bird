"""Optional seasonal range checks for the clip currently being reviewed."""
import threading
from datetime import datetime
from functools import lru_cache

import numpy as np


class RegionalCheck:
    def __init__(self, settings):
        self.settings = settings
        self.lock = threading.Lock()

    @staticmethod
    @lru_cache(maxsize=6)
    def scores(model, labels, version, latitude, longitude, week):
        try:
            from ai_edge_litert.interpreter import Interpreter
        except ImportError:
            from tflite_runtime.interpreter import Interpreter
        engine = Interpreter(model_path=str(model), num_threads=1)
        engine.allocate_tensors()
        coordinates = np.array([[latitude, longitude, week]], dtype=np.float32)
        engine.set_tensor(engine.get_input_details()[0]["index"], coordinates)
        engine.invoke()
        values = engine.get_tensor(engine.get_output_details()[0]["index"])[0]
        names = labels.read_text(encoding="utf-8").splitlines()
        if len(names) != len(values) or len(names) != 6522:
            raise ValueError("Range model and labels do not match")
        return dict(zip(names, values))

    def check(self, visit):
        cfg = self.settings.config
        if cfg.latitude is None or visit["dismissed"] or visit["identification"]["source"] == "manual":
            return None
        model = self.settings.resolve("models/birdnet-range.tflite")
        labels = self.settings.resolve(cfg.audio_labels_path)
        guesses = visit["predictions"][:1] + (visit["audio"] or {}).get("detections", [])
        if not guesses:
            return None
        try:
            stamp = datetime.fromisoformat(visit["seen_at"])
            week = (stamp.month - 1) * 4 + min(4, (stamp.day - 1) // 7 + 1)
            version = (model.stat().st_mtime_ns, labels.stat().st_mtime_ns)
            with self.lock:
                scores = self.scores(model, labels, version, cfg.latitude, cfg.longitude, week)
            unusual = []
            for guess in guesses:
                name = guess.get("scientific_name") or guess["species"].partition(" (")[0]
                if name in scores and scores[name] < .03:
                    unusual.append(guess["species"])
            return {"unusual": list(dict.fromkeys(unusual)), "week": week}
        except (ImportError, OSError, ValueError, RuntimeError):
            return {"unavailable": True}
