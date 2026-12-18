import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest

from bird.backups import BackupError, BackupManager
from bird.config import Settings
from bird.store import Store

ID = 'a' * 64
OTHER = 'b' * 64


def journal(root):
    settings = Settings(root)
    store = Store(settings.data / 'birds.sqlite3')
    return settings, store, BackupManager(settings, store)


def populate(settings, store):
    store.add((ID, 'camera clip', 'Feeder', '2026-12-17T12:00:00+00:00', '2026-12-17T12:01:00+00:00'))
    store.execute("UPDATE visits SET status='ready',species='Blue Jay',confidence=.95,correction='Northern Cardinal',reviewed=1,thumb=1 WHERE id=?", (ID,))
    store.execute("INSERT INTO audio_jobs(visit_id,status,next_window,detections) VALUES (?,'processing',2,?)", (ID, json.dumps([{'species': 'Eurasian Magpie', 'confidence': .97}])))
    store.execute('INSERT INTO clip_labels VALUES (?,?)', (ID, 'A saved name'))
    (settings.data / 'clips' / f'{ID}.mp4').write_bytes(b'video bytes')
    (settings.data / 'thumbs' / f'{ID}.jpg').write_bytes(b'image bytes')
    receipt = settings.data / 'capture/receipts'
    receipt.mkdir(exist_ok=True)
    (receipt / f'{ID}.json').write_text(json.dumps({'id': ID}))


def rewrite(path, target, updates=None, extra=None):
    with zipfile.ZipFile(path) as source:
        files = {info.filename: source.read(info) for info in source.infolist()}
    manifest = json.loads(files.pop('manifest.json'))
    files.update(updates or {})
    files.update(extra or {})
    manifest['entries'] = {name: {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()} for name, data in files.items()}
    with zipfile.ZipFile(target, 'w') as archive:
        for name, data in files.items(): archive.writestr(name, data)
        archive.writestr('manifest.json', json.dumps(manifest))
    return target


def test_backup_round_trip_streams_media_and_preserves_labels(tmp_path):
    settings, store, manager = journal(tmp_path / 'source')
    populate(settings, store)
    settings.save({'name': 'My garden', 'capture_enabled': True})
    (settings.data / 'blink-auth.json').write_text('{"password":"never export this"}')
    (settings.data / 'capture/usb.img').write_bytes(b'not part of archive')
    info = manager.create()
    preview = manager.inspect(info['path'])
    assert preview['counts']['visits'] == 1 and preview['media_files'] == 2
    assert preview['scope'] == 'real' and preview['settings']['name'] == 'My garden'
    assert 'capture_enabled' not in preview['settings'] and 'blink_auth_path' not in preview['settings']
    with zipfile.ZipFile(info['path']) as archive:
        assert not any('auth' in name or 'usb.img' in name for name in archive.namelist())
    target_settings, target_store, target = journal(tmp_path / 'target')
    result = target.restore(info['path'], confirmed=True, expected_fingerprint=preview['fingerprint'])
    assert result['visits'] == 1 and result['audio_jobs'] == 1 and result['clip_labels'] == 1
    assert target_store.visits()[0]['correction'] == 'Northern Cardinal'
    assert target_store.rows('SELECT status,next_window FROM audio_jobs')[0] == {'status': 'queued', 'next_window': 2}
    assert (target_settings.data / 'clips' / f'{ID}.mp4').read_bytes() == b'video bytes'
    assert (target_settings.data / 'capture/receipts' / f'{ID}.json').exists()
    assert target_settings.config.name == 'The backyard' and not target_settings.config.capture_enabled
    assert manager.list()[0]['id'] == info['id']
    assert manager.resolve(info['id']) == Path(info['path'])


def test_restore_is_explicit_merge_and_keeps_existing_edits(tmp_path):
    settings, store, manager = journal(tmp_path / 'source')
    populate(settings, store)
    store.add((OTHER, 'other clip', 'Feeder', '2026-12-18', '2026-12-18'))
    archive = manager.create(include_media=False)
    other_settings, other_store, target = journal(tmp_path / 'target')
    populate(other_settings, other_store)
    other_store.execute("UPDATE visits SET correction='My newer correction' WHERE id=?", (ID,))
    other_store.execute("UPDATE clip_labels SET species='My newer label' WHERE visit_id=?", (ID,))
    with pytest.raises(BackupError, match='confirm'):
        target.restore(archive['path'])
    with pytest.raises(BackupError, match='changed'):
        target.restore(archive['path'], confirmed=True, expected_fingerprint='wrong')
    preview = target.inspect(archive['path'])
    assert any('Database-only' in message for message in preview['warnings'])
    result = target.restore(archive['path'], confirmed=True)
    assert result['visits'] == 1
    assert other_store.rows('SELECT correction FROM visits WHERE id=?', (ID,))[0]['correction'] == 'My newer correction'
    assert other_store.rows('SELECT species FROM clip_labels WHERE visit_id=?', (ID,))[0]['species'] == 'My newer label'
    assert len(other_store.visits()) == 2


