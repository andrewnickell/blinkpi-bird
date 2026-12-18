"""An isolated demo journal with illustrations and an optional real-audio reference."""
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
    ("Cardinalis cardinalis (Northern Cardinal)", "#b94a36", "#78392e"),
    ("Cyanocitta cristata (Blue Jay)", "#648da7", "#354e61"),
    ("Spinus tristis (American Goldfinch)", "#d6b541", "#5d6250"),
]


def illustration(index):
    """Original flat-color artwork, deliberately labelled as sample footage."""
    _, feather, wing = SPECIES[index]
    image = Image.new("RGB", (960, 540), "#e3e6d9")
    draw = ImageDraw.Draw(image)
    draw.ellipse((695, 35, 825, 165), fill="#ece0b8")
    for x, y, radius in [(85, 80, 110), (860, 390, 175), (60, 500, 190), (400, 10, 95)]:
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill="#d5ddcc")
    draw.line((0, 455, 960, 390), fill="#7b8469", width=16)
    for x, y in [(120, 432), (700, 395), (830, 390)]:
        draw.line((x, y, x+55, y-100), fill="#7b8469", width=5)
        draw.ellipse((x+15, y-95, x+70, y-45), fill="#a1af90")
        draw.ellipse((x-20, y-65, x+25, y-20), fill="#a1af90")
    draw.polygon([(395, 315), (235, 395), (295, 413), (450, 370)], fill=wing)
    draw.ellipse((345, 230, 615, 405), fill=feather)
    draw.ellipse((505, 150, 640, 295), fill=feather)
    if index != 2:
        draw.polygon([(527, 185), (553, 123), (605, 180)], fill=feather)
    draw.ellipse((390, 270, 550, 365), fill=wing)
    if index == 1:
        for y in [298, 316, 334]:
            draw.line((418, y, 516, y-10), fill="#dfe7df", width=7)
    if index == 2:
        draw.ellipse((558, 164, 622, 200), fill=wing)
    draw.polygon([(630, 212), (682, 233), (631, 247)], fill="#c29a55")
    draw.ellipse((596, 202, 610, 216), fill="#263d31")
    draw.ellipse((600, 204, 604, 208), fill="#fffef8")
    draw.line((475, 393, 470, 421), fill="#566148", width=5)
    draw.line((520, 392, 524, 417), fill="#566148", width=5)
    draw.rounded_rectangle((28, 26, 354, 66), radius=8, fill="#f7f6ef")
    font = ImageFont.load_default(size=18)
    draw.text((43, 37), "DEMO / ILLUSTRATED VISIT", font=font, fill="#355846")
    return image


class Demo:
    def __init__(self, settings):
        self.settings = settings
        self.directory = settings.data / "demo"
        for folder in (self.directory, self.directory / "clips", self.directory / "thumbs"):
            folder.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.directory / "birds.sqlite3")
        self.live = False
        self.sample_lock = threading.Lock()

    def seed(self, reset=False):
        if self.store.rows("SELECT id FROM visits LIMIT 1") and not reset:
            return
        templates = []
        for index in range(3):
            thumb = self.directory / f"sample-{index}.jpg"
            video = self.directory / f"sample-{index}.mp4"
            illustration(index).save(thumb, quality=90)
            if shutil.which("ffmpeg") and not video.exists():
                subprocess.run(["ffmpeg", "-v", "error", "-loop", "1", "-i", str(thumb),
                    "-t", "4", "-r", "8", "-vf", "scale=640:-2", "-c:v", "libx264",
                    "-preset", "ultrafast", "-crf", "28", "-pix_fmt", "yuv420p", "-threads", "1",
                    "-movflags", "+faststart", "-y", str(video)], check=True, capture_output=True, timeout=45)
            templates.append((thumb, video))
        if reset:
            self.store.execute("DELETE FROM audio_jobs")
            self.store.execute("DELETE FROM clip_labels")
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
            self.store.add((identity, "demo:illustration", "Demo feeder", seen, current.isoformat()))
            confidence = .48 if index == 3 else .93 - kind * .04
            name = None if index == 3 else SPECIES[kind][0]
            self.store.execute("""UPDATE visits SET status='ready', species=?, confidence=?, predictions=?,
                duration=?,thumb=1 WHERE id=?""", (name, confidence,
                json.dumps([{"species": SPECIES[kind][0], "confidence": confidence}]),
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

    def live_status(self):
        visits = self.store.visits()
        clip = next((v["clip_url"] for v in visits if v["duration"]), None)
        return {"state": "streaming" if self.live else "idle", "error": None,
                "camera": "Demo feeder", "configured": True, "has_frame": self.live,
                "is_demo": True, "clip_url": clip}
