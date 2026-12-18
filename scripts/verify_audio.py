"""Exercise the real audio queue with a pinned reference recording, in an isolated journal.

Run from this checkout after downloading BirdNET weights. No samples enter your
real journal. The reference is the upstream BirdNET-Pi magpie test recording.
"""
import json
import subprocess
import time
from pathlib import Path

from bird.config import Settings
from bird.pipeline import Pipeline
from bird.store import Store
from bird.reference import load_reference


def main():
    root = Path('data/audio-validation').resolve()
    root.mkdir(parents=True, exist_ok=True)
    reference = root / 'Pica-pica-reference.wav'
    load_reference(reference)
    video = root / 'reference-feeder.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=green:s=320x240:r=5',
        '-i', str(reference), '-t', '30', '-c:v', 'libx264', '-c:a', 'aac', '-threads', '1',
        '-pix_fmt', 'yuv420p', '-y', str(video)], check=True, timeout=45)
    settings = Settings(root)
    settings.save({'audio_enabled': True, 'demo_mode': False,
        'audio_model_path': str(Path('models/birdnet-2.4.tflite').resolve()),
        'audio_labels_path': str(Path('models/birdnet-labels.txt').resolve()),
        'audio_names_path': str(Path('models/birdnet-names.json').resolve())})
    pipeline = Pipeline(settings, Store(settings.data / 'birds.sqlite3'))
    identity = pipeline.ingest(video, 'BirdNET-Pi reference recording, not a feeder visit')
    pipeline.store.enqueue_audio(identity, retry=True)
    start = time.monotonic()
    for _ in range(240):
        pipeline.work_once()
        visit = next(row for row in pipeline.store.visits() if row['id'] == identity)
        if visit['audio']['status'] not in {'queued', 'processing'}:
            break
        time.sleep(.5)
    else:
        raise RuntimeError(f'Audio remained deferred: {pipeline.audio.reason}. Try when the computer is less busy.')
    report = {'reference': 'BirdNET-Pi Pica pica 30s test recording', 'clip': str(video),
              'elapsed_seconds': round(time.monotonic() - start, 2),
              'audio': visit['audio'], 'resources': pipeline.audio.resources,
              'note': 'Host validation only; not a Raspberry Pi performance benchmark.'}
    (root / 'result.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))
    if visit['audio']['status'] != 'ready' or not any(item['scientific_name'] == 'Pica pica' for item in visit['audio']['detections']):
        raise RuntimeError('The reference magpie was not detected')


if __name__ == '__main__':
    main()
