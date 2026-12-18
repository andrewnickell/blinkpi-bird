import io
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bird.app import create_app
from bird.classifier import Classifier
from bird.demo import REFERENCE_ID
from bird.reference import load_reference

HEADERS = {'X-Bird-Client': 'journal'}
REFERENCE = Path('data/audio-validation/Pica-pica-reference.wav').resolve()
MODELS = [Path('models', filename).resolve() for filename in ('birdnet-2.4.tflite', 'birdnet-labels.txt', 'birdnet-names.json')]


@pytest.fixture
def app(tmp_path):
    if not shutil.which('ffmpeg') or not REFERENCE.exists():
        pytest.skip('Run scripts/verify_audio.py first to prepare the reference recording')
    app = create_app(tmp_path, start_worker=False)
    cache = app.state.settings.data / 'audio-validation' / REFERENCE.name
    cache.parent.mkdir()
    shutil.copyfile(REFERENCE, cache)
    app.state.settings.save(dict(zip(('audio_model_path', 'audio_labels_path', 'audio_names_path'), map(str, MODELS))))
    app.state.pipeline.demo_audio.probe.sample = lambda: {'cpu_percent': 15, 'available_mb': 1024, 'temperature_c': 45}
    return app


def test_real_demo_clip_has_audio_and_no_seeded_result(app):
    with TestClient(app) as client:
        assert client.post('/api/demo/audio/sample', headers=HEADERS).status_code == 422
        client.post('/api/demo', json={'enabled': True}, headers=HEADERS)
        sample = client.post('/api/demo/audio/sample', headers=HEADERS)
        assert sample.status_code == 200 and sample.json()['id'] == REFERENCE_ID
        row = next(v for v in client.get('/api/visits').json()['visits'] if v['id'] == REFERENCE_ID)
        assert row['audio_reference'] and row['demo']
        assert row['audio'] is None and row['species'] is None and row['predictions'] == []
        assert 'BirdNET-Pi' in row['reference']['source_url']
        clip = app.state.demo.directory / 'clips' / f'{REFERENCE_ID}.mp4'
        info = subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=codec_name', '-of', 'csv=p=0', str(clip)])
        assert b'aac' in info
        assert client.get(row['clip_url']).status_code == 200
        assert client.patch(f'/api/visits/{REFERENCE_ID}', json={'species': 'My bird label'}, headers=HEADERS).status_code == 200
        renamed = next(v for v in client.get('/api/visits').json()['visits'] if v['id'] == REFERENCE_ID)
        assert renamed['display_species'] == 'My bird label' and renamed['species'] is None
        assert renamed['identification']['source'] == 'manual'
        client.patch(f'/api/visits/{REFERENCE_ID}', json={'species': None}, headers=HEADERS)
        assert app.state.store.visits() == []
        client.post('/api/demo/audio/sample', headers=HEADERS)
        assert len(client.get('/api/visits').json()['visits']) == 7


def test_demo_runs_real_model_and_keeps_real_journal_untouched(app):
    if not all(path.is_file() for path in MODELS) or not Classifier.runtime_available():
        pytest.skip('BirdNET model/runtime required')
    with TestClient(app) as client:
        client.post('/api/demo', json={'enabled': True}, headers=HEADERS)
        client.post('/api/demo/audio/sample', headers=HEADERS)
        assert not app.state.settings.config.audio_enabled  # Explicit demo action works independently.
        assert client.post(f'/api/visits/{REFERENCE_ID}/audio/retry', headers=HEADERS).json()['queued']
        pipeline = app.state.pipeline
        assert pipeline.demo_audio.model is pipeline.audio.model
        assert pipeline.work_once() == 'audio'
        first = app.state.demo.store.rows('SELECT next_window FROM audio_jobs')[0]['next_window']
        assert first == 1
        client.post('/api/demo', json={'enabled': False}, headers=HEADERS)
        pipeline.work_once()
        assert app.state.demo.store.rows('SELECT next_window FROM audio_jobs')[0]['next_window'] == first
        client.post('/api/demo', json={'enabled': True}, headers=HEADERS)
        for _ in range(10):
            pipeline.work_once()
        job = app.state.demo.store.rows('SELECT * FROM audio_jobs WHERE visit_id=?', (REFERENCE_ID,))[0]
        import json
        assert job['status'] == 'ready'
        detections = json.loads(job['detections'])
        assert detections[0]['scientific_name'] == 'Pica pica' and detections[0]['confidence'] > .9
        assert app.state.store.visits() == []
        assert app.state.store.rows('SELECT * FROM audio_jobs') == []
        client.post('/api/demo', json={'enabled': True, 'reset': True}, headers=HEADERS)
        assert app.state.demo.store.rows('SELECT * FROM audio_jobs') == []
        assert len(app.state.demo.store.visits()) == 6


def test_bad_reference_download_is_not_published(tmp_path, monkeypatch):
    monkeypatch.setattr('bird.reference.urlopen', lambda *args, **kwargs: io.BytesIO(b'not the pinned recording'))
    destination = tmp_path / 'reference.wav'
    with pytest.raises(RuntimeError, match='verification'):
        load_reference(destination)
    assert not destination.exists()
