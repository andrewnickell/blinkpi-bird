import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from bird.app import create_app
from bird.journal import briefing
from bird.library import Library

HEADERS = {"X-Bird-Client": "journal"}
DENVER = ZoneInfo("America/Denver")


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path, start_worker=False)


def add(app, number, name, when, camera="Feeder", favorite=False, thumb=1):
    identity = f"{number:064x}"
    store = app.state.store
    store.add((identity, "camera", camera, when, when))
    store.execute("UPDATE visits SET status='ready',species=?,confidence=.95,predictions=?,thumb=?,favorite=? WHERE id=?",
                  (name, json.dumps([{"species": name, "confidence": .95}]), thumb, int(favorite), identity))
    return identity


def rows(app, camera=""):
    return Library(app.state.store)._camera_rows(camera)


def test_briefing_counts_today_and_calls_out_first_sightings(app):
    now = datetime(2026, 12, 18, 15, 0, tzinfo=DENVER)
    add(app, 1, "Blue Jay", "2026-12-10T15:00:00+00:00")                # earlier: not new today
    add(app, 2, "Blue Jay", "2026-12-18T16:00:00+00:00")
    add(app, 3, "Northern Cardinal", "2026-12-18T17:00:00+00:00")
    add(app, 4, "Northern Cardinal", "2026-12-18T18:00:00+00:00")
    add(app, 5, "Blue Jay", "2026-12-19T09:00:00+00:00")                # future relative to `now`
    result = briefing(rows(app), now)
    assert result["count"] == 3 and result["species"] == 2
    assert result["leader"] == "Northern Cardinal"
    assert result["new"] == ["Northern Cardinal"]                        # the jay was already known
    assert result["latest"] == f"{4:064x}"


def test_briefing_since_a_previous_visit_and_on_this_day_memories(app):
    now = datetime(2026, 12, 18, 15, 0, tzinfo=DENVER)
    add(app, 1, "American Robin", "2025-12-18T17:00:00+00:00")
    add(app, 2, "Blue Jay", "2026-12-16T17:00:00+00:00")
    add(app, 3, "Blue Jay", "2026-12-17T17:00:00+00:00")
    since = datetime(2026, 12, 17, 0, 0, tzinfo=timezone.utc)
    result = briefing(rows(app), now, since)
    assert result["count"] == 1
    assert result["memories"] == [{"id": f"{1:064x}", "name": "American Robin", "year": 2025}]
    # An unreasonable "since" in the future falls back to the start of today.
    assert briefing(rows(app), now, datetime(2027, 1, 1, tzinfo=timezone.utc))["count"] == 0
    assert briefing([], now) == {"count": 0, "species": 0, "new": [], "leader": None, "latest": None, "memories": []}


def test_briefing_endpoint_follows_the_camera_and_zone(app):
    add(app, 1, "Blue Jay", datetime.now(timezone.utc).isoformat(), camera="Garden")
    api = TestClient(app, headers=HEADERS)
    garden = api.get("/api/briefing", params={"camera": "Garden", "zone_name": "UTC"}).json()
    feeder = api.get("/api/briefing", params={"camera": "Feeder", "zone_name": "UTC"}).json()
    assert garden["count"] == 1 and feeder["count"] == 0
    assert api.get("/api/briefing", params={"offset_minutes": 9999}).status_code == 422


def test_frame_photos_prefer_favorites_and_respect_the_camera(app):
    api = TestClient(app, headers=HEADERS)
    plain = add(app, 1, "Blue Jay", "2026-12-17T10:00:00+00:00")
    add(app, 2, "Blue Jay", "2026-12-17T11:00:00+00:00", thumb=0)       # no picture: never shown
    result = api.get("/api/frame-photos").json()
    assert result["favorites"] is False and [p["id"] for p in result["photos"]] == [plain]
    star = add(app, 3, "Northern Cardinal", "2026-12-17T12:00:00+00:00", camera="Garden", favorite=True)
    result = api.get("/api/frame-photos").json()
    assert result["favorites"] is True and [p["id"] for p in result["photos"]] == [star]
    assert set(result["photos"][0]) == {"id", "seen_at", "camera", "display_species"}
    garden = api.get("/api/frame-photos", params={"camera": "Garden"}).json()
    assert [p["id"] for p in garden["photos"]] == [star]
    assert api.get("/api/frame-photos", params={"camera": "Nowhere"}).json()["photos"] == []


def test_annual_report_is_a_pdf_for_the_requested_year(app):
    add(app, 1, "Blue Jay", "2026-03-02T10:00:00+00:00")
    add(app, 2, "Northern Cardinal", "2026-07-02T10:00:00+00:00")
    api = TestClient(app, headers=HEADERS)
    report = api.get("/api/annual.pdf", params={"year": 2026, "zone_name": "UTC"})
    assert report.status_code == 200 and report.content.startswith(b"%PDF")
    assert report.headers["content-type"] == "application/pdf"
    assert "blinkybird-2026.pdf" in report.headers["content-disposition"]
    assert api.get("/api/annual.pdf", params={"year": 2031}).content.startswith(b"%PDF")   # empty years still render
    assert api.get("/api/annual.pdf", params={"year": 1200}).status_code == 422
    assert api.get("/api/annual.pdf").status_code == 422
