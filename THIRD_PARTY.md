# Components and model provenance

The BlinkPi capture engine is included and extended in this repository. Other dependencies and models are installed separately.

- **BlinkPi:** [OVR92/BlinkPi](https://github.com/OVR92/BlinkPi), MIT. Capture source imported from `0e5d5e2f082eeb51470df0165c87ab0b5ad4acf5` into `blink_usb_bridge/`. Original copyright/license: `licenses/BlinkPi-MIT.txt`. Provenance and modifications: [UPSTREAM.md](UPSTREAM.md).
- **blinkpy 0.26.0:** [fronzbot/blinkpy](https://github.com/fronzbot/blinkpy), MIT. Optional authentication/live-stream dependency.
- **Google Coral model and labels:** [pinned source](https://github.com/google-coral/test_data/tree/104342d2d3480b3e66203073dac24f4e2dbb4c41), [repository license](https://github.com/google-coral/test_data/blob/104342d2d3480b3e66203073dac24f4e2dbb4c41/LICENSE). Apache-2.0 repository; preserve upstream notices and review model/data terms before redistributing weights in an appliance. Installation downloads `mobilenet_v2_1.0_224_inat_bird_quant.tflite` (3,579,500 bytes) and `inat_bird_labels.txt` (37,146 bytes). The downloader verifies pinned Git blob hashes. This is the CPU model, not the Edge TPU binary.
- **LiteRT:** [Google AI Edge](https://github.com/google-ai-edge/LiteRT), Apache-2.0.
- **FastAPI:** MIT; **Starlette**, **Uvicorn**, **HTTPX**, **NumPy:** BSD-3-Clause; **Pillow:** MIT-CMU; **python-multipart:** Apache-2.0. Consult installed distributions for notices.
- **FFmpeg / ffprobe:** external tools; licensing depends on the installed build. See [FFmpeg legal information](https://ffmpeg.org/legal.html).

Bird/branch SVG illustrations are original project assets. No stock bird photos or fabricated sightings ship in the app.