def test_media_conflicts_are_kept_not_overwritten(tmp_path):
    settings, store, manager = journal(tmp_path / 'source')
    populate(settings, store)
    archive = manager.create()
    dest_settings, dest_store, target = journal(tmp_path / 'target')
    (dest_settings.data / 'clips' / f'{ID}.mp4').write_bytes(b'keep existing file')
    result = target.restore(archive['path'], confirmed=True)
    assert result['media_conflicts'] == 1
    assert (dest_settings.data / 'clips' / f'{ID}.mp4').read_bytes() == b'keep existing file'


def test_demo_backup_cannot_restore_into_real_journal(tmp_path):
    settings, _, real = journal(tmp_path / 'source')
    directory = settings.data / 'demo'
    directory.mkdir()
    store = Store(directory / 'birds.sqlite3')
    store.add((ID, 'demo:illustration', 'Demo', '2026-12-17', '2026-12-17'))
    demo = BackupManager(settings, store, media_root=directory)
    archive = demo.create(include_media=False)
    assert demo.inspect(archive['path'])['scope'] == 'demo'
    with pytest.raises(BackupError, match='same journal type'):
        real.restore(archive['path'], confirmed=True)
    assert real.store.visits() == []


@pytest.mark.parametrize('name', ['../escape.txt', '/absolute.txt', 'clips/../../escape.mp4', 'scripts/evil.py', 'clips\\bad.mp4'])
def test_unsafe_zip_members_are_rejected_before_any_restore(tmp_path, name):
    settings, store, manager = journal(tmp_path / 'source')
    populate(settings, store)
    archive = manager.create()
    bad = rewrite(archive['path'], tmp_path / 'bad.zip', extra={name: b'bad'})
    with pytest.raises(BackupError, match='unsafe|unsupported'):
        manager.inspect(bad)


def test_checksum_failure_and_compression_bomb_are_rejected(tmp_path):
    settings, store, manager = journal(tmp_path / 'source')
    populate(settings, store)
    archive = manager.create()
    bad = tmp_path / 'corrupt.zip'
    with zipfile.ZipFile(archive['path']) as source, zipfile.ZipFile(bad, 'w') as target:
        for info in source.infolist():
            target.writestr(info.filename, b'wrong bytes' if info.filename.startswith('clips/') else source.read(info))
    with pytest.raises(BackupError, match='metadata|checksum'):
        manager.inspect(bad)
    bomb = tmp_path / 'bomb.zip'
    with zipfile.ZipFile(bomb, 'w', compression=zipfile.ZIP_DEFLATED) as target:
        target.writestr('manifest.json', b'0' * 1024 ** 2)
    with pytest.raises(BackupError, match='compression'):
        manager.inspect(bomb)


def test_archive_database_views_are_not_queried_as_journal_tables(tmp_path):
    settings, store, manager = journal(tmp_path / 'source')
    populate(settings, store)
    archive = manager.create()
    database = tmp_path / 'evil.sqlite3'
    with sqlite3.connect(database) as db:
        db.execute("CREATE VIEW visits AS SELECT load_extension('evil') AS id")
    bad = rewrite(archive['path'], tmp_path / 'view.zip', updates={'database.sqlite3': database.read_bytes()})
    with pytest.raises(BackupError, match='unsupported table'):
        manager.inspect(bad)


def test_imported_trigger_ddl_is_never_installed(tmp_path):
    settings, store, manager = journal(tmp_path / 'source')
    populate(settings, store)
    # A trigger stored in the source file must not execute during validation or
    # be copied into the live database. Only rows are merged.
    store.execute("CREATE TRIGGER evil_backup_trigger AFTER INSERT ON visits BEGIN SELECT load_extension('evil'); END")
    archive = manager.create(include_media=False)
    _, target_store, target = journal(tmp_path / 'target')
    assert target.restore(archive['path'], confirmed=True)['visits'] == 1
    assert target_store.rows("SELECT name FROM sqlite_master WHERE name='evil_backup_trigger'") == []


