from fastapi.testclient import TestClient

from bird.app import create_app
from bird.setup import WorkerTimings


def test_estimate_needs_local_measurements():
    timings = WorkerTimings()
    assert timings.estimate(0, 0) == 0
    assert timings.estimate(1, 0) is None
    for seconds in [2, 1, 80]:
        timings.record("video", seconds)
    assert timings.estimate(3, 0) == 6
    assert timings.estimate(3, 2) is None
    timings.record("audio", .5)
    assert timings.estimate(3, 2) == 8


def test_system_health_tracks_worker_and_remaining_windows(tmp_path, monkeypatch):
    app = create_app(tmp_path, start_worker=False)
    pipeline = app.state.pipeline
    store = pipeline.store
    with TestClient(app) as client:
        def read():
            response = client.get("/api/system/health")
            assert response.status_code == 200
            return response.json()

        info = read()
        assert 0 <= info["available_mb"] <= info["total_mb"]
        assert 0 <= info["free_bytes"] <= info["total_bytes"]
        assert info["seconds_remaining"] == 0
        store.add(("a", "upload", "Garden", "2026-09-01", "2026-09-01"))
        assert read()["video_pending"] == 1
        assert read()["seconds_remaining"] is None
        monkeypatch.setattr(pipeline, "process", lambda row: None)
        pipeline.work_once()
        assert read()["seconds_remaining"] is not None
        store.execute("UPDATE visits SET status='ready', duration=10")
        store.enqueue_audio("a", 5)
        store.execute("UPDATE audio_jobs SET next_window=1")
        pipeline.audio.reason = "too_warm"
        assert read()["seconds_remaining"] is None
        assert read()["paused"] == "too_warm"
        pipeline.audio.reason = "analyzing"
        pipeline.timings.record("audio", 1)
        info = read()
        assert info["audio_pending"] == 1
        assert info["seconds_remaining"] == 3
        app.state.settings.save({"demo_mode": True})
        assert read()["demo"] and read()["audio_pending"] == 0
