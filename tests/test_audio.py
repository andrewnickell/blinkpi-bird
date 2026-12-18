import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from bird.app import create_app
from bird.audio import BirdNET, ResourceProbe
from bird.classifier import Classifier
from bird.config import Settings
from bird.pipeline import Pipeline
from bird.store import Store


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    settings = Settings(tmp_path)
    settings.save({'audio_enabled': True})
    pipeline = Pipeline(settings, Store(settings.data / 'birds.sqlite3'))
    monkeypatch.setattr(pipeline.audio.probe, 'sample', lambda: {'cpu_percent': 20, 'available_mb': 1024, 'temperature_c': 45})
    for path in pipeline.audio.paths():
        path.parent.mkdir(exist_ok=True)
        path.touch()
    monkeypatch.setattr(Classifier, 'runtime_available', lambda: True)
    monkeypatch.setattr(pipeline.audio.model, 'load', lambda *args: None)
    monkeypatch.setattr(pipeline.audio.model, 'predict', lambda *args: [{'species': 'Pica pica (Eurasian Magpie)', 'scientific_name': 'Pica pica', 'confidence': .95}])
    return pipeline


def make_clip(tmp_path, sound='sine=frequency=440:sample_rate=48000', seconds=7):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('FFmpeg and ffprobe required')
    path = tmp_path / 'sample.mp4'
    command = ['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=green:s=160x120:r=5']
    if sound:
        command += ['-f', 'lavfi', '-i', sound, '-c:a', 'aac']
    command += ['-t', str(seconds), '-c:v', 'libx264', '-threads', '1', '-pix_fmt', 'yuv420p', str(path)]
    subprocess.run(command, check=True, capture_output=True, timeout=30)
    return path


def ingest_ready(pipeline, path):
    identity = pipeline.ingest(path, 'test audio')
    pipeline.store.execute("UPDATE visits SET status='ready',species='Blue Jay',correction='My visual ID' WHERE id=?", (identity,))
    return identity


def test_audio_yields_after_each_window_and_new_video_wins(pipeline, tmp_path, monkeypatch):
    identity = ingest_ready(pipeline, make_clip(tmp_path))
    assert pipeline.work_once() == 'audio'
    job = pipeline.store.visits()[0]['audio']
    assert job['status'] == 'queued' and job['next_window'] == 1
    assert job['analyzed_seconds'] == 3
    # A newly arrived video is processed before the remaining audio window.
    pipeline.store.add(('f' * 64, 'new video', 'Feeder', '2026-12-17', '2026-12-17'))
    processed = []
    def process(row):
        processed.append(row['id'])
        pipeline.store.execute("UPDATE visits SET status='ready' WHERE id=?", (row['id'],))
    monkeypatch.setattr(pipeline, 'process', process)
    assert pipeline.work_once() == 'video'
    assert processed == ['f' * 64]
    assert pipeline.work_once() == 'audio'
    row = next(v for v in pipeline.store.visits() if v['id'] == identity)
    assert row['audio']['status'] == 'ready'
    assert row['audio']['analyzed_seconds'] == 6
    assert len(row['audio']['detections']) == 1
    assert row['audio']['detections'][0]['scientific_name'] == 'Pica pica'
    assert row['species'] == 'Blue Jay' and row['correction'] == 'My visual ID'


@pytest.mark.parametrize('resource,reason', [
    ({'cpu_percent': 85, 'available_mb': 1024, 'temperature_c': 45}, 'cpu_busy'),
    ({'cpu_percent': 20, 'available_mb': 64, 'temperature_c': 45}, 'low_memory'),
    ({'cpu_percent': 20, 'available_mb': 1024, 'temperature_c': 80}, 'too_warm'),
    ({'cpu_percent': None, 'available_mb': 1024, 'temperature_c': None}, 'measuring_load'),
])
def test_load_limits_leave_the_job_queued(pipeline, tmp_path, monkeypatch, resource, reason):
    identity = ingest_ready(pipeline, make_clip(tmp_path))
    monkeypatch.setattr(pipeline.audio.probe, 'sample', lambda: resource)
    assert not pipeline.audio.step()
    assert pipeline.audio.reason == reason
    assert pipeline.store.rows('SELECT status,next_window FROM audio_jobs WHERE visit_id=?', (identity,))[0] == {'status': 'queued', 'next_window': 0}


def test_live_view_capture_and_demo_defer_audio(pipeline, tmp_path):
    ingest_ready(pipeline, make_clip(tmp_path))
    pipeline.audio.live_busy = lambda: True
    assert not pipeline.audio.step() and pipeline.audio.reason == 'live_view'
    pipeline.audio.live_busy = lambda: False
    pipeline.capture.running = True
    assert not pipeline.audio.step() and pipeline.audio.reason == 'capturing'
    pipeline.capture.running = False
    pipeline.settings.save({'demo_mode': True})
    assert not pipeline.audio.step() and pipeline.audio.reason == 'demo_mode'


