import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from bird.classifier import Classifier
from bird.config import Settings
from bird.pipeline import Pipeline, thumbnail_index
from bird.store import Store


def test_thumbnail_requires_support_and_rewards_clarity():
    evidence = {"frames": [{"species": "background", "confidence": .99},
                           {"species": "Blue Jay", "confidence": .91},
                           {"species": "Blue Jay", "confidence": .89}]}
    assert thumbnail_index([90, 1, 75], evidence, "Blue Jay") == 2
    assert thumbnail_index([90, 70, 71], evidence, "Blue Jay") == 1
    assert thumbnail_index([90, 70, 71], {}, None) == 0


@pytest.fixture
def pipeline(tmp_path):
    settings = Settings(tmp_path)
    return Pipeline(settings, Store(settings.data / "birds.sqlite3"))


@pytest.fixture
def video(tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("FFmpeg and ffprobe required for video integration checks")
    path = tmp_path / "test.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=green:s=320x240:r=10", "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True, timeout=30)
    return path


def test_real_video_extracts_thumbnail_without_model(pipeline, video):
    identity = pipeline.ingest(video, "test")
    pipeline.process(pipeline.store.visits()[0])
    row = pipeline.store.visits()[0]
    assert row["id"] == identity
    assert row["status"] == "needs_model"
    assert row["species"] is None
    assert row["duration"] == pytest.approx(2)
    assert row["thumb"] == 1
    assert Image.open(pipeline.settings.data / "thumbs" / f"{identity}.jpg").width == 960


def test_camera_modes_control_analysis_and_keep_archived_video_playable(pipeline, video):
    pipeline.settings.save({"audio_enabled": True, "camera_profiles": {
        "Wide": {"mode": "archive"}, "Perch": {"mode": "audio"}
    }})
    pipeline.ingest(video, "wide", camera="Wide")
    sound = video.with_name("sound.mp4")
    sound.write_bytes(video.read_bytes() + b"different camera")
    pipeline.ingest(sound, "perch", camera="Perch")
    assert pipeline.work_once() == pipeline.work_once() == "video"
    visits = {visit["camera"]: visit for visit in pipeline.store.visits()}
    assert visits["Wide"]["status"] == visits["Perch"]["status"] == "archived"
    assert visits["Wide"]["audio"] is None
    assert visits["Perch"]["audio"]["status"] == "queued"
    assert all(visit["thumb_url"] and visit["clip_url"] for visit in visits.values())


def test_failed_video_remains_retryable(pipeline, tmp_path):
    path = tmp_path / "bad.mp4"
    path.write_bytes(b"invalid video")
    pipeline.ingest(path, "bad")
    pipeline.process(pipeline.store.visits()[0])
    row = pipeline.store.visits()[0]
    assert row["status"] == "error"
    assert row["error"]
    assert row["species"] is None


def test_inbox_waits_for_stability(pipeline, video):
    target = pipeline.settings.data / "inbox" / "visit.mp4"
    shutil.copyfile(video, target)
    pipeline.scan_inbox()
    assert pipeline.store.visits() == []
    pipeline.scan_inbox()
    pipeline.scan_inbox()
    assert len(pipeline.store.visits()) == 1


def test_actual_downloaded_model_background_is_not_a_species(pipeline, video):
    model = Path("models/birds.tflite").resolve()
    labels = Path("models/labels.txt").resolve()
    if not model.exists() or not Classifier.runtime_available():
        pytest.skip("Download the model and install LiteRT for the real-inference check")
    pipeline.settings.save({"model_path": str(model), "labels_path": str(labels)})
    pipeline.ingest(video, "real model")
    pipeline.process(pipeline.store.visits()[0])
    visit = pipeline.store.visits()[0]
    assert visit["status"] == "no_bird"
    assert visit["species"] is None
    assert visit["predictions"][0]["species"] == "background"
    assert 0 <= visit["confidence"] <= 1


@pytest.mark.parametrize("top,score,expected_status,expected_species", [
    ("Blue Jay", .9, "ready", "Blue Jay"),
    ("Blue Jay", .4, "ready", None),
    ("background", .9, "no_bird", None),
])
def test_confidence_and_background_gate(pipeline, video, monkeypatch, top, score, expected_status, expected_species):
    for filename in ("birds.tflite", "labels.txt"):
        (pipeline.settings.root / filename).touch()
    custom_crop = [0.1, 0.2, 0.8, 0.9]
    pipeline.settings.save({"model_path": "birds.tflite", "labels_path": "labels.txt",
                            "camera_profiles": {"Feeder": {"mode": "video", "crop": custom_crop}}})
    monkeypatch.setattr(pipeline.classifier, "runtime_available", lambda: True)
    monkeypatch.setattr(pipeline.classifier, "load", lambda *args: None)
    def predict(frames, crop):
        assert crop == custom_crop
        return [{"species": top, "confidence": score}]

    monkeypatch.setattr(pipeline.classifier, "predict", predict)
    pipeline.ingest(video, "threshold")
    pipeline.process(pipeline.store.visits()[0])
    visit = pipeline.store.visits()[0]
    assert (visit["status"], visit["species"]) == (expected_status, expected_species)
