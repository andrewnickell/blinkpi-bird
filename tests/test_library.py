import json

import pytest

from bird.library import Library
from bird.store import Store


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / 'journal.sqlite3')


def visit(store, number, name=None, score=.95, when='2026-12-17T12:00:00+00:00', camera='Feeder', favorite=False, source='camera'):
    identity = f'{number:064x}'
    store.add((identity, source, camera, when, when))
    predictions = [{'species': name, 'confidence': score}] if name else []
    store.execute("UPDATE visits SET status='ready',species=?,confidence=?,predictions=?,favorite=?,thumb=1 WHERE id=?",
                  (name, score if name else None, json.dumps(predictions), int(favorite), identity))
    return identity


def audio(store, identity, name='Pica pica (Eurasian Magpie)', score=.97, support=2):
    scientific = name.partition(' (')[0]
    evidence = {'version': 1, 'kind': 'audio', 'analyzed_windows': support,
                'species': {scientific: {'support': support,
                    'windows': [{'start_seconds': i * 3, 'confidence': score} for i in range(support)], 'max_confidence': score}}}
    store.execute("INSERT INTO audio_jobs(visit_id,status,detections,evidence) VALUES (?,'ready',?,?)",
                  (identity, json.dumps([{'species': name, 'scientific_name': scientific, 'confidence': score, 'start_seconds': 0, 'end_seconds': 3}]), json.dumps(evidence)))


def test_filters_search_every_visit_beyond_the_old_200_limit(store):
    first = visit(store, 1, 'Rare Bird', when='2026-01-01T00:00:00+00:00')
    for number in range(2, 236):
        visit(store, number, 'Common Bird', when='2026-12-17T12:00:00+00:00')
    library = Library(store)
    found = library.query(search='rare')
    assert found['total'] == 1 and found['visits'][0]['id'] == first
    page = library.query(limit=20, offset=220)
    assert page['total'] == 235 and len(page['visits']) == 15 and not page['has_more']
    assert library.query(limit=20)['has_more']
    assert library.query(sort='oldest', limit=1)['visits'][0]['id'] == first


def test_modality_species_camera_favorite_and_review_filters(store):
    mixed = visit(store, 1, 'Cyanocitta cristata (Blue Jay)', camera='Back feeder', favorite=True)
    audio(store, mixed)
    reference = visit(store, 2, source='demo:birdnet-reference', camera='Reference')
    audio(store, reference)
    unknown = visit(store, 3, camera='Front feeder')
    library = Library(store)
    assert {v['id'] for v in library.query(modality='audio')['visits']} == {mixed, reference}
    assert {v['id'] for v in library.query(modality='video')['visits']} == {mixed, unknown}
    assert library.query(modality='both')['visits'][0]['id'] == mixed
    assert library.query(species='Eurasian Magpie', camera='Back feeder', favorite=True)['visits'][0]['id'] == mixed
    assert library.query(search='pica pica')['total'] == 2
    assert library.query(review=True)['visits'][0]['id'] == unknown
    assert library.query()['facets']['cameras'] == ['Back feeder', 'Front feeder', 'Reference']


def test_date_filters_use_the_viewers_local_calendar_day(store):
    late = visit(store, 1, 'Blue Jay', when='2026-12-18T02:00:00+00:00')  # Dec 17, 19:00 in Denver.
    early = visit(store, 2, 'Blue Jay', when='2026-12-17T03:00:00+00:00')  # Dec 16, 20:00 in Denver.
    library = Library(store)
    result = library.query(date_from='2026-12-17', date_to='2026-12-17', offset_minutes=420)
    assert [v['id'] for v in result['visits']] == [late]
    assert library.summary('2026-12-17', offset_minutes=420)['today'] == 1
    assert library.recap('2026-12-17', offset_minutes=420)['visits'] == 1


