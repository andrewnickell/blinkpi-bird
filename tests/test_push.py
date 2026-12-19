import base64
import os
from datetime import datetime, timedelta, timezone

import pytest
import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bird import push
from bird.app import create_app
from bird.config import Settings
from bird.library import Library
from bird.regional import RegionalCheck
from bird.store import Store


@pytest.fixture
def device():
    def encode(raw):
        return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    key = ec.generate_private_key(ec.SECP256R1()).public_key()
    return dict(endpoint="https://fcm.googleapis.com/fcm/send/example", email="owner@example.org",
                auth=encode(os.urandom(16)), p256dh=encode(key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)))


@pytest.fixture
def service(tmp_path):
    settings = Settings(tmp_path)
    store = Store(tmp_path / "birds.sqlite3")
    library = Library(store)
    service = push.PushService(settings, store, lambda: library, RegionalCheck(settings))
    app = FastAPI()

    @app.middleware("http")
    async def session(request, call_next):
        request.state.role = request.headers.get("test-role", "owner")
        return await call_next(request)

    service.register(app)
    return service, TestClient(app)


def add(service, i, when, name):
    stamp = when.isoformat()
    visit = f"{i:064x}"
    service.store.add((visit, "camera", "Feeder", stamp, stamp))
    service.store.execute("UPDATE visits SET correction=? WHERE id=?", (name, visit))


@pytest.mark.parametrize("endpoint", [
    "http://fcm.googleapis.com/abc", "https://localhost/abc", "https://192.168.0.1/api",
    "https://fcm.googleapis.com.evil.example/path", "https://fcm.googleapis.com@localhost/abc",
    "https://web.push.apple.com:8088/foo", "https://notnotify.windows.com/abc",
])
def test_only_push_services(service, device, endpoint):
    _, client = service
    response = client.post("/api/push/subscribe", json=device | {"endpoint": endpoint})
    assert response.status_code == 422


def test_owner_only_persistent_keys_and_no_secret_leak(service, device):
    sender, client = service
    for role in ["viewer", "open"]:
        assert client.post("/api/push/subscribe", json=device, headers={"test-role": role}).status_code == 403
    key = client.get("/api/push/key").json()["public_key"]
    assert len(key) == 87 and sender._public() == key
    assert client.post("/api/push/subscribe", json=device).is_success
    endpoint = {"endpoint": device["endpoint"]}
    result = client.post("/api/push/status", json=endpoint).json()
    assert result["prefs"]["discoveries"]
    assert {"auth", "p256dh", "endpoint"}.isdisjoint(result["prefs"])
    assert client.post("/api/push/unsubscribe", json=endpoint).is_success
    assert not sender._devices()


def test_journal_requires_signed_in_owner(tmp_path, device):
    app = create_app(tmp_path, start_worker=False)
    with TestClient(app, base_url="https://pi.home.ts.net", headers={"X-Bird-Client": "journal"}) as client:
        assert client.get("/api/push/key").json() == {"owner_required": True}
        assert client.post("/api/push/subscribe", json=device).status_code == 403
        password = "private backyard test only"
        app.state.family.set_password("owner", password)
        assert client.get("/api/push/key").status_code == 401
        login = client.post("/api/family/login", json={"username": "owner", "password": password})
        assert login.is_success
        assert client.get("/api/push/key").json()["public_key"]
        assert client.post("/api/push/subscribe", json=device).is_success
        assert client.post("/api/push/unsubscribe", json={"endpoint": device["endpoint"]}).is_success


def test_real_encryption_no_network_no_redirects(service, device, monkeypatch):
    sender, client = service
    sender._public()
    client.post("/api/push/subscribe", json=device)
    requests_made = []

    def transport(session, request, **kwargs):
        assert kwargs["allow_redirects"] is False
        assert request.url == device["endpoint"]
        assert request.headers["Content-Encoding"] == "aes128gcm"
        assert b"backyard" not in request.body
        requests_made.append(request)
        result = requests.Response()
        result.status_code = 201
        return result

    monkeypatch.setattr(requests.Session, "send", transport)
    assert client.post("/api/push/test", json={"endpoint": device["endpoint"]}).is_success
    assert len(requests_made) == 1


def test_discoveries_watchlist_cooldown_and_expiration(service, device, monkeypatch):
    sender, client = service
    sent = []
    monkeypatch.setattr(push, "deliver", lambda d, payload, key: sent.append(payload) or "ok")
    now = datetime.now(timezone.utc) + timedelta(minutes=1)
    add(sender, 1, now - timedelta(hours=2), "Jay")
    client.post("/api/push/subscribe", json=device | {"watching": True})
    sender.scan(now)
    add(sender, 2, now, "Jay")
    sender.scan(now)
    assert not sent
    sender.store.execute("INSERT INTO field_guide VALUES('jay','',1)")
    add(sender, 3, now, "Jay")
    sender.scan(now)
    assert sent[-1]["title"] == "On your watchlist"
    add(sender, 4, now, "Robin")
    sender.scan(now)
    assert sent[-1]["title"] == "New species"
    add(sender, 5, now + timedelta(minutes=10), "Jay")
    sender.scan(now + timedelta(minutes=11))
    sender.revision = None  # Simulate a restart.
    sender.scan(now + timedelta(minutes=12))
    assert len(sent) == 2
    monkeypatch.setattr(push, "deliver", lambda *args: "expired")
    add(sender, 6, now + timedelta(hours=1), "Finch")
    sender.scan(now + timedelta(hours=2))
    assert not sender._devices()


def test_rare_quiet_and_demo(service, device, monkeypatch):
    sender, client = service
    sender.settings.save({"latitude": 44, "longitude": -100})
    monkeypatch.setattr(sender.regional, "check", lambda row: {"unusual": ["Cardinal"]})
    sent = []
    monkeypatch.setattr(push, "deliver", lambda d, payload, key: sent.append(payload) or "ok")
    client.post("/api/push/subscribe", json=device | {"discoveries": False, "unusual": True, "quiet": True})
    now = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=23)
    add(sender, 1, now, "Cardinal")
    sender.scan(now)
    tomorrow = now + timedelta(hours=10)
    sender.scan(tomorrow)
    assert not sent
    add(sender, 2, tomorrow, "Cardinal")
    sender.settings.save({"demo_mode": True})
    sender.scan(tomorrow)
    assert not sent
    sender.settings.save({"demo_mode": False})
    sender.scan(tomorrow)
    assert sent[-1]["title"] == "Unusual this season"