@pytest.mark.parametrize('sound,status', [(None, 'no_audio'), ('anullsrc=r=48000:cl=mono', 'ready')])
def test_missing_and_silent_audio_never_invoke_model(pipeline, tmp_path, monkeypatch, sound, status):
    identity = ingest_ready(pipeline, make_clip(tmp_path, sound, seconds=3))
    def unexpected(*args):
        raise AssertionError('No model should be loaded for absent/silent audio')
    monkeypatch.setattr(pipeline.audio.model, 'load', unexpected)
    pipeline.audio.step()
    job = pipeline.store.rows('SELECT * FROM audio_jobs WHERE visit_id=?', (identity,))[0]
    assert job['status'] == status
    assert json.loads(job['detections']) == []


def test_audio_progress_survives_restart(pipeline, tmp_path):
    identity = ingest_ready(pipeline, make_clip(tmp_path))
    pipeline.audio.step()
    pipeline.store.execute("UPDATE audio_jobs SET status='processing' WHERE visit_id=?", (identity,))
    restarted = Store(pipeline.store.path)
    job = restarted.rows('SELECT * FROM audio_jobs WHERE visit_id=?', (identity,))[0]
    assert job['status'] == 'queued' and job['next_window'] == 1
    assert len(json.loads(job['detections'])) == 1


def test_video_arriving_during_audio_decode_prevents_model_invocation(pipeline, tmp_path, monkeypatch):
    identity = ingest_ready(pipeline, make_clip(tmp_path))
    original = subprocess.run
    def run(command, **kwargs):
        result = original(command, **kwargs)
        if command[0] == 'ffmpeg':
            pipeline.store.add(('e' * 64, 'new video during decode', 'Feeder', '2026-12-17', '2026-12-17'))
        return result
    def unexpected(*args):
        raise AssertionError('A newly queued video must prevent audio inference')
    monkeypatch.setattr('bird.audio.subprocess.run', run)
    monkeypatch.setattr(pipeline.audio.model, 'predict', unexpected)
    pipeline.audio.step()
    job = pipeline.store.rows('SELECT status,next_window FROM audio_jobs WHERE visit_id=?', (identity,))[0]
    assert job == {'status': 'queued', 'next_window': 0}
    assert pipeline.audio.reason == 'video_priority'


def test_audio_duration_cap_limits_work_per_clip(pipeline, tmp_path):
    pipeline.settings.save({'audio_max_seconds': 3})
    ingest_ready(pipeline, make_clip(tmp_path))
    pipeline.audio.step()
    job = pipeline.store.visits()[0]['audio']
    assert job['status'] == 'ready' and job['next_window'] == 1
    assert job['analyzed_seconds'] == 3


def test_audio_queue_limit_is_atomic_and_deduplicated(pipeline):
    ids = [f'{n:064x}' for n in range(10)]
    for identity in ids:
        pipeline.store.add((identity, 'queue test', 'Feeder', '2026-12-17', '2026-12-17'))
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda identity: pipeline.store.enqueue_audio(identity, limit=2), ids))
    assert pipeline.store.rows("SELECT COUNT(*) AS n FROM audio_jobs WHERE status='queued'")[0]['n'] == 2
    assert pipeline.store.rows("SELECT COUNT(*) AS n FROM audio_jobs WHERE status='queue_full'")[0]['n'] == 8
    assert not pipeline.store.enqueue_audio(ids[0], limit=2)


def test_audio_api_is_opt_in_and_separate_from_visual_id(tmp_path):
    app = create_app(tmp_path, start_worker=False)
    headers = {'X-Bird-Client': 'journal'}
    with TestClient(app) as client:
        assert client.post('/api/audio/queue', headers=headers).status_code == 422
        settings = client.get('/api/settings').json() | {'audio_enabled': True}
        assert client.put('/api/settings', json=settings, headers=headers).status_code == 200
        assert client.get('/api/status').json()['audio']['enabled']
        assert client.post('/api/audio/queue', headers=headers).json() == {'queued': 0}
        invalid = settings | {'audio_max_cpu_percent': 100}
        assert client.put('/api/settings', json=invalid, headers=headers).status_code == 422


def test_real_birdnet_logits_identify_reference_magpie():
    paths = [Path('models') / name for name in ('birdnet-2.4.tflite', 'birdnet-labels.txt', 'birdnet-names.json')]
    wav = Path('data/audio-validation/Pica-pica-reference.wav')
    if not all(p.exists() for p in paths) or not wav.exists() or not Classifier.runtime_available() or not shutil.which('ffmpeg'):
        pytest.skip('Run scripts/verify_audio.py to fetch the pinned reference and model assets')
    model = BirdNET()
    model.load(*paths)
    raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-ss', '3', '-i', str(wav), '-t', '3', '-ac', '1', '-ar', '48000', '-f', 'f32le', '-c:a', 'pcm_f32le', 'pipe:1'])
    detections = model.predict(np.frombuffer(raw, dtype='<f4'), .8)
    assert detections[0]['scientific_name'] == 'Pica pica'
    assert .9 < detections[0]['confidence'] <= 1
