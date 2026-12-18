"""Exercise journal browsing and restore approval through the HTTP boundary."""

import json

import pytest
from fastapi.testclient import TestClient

from bird.app import create_app


HEADERS = {'X-Bird-Client': 'journal'}


@pytest.fixture
def journal(tmp_path):
    app = create_app(tmp_path, start_worker=False)
    with TestClient(app) as client:
        yield app, client


def add_visit(app, number, name='Blue Jay', when='2026-12-17T12:00:00+00:00', camera='Feeder', source='camera'):
    identity = f'{number:064x}'
    app.state.store.add((identity, source, camera, when, when))
    app.state.store.execute(
        "UPDATE visits SET status='ready',species=?,confidence=?,predictions=? WHERE id=?",
        (name, .96 if name else None, json.dumps([{'species': name, 'confidence': .96}] if name else []), identity))
    return identity


def add_audio(app, identity, name='Pica pica (Eurasian Magpie)'):
    scientific = name.partition(' (')[0]
    evidence = {'version': 1, 'kind': 'audio', 'analyzed_windows': 2,
                'species': {scientific: {'support': 2, 'max_confidence': .97,
                    'windows': [{'start_seconds': 0, 'confidence': .97}, {'start_seconds': 3, 'confidence': .97}]}}}
    app.state.store.execute("INSERT INTO audio_jobs(visit_id,status,detections,evidence) VALUES (?,'ready',?,?)",
        (identity, json.dumps([{'species': name, 'scientific_name': scientific, 'confidence': .97,
                               'start_seconds': 0, 'end_seconds': 3}]), json.dumps(evidence)))


def test_library_search_and_pagination_reach_older_history(journal):
    app, client = journal
    first = add_visit(app, 1, 'Rare Bird', when='2026-01-01T12:00:00+00:00', camera='Old feeder')
    for number in range(2, 207):
        add_visit(app, number)
    found = client.get('/api/library', params={'search': 'rare'}).json()
    assert found['total'] == 1
    assert found['visits'][0]['id'] == first
    assert 'Rare Bird' in found['facets']['species']
    assert 'Old feeder' in found['facets']['cameras']
    last = client.get('/api/library', params={'sort': 'oldest', 'limit': 20, 'offset': 200}).json()
    assert last['total'] == 206 and len(last['visits']) == 6
    assert last['offset'] == 200 and not last['has_more']
    assert client.get('/api/library?limit=20').json()['has_more']


def test_filters_combine_audio_species_camera_and_favorite(journal):
    app, client = journal
    mixed = add_visit(app, 1, 'Cyanocitta cristata (Blue Jay)', camera='Back feeder')
    add_audio(app, mixed)
    reference = add_visit(app, 2, None, camera='Reference', source='demo:birdnet-reference')
    add_audio(app, reference)
    unknown = add_visit(app, 3, None, camera='Front feeder')
    assert client.patch(f'/api/visits/{mixed}/favorite', json={'favorite': True}, headers=HEADERS).json() == {'favorite': True}
    result = client.get('/api/library', params={'modality': 'both', 'species': 'Eurasian Magpie',
        'camera': 'Back feeder', 'favorite': True}).json()
    assert [row['id'] for row in result['visits']] == [mixed]
    assert result['visits'][0]['favorite']
    assert {row['id'] for row in client.get('/api/library?modality=audio').json()['visits']} == {mixed, reference}
    assert {row['id'] for row in client.get('/api/library?modality=video').json()['visits']} == {mixed, unknown}
    assert [row['id'] for row in client.get('/api/library?review=true').json()['visits']] == [unknown]
    assert client.get(f'/api/visits/{reference}').json()['reference']['source_url'].startswith('https://')


def test_mutations_refresh_cached_filters_and_discoveries(journal):
    app, client = journal
    identity = add_visit(app, 1)
    assert client.get('/api/library?favorite=true').json()['total'] == 0
    assert client.get('/api/discoveries').json()['discoveries'][0]['name'] == 'Blue Jay'
    assert client.patch(f'/api/visits/{identity}/favorite', json={'favorite': True}, headers=HEADERS).status_code == 200
    assert client.get('/api/library?favorite=true').json()['total'] == 1
    assert client.patch(f'/api/visits/{identity}', json={'species': 'Northern Cardinal'}, headers=HEADERS).status_code == 200
    assert client.get('/api/library?species=Blue+Jay').json()['total'] == 0
    changed = client.get('/api/library?species=Northern+Cardinal').json()['visits'][0]
    assert changed['display_species'] == 'Northern Cardinal'
    assert changed['first_species']
    assert client.get('/api/discoveries').json()['discoveries'][0]['name'] == 'Northern Cardinal'
    assert client.get('/api/species').json()['species'][0]['name'] == 'Northern Cardinal'
    assert client.patch(f'/api/visits/{identity}/favorite', json={'favorite': False}, headers=HEADERS).status_code == 200
    assert client.get('/api/library?favorite=true').json()['total'] == 0


