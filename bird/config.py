import json
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Config:
    name: str = "The backyard"
    demo_mode: bool = False
    auto_update_check: bool = True
    capture_enabled: bool = False
    usb_retention_days: int = 7
    poll_seconds: int = 30
    confidence_threshold: float = 0.65
    crop: list[float] = field(default_factory=lambda: [0, 0, 1, 1])
    model_path: str = "models/birds.tflite"
    labels_path: str = "models/labels.txt"
    blink_auth_path: str = "data/blink-auth.json"
    live_camera: str = ""
    audio_enabled: bool = False
    audio_confidence_threshold: float = 0.8
    audio_max_seconds: int = 30
    audio_queue_limit: int = 100
    audio_max_cpu_percent: int = 60
    audio_min_free_mb: int = 256
    audio_max_temperature: int = 75
    audio_model_path: str = "models/birdnet-2.4.tflite"
    audio_labels_path: str = "models/birdnet-labels.txt"
    audio_names_path: str = "models/birdnet-names.json"

    def validate(self):
        if not 10 <= self.poll_seconds <= 3600:
            raise ValueError("Polling must be between 10 and 3600 seconds")
        if not 0 <= self.confidence_threshold <= 1:
            raise ValueError("Confidence must be between 0 and 1")
        if len(self.crop) != 4 or not all(0 <= x <= 1 for x in self.crop):
            raise ValueError("Crop must contain four values between 0 and 1")
        if self.crop[0] >= self.crop[2] or self.crop[1] >= self.crop[3]:
            raise ValueError("Crop must be [left, top, right, bottom]")
        if not isinstance(self.capture_enabled, bool):
            raise ValueError("Capture enabled must be true or false")
        if not isinstance(self.demo_mode, bool) or not isinstance(self.auto_update_check, bool):
            raise ValueError("Demo and update-check settings must be true or false")
        if not 1 <= self.usb_retention_days <= 90:
            raise ValueError("USB retention must be between 1 and 90 days")
        if not 1 <= len(self.name) <= 80:
            raise ValueError("Garden name must be 1–80 characters")
        if not isinstance(self.audio_enabled, bool):
            raise ValueError("Audio enabled must be true or false")
        for value, low, high, label in (
            (self.audio_confidence_threshold, .1, .99, "Audio confidence"),
            (self.audio_max_seconds, 3, 120, "Audio duration"),
            (self.audio_queue_limit, 1, 500, "Audio queue limit"),
            (self.audio_max_cpu_percent, 20, 95, "Audio CPU limit"),
            (self.audio_min_free_mb, 128, 4096, "Audio memory reserve"),
            (self.audio_max_temperature, 40, 85, "Audio temperature limit"),
        ):
            if not low <= value <= high:
                raise ValueError(f"{label} must be between {low} and {high}")


class Settings:
    def __init__(self, root: Path):
        self.lock = threading.RLock()
        self.root = root.resolve()
        self.path = self.root / "config.local.json"
        self.data = self.root / "data"
        for folder in (self.data, self.data / "clips", self.data / "thumbs", self.data / "inbox", self.data / "capture"):
            folder.mkdir(parents=True, exist_ok=True)
        raw = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        raw.pop("blinkpi_url", None)  # Migrate the initial separate-server prototype.
        self.config = Config(**raw)
        self.config.validate()

    def resolve(self, path: str) -> Path:
        return (self.root / path).resolve()

    def save(self, values: dict):
        with self.lock:
            updated = Config(**(asdict(self.config) | values))
            updated.validate()
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(asdict(updated), indent=2), encoding="utf-8")
            os.replace(temp, self.path)
            self.config = updated
