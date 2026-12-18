from datetime import datetime

import pytest

from bird.insights import insights
from bird.library import Library
from bird.store import Store


@pytest.fixture
def journal(tmp_path):
    return Library(Store(tmp_path / "sightings.sqlite3"))


def add(journal, number, when, bird, camera="Pine", favorite=False):
    identity = f"{number:064x}"
    journal.store.add((identity, "camera", camera, when, when))
    journal.store.execute("UPDATE visits SET correction=?,favorite=?,thumb=1 WHERE id=?",
                          (bird, int(favorite), identity))
    return identity


def test_calendar_and_recap_follow_spring_forward(journal):
    # Denver's March 8 is 23 hours long. Check both sides of local midnight.
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        ZoneInfo("America/Denver")
    except ZoneInfoNotFoundError:
        pytest.skip("No timezone database installed")
    add(journal, 1, "2026-03-08T06:55:00Z", "Jay")
    add(journal, 2, "2026-03-08T07:15:00Z", "Robin")
    add(journal, 3, "2026-03-09T06:05:00Z", "Jay")
    data = insights(journal, "2026-03-08", 360, zone_name="America/Denver")
    assert data["days"] == {"2026-03-07": 1, "2026-03-08": 1, "2026-03-09": 1}
    assert data["hours"][6][0] == 1
    assert journal.recap("2026-03-08", 360, zone_name="America/Denver")["visits"] == 1


def test_week_heatmap_calendar_and_scope(journal):
    add(journal, 1, "2026-08-01T07:00:00Z", "Jay", camera="Oak")
    add(journal, 2, "2026-08-02T23:30:00Z", "Unknown", camera="Oak")
    add(journal, 3, "2026-08-03T07:00:00Z", "Jay")
    add(journal, 4, "2026-08-03T08:00:00Z", None)
    favorite = add(journal, 5, "2026-08-10T01:00:00Z", "Jay", favorite=True)
    add(journal, 6, "2026-08-10T15:00:00Z", "Robin")
    data = insights(journal, "2026-08-09", 420, "Pine")
    assert data["days"] == {"2026-08-03": 2, "2026-08-09": 1, "2026-08-10": 1}
    assert data["hours"][0][0] == data["hours"][6][18] == 1
    assert sum(map(sum, data["hours"])) == 3
    assert data["week"]["sightings"] == 2
    assert data["week"]["regulars"] == [{"name": "Jay", "days": 2, "count": 2}]
    assert data["week"]["new"][0]["date"] == "2026-08-03"
    assert [v["id"] for v in data["highlights"]] == [favorite]
    assert insights(journal, "2026-08-09", 420)["week"]["new"] == []
    assert insights(journal, camera="Empty")["life"]["birds"] == []
    with pytest.raises(ValueError):
        insights(journal, "bad")


def test_life_milestones_and_corrections(journal, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 10, 10, tzinfo=tz)

    monkeypatch.setattr("bird.insights.datetime", Clock)
    add(journal, 1, "2025-01-01T10:00:00Z", "Robin")
    north = add(journal, 2, "2026-03-01T10:00:00Z", "Robin")
    south = add(journal, 3, "2026-09-01T10:00:00Z", "Robin")
    for i in range(4, 101):
        last = add(journal, i, "2026-10-01T08:00:00Z", f"Bird {min(i,12)}")
    life = insights(journal)["life"]
    assert life["returning"]["id"] == north
    assert insights(journal, latitude=-35)["life"]["returning"]["id"] == south
    assert life["monthly"] == {"name": "Bird 12", "count": 89}
    assert life["tenth"]["name"] == "Bird 12"
    assert life["hundredth"]["id"] == last
    journal.store.execute("UPDATE visits SET dismissed=1 WHERE correction='Bird 12'")
    life = insights(journal)["life"]
    assert life["hundredth"] is life["tenth"] is None


def test_one_clip_with_visual_and_audio_counts_once(journal):
    identity = add(journal, 1, "2026-01-01T00:00:00Z", "Jay")
    journal.store.execute("INSERT INTO clip_labels VALUES (?,?)", (identity, "Testus (Jay)"))
    life = insights(journal)["life"]
    assert life["sightings"] == 1
    assert len(life["birds"]) == life["birds"][0]["count"] == 1