def test_missing_media_is_visible_in_preview(tmp_path):
    settings, store, manager = journal(tmp_path / 'source')
    store.add((ID, 'clip', 'Feeder', '2026-12-17', '2026-12-17'))
    archive = manager.create()
    preview = manager.inspect(archive['path'])
    assert preview['missing_media']['clips'] == 1
    assert any('already missing' in message for message in preview['warnings'])


@pytest.mark.parametrize(('table', 'column', 'payload'), [
    ('visits', 'predictions', '[1]'),
    ('visits', 'predictions', '[{"species":17,"confidence":0.9}]'),
    ('visits', 'predictions', '[{"species":"Jay","confidence":"high"}]'),
    ('visits', 'evidence', '{"frames":[1]}'),
    ('visits', 'evidence', '{"frames":[{"species":"Jay","confidence":null}]}'),
    ('visits', 'evidence', '{"frame_count":"two"}'),
    ('audio_jobs', 'detections', '[1]'),
    ('audio_jobs', 'detections', '[{"species":"Jay","confidence":0.9,"scientific_name":[]}]'),
    ('audio_jobs', 'detections', '[{"species":"Jay","confidence":0.9,"start_seconds":"now"}]'),
    ('audio_jobs', 'evidence', '{"species":[]}'),
    ('audio_jobs', 'evidence', '{"species":{"Jay":1}}'),
    ('audio_jobs', 'evidence', '{"species":{"Jay":{"support":"two"}}}'),
    ('audio_jobs', 'evidence', '{"species":{"Jay":{"windows":[1]}}}'),
    ('audio_jobs', 'evidence', '{"species":{"Jay":{"windows":[{"confidence":0.9}]}}}'),
    ('audio_jobs', 'evidence', '{"species":{"Jay":{"windows":[{"start_seconds":[],"confidence":0.9}]}}}'),
    ('audio_jobs', 'evidence', '{"species":{"Jay":{"max_confidence":1e309}}}'),
])
def test_nested_model_payload_is_validated_before_restore(tmp_path, table, column, payload):
    settings, store, manager = journal(tmp_path / 'source')
    populate(settings, store)
    store.execute(f'UPDATE {table} SET {column}=?', (payload,))
    backup = manager.create(include_media=False)
    _, target_store, target = journal(tmp_path / 'target')
    for action in (lambda: target.inspect(backup['path']),
                   lambda: target.restore(backup['path'], confirmed=True)):
        with pytest.raises(BackupError, match='model evidence|invalid JSON'):
            action()
    assert target_store.visits() == []


def test_valid_nested_evidence_round_trip_can_be_identified(tmp_path):
    from bird.identification import identify

    settings, store, manager = journal(tmp_path / 'source')
    populate(settings, store)
    frames = [{'species': 'Blue Jay', 'confidence': .95}] * 2
    store.execute('UPDATE visits SET predictions=?,evidence=?',
                  (json.dumps(frames), json.dumps({'version': 1, 'kind': 'visual', 'frame_count': 2, 'frames': frames})))
    audio = {'version': 1, 'kind': 'audio', 'analyzed_windows': 2,
             'species': {'Eurasian Magpie': {'support': 2, 'max_confidence': .97,
                         'windows': [{'start_seconds': 0, 'confidence': .96}, {'start_seconds': 3, 'confidence': .97}]}}}
    store.execute('UPDATE audio_jobs SET evidence=?', (json.dumps(audio),))
    backup = manager.create(include_media=False)
    _, target_store, target = journal(tmp_path / 'target')
    target.restore(backup['path'], confirmed=True)
    visit = target_store.visits()[0]
    assert identify(visit)['name'] == 'A saved name'
    assert visit['evidence']['frames'] == frames
    assert visit['audio']['evidence'] == audio


@pytest.mark.parametrize('correction', ['My newer correction', None])
def test_incoming_label_cannot_rename_preexisting_visit(tmp_path, correction):
    from bird.identification import identify

    settings, store, manager = journal(tmp_path / 'source')
    populate(settings, store)
    backup = manager.create(include_media=False)
    _, target_store, target = journal(tmp_path / 'target')
    target_store.add((ID, 'camera clip', 'Feeder', '2026-12-17', '2026-12-17'))
    target_store.execute('UPDATE visits SET correction=? WHERE id=?', (correction, ID))
    result = target.restore(backup['path'], confirmed=True)
    assert result['clip_labels'] == 0
    assert target_store.rows('SELECT * FROM clip_labels') == []
    visit = target_store.visits()[0]
    assert visit['correction'] == correction
    assert identify(visit)['name'] == (correction or 'Eurasian Magpie')