def test_first_species_and_recap_preserve_seen_heard_provenance(store):
    first = visit(store, 1, 'Cyanocitta cristata (Blue Jay)', when='2026-12-01T12:00:00+00:00')
    repeat = visit(store, 2, 'Cyanocitta cristata (Blue Jay)')
    cardinal = visit(store, 3, 'Cardinalis cardinalis (Northern Cardinal)', favorite=True)
    audio(store, repeat)
    library = Library(store)
    discoveries = library.discoveries()
    assert len(discoveries) == 3
    assert next(d for d in discoveries if d['name'].endswith('(Blue Jay)'))['visit_id'] == first
    heard = next(d for d in discoveries if d['source'] == 'audio')
    assert heard['label'] == 'Heard' and heard['visit_id'] == repeat
    rows = {v['id']: v for v in library.query()['visits']}
    assert rows[first]['first_species']
    assert rows[repeat]['first_species']  # First heard Magpie, not a new Blue Jay.
    assert rows[repeat]['discoveries'][0]['source'] == 'audio'
    recap = library.recap('2026-12-17')
    assert recap['visits'] == 2 and recap['species_count'] == 3
    assert recap['seen_species_count'] == 2 and recap['heard_species_count'] == 1
    assert {d['visit_id'] for d in recap['new_species']} == {repeat, cardinal}
    assert recap['highlights'][0]['id'] == cardinal
    assert {s['source'] for s in library.species('all')} == {'visual', 'audio'}
    assert len(library.species()) == 2  # Existing collection semantics remain visual by default.


def test_discoveries_follow_corroboration_and_cache_invalidates_on_correction(store):
    identity = visit(store, 1, 'Blue Jay')
    evidence = {'version': 1, 'kind': 'visual', 'frame_count': 4, 'frames': [
        {'species': 'Blue Jay', 'confidence': .99}, {'species': 'Robin', 'confidence': .5},
        {'species': 'Robin', 'confidence': .5}, {'species': 'Robin', 'confidence': .5}]}
    store.execute('UPDATE visits SET evidence=? WHERE id=?', (json.dumps(evidence), identity))
    library = Library(store)
    assert library.discoveries() == []
    assert library.summary()['review'] == 1
    store.execute("UPDATE visits SET correction='Northern Cardinal',reviewed=1 WHERE id=?", (identity,))
    discoveries = library.discoveries()
    assert len(discoveries) == 1 and discoveries[0]['name'] == 'Northern Cardinal'
    assert library.summary()['review'] == 0
    store.execute("UPDATE visits SET favorite=1 WHERE id=?", (identity,))
    assert library.query(favorite=True)['total'] == 1


@pytest.mark.parametrize('values', [
    {'date_from': 'bad date'}, {'date_from': '2026-12-18', 'date_to': '2026-12-17'},
    {'offset_minutes': 900}, {'modality': 'microphone'}, {'sort': 'random'}, {'limit': 500}, {'offset': -1},
])
def test_invalid_filters_are_rejected(store, values):
    with pytest.raises(ValueError):
        Library(store).query(**values)


def test_grouped_runs_follow_camera_species_and_two_minute_gaps(store):
    def at(seconds):
        return f'2026-12-17T12:{seconds // 60:02d}:{seconds % 60:02d}+00:00'
    first = visit(store, 1, 'Blue Jay', when=at(0))
    second = visit(store, 2, 'Blue Jay', when=at(60), score=.99)
    visit(store, 3, 'Blue Jay', when=at(60), camera='Garden')       # other camera never joins the run
    visit(store, 4, 'Northern Cardinal', when=at(100))               # an intervening species ends it
    late = visit(store, 5, 'Blue Jay', when=at(150))
    far = visit(store, 6, 'Blue Jay', when=at(400))                  # more than 120 s after the last one
    library = Library(store)
    result = library.query(grouped=True, sort='oldest', camera='Feeder')
    leads = {v['id']: v['recordings'] for v in result['visits']}
    assert leads[first] == [first, second]
    assert leads[late] == [late] and leads[far] == [far]
    assert result['total'] == 4 and len(leads) == 4
    newest = {v['id']: v['recordings'] for v in library.query(grouped=True, camera='Feeder')['visits']}
    assert second in newest and newest[second] == [first, second]
    best = {v['id'] for v in library.query(grouped=True, sort='confidence', camera='Feeder')['visits']}
    assert second in best and first not in best
    assert len(library.query(grouped=False, camera='Feeder')['visits']) == 5
    assert all('recordings' not in v for v in library.query(grouped=False)['visits'])
    # Filtering never hides the intervening species that ended a run.
    only_jays = {v['id']: v['recordings'] for v in library.query(grouped=True, species='Blue Jay', camera='Feeder')['visits']}
    assert late in only_jays and only_jays[late] == [late]
