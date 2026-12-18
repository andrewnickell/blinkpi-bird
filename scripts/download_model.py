"""Download the CPU model and labels from a pinned Coral commit; verify Git blobs."""
import hashlib
import os
from pathlib import Path
from urllib.request import urlopen

COMMIT = "104342d2d3480b3e66203073dac24f4e2dbb4c41"
ASSETS = {
    "mobilenet_v2_1.0_224_inat_bird_quant.tflite": ("birds.tflite", "225ffa93c74237a64e1a5782fce3dfbc61f9d380"),
    "inat_bird_labels.txt": ("labels.txt", "dfe4777e80d5086d4dfc047c2ee251924a58a401"),
}


def download(root=Path("models"), assets=ASSETS):
    root.mkdir(parents=True, exist_ok=True)
    for source, (filename, expected) in assets.items():
        with urlopen(f"https://raw.githubusercontent.com/google-coral/test_data/{COMMIT}/{source}", timeout=60) as response:
            data = response.read()
        blob = b"blob " + str(len(data)).encode() + b"\0" + data
        if hashlib.sha1(blob).hexdigest() != expected:
            raise RuntimeError(f"Verification failed for {source}")
        target = root / filename
        temp = target.with_suffix(".partial")
        temp.write_bytes(data)
        os.replace(temp, target)
        print(f"Verified {target} ({len(data):,} bytes)")


if __name__ == "__main__":
    download()
