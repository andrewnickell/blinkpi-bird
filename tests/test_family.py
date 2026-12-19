import sqlite3
import time

from fastapi.testclient import TestClient
import pytest

from bird.app import create_app

OWNER = {"username": "owner", "password": "quiet garden before dawn"}
VIEWER = {"username": "Robin", "password": "a different garden at dusk"}
HEADERS = {"X-Bird-Client": "journal"}
BASE = "https://birds.home.ts.net"


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path, start_worker=False)


def enable(app):
    app.state.family.set_password("owner", OWNER["password"])


def client(app):
    return TestClient(app, base_url=BASE, headers=HEADERS)


def login(app, account):
    user = client(app)
    result = user.post("/api/family/login", json=account)
    assert result.status_code == 200, result.text
    cookie = result.headers["set-cookie"].lower()
    assert "__host-blinkybird=" in cookie and "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie
    return user


def test_local_only_bootstrap_and_tls(app):
    user = client(app)
    assert user.get("/api/settings").status_code == 200
    assert user.post("/api/family/login", json=OWNER).status_code == 403
    assert user.put("/api/family/viewers", json=OWNER).status_code == 403
    enable(app)
    assert b"quiet garden" not in app.state.family.path.read_bytes()
    assert 'data-role="login"' in user.get("/").text
    assert user.get("/static/login.html").status_code == 200
    for path in ["/api/status", "/api/settings", "/api/live/frame", "/media/" + "a"*64 + "/clip", "/openapi.json"]:
        assert user.get(path).status_code == 401
    local = TestClient(app, base_url="http://localhost", headers=HEADERS, client=("127.0.0.1", 5000))
    assert local.post("/api/family/login", json=OWNER).status_code == 200
    assert local.get("/api/settings").status_code == 200
    for url in ["http://localhost", "http://192.168.1.12"]:
        remote = TestClient(app, base_url=url, headers=HEADERS, client=("192.168.1.51", 5000))
        assert remote.post("/api/family/login", json=OWNER).status_code == 403
    assert TestClient(app, base_url=BASE).post("/api/family/login", json=OWNER).status_code == 403
    assert user.post("/api/family/login", json=OWNER, headers={"Origin": "https://elsewhere.test"}).status_code == 403


def test_viewer_can_browse_but_never_change_journal(app):
    enable(app)
    owner = login(app, OWNER)
    assert 'data-role="owner"' in owner.get("/").text
    assert owner.post("/api/family/viewers", json=OWNER).status_code == 422
    assert owner.post("/api/family/viewers", json=dict(VIEWER, password="short")).status_code == 422
    assert owner.post("/api/family/viewers", json=VIEWER).json() == ["robin"]
    assert owner.post("/api/family/viewers", json=VIEWER).status_code == 422
    viewer = login(app, VIEWER)
    assert 'data-role="viewer"' in viewer.get("/").text
    assert viewer.get("/api/status").json()["inbox"] == ""
    identity = "a" * 64
    stamp = "2026-04-01T17:30:00Z"
    app.state.store.add((identity, "test", "Feeder", stamp, stamp))
    (app.state.settings.data / "clips" / (identity + ".mp4")).write_bytes(b"example")
    clip = viewer.get(f"/media/{identity}/clip")
    assert clip.content == b"example" and "no-store" in clip.headers["cache-control"]
    assert viewer.get(f"/api/visits/{identity}").status_code == 200
    assert viewer.get("/api/library").status_code == 200
    for path in ["/api/settings", "/api/backups", "/api/backups/anything/download", "/api/updates",
                 "/api/tailscale", "/api/family/viewers", "/api/system/health", "/api/push/status"]:
        assert viewer.get(path).status_code == 403
    for method, path in [("PUT", "/api/settings"), ("POST", "/api/live/start"), ("POST", "/api/demo"),
                         ("PATCH", f"/api/visits/{identity}/favorite"), ("POST", "/api/backups/restore"),
                         ("POST", "/api/updates/install"), ("POST", "/api/family/viewers"),
                         ("PUT", "/api/guide"), ("DELETE", "/api/family/viewers/owner")]:
        assert viewer.request(method, path).status_code == 403
    assert owner.delete("/api/family/viewers/owner").status_code == 200
    assert owner.get("/api/settings").status_code == 200
    assert owner.put("/api/family/viewers", json=VIEWER).status_code == 200
    assert viewer.get("/api/library").status_code == 401
    viewer = login(app, VIEWER)
    assert owner.delete("/api/family/viewers/robin").json() == []
    assert viewer.get(f"/media/{identity}/clip").status_code == 401
    assert owner.post("/api/family/logout").status_code == 200
    assert owner.get("/api/status").status_code == 401


def test_owner_reset_expiry_and_login_throttling(app):
    enable(app)
    owner = login(app, OWNER)
    enable(app)
    assert owner.get("/api/status").status_code == 401
    owner = login(app, OWNER)
    with sqlite3.connect(app.state.family.path) as db:
        db.execute("UPDATE sessions SET expires=?", (time.time() - 5,))
    assert owner.get("/api/status").status_code == 401
    assert owner.post("/api/family/login", json=VIEWER).status_code == 401
    for _ in range(7):
        owner.post("/api/family/login", json=dict(VIEWER, username=""))
    assert owner.post("/api/family/login", json=OWNER).status_code == 429


# Every GET route a signed-in viewer may reach. A new route that is not listed here must be owner-only;
# add it to bird.family.READS (and this set) only when it is safe for a read-only family member.
VIEWER_READS = {
    "/", "/api/status", "/api/visits", "/api/library", "/api/discoveries", "/api/recap", "/api/insights",
    "/api/species", "/api/summary", "/api/bird-profile", "/api/live/frame", "/api/guide", "/api/briefing",
    "/api/annual.pdf", "/api/frame-photos", "/api/capture/health", "/api/visits/{identity}", "/media/{identity}/{kind}",
}


def test_viewer_reaches_exactly_the_approved_get_routes(app):
    enable(app)
    owner = login(app, OWNER)
    owner.post("/api/family/viewers", json=VIEWER)
    viewer = login(app, VIEWER)
    reachable, blocked = set(), set()
    for route in app.routes:
        if "GET" not in getattr(route, "methods", ()):
            continue
        path = route.path
        if path.startswith("/static") or path in {"/sw.js", "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"}:
            continue
        url = path.replace("{identity}", "a" * 64).replace("{kind}", "clip").replace("{name}", "robin")
        status = viewer.get(url).status_code
        assert status != 401, path
        (blocked if status == 403 else reachable).add(path)
    assert reachable == VIEWER_READS, (reachable ^ VIEWER_READS)
    assert blocked, "owner-only routes must exist"
    assert "/api/backups/{identity}/download" in blocked and "/api/settings" in blocked
    # Documentation and the schema are never exposed to signed-out or signed-in browsers.
    for path in ("/openapi.json", "/docs", "/redoc"):
        assert viewer.get(path).status_code in (403, 404)
        assert client(app).get(path).status_code == 401
