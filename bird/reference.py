"""Pinned BirdNET-Pi reference audio, fetched only for an explicit demo/test action."""
import hashlib
import os
from pathlib import Path
from urllib.request import urlopen

REFERENCE_COMMIT = "88985a3a6fb1931a33f26ba1c46717a2a444c5b7"
REFERENCE_BLOB = "2ff22a6b842a9da955551b88f9a07e65f56975e3"
REFERENCE_URL = f"https://raw.githubusercontent.com/Nachtzuster/BirdNET-Pi/{REFERENCE_COMMIT}/tests/testdata/Pica%20pica_30s.wav"
SOURCE_URL = f"https://github.com/Nachtzuster/BirdNET-Pi/blob/{REFERENCE_COMMIT}/tests/testdata/Pica%20pica_30s.wav"
LICENSE_URL = f"https://github.com/Nachtzuster/BirdNET-Pi/blob/{REFERENCE_COMMIT}/LICENSE"


def valid_reference(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest() == REFERENCE_BLOB


def load_reference(destination: Path, cached=()):
    for path in (destination, *cached):
        if path.is_file():
            data = path.read_bytes()
            if valid_reference(data):
                break
    else:
        with urlopen(REFERENCE_URL, timeout=45) as response:
            data = response.read(4 * 1024 * 1024)
        if not valid_reference(data):
            raise RuntimeError("Birdsong reference verification failed; the sample was not installed")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".partial")
    temporary.write_bytes(data)
    os.replace(temporary, destination)
    return destination
