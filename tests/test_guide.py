import json

import pytest
from fastapi.testclient import TestClient

from bird.app import create_app

HEADERS = {"X-Bird-Client": "journal"}


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path, start_worker=False)


@pytest.fixture
def api(app):
    return TestClient(app, headers=HEADERS)


def seen(app, number, name, when):
    identity = f"{number:064x}"
    store = app.state.store
    store.add((identity, "camera", "Feeder", when, when))
    store.execute("UPDATE visits SET status='ready',species=?,confidence=.95,predictions=?,thumb=1 WHERE id=?",
                  (name, json.dumps([{"species": name, "confidence": .95}]), identity))
    return identity


def test_notes_and_watchlist_are_saved_independently(api):
    assert api.get("/api/guide").json() == {"watched": []}
    assert api.put("/api/guide", json={"species": "Blue Jay", "note": "Loves peanuts"}).json() == {"saved": True}
    assert api.put("/api/guide", json={"species": "Blue Jay", "favorite": True}).status_code == 200
    # Starring never erases the note, and editing the note never clears the star.
    guide = api.get("/api/guide", params={"species": "Blue Jay"}).json()
    assert guide["note"] == "Loves peanuts" and guide["favorite"] is True
    api.put("/api/guide", json={"species": "Blue Jay", "note": "Brings friends"})
    guide = api.get("/api/guide", params={"species": "Blue Jay"}).json()
    assert guide["note"] == "Brings friends" and guide["favorite"] is True
    assert api.get("/api/guide").json()["watched"] == [guide["key"]]
    api.put("/api/guide", json={"species": "Blue Jay", "favorite": False})
    assert api.get("/api/guide").json() == {"watched": []}


def test_catalog_birds_work_before_a_visit_but_unknown_species_do_not(api):
    assert api.put("/api/guide", json={"species": "Northern Cardinal", "favorite": True}).status_code == 200
    assert api.put("/api/guide", json={"species": "Dodo", "favorite": True}).status_code == 404
    assert api.put("/api/guide", json={"species": "Blue Jay"}).status_code == 422
    assert api.put("/api/guide", json={"species": "Blue Jay", "note": "x", "extra": 1}).status_code == 422


def test_a_species_recorded_in_the_journal_is_accepted_and_counted_by_month(app, api):
    seen(app, 1, "Zebra Finch", "2026-04-02T12:00:00+00:00")
    seen(app, 2, "Zebra Finch", "2025-04-20T12:00:00+00:00")
    seen(app, 3, "Zebra Finch", "2026-07-04T12:00:00+00:00")
    assert api.put("/api/guide", json={"species": "Zebra Finch", "note": "Visitor"}).status_code == 200
    guide = api.get("/api/guide", params={"species": "Zebra Finch", "zone_name": "UTC"}).json()
    assert guide["monthly"][3] == 2 and guide["monthly"][6] == 1 and sum(guide["monthly"]) == 3
    assert api.get("/api/guide", params={"species": "Zebra Finch", "camera": "Garden"}).json()["monthly"] == [0] * 12


def test_viewers_do_not_receive_notes(app):
    from test_family import OWNER, VIEWER, enable, login
    enable(app)
    owner = login(app, OWNER)
    owner.put("/api/guide", json={"species": "Blue Jay", "note": "private"})
    owner.post("/api/family/viewers", json=VIEWER)
    viewer = login(app, VIEWER)
    guide = viewer.get("/api/guide", params={"species": "Blue Jay"})
    assert guide.status_code == 200 and "note" not in guide.json()
