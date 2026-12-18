import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bird.app import create_app
from bird.store import Store

HEADERS = {"X-Bird-Client": "journal"}


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path, start_worker=False)


@pytest.fixture
def client(app):
    with TestClient(app) as client:
        yield client


def upload(client, content=b"a video placeholder"):
    return client.post("/api/import", files={"file": ("feeder.mp4", content, "video/mp4")}, headers=HEADERS)


def test_upload_deduplicates_by_content_and_survives_restart(client, app):
    first = upload(client)
    assert first.status_code == 200
    identity = first.json()["id"]
    assert identity == hashlib.sha256(b"a video placeholder").hexdigest()
    assert upload(client).json()["id"] == identity
    assert len(client.get("/api/visits").json()["visits"]) == 1
    assert client.get(f"/media/{identity}/clip").content == b"a video placeholder"
    app.state.store.execute("UPDATE visits SET status='processing'")
    recovered = Store(app.state.store.path)
    assert recovered.visits()[0]["status"] == "queued"


def test_correction_collection_and_retry_preserve_model_result(client, app):
    identity = upload(client).json()["id"]
    app.state.store.execute("UPDATE visits SET species='Blue Jay',confidence=.8,status='ready' WHERE id=?", (identity,))
    assert client.patch(f"/api/visits/{identity}", json={"species": "Northern Cardinal"}, headers=HEADERS).status_code == 200
    visit = client.get("/api/visits").json()["visits"][0]
    assert visit["species"] == "Blue Jay"
    assert visit["display_species"] == "Northern Cardinal"
    assert client.get("/api/species").json()["species"][0]["name"] == "Northern Cardinal"
    assert client.post(f"/api/visits/{identity}/retry", headers=HEADERS).json()["queued"]
    assert app.state.store.visits()[0]["correction"] == "Northern Cardinal"
    client.patch(f"/api/visits/{identity}", json={"species": None}, headers=HEADERS)
    assert app.state.store.visits()[0]["display_species"] == "Blue Jay"


def test_review_no_bird_is_reversible_and_heard_confirmation_stays_acoustic(client, app):
    identity = upload(client).json()["id"]
    url = f"/api/visits/{identity}"
    app.state.store.execute("UPDATE visits SET species='Blue Jay',confidence=.9,status='ready'")
    assert client.patch(url, json={"no_bird": True}, headers=HEADERS).status_code == 200
    assert client.get(url).json()["display_species"] == "No bird identified"
    assert client.get("/api/discoveries").json()["discoveries"] == []
    assert client.patch(url, json={"species": "Eurasian Magpie", "heard": True}, headers=HEADERS).status_code == 200
    assert client.get(url).json()["display_species"] == "Eurasian Magpie"
    discoveries = client.get("/api/discoveries").json()["discoveries"]
    assert {(item["source"], item["name"]) for item in discoveries} == {
        ("audio", "Eurasian Magpie"), ("visual", "Blue Jay")}
    client.patch(url, json={"species": None}, headers=HEADERS).raise_for_status()
    assert client.get(url).json()["display_species"] == "Blue Jay"


def test_storage_cleanup_requires_matching_preview_and_protects_pending_favorites_and_usb(client, app):
    # Use a tiny budget to exercise the real file flow without writing large clips.
    app.state.settings.config.storage_budget_gb = 15 / 1e9
    oldest, favorite, pending, buffered = [upload(client, bytes([n]) * 5).json()["id"] for n in range(4)]
    store = app.state.store
    store.execute("UPDATE visits SET status='ready',seen_at='2025-01-01T00:00:00+00:00' WHERE id=?", (oldest,))
    store.execute("UPDATE visits SET status='ready',favorite=1 WHERE id=?", (favorite,))
    store.execute("UPDATE visits SET status='ready',source='blinkpi:blink/example.mp4' WHERE id=?", (buffered,))
    app.state.pipeline.capture.buffer_paths = {"blink/example.mp4"}

    plan = client.get("/api/storage").json()
    assert plan["count"] == 1 and plan["examples"][0]["id"] == oldest
    assert plan["protected_bytes"] == 15
    url = "/api/storage/cleanup"
    approval = {"confirmed": True, "fingerprint": plan["fingerprint"]}
    assert client.post(url, json=approval | {"confirmed": False}, headers=HEADERS).status_code == 422
    client.patch(f"/api/visits/{oldest}/favorite", json={"favorite": True}, headers=HEADERS).raise_for_status()
    assert client.post(url, json=approval, headers=HEADERS).status_code == 422
    client.patch(f"/api/visits/{oldest}/favorite", json={"favorite": False}, headers=HEADERS).raise_for_status()
    assert client.post(url, json=approval, headers=HEADERS).json() == {"removed": 1, "skipped": 0}
    assert client.get(f"/api/visits/{oldest}").json()["clip_url"] is None
    assert client.get(f"/media/{oldest}/clip").status_code == 404
    for identity in (favorite, pending, buffered):
        assert client.get(f"/media/{identity}/clip").status_code == 200
    assert client.get("/api/capture/health").json()["cameras"][0]["video_pending"] == 1


