"""Fetch the BirdNET 2.4 acoustic model, range model, and labels.

Weights are CC BY-NC-SA 4.0; see THIRD_PARTY.md. Git blob hashes pin the exact
upstream files. Downloading does not enable audio inference.
"""
import hashlib
import os
from pathlib import Path
from urllib.request import urlopen

COMMIT = "88985a3a6fb1931a33f26ba1c46717a2a444c5b7"
ASSETS = {
    "BirdNET_GLOBAL_6K_V2.4_MData_Model_V2_FP16.tflite": ("birdnet-range.tflite", "f5c31526b961c3b07f4667029356926a3183de00"),
    "BirdNET_GLOBAL_6K_V2.4_Model_FP16.tflite": ("birdnet-2.4.tflite", "f08dc46bf38ae471d2c956f6c8d7c8dcf652eb2a"),
    "BirdNET_GLOBAL_6K_V2.4_Model_FP16_Labels.txt": ("birdnet-labels.txt", "ecad1cf7a07b0dc4a207ab3a737512f8b13d8d3a"),
    "l18n/labels_en.json": ("birdnet-names.json", "6ec4fd7db7546e59fb859319ffb1a7ff4214ec99"),
}


def download(root=Path("models")):
    root.mkdir(parents=True, exist_ok=True)
    for source, (filename, expected) in ASSETS.items():
        with urlopen(f"https://raw.githubusercontent.com/Nachtzuster/BirdNET-Pi/{COMMIT}/model/{source}", timeout=60) as response:
            data = response.read()
        actual = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        if actual != expected:
            raise RuntimeError(f"Verification failed: {source}")
        target = root / filename
        temporary = target.with_suffix(".partial")
        temporary.write_bytes(data)
        os.replace(temporary, target)
        print(f"Verified {target}: {len(data):,} bytes")


if __name__ == "__main__":
    download()
