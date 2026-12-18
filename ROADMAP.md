# Next steps and BirdNET on the Pi 4

## Recommendation

Clip-based BirdNET recognition is now implemented as an optional feature. It shares the video worker, yields after every three-second audio window, and defers during live view, USB capture, or high CPU/low memory/high temperature. No microphone monitoring is installed. The next step is benchmarking real Blink recordings on the actual Pi; support for BirdNET on a Pi 4 is not evidence that continuous audio and video will all run comfortably together.

Do not install the entire BirdNET-Pi stack over this application. Its [upstream README](https://github.com/Nachtzuster/BirdNET-Pi#installation) explicitly says installing on other servers is unsupported; it includes its own web interface and multiple services. The [Cornell hardware guide](https://birdnet.cornell.edu/birdnet-pi/) recommends a Pi 4B or Pi 5 for the listening station by itself.

Instead, reuse the BirdNET acoustic model inside this application. The [BirdNET library](https://birdnet-team.github.io/birdnet/stable/reference/backends.html) supports a LiteRT CPU backend without full TensorFlow; its acoustic 2.4 model has an int8 variant. We already use LiteRT for images. Shared runtime availability does not make the model memory or compute cost free: this must still be measured.

## Lowest-cost paths first

1. **Use the existing birdsong box.** If his current device exports detections, import those records instead of running the same task again on this Pi. Keep “heard nearby” separate from “seen at the feeder.”
2. **Analyze audio in feeder clips.** If the Blink recordings contain usable audio, run acoustic inference only for recorded visits, using the same background queue as image jobs. This avoids a second microphone and continuous analysis, although quiet visitors may produce no useful song.
3. **Add a microphone later.** For ambient birdsong, use bounded recording windows, one inference worker, a bounded queue, and pause/defer acoustic work during live view or video processing. Duty cycling reduces coverage, so show the listening schedule and gaps clearly.

Before choosing a default schedule, measure memory use, temperature/throttling, clip-processing time, and queue age on the actual Pi. Prefer processing a few frames per visit to repeatedly decoding entire videos. Keep live view on demand. Do not promise simultaneous 24/7 audio/video operation before a sustained hardware test.

BirdNET model licenses have noncommercial/share-alike terms; see the [official model documentation](https://birdnet-team.github.io/BirdNET-Analyzer/stable/models.html) before distributing acoustic weights or turning this into a commercial product. The optional installer downloads only the acoustic model/labels; it does not install the BirdNET-Pi stack.

## Other useful features, in order

1. **A small health panel:** disk space, Pi temperature/throttling, last capture, queue length, and processing duration. Make problems visible before adding more workloads.
2. **New-species notifications:** optional alerts for genuinely new visitors, with confidence/review controls to avoid false surprises.
3. **Export and backup:** a simple journal export and restore flow; keep the photo/video archive independent of the USB capture buffer.
4. **Seen / heard evidence:** separate image and audio results, with a combined timeline and a clear indication when the two disagree. A nearby calling bird is not proof that the same species is in the image.
