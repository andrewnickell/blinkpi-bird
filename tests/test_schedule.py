import json
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bird.config import Settings
from bird.pipeline import Pipeline
from bird.schedule import ScheduledBackups
from bird.store import Store


@pytest.fixture
def parts(tmp_path):
    settings = Settings(tmp_path / "home")
    store = Store(settings.data / "birds.sqlite3")
    return settings, store, Pipeline(settings, store)


@pytest.fixture
def drive(tmp_path):
    folder = tmp_path / "usb"
    folder.mkdir()
    (folder / ".blinkybird").write_text("")
    return folder


def schedule(parts, drive=None, **plan):
    settings, store, pipeline = parts
    service = ScheduledBackups(settings, store, pipeline)
    if drive:
        service.target.write_text(str(drive), encoding="utf-8")
    service.plan = service.plan.model_copy(update={"enabled": True, **plan})
    return service


def archives(folder):
    return sorted(path.name for path in folder.glob("*.zip"))


def test_the_drive_needs_an_absolute_path_and_the_marker_file(parts, tmp_path, drive):
    service = schedule(parts)
    with pytest.raises(ValueError):
        service.folder()                                     # no target configured
    service.target.write_text("relative/path", encoding="utf-8")
    with pytest.raises(ValueError):
        service.folder()
    service.target.write_text(str(tmp_path / "unmarked"), encoding="utf-8")
    (tmp_path / "unmarked").mkdir()
    with pytest.raises(ValueError):
        service.folder()
    service.target.write_text(str(drive), encoding="utf-8")
    assert service.folder() == drive.resolve()


def test_tick_waits_for_the_hour_then_backs_up_to_the_drive_only(parts, drive):
    settings = parts[0]
    service = schedule(parts, drive, hour=2)
    service.tick(datetime(2026, 12, 18, 1, 59))
    assert archives(drive) == [] and not service.data.get("last")
    service.tick(datetime(2026, 12, 18, 2, 5))
    assert len(archives(drive)) == 1 and service.data["last"].startswith("2026-12-18")
    assert not list((settings.data / "backups").glob("*.zip"))     # never fills the SD card
    service.tick(datetime(2026, 12, 18, 23, 0))                  # same day: no second copy
    assert len(archives(drive)) == 1


def test_interval_and_retention_remove_only_archives_it_created(parts, drive):
    stranger = drive / ("f" * 32 + ".zip")
    stranger.write_bytes(b"someone else's file")
    service = schedule(parts, drive, hour=0, interval=2, keep=2)
    day = datetime(2026, 12, 1, 3, 0)
    for offset in range(0, 9):
        service.tick(day + timedelta(days=offset))
    assert len(archives(drive)) == 2 + 1                          # keep=2 plus the stranger
    assert stranger.exists()
    assert len(service.data["archives"][str(drive.resolve())]) == 2
    assert service.data["last"].startswith("2026-12-09")           # 1st, 3rd, 5th, 7th, 9th


def test_a_missing_drive_is_reported_and_retried_after_an_hour(parts, drive):
    service = schedule(parts, drive, hour=0)
    (drive / ".blinkybird").unlink()
    start = datetime(2026, 12, 18, 3, 0)
    service.tick(start)
    assert "unavailable" in service.data["error"] and service.running is False
    retry = datetime.fromisoformat(service.data["retry"])
    assert retry == start + timedelta(hours=1)
    (drive / ".blinkybird").write_text("")
    service.tick(start + timedelta(minutes=30))                  # still inside the backoff
    assert archives(drive) == []
    service.tick(retry)
    assert len(archives(drive)) == 1 and service.data["error"] is None


def test_demo_mode_and_disabled_plans_do_nothing(parts, drive):
    service = schedule(parts, drive, hour=0, enabled=False)
    service.tick(datetime(2026, 12, 18, 3, 0))
    assert archives(drive) == []
    service.plan = service.plan.model_copy(update={"enabled": True})
    parts[0].config.demo_mode = True
    service.tick(datetime(2026, 12, 18, 3, 0))
    assert archives(drive) == []


def test_enabling_requires_a_configured_drive_and_the_plan_is_saved(parts, drive):
    service = schedule(parts)
    app = FastAPI()
    service.register(app)
    api = TestClient(app)
    plan = {"enabled": True, "hour": 4, "interval": 3, "keep": 5, "media": False}
    assert api.put("/api/backup-schedule", json=plan).status_code == 422
    service.target.write_text(str(drive), encoding="utf-8")
    status = api.put("/api/backup-schedule", json=plan).json()
    assert status["plan"] == plan and status["configured"] is True
    assert json.loads(service.path.read_text())["plan"] == plan
    assert api.put("/api/backup-schedule", json=dict(plan, hour=24)).status_code == 422
    assert api.put("/api/backup-schedule", json=dict(plan, enabled=False)).json()["plan"]["enabled"] is False
    reloaded = ScheduledBackups(*parts)
    assert reloaded.plan.hour == 4 and reloaded.plan.enabled is False
