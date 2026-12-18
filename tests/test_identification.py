import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bird.app import create_app
from bird.identification import identify


@pytest.mark.parametrize('score,threshold,name,grade', [
    (.97, .8, 'Blue Jay', 'high'),
    (.85, .8, 'Blue Jay', 'likely'),
    (.79, .8, 'Unidentified visitor', 'review'),
    (.8, .8, 'Blue Jay', 'likely'),
])
def test_auto_naming_uses_threshold_and_confidence_grade(score, threshold, name, grade):
    result = identify({'species': 'Blue Jay', 'confidence': score, 'status': 'ready'}, threshold)
    assert result['name'] == name and result['grade'] == grade


def test_manual_name_wins_over_confident_models():
    result = identify({'species': 'Blue Jay', 'confidence': .99, 'correction': 'Northern Cardinal'})
    assert result['name'] == 'Northern Cardinal'
    assert result['grade'] == 'manual' and result['confidence'] is None


def test_adjusted_threshold_can_use_a_stored_candidate_without_rerunning_model():
    visit = {'species': None, 'confidence': .75, 'predictions': [{'species': 'Blue Jay', 'confidence': .75}]}
    assert identify(visit, .8)['source'] == 'unidentified'
    assert identify(visit, .7)['name'] == 'Blue Jay'
    assert identify({'species': None, 'confidence': .99, 'predictions': [{'species': 'background'}]})['source'] == 'unidentified'


def test_audio_names_an_unidentified_clip_with_heard_provenance():
    audio = {'detections': [{'species': 'Pica pica (Eurasian Magpie)', 'confidence': .97}]}
    result = identify({'species': None, 'audio': audio, 'audio_reference': True})
    assert result['name'] == 'Pica pica (Eurasian Magpie)'
    assert result['source'] == 'audio' and result['grade'] == 'high'
    # A confident visible bird remains the title even if another bird calls nearby.
    seen = identify({'species': 'Blue Jay', 'confidence': .95, 'audio': audio})
    assert seen['name'] == 'Blue Jay' and seen['source'] == 'visual'


def test_audio_clip_rename_and_revert_do_not_create_visual_sightings(tmp_path):
    app = create_app(tmp_path, start_worker=False)
    store = app.state.demo.store
    identity = 'b' * 64
    store.add((identity, 'demo:birdnet-reference', 'Audio reference', '2026-12-17', '2026-12-17'))
    store.execute("UPDATE visits SET status='ready' WHERE id=?", (identity,))
    store.execute("INSERT INTO audio_jobs(visit_id,status,detections) VALUES (?,'ready',?)", (identity, json.dumps([{'species': 'Eurasian Magpie', 'confidence': .97}])))
    app.state.settings.save({'demo_mode': True})
    headers = {'X-Bird-Client': 'journal'}
    # No lifespan is needed; avoid generating unrelated sample footage in this API check.
    client = TestClient(app)
    row = client.get('/api/visits').json()['visits'][0]
    assert row['display_species'] == 'Eurasian Magpie'
    assert client.get('/api/summary').json()['review'] == 0
    client.patch(f'/api/visits/{identity}', json={'species': 'My corrected bird'}, headers=headers)
    row = client.get('/api/visits').json()['visits'][0]
    assert row['display_species'] == 'My corrected bird' and row['identification']['grade'] == 'manual'
    assert row['species'] is None
    assert client.get('/api/species').json()['species'] == []
    client.patch(f'/api/visits/{identity}', json={'species': None}, headers=headers)
    assert client.get('/api/visits').json()['visits'][0]['display_species'] == 'Eurasian Magpie'


def test_title_collection_and_review_count_follow_the_same_threshold(tmp_path):
    app = create_app(tmp_path, start_worker=False)
    store = app.state.store
    identity = 'c' * 64
    store.add((identity, 'real clip', 'Feeder', '2026-12-17', '2026-12-17'))
    store.execute("UPDATE visits SET status='ready',confidence=.75,predictions=? WHERE id=?", (json.dumps([{'species': 'Blue Jay', 'confidence': .75}]), identity))
    app.state.settings.save({'confidence_threshold': .8})
    client = TestClient(app)
    assert client.get('/api/visits').json()['visits'][0]['display_species'] == 'Unidentified visitor'
    assert client.get('/api/summary').json()['review'] == 1
    assert client.get('/api/species').json()['species'] == []
    app.state.settings.save({'confidence_threshold': .7})
    assert client.get('/api/visits').json()['visits'][0]['display_species'] == 'Blue Jay'
    assert client.get('/api/summary').json()['review'] == 0
    assert client.get('/api/species').json()['species'][0]['name'] == 'Blue Jay'