def test_settings_validation_and_atomic_persistence(client, app):
    settings = client.get("/api/settings").json()
    invalid = settings | {"crop": [.8, 0, .2, 1]}
    assert client.put("/api/settings", json=invalid, headers=HEADERS).status_code == 422
    assert not app.state.settings.path.exists()
    assert client.put("/api/settings", json=settings | {"model_path": "/etc/passwd"}, headers=HEADERS).status_code == 422
    updated = settings | {"name": "Dad's feeder", "capture_enabled": True, "usb_retention_days": 14}
    assert client.put("/api/settings", json=updated, headers=HEADERS).status_code == 200
    assert json.loads(app.state.settings.path.read_text())["name"] == "Dad's feeder"
    assert client.get("/api/status").json()["name"] == "Dad's feeder"
    assert client.get("/api/status").json()["capture"]["mode"] == "integrated"
    assert "blinkpi_url" not in client.get("/api/settings").json()


def test_reject_cross_origin_and_invalid_media(client):
    assert client.post("/api/reclassify").status_code == 403
    assert client.post("/api/reclassify", headers=HEADERS | {"Origin": "https://other.example"}).status_code == 403
    assert client.get("/media/../../config.local.json/clip").status_code == 404
    assert client.get("/media/" + "f" * 64 + "/clip").status_code == 404
    assert client.post("/api/import", files={"file": ("bad.txt", b"x")}, headers=HEADERS).status_code == 422
    assert upload(client, b"").status_code == 422


def test_no_fake_visits_and_live_setup_is_explicit(client):
    assert client.get("/api/visits").json() == {"visits": []}
    assert client.get("/api/species").json() == {"species": []}
    assert client.get("/").status_code == 200
    assert client.get("/static/app.js").status_code == 200
    assert client.post("/api/live/start", headers=HEADERS).status_code == 422
    assert client.get("/api/status").json()["live"]["state"] == "idle"


def test_live_camera_discovery_and_selection(client, app, monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    live = app.state.live
    auth = app.state.settings.resolve(app.state.settings.config.blink_auth_path)
    assert client.post("/api/live/cameras", headers=HEADERS).status_code == 422
    auth.write_text("{}", encoding="utf-8")
    app.state.settings.save({"live_camera": "Feeder"})

    @asynccontextmanager
    async def connect():
        blink = SimpleNamespace(cameras={"Feeder": object(), "Side yard": object()})
        live.cameras = list(blink.cameras)
        yield blink

    selected = []

    async def run(camera):
        selected.append(camera)
        await asyncio.Event().wait()

    monkeypatch.setattr(live, "connect", connect)
    monkeypatch.setattr(live, "run", run)
    monkeypatch.setattr("bird.app.shutil.which", lambda _: "ffmpeg")
    assert client.post("/api/live/cameras", headers=HEADERS).json()["cameras"] == ["Feeder", "Side yard"]
    response = client.post("/api/live/start", headers=HEADERS, json={"camera": "Side yard"})
    assert response.status_code == 200
    assert response.json()["camera"] == "Side yard"
    assert response.json()["default_camera"] == "Feeder"
    assert selected == ["Side yard"]
    assert client.post("/api/live/start", headers=HEADERS, json={"camera": "Feeder"}).status_code == 422
    assert client.post("/api/live/stop", headers=HEADERS).status_code == 200
    assert client.get("/api/settings").json()["live_camera"] == "Feeder"


def test_summary_includes_visits_beyond_display_limit(client, app):
    from bird.pipeline import now
    for number in range(205):
        app.state.store.add((f'{number:064x}', 'summary test', 'Feeder', now(), now()))
    assert len(client.get('/api/visits').json()['visits']) == 200
    summary = client.get('/api/summary?offset_minutes=0').json()
    assert summary == {'total': 205, 'today': 205, 'review': 205}
    assert client.get('/api/summary?offset_minutes=9999').status_code == 422


def test_capture_controls_require_installation_and_wake_same_worker(client, app, monkeypatch):
    assert client.post('/api/capture/sync', headers=HEADERS).status_code == 422
    settings = client.get('/api/settings').json() | {'capture_enabled': True}
    assert client.put('/api/settings', json=settings, headers=HEADERS).status_code == 200
    assert client.post('/api/capture/sync', headers=HEADERS).status_code == 422
    capture = app.state.pipeline.capture
    capture.marker.write_text('{}')
    monkeypatch.setattr(capture, 'platform_supported', lambda: True)
    app.state.pipeline.wake.clear()
    assert client.post('/api/capture/sync', headers=HEADERS).json() == {'requested': True}
    assert app.state.pipeline.wake.is_set()
