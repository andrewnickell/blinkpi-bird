# Components and model provenance

The BlinkPi capture engine is included and extended in this repository. Other dependencies and models are installed separately.

**Optional wildlife classification** uses [Google Coral’s quantized MobileNet V2 ImageNet model and labels](https://github.com/google-coral/test_data/tree/104342d2d3480b3e66203073dac24f4e2dbb4c41) from the same release as the bird classifier. The [upstream repository license](https://github.com/google-coral/test_data/blob/104342d2d3480b3e66203073dac24f4e2dbb4c41/LICENSE) and model/data terms apply. The installer verifies the pinned Git blob hashes for `mobilenet_v2_1.0_224_quant.tflite` (3,610,798 bytes) and `imagenet_labels.txt`. The weights are downloaded locally and excluded from Git.

Run `python scripts/download_wildlife_model.py` from the project root and enable **Settings → Identification → Identify squirrels and other wildlife**. If the bird model has no accepted visual match, a second pass checks up to three already decoded frames. The mean score and at least two agreeing frames must meet the higher of 65% or the image threshold. This general-purpose model recognizes a limited set of visitors including squirrels, rabbits, foxes, cats and skunks. It can miss other animals and mixed scenes. The squirrel label groups detections of the ImageNet fox squirrel class, without attempting a species-level identification.

Use **Visitor book → Filters → Evidence → Other wildlife** to see these clips. Manually correcting a clip to “Squirrel” works without the optional model. Wildlife stays out of bird totals and the life list. Independently identified calls still count as heard. Existing clips can be reclassified from Settings.

- **BlinkPi:** [OVR92/BlinkPi](https://github.com/OVR92/BlinkPi), MIT. Capture source imported from `0e5d5e2f082eeb51470df0165c87ab0b5ad4acf5` into `blink_usb_bridge/`. Original copyright/license: `licenses/BlinkPi-MIT.txt`. Provenance and modifications: [UPSTREAM.md](UPSTREAM.md).
- **blinkpy 0.26.0:** [fronzbot/blinkpy](https://github.com/fronzbot/blinkpy), MIT. Optional authentication/live-stream dependency.
- **Google Coral model and labels:** [pinned source](https://github.com/google-coral/test_data/tree/104342d2d3480b3e66203073dac24f4e2dbb4c41), [repository license](https://github.com/google-coral/test_data/blob/104342d2d3480b3e66203073dac24f4e2dbb4c41/LICENSE). Apache-2.0 repository; preserve upstream notices and review model/data terms before redistributing weights in an appliance. Installation downloads `mobilenet_v2_1.0_224_inat_bird_quant.tflite` (3,579,500 bytes) and `inat_bird_labels.txt` (37,146 bytes). The downloader verifies pinned Git blob hashes. This is the CPU model, not the Edge TPU binary.
- **LiteRT:** [Google AI Edge](https://github.com/google-ai-edge/LiteRT), Apache-2.0.
- **BirdNET 2.4 acoustic and range models:** optional FP16 acoustic and MData V2 weights, scientific labels, and English name mapping are downloaded from [Nachtzuster/BirdNET-Pi commit 88985a3](https://github.com/Nachtzuster/BirdNET-Pi/tree/88985a3a6fb1931a33f26ba1c46717a2a444c5b7/model), with Git blob hashes verified. The model weights are [CC BY-NC-SA 4.0](https://birdnet-team.github.io/BirdNET-Analyzer/stable/models.html); attribution goes to the BirdNET team at Cornell Lab of Ornithology and Chemnitz University of Technology. The English name mapping is supplied by BirdNET-Pi under its [upstream license](https://github.com/Nachtzuster/BirdNET-Pi/blob/88985a3a6fb1931a33f26ba1c46717a2a444c5b7/LICENSE). Models are not bundled in Git or the Python wheel. `scripts/verify_audio.py` downloads the pinned upstream magpie test recording for local verification only, into ignored data. Review upstream audio/model terms before redistributing these assets or using them commercially.
- **psutil:** BSD-3-Clause; small cross-platform CPU/memory telemetry dependency. No BirdNET-Pi services, TensorFlow, PyTorch, or microphone capture packages are installed.
- **FastAPI:** MIT; **Starlette**, **Uvicorn**, **HTTPX**, **NumPy:** BSD-3-Clause; **Pillow:** MIT-CMU; **python-multipart:** Apache-2.0. Consult installed distributions for notices.
- **FFmpeg / ffprobe:** external tools; licensing depends on the installed build. See [FFmpeg legal information](https://ffmpeg.org/legal.html).

Bird/branch SVG illustrations are original project assets. No stock bird photos or fabricated sightings ship in the app.

The **Try real birdsong** action downloads the pinned BirdNET-Pi `tests/testdata/Pica pica_30s.wav` reference recording and verifies Git blob `2ff22a6b842a9da955551b88f9a07e65f56975e3`. Attribution: BirdNET-Pi project / Patrick McGuire, with BirdNET developed by the Cornell Lab of Ornithology and Chemnitz University of Technology. Source and the [upstream license](https://github.com/Nachtzuster/BirdNET-Pi/blob/88985a3a6fb1931a33f26ba1c46717a2a444c5b7/LICENSE) appear in the visit dialog. The runtime-produced demo MP4 converts the recording to AAC and adds an original waveform cover; that sample adaptation is provided under CC BY-NC-SA 4.0 as well. The recording and generated MP4 are cached in ignored demo data rather than bundled into the repository or wheel.

## Demo photographs

Courtney Celley, U.S. Fish and Wildlife Service, Midwest Region. Public-domain photographs via Wikimedia Commons, bundled as 960-pixel JPEGs for offline sample playback.

- [Male Northern Cardinal](https://commons.wikimedia.org/wiki/File:Male_Northern_Cardinal_(42253318221).jpg)
- [Blue jay](https://commons.wikimedia.org/wiki/File:Blue_jay_(53703359196).jpg)
- [American Goldfinch](https://commons.wikimedia.org/wiki/File:American_Goldfinch_(28404167888).jpg)