def test_recap_and_discoveries_keep_seen_and_heard_distinct_on_local_dates(journal):
    app, client = journal
    earlier = add_visit(app, 1, when='2026-12-17T03:00:00+00:00')  # Dec 16 in Denver.
    later = add_visit(app, 2, when='2026-12-18T02:00:00+00:00')  # Dec 17 in Denver.
    add_audio(app, later, 'Blue Jay')
    params = {'date_from': '2026-12-17', 'date_to': '2026-12-17', 'offset_minutes': 420}
    assert [row['id'] for row in client.get('/api/library', params=params).json()['visits']] == [later]
    recap = client.get('/api/recap?day=2026-12-17&offset_minutes=420').json()
    assert recap['visits'] == 1
    assert recap['seen_species_count'] == recap['heard_species_count'] == 1
    assert {(row['source'], row['visit_id']) for row in recap['new_species']} == {('audio', later)}
    discoveries = client.get('/api/discoveries').json()['discoveries']
    assert {(row['label'], row['visit_id']) for row in discoveries} == {('Seen', earlier), ('Heard', later)}
    assert {row['id'] for row in recap['highlights']} == {later}


@pytest.mark.parametrize('url', [
    '/api/library?modality=invalid', '/api/library?sort=invalid', '/api/library?limit=0',
    '/api/library?offset=-1', '/api/library?date_from=not-a-date',
    '/api/library?date_from=2026-12-18&date_to=2026-12-17',
    '/api/library?offset_minutes=841', '/api/recap?day=2026-02-30',
])
def test_invalid_library_requests_are_rejected(journal, url):
    _, client = journal
    assert client.get(url).status_code == 422


def test_favorites_require_same_origin_and_an_existing_visit(journal):
    app, client = journal
    identity = add_visit(app, 1)
    url = f'/api/visits/{identity}/favorite'
    assert client.patch(url, json={'favorite': True}).status_code == 403
    assert client.patch(url, json={'favorite': True}, headers=HEADERS | {'Origin': 'https://other.example'}).status_code == 403
    assert client.patch('/api/visits/' + 'f' * 64 + '/favorite', json={'favorite': True}, headers=HEADERS).status_code == 404
    assert not client.get(f'/api/visits/{identity}').json()['favorite']


def test_backup_download_preview_and_explicit_restore_refresh_library(journal):
    app, client = journal
    identity = add_visit(app, 1)
    client.patch(f'/api/visits/{identity}/favorite', json={'favorite': True}, headers=HEADERS)
    created = client.post('/api/backups?include_media=false', headers=HEADERS)
    assert created.status_code == 200, created.text
    metadata = created.json()
    assert 'path' not in metadata
    archive = client.get(f"/api/backups/{metadata['id']}/download")
    assert archive.status_code == 200
    assert client.get('/api/backups').json()['backups'][0]['id'] == metadata['id']
    app.state.store.execute('DELETE FROM visits WHERE id=?', (identity,))
    assert client.get('/api/library').json()['total'] == 0
    preview_response = client.post('/api/backups/preview', files={'file': ('journal.zip', archive.content, 'application/zip')}, headers=HEADERS)
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    assert preview['preview']['counts']['visits'] == 1
    assert client.get('/api/library').json()['total'] == 0  # Reviewing never restores anything.
    approval = {'upload_id': preview['upload_id'], 'fingerprint': preview['fingerprint']}
    assert client.post('/api/backups/restore', json=approval, headers=HEADERS).status_code == 422
    assert client.post('/api/backups/restore', json=approval | {'fingerprint': 'changed', 'confirmed': True}, headers=HEADERS).status_code == 422
    assert client.get('/api/library').json()['total'] == 0
    restored = client.post('/api/backups/restore', json=approval | {'confirmed': True}, headers=HEADERS)
    assert restored.status_code == 200, restored.text
    assert restored.json()['restored'] and not restored.json()['settings_restored']
    assert client.get('/api/library?favorite=true').json()['visits'][0]['id'] == identity

