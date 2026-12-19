"""An isolated demo journal with photo samples and an optional real-audio reference."""
import hashlib
import json
import shutil
import subprocess
import threading
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import numpy as np

from .store import Store
from .reference import LICENSE_URL, SOURCE_URL, load_reference

REFERENCE_ID = hashlib.sha256(b"blinkpi-bird-demo:real-birdsong-v1").hexdigest()
REFERENCE_SOURCE = "demo:birdnet-reference"

SPECIES = [
    "Cardinalis cardinalis (Northern Cardinal)",
    "Cyanocitta cristata (Blue Jay)",
    "Spinus tristis (American Goldfinch)",
]

DEMO_CAMERAS = ("Feeder", "Garden")


class Demo:
    def __init__(self, settings):
        self.settings = settings
        self.directory = settings.data / "demo"
        for folder in (self.directory, self.directory / "clips", self.directory / "thumbs"):
            folder.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.directory / "birds.sqlite3")
        self.live = False
        self.camera = DEMO_CAMERAS[0]
        self.sample_lock = threading.Lock()

    def seed(self, reset=False):
        existing = self.store.rows("SELECT id FROM visits WHERE source='demo:photo'")
        if existing and not reset:
            return
        templates = []
        for index in range(3):
            thumb = Path(__file__).parent / "static" / f"demo-{index}.jpg"
            video = self.directory / f"photo-{index}.mp4"
            if shutil.which("ffmpeg") and not video.exists():
                subprocess.run(["ffmpeg", "-v", "error", "-loop", "1", "-i", str(thumb),
                    "-t", "4", "-r", "8", "-vf", "scale=640:-2", "-c:v", "libx264",
                    "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p", "-threads", "1",
                    "-movflags", "+faststart", "-y", str(video)], check=True, capture_output=True, timeout=45)
            templates.append((thumb, video))
        if reset:
            self.store.execute("DELETE FROM audio_jobs")
            self.store.execute("DELETE FROM clip_labels")
            self.store.execute("DELETE FROM field_guide")
            self.store.execute("DELETE FROM visits")
        current = datetime.now(timezone.utc)
        for index, minutes in enumerate((12, 38, 84, 175, 310, 1520)):
            kind = index % 3
            identity = hashlib.sha256(f"blinkpi-bird-demo-v1:{index}".encode()).hexdigest()
            thumb, video = templates[kind]
            shutil.copyfile(thumb, self.directory / "thumbs" / f"{identity}.jpg")
            if video.exists():
                shutil.copyfile(video, self.directory / "clips" / f"{identity}.mp4")
            seen = (current - timedelta(minutes=minutes)).isoformat()
            camera = DEMO_CAMERAS[index % 2]
            if self.store.execute("UPDATE visits SET camera=?,source='demo:photo' WHERE id=? AND source='demo:illustration'", (camera, identity)):
                continue
            self.store.add((identity, "demo:photo", camera, seen, current.isoformat()))
            confidence = .48 if index == 3 else .93 - kind * .04
            name = None if index == 3 else SPECIES[kind]
            self.store.execute("""UPDATE visits SET status='ready', species=?, confidence=?, predictions=?,
                duration=?,thumb=1 WHERE id=?""", (name, confidence,
                json.dumps([{"species": SPECIES[kind], "confidence": confidence}]),
                4 if video.exists() else None, identity))

    def prepare_audio_sample(self):
        """Add a waveform-covered video with real reference audio; no seeded detections."""
        if not shutil.which("ffmpeg"):
            raise ValueError("Install FFmpeg to prepare the real birdsong demo")
        with self.sample_lock:
            video = self.directory / "clips" / f"{REFERENCE_ID}.mp4"
            thumb = self.directory / "thumbs" / f"{REFERENCE_ID}.jpg"
            if not video.exists() or not thumb.exists():
                reference = load_reference(self.directory / "reference.wav", cached=(
                    self.settings.data / "audio-validation" / "Pica-pica-reference.wav",))
                with wave.open(str(reference), "rb") as stream:
                    samples = np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2").astype(np.float32)
                amplitudes = np.max(np.abs(samples.reshape(240, -1)), axis=1)
                amplitudes /= max(1, float(amplitudes.max()))
                image = Image.new("RGB", (960, 540), "#f1f2e9")
                draw = ImageDraw.Draw(image)
                draw.text((48, 44), "BIRDSONG / REAL AUDIO DEMO", fill="#355846", font=ImageFont.load_default(size=24))
                draw.text((48, 98), "Listen first. Then let BirdNET take a turn.", fill="#647062", font=ImageFont.load_default(size=19))
                for index, amplitude in enumerate(amplitudes):
                    x = 48 + index * 3.6
                    height = max(3, float(amplitude) * 115)
                    draw.line((x, 290-height, x, 290+height), fill="#648270", width=2)
                draw.text((48, 455), "30-second reference recording / no camera footage", fill="#647062", font=ImageFont.load_default(size=18))
                draw.text((48, 493), "BirdNET-Pi reference sample / CC BY-NC-SA 4.0", fill="#647062", font=ImageFont.load_default(size=14))
                image.save(thumb, quality=90)
                temporary = video.with_suffix(".partial.mp4")
                try:
                    subprocess.run(["ffmpeg", "-v", "error", "-loop", "1", "-i", str(thumb),
                        "-i", str(reference), "-t", "30", "-r", "5", "-vf", "scale=640:-2",
                        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-threads", "1",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                        "-y", str(temporary)], check=True, capture_output=True, timeout=60)
                    temporary.replace(video)
                finally:
                    temporary.unlink(missing_ok=True)
            timestamp = datetime.now(timezone.utc).isoformat()
            self.store.add((REFERENCE_ID, REFERENCE_SOURCE, "BirdNET-Pi audio reference", timestamp, timestamp))
            self.store.execute("UPDATE visits SET status='ready',duration=30,thumb=1 WHERE id=?", (REFERENCE_ID,))
            return {"id": REFERENCE_ID, "source_url": SOURCE_URL, "license_url": LICENSE_URL}

    def live_status(self, camera=""):
        visits = self.store.visits()
        selected = camera or self.camera
        clip = next((v["clip_url"] for v in visits if v["duration"] and v["camera"] == selected), None)
        return {"state": "streaming" if self.live else "idle", "error": None,
                "camera": selected, "cameras": DEMO_CAMERAS, "configured": True, "has_frame": self.live,
                "is_demo": True, "clip_url": clip}
