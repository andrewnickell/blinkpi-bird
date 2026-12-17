import shutil

import pytest
from fastapi.testclient import TestClient

from bird.app import create_app

HEADERS = {"X-Bird-Client": "journal"}


def test_demo_is_isolated_and_never_starts_a_camera(tmp_path, monkeypatch):
    app = create_app(tmp_path, start_worker=False)
    # Image-only fallback keeps demo available even on a computer without FFmpeg.
    monkeypatch.setattr('bird.demo.shutil.which', lambda *args: None)
    real = app.state.store
    real.add(('f' * 64, 'real camera', 'Real feeder', '2026-12-17T12:00:00+00:00', '2026-12-17T12:00:00+00:00'))
    with TestClient(app) as client:
        result = client.post('/api/demo', json={'enabled': True}, headers=HEADERS)
        assert result.status_code == 200
        assert client.get('/api/status').json()['demo_mode']
        visits = client.get('/api/visits').json()['visits']
        assert len(visits) == 6 and all(v['demo'] for v in visits)
        assert all(v['id'] != 'f' * 64 for v in visits)
        assert len(real.visits()) == 1
        identity = visits[0]['id']
        assert client.get(visits[0]['thumb_url']).status_code == 200
        assert client.patch(f'/api/visits/{identity}', json={'species': 'Demo correction'}, headers=HEADERS).status_code == 200
        assert real.visits()[0]['correction'] is None
        assert client.post('/api/capture/sync', headers=HEADERS).status_code == 422
        assert client.post('/api/reclassify', headers=HEADERS).status_code == 422
        assert client.post('/api/import', files={'file': ('clip.mp4', b'bytes')}, headers=HEADERS).status_code == 422
        assert app.state.live.task is None
        client.post('/api/demo', json={'enabled': True, 'reset': True}, headers=HEADERS)
        assert all(not row['correction'] for row in app.state.demo.store.visits())
        client.post('/api/demo', json={'enabled': False}, headers=HEADERS)
        assert client.get('/api/visits').json()['visits'][0]['id'] == 'f' * 64
        assert client.get(f'/media/{identity}/thumb').status_code == 404


def test_demo_has_real_playable_sample_video_without_login(tmp_path):
    if not shutil.which('ffmpeg'):
        pytest.skip('FFmpeg needed for demo sample encoding')
    app = create_app(tmp_path, start_worker=False)
    with TestClient(app) as client:
        client.post('/api/demo', json={'enabled': True}, headers=HEADERS)
        visits = client.get('/api/visits').json()['visits']
        clip = client.get(visits[0]['clip_url'])
        assert clip.status_code == 200 and b'ftyp' in clip.content[:40]
        live = client.post('/api/live/start', headers=HEADERS).json()
        assert live['is_demo'] and live['state'] == 'streaming'
        assert app.state.live.task is None
        assert client.post('/api/live/stop', headers=HEADERS).json()['state'] == 'idle'
