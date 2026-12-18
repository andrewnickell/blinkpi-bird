import json

import pytest

from bird import wildlife
from bird.config import Settings
from bird.library import Library
from bird.store import Store


@pytest.mark.parametrize("label,score,votes,expected", [
    ("fox squirrel, eastern fox squirrel, Sciurus niger", .82, 2, "Squirrel"),
    ("wood rabbit, cottontail", .81, 3, "Rabbit"),
    ("squirrel monkey, Saimiri sciureus", .99, 3, "background"),
    ("fox squirrel", .89, 1, "background"),
    ("fox squirrel", .62, 3, "background"),
])
def test_second_pass(monkeypatch, tmp_path, label, score, votes, expected):
    settings = Settings(tmp_path)
    settings.save({"wildlife_enabled": True})
    (tmp_path / "models").mkdir()
    for filename in ("wildlife.tflite", "wildlife-labels.txt"):
        (tmp_path / "models" / filename).touch()

    def predict(self, frames, crop):
        assert frames == [0, 1, 2] and crop == settings.config.crop
        self.last_evidence = {"version": 1, "frames": [
            {"species": label if i < votes else "other", "confidence": score} for i in frames]}
        return [{"species": label, "confidence": score}]

    monkeypatch.setattr(wildlife.Classifier, "load", lambda *args: None)
    monkeypatch.setattr(wildlife.Classifier, "predict", predict)
    original = [{"species": "background", "confidence": .99}]
    result, evidence = wildlife.classify(settings, list(range(4)),
                                         settings.config.crop, original, {})
    assert result[0]["species"] == expected
    if expected != "background":
        assert evidence["wildlife_label"] == label
        assert evidence["frames"][0]["species"] == expected


def test_skip_disabled_missing_and_confirmed_bird(monkeypatch, tmp_path):
    settings = Settings(tmp_path)
    monkeypatch.setattr(wildlife, "Classifier", lambda: pytest.fail("unexpected second pass"))
    bird = [{"species": "Blue Jay", "confidence": .9}]
    unknown = [{"species": "background", "confidence": .9}]
    assert wildlife.classify(settings, [], [], unknown, {}) == (unknown, {})
    settings.save({"wildlife_enabled": True})
    assert wildlife.classify(settings, [], [], unknown, {}) == (unknown, {})
    monkeypatch.setattr(settings, "resolve", lambda path: pytest.fail("unexpected model access"))
    assert wildlife.classify(settings, [], [], bird, {}) == (bird, {})


def test_wildlife_preserves_audio_without_counting_mammal_as_bird(tmp_path):
    store = Store(tmp_path / "store.sqlite3")
    when = "2026-10-12T11:00:00+00:00"
    store.add(("a", "camera", "Feeder", when, when))
    store.execute("UPDATE visits SET status='ready',species='Squirrel',confidence=.95 WHERE id='a'")
    store.execute("INSERT INTO audio_jobs(visit_id,status,detections) VALUES ('a','ready',?)",
                  (json.dumps([{"species": "Blue Jay", "confidence": .99}]),))
    library = Library(store)
    visit = library.query(modality="wildlife", species="Squirrel")["visits"][0]
    assert visit["wildlife"] and not visit["identification"]["disagreement"]
    assert not library.species("visual")
    assert library.species("audio")[0]["name"] == "Blue Jay"
    assert library.query(modality="both")["total"] == 1
    store.execute("UPDATE visits SET correction='Robin' WHERE id='a'")
    assert library.query(modality="wildlife")["total"] == 0
    assert library.species("visual")[0]["name"] == "Robin"
