"""Portable journal backups and validated, non-destructive merge restoration.

Only data from known tables is read. Archive DDL, triggers, credentials, USB images,
and executable files are never installed or executed during restore.
"""
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import uuid
import zipfile
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

FORMAT = 'blinkpi-bird-journal'
VERSION = 1
MAX_TOTAL = 8 * 1024 ** 3
MAX_DATABASE = 256 * 1024 ** 2
MAX_MEMBERS = 100_000
MAX_MANIFEST = 16 * 1024 ** 2
MAX_RATIO = 200
CHUNK = 1024 * 1024
IDENTITY = re.compile(r'^[0-9a-f]{64}$')
BACKUP_ID = re.compile(r'^\d{8}T\d{12}Z-[0-9a-f]{12}$')
MEMBER = re.compile(r'^(?:database\.sqlite3|settings\.json|clips/[0-9a-f]{64}\.mp4|thumbs/[0-9a-f]{64}\.jpg|receipts/[0-9a-f]{64}\.json)$')
TABLES = {
    'visits': ('id', 'source', 'camera', 'seen_at', 'imported_at', 'status', 'species', 'confidence',
               'predictions', 'correction', 'reviewed', 'error', 'duration', 'thumb', 'evidence', 'favorite',
               'dismissed', 'media_pruned'),
    'audio_jobs': ('visit_id', 'status', 'next_window', 'duration', 'analyzed_seconds', 'detections',
                   'error', 'model', 'updated_at', 'evidence'),
    'clip_labels': ('visit_id', 'species'),
    'field_guide': ('species', 'note', 'favorite'),
    'imports': ('source',),
}
REQUIRED = {
    'visits': {'id', 'source', 'camera', 'seen_at', 'imported_at', 'status', 'predictions'},
    'audio_jobs': {'visit_id', 'status', 'detections'},
    'clip_labels': {'visit_id', 'species'},
    'field_guide': {'species', 'note', 'favorite'},
    'imports': {'source'},
}
SAFE_SETTINGS = {
    'name', 'confidence_threshold', 'crop', 'camera_profiles', 'storage_budget_gb',
    'audio_confidence_threshold', 'audio_max_seconds',
    'audio_queue_limit', 'audio_max_cpu_percent', 'audio_min_free_mb', 'audio_max_temperature',
}


class BackupError(ValueError):
    pass


def _json(data):
    def finite_float(value):
        parsed = float(value)
        if not math.isfinite(parsed):
            raise ValueError(value)
        return parsed
    try:
        return json.loads(data, parse_float=finite_float,
                          parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
    except (ValueError, UnicodeError, TypeError, RecursionError) as exc:
        raise BackupError('Backup contains invalid JSON') from exc


def _model_payload(key, value):
    """Check nested values consumed by identification, playback, and resumed jobs."""
    def invalid():
        raise BackupError('Backup contains invalid model evidence')

    def number(value, maximum=1000):
        return type(value) in (int, float) and math.isfinite(value) and 0 <= value <= maximum

    def prediction(item):
        if not isinstance(item, dict) or not isinstance(item.get('species'), str) or not number(item.get('confidence'), 1):
            invalid()
        if 'scientific_name' in item and not isinstance(item['scientific_name'], str):
            invalid()
        for field in ('start_seconds', 'end_seconds'):
            if field in item and not number(item[field]):
                invalid()

    if key != 'evidence':
        if not isinstance(value, list):
            invalid()
        for item in value:
            prediction(item)
        return
    if not isinstance(value, dict):
        invalid()
    for field in ('version', 'frame_count', 'analyzed_windows'):
        if field in value and (type(value[field]) is not int or not 0 <= value[field] <= 1000):
            invalid()
    if 'kind' in value and not isinstance(value['kind'], str):
        invalid()
    if 'frames' in value:
        if not isinstance(value['frames'], list):
            invalid()
        for frame in value['frames']:
            prediction(frame)
    if 'species' in value:
        if not isinstance(value['species'], dict):
            invalid()
        for record in value['species'].values():
            if not isinstance(record, dict):
                invalid()
            if 'support' in record and (type(record['support']) is not int or not 0 <= record['support'] <= 1000):
                invalid()
            if 'max_confidence' in record and not number(record['max_confidence'], 1):
                invalid()
            if 'windows' in record:
                if not isinstance(record['windows'], list):
                    invalid()
                for window in record['windows']:
                    if not isinstance(window, dict) or not number(window.get('start_seconds')) or not number(window.get('confidence'), 1):
                        invalid()


def _digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(CHUNK), b''):
            result.update(chunk)
    return result.hexdigest()


def _regular(path):
    return path.is_file() and not path.is_symlink() and path.resolve() == path.absolute()


class BackupManager:
    def __init__(self, settings, store, media_root=None):
        self.settings, self.store = settings, store
        self.media_root = Path(media_root or settings.data).resolve()
        self.directory = settings.data / 'backups'
        self.directory.mkdir(parents=True, exist_ok=True)
        if self.directory.resolve() != self.directory.absolute():
            raise BackupError('Backup directory must not contain symlinks')
        self.scope = 'demo' if self.media_root == settings.data / 'demo' else 'real'
        self.lock = threading.RLock()

    def resolve(self, identity):
        if not BACKUP_ID.fullmatch(identity):
            raise BackupError('Invalid backup identifier')
        path = self.directory / f'{identity}.zip'
        if not _regular(path):
            raise BackupError('Backup not found')
        return path

    def create(self, include_media=True):
        with self.lock, tempfile.TemporaryDirectory(prefix='.create-', dir=self.directory) as temporary:
            staging = Path(temporary)
            database = staging / 'database.sqlite3'
            with self.store.connect() as source:
                target = sqlite3.connect(database)
                try:
                    source.backup(target)
                finally:
                    target.close()
            if database.stat().st_size > MAX_DATABASE:
                raise BackupError('Journal database exceeds the 256 MB backup limit')
            settings = {key: value for key, value in asdict(self.settings.config).items() if key in SAFE_SETTINGS}
            (staging / 'settings.json').write_text(json.dumps(settings, indent=2), encoding='utf-8')
            identity = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '-' + uuid.uuid4().hex[:12]
            final = self.directory / f'{identity}.zip'
            partial = staging / 'backup.partial'
            entries = {}
            missing = {'clips': 0, 'thumbs': 0}
            total = 0
            counts = {}
            def add(archive, path, name):
                nonlocal total
                if not MEMBER.fullmatch(name):
                    raise BackupError('Unsupported backup member name')
                if not _regular(path):
                    raise BackupError(f'Cannot back up a non-regular file: {name}')
                size = path.stat().st_size
                total += size
                if total > MAX_TOTAL or len(entries) >= MAX_MEMBERS - 1:
                    raise BackupError('Backup exceeds the 8 GB or file-count limit')
                if shutil.disk_usage(self.directory).free < size + 32 * CHUNK:
                    raise BackupError('Not enough free space to finish the backup')
                digest = hashlib.sha256()
                copied = 0
                with path.open('rb') as source, archive.open(name, 'w', force_zip64=True) as output:
                    for chunk in iter(lambda: source.read(CHUNK), b''):
                        output.write(chunk)
                        digest.update(chunk)
                        copied += len(chunk)
                if copied != size:
                    raise BackupError(f'A file changed during backup: {name}')
                entries[name] = {'size': copied, 'sha256': digest.hexdigest()}
            with zipfile.ZipFile(partial, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                add(archive, database, 'database.sqlite3')
                add(archive, staging / 'settings.json', 'settings.json')
                with self._database(database) as snapshot:
                    tables = self._schema(snapshot)
                    for table in tables:
                        counts[table] = snapshot.execute(f'SELECT COUNT(*) FROM "{table}" NOT INDEXED').fetchone()[0]
                    if include_media:
                        pruned = ',media_pruned' if 'media_pruned' in tables['visits'] else ',0 AS media_pruned'
                        for row in snapshot.execute(f'SELECT id,thumb{pruned} FROM visits NOT INDEXED'):
                            clip_id = row['id']
                            if not isinstance(clip_id, str) or not IDENTITY.fullmatch(clip_id):
                                raise BackupError('Journal contains an invalid visit identifier')
                            for kind, suffix in (('clips', '.mp4'), ('thumbs', '.jpg')):
                                if kind == 'clips' and row['media_pruned']:
                                    continue
                                path = self.media_root / kind / f'{clip_id}{suffix}'
                                if path.exists():
                                    add(archive, path, f'{kind}/{clip_id}{suffix}')
                                elif kind == 'clips' or row['thumb']:
                                    missing[kind] += 1
                            receipt = self.media_root / 'capture/receipts' / f'{clip_id}.json'
                            if receipt.exists():
                                add(archive, receipt, f'receipts/{clip_id}.json')
                manifest = {'format': FORMAT, 'version': VERSION, 'id': identity,
                            'created_at': datetime.now(timezone.utc).isoformat(),
                            'scope': self.scope,
                            'include_media': bool(include_media), 'counts': counts, 'missing_media': missing,
                            'entries': entries}
                archive.writestr('manifest.json', json.dumps(manifest, indent=2))
            os.replace(partial, final)
            return self._metadata(final, manifest) | {'path': str(final)}

    def list(self):
        result = []
        for path in sorted(self.directory.glob('*.zip'), reverse=True):
            if not BACKUP_ID.fullmatch(path.stem) or not _regular(path):
                continue
            try:
                with zipfile.ZipFile(path) as archive:
                    member = archive.getinfo('manifest.json')
                    if member.file_size > MAX_MANIFEST:
                        continue
                    manifest = _json(archive.read(member))
                if manifest.get('format') == FORMAT and manifest.get('version') == VERSION:
                    result.append(self._metadata(path, manifest))
            except (BackupError, OSError, KeyError, zipfile.BadZipFile):
                continue
        return result

    def _metadata(self, path, manifest):
        return {key: manifest.get(key) for key in ('id', 'created_at', 'scope', 'version', 'include_media', 'counts', 'missing_media')} | {
            'filename': path.name, 'bytes': path.stat().st_size}

    @contextmanager
    def _database(self, path):
        connection = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute('PRAGMA trusted_schema=OFF')
            connection.execute('PRAGMA query_only=ON')
            yield connection
        except sqlite3.DatabaseError as exc:
            raise BackupError('Backup database is invalid or unsupported') from exc
        finally:
            connection.close()

    def _schema(self, source):
        objects = {row['name']: row for row in source.execute('SELECT name,type,sql FROM sqlite_master')}
        if 'visits' not in objects:
            raise BackupError('Backup is missing the visits table')
        available = {}
        for table, allowed in TABLES.items():
            if table not in objects:
                continue
            definition = objects[table]
            sql = definition['sql'] or ''
            if definition['type'] != 'table' or not re.match(r'^CREATE\s+TABLE\b', sql, re.I) or re.search(r'\bCHECK\s*\(', sql, re.I):
                raise BackupError('Backup contains an unsupported table definition')
            fields = source.execute(f'PRAGMA table_xinfo("{table}")').fetchall()
            if any(row['hidden'] for row in fields):
                raise BackupError('Generated database columns are not supported')
            columns = [row['name'] for row in fields]
            if not REQUIRED[table] <= set(columns):
                raise BackupError(f'Backup table {table} is missing required fields')
            # Ignore unknown additive columns, tables, indexes, and triggers. Never execute their DDL.
            available[table] = [name for name in allowed if name in columns]
            check = source.execute(f'PRAGMA quick_check("{table}")').fetchall()
            if not check or any(row[0] != 'ok' for row in check):
                raise BackupError('Backup database integrity check failed')
        return available

    def _validate_row(self, table, row):
        data = dict(row)
        if table == 'field_guide':
            if (not isinstance(data.get('species'), str) or not 1 <= len(data['species']) <= 720
                    or not isinstance(data.get('note'), str) or len(data['note']) > 4000):
                raise BackupError('Invalid field guide entry')
        for key in REQUIRED[table]:
            if key in data and data[key] is None:
                raise BackupError('Backup contains a missing required journal value')
        for key, value in data.items():
            if isinstance(value, str) and len(value) > CHUNK:
                raise BackupError('Backup contains an oversized journal value')
            if isinstance(value, float) and not math.isfinite(value):
                raise BackupError('Backup contains a non-finite number')
            if key in {'id', 'visit_id'} and (not isinstance(value, str) or not IDENTITY.fullmatch(value)):
                raise BackupError('Backup contains an invalid visit identifier')
            if key in {'predictions', 'detections', 'evidence'} and value is not None:
                _model_payload(key, _json(value))
            if key == 'confidence' and value is not None and (not isinstance(value, (int, float)) or not 0 <= value <= 1):
                raise BackupError('Backup contains an invalid confidence score')
            if key in {'duration', 'analyzed_seconds', 'next_window'} and value is not None and (not isinstance(value, (int, float)) or not 0 <= value <= 1000):
                raise BackupError('Backup contains an invalid duration or progress value')
            if key in {'favorite', 'reviewed', 'thumb', 'dismissed', 'media_pruned'} and value not in {None, 0, 1}:
                raise BackupError('Backup contains an invalid flag')
        if table in {'visits', 'audio_jobs'} and data.get('status') == 'processing':
            data['status'] = 'queued'
        return data

    @contextmanager
    def _validated(self, path):
        path = Path(path).resolve()
        if not path.is_file() or path.stat().st_size > MAX_TOTAL + MAX_MANIFEST:
            raise BackupError('Backup file is missing or exceeds the 8 GB limit')
        with tempfile.TemporaryDirectory(prefix='.validate-', dir=self.directory) as temporary:
            staging = Path(temporary)
            try:
                archive = zipfile.ZipFile(path)
            except (OSError, zipfile.BadZipFile) as exc:
                raise BackupError('Choose a valid journal ZIP backup') from exc
            with archive:
                infos = archive.infolist()
                if len(infos) > MAX_MEMBERS or sum(info.file_size for info in infos) > MAX_TOTAL + MAX_MANIFEST:
                    raise BackupError('Backup exceeds the expanded-size or file-count limit')
                names = [info.filename for info in infos]
                if len(names) != len(set(names)) or names.count('manifest.json') != 1:
                    raise BackupError('Backup contains duplicate files or no manifest')
                for info in infos:
                    name = info.filename
                    mode = info.external_attr >> 16
                    if info.flag_bits & 1 or stat.S_ISLNK(mode) or info.is_dir():
                        raise BackupError('Encrypted files, links, and directories are not supported')
                    if name != 'manifest.json' and not MEMBER.fullmatch(name):
                        raise BackupError('Backup contains an unsupported or unsafe file path')
                    if PurePosixPath(name).is_absolute() or '\\' in name or '..' in PurePosixPath(name).parts:
                        raise BackupError('Backup contains an unsafe path')
                    if info.file_size / max(1, info.compress_size) > MAX_RATIO:
                        raise BackupError('Backup has an unsafe compression ratio')
                    if info.file_size > (MAX_DATABASE if name == 'database.sqlite3' else MAX_MANIFEST if name == 'manifest.json' else 200 * CHUNK if name.startswith('clips/') else 16 * CHUNK):
                        raise BackupError('A backup file exceeds its permitted size')
                manifest_info = archive.getinfo('manifest.json')
                raw_manifest = archive.read(manifest_info)
                manifest = _json(raw_manifest)
                if not isinstance(manifest, dict) or manifest.get('format') != FORMAT or manifest.get('version') != VERSION:
                    raise BackupError('Unsupported backup format or version')
                if manifest.get('scope') not in {'real', 'demo'} or not isinstance(manifest.get('include_media'), bool):
                    raise BackupError('Backup scope or media declaration is invalid')
                if not isinstance(manifest.get('id'), str) or not BACKUP_ID.fullmatch(manifest['id']):
                    raise BackupError('Backup identifier is invalid')
                missing = manifest.get('missing_media', {})
                if not isinstance(missing, dict) or any(key not in {'clips', 'thumbs'} or not isinstance(value, int) or value < 0 for key, value in missing.items()):
                    raise BackupError('Backup missing-media declaration is invalid')
                entries = manifest.get('entries')
                if not isinstance(entries, dict) or set(entries) != set(names) - {'manifest.json'} or 'database.sqlite3' not in entries:
                    raise BackupError('Backup manifest does not match its files')
                for name, expected in entries.items():
                    if not isinstance(expected, dict) or expected.get('size') != archive.getinfo(name).file_size or not re.fullmatch(r'[0-9a-f]{64}', str(expected.get('sha256'))):
                        raise BackupError('Backup manifest contains invalid file metadata')
                    digest = hashlib.sha256()
                    output = (staging / name).open('wb') if name in {'database.sqlite3', 'settings.json'} else None
                    try:
                        with archive.open(name) as stream:
                            for chunk in iter(lambda: stream.read(CHUNK), b''):
                                digest.update(chunk)
                                if output:
                                    output.write(chunk)
                    finally:
                        if output:
                            output.close()
                    if digest.hexdigest() != expected['sha256']:
                        raise BackupError(f'Backup checksum failed: {name}')
                    if name.startswith('receipts/'):
                        if archive.getinfo(name).file_size > 1024:
                            raise BackupError('Backup receipt is too large')
                        receipt = _json(archive.read(name))
                        if not isinstance(receipt, dict) or receipt.get('id') != PurePosixPath(name).stem:
                            raise BackupError('Backup receipt does not match its clip')
                settings = {}
                if 'settings.json' in entries:
                    settings = _json((staging / 'settings.json').read_text(encoding='utf-8'))
                    if not isinstance(settings, dict):
                        raise BackupError('Backup settings are invalid')
                    settings = {key: value for key, value in settings.items() if key in SAFE_SETTINGS}
                with self._database(staging / 'database.sqlite3') as source:
                    schema = self._schema(source)
                    counts = {}
                    for table, columns in schema.items():
                        counts[table] = 0
                        fields = ','.join(f'"{field}"' for field in columns)
                        for row in source.execute(f'SELECT {fields} FROM "{table}" NOT INDEXED'):
                            self._validate_row(table, row)
                            counts[table] += 1
                    preview = self._metadata(path, manifest) | {'counts': counts, 'settings': settings,
                        'media_files': sum(name.startswith(('clips/', 'thumbs/')) for name in entries),
                        'fingerprint': hashlib.sha256(raw_manifest).hexdigest(),
                        'warnings': ['Settings are exported for reference; restore never changes capture settings or credentials.']}
                    if not manifest.get('include_media'):
                        preview['warnings'].append('Database-only backup: videos and thumbnails are not included.')
                    if any((manifest.get('missing_media') or {}).values()):
                        preview['warnings'].append('Some source media was already missing when this backup was created.')
                    yield archive, source, schema, preview

    def inspect(self, path):
        with self.lock, self._validated(path) as (_, _, _, preview):
            return preview

    def restore(self, path, confirmed=False, expected_fingerprint=None):
        if confirmed is not True:
            raise BackupError('Preview the backup and explicitly confirm restoration first')
        with self.lock, self._validated(path) as (archive, source, schema, preview):
            if preview['scope'] != self.scope:
                raise BackupError('Demo and real-journal backups must be restored into the same journal type')
            if expected_fingerprint is not None and preview['fingerprint'] != expected_fingerprint:
                raise BackupError('The backup changed after review; preview it again')
            needed = sum(info.file_size for info in archive.infolist() if info.filename.startswith(('clips/', 'thumbs/', 'receipts/')))
            if shutil.disk_usage(self.media_root).free < needed + 32 * CHUNK:
                raise BackupError('Not enough free disk space to restore this backup')
            counts = {'visits': 0, 'audio_jobs': 0, 'clip_labels': 0, 'field_guide': 0, 'media_restored': 0, 'media_kept': 0, 'media_conflicts': 0}
            # Validate all content before the transaction or media publication begins.
            with self.store.connect() as target:
                target.execute('BEGIN IMMEDIATE')
                target.execute('CREATE TEMP TABLE restore_new_visits(id TEXT PRIMARY KEY)')
                restore_tables = ('visits', 'audio_jobs', 'clip_labels', 'field_guide')
                target_columns = {table: {row['name'] for row in target.execute(f'PRAGMA table_info("{table}")')} for table in restore_tables}
                for table in restore_tables:
                    if table not in schema:
                        continue
                    columns = [column for column in schema[table] if column in target_columns[table]]
                    fields = ','.join(f'"{column}"' for column in columns)
                    placeholders = ','.join('?' for _ in columns)
                    for row in source.execute(f'SELECT {fields} FROM "{table}" NOT INDEXED'):
                        values = self._validate_row(table, row)
                        if table in {'audio_jobs', 'clip_labels'} and not target.execute('SELECT 1 FROM visits WHERE id=?', (values['visit_id'],)).fetchone():
                            continue
                        # Labels have precedence over visits.correction. Only restore them
                        # for newly merged visits, preserving every existing naming choice.
                        if table == 'clip_labels' and not target.execute('SELECT 1 FROM restore_new_visits WHERE id=?', (values['visit_id'],)).fetchone():
                            continue
                        cursor = target.execute(f'INSERT OR IGNORE INTO "{table}" ({fields}) VALUES ({placeholders})', [values[column] for column in columns])
                        counts[table] += cursor.rowcount
                        if table == 'visits' and cursor.rowcount:
                            target.execute('INSERT INTO restore_new_visits VALUES (?)', (values['id'],))
                for info in archive.infolist():
                    name = info.filename
                    if not name.startswith(('clips/', 'thumbs/', 'receipts/')):
                        continue
                    relative = PurePosixPath(name)
                    identity = relative.stem
                    visit = target.execute('SELECT media_pruned FROM visits WHERE id=?', (identity,)).fetchone()
                    if not visit:
                        continue
                    destination = self.media_root / ('capture/receipts' if relative.parts[0] == 'receipts' else relative.parts[0]) / relative.name
                    if destination.parent.resolve() != destination.parent.absolute():
                        raise BackupError('Restore destination contains a symlink')
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    if destination.resolve() != destination.absolute():
                        raise BackupError('Restore destination contains a symlink')
                    if destination.exists():
                        counts['media_kept'] += 1
                        if not _regular(destination) or _digest(destination) != preview_entry(archive, name):
                            counts['media_conflicts'] += 1
                        elif relative.parts[0] == 'clips' and visit['media_pruned']:
                            target.execute('UPDATE visits SET media_pruned=0 WHERE id=?', (identity,))
                        continue
                    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.partial', delete=False) as temp:
                        staged = Path(temp.name)
                    try:
                        with archive.open(info) as stream, staged.open('wb') as output:
                            shutil.copyfileobj(stream, output, length=CHUNK)
                        # The app holds its activity lock during restore. Do not replace an
                        # independently-created destination even if an external writer races.
                        if destination.exists():
                            counts['media_kept'] += 1
                        else:
                            os.link(staged, destination)
                            counts['media_restored'] += 1
                            if relative.parts[0] == 'clips' and visit['media_pruned']:
                                target.execute('UPDATE visits SET media_pruned=0 WHERE id=?', (identity,))
                    finally:
                        staged.unlink(missing_ok=True)
            return counts | {'restored': True, 'settings_restored': False, 'warnings': preview['warnings']}


def preview_entry(archive, name):
    """Retrieve a checksum from the already-validated manifest without loading media."""
    return _json(archive.read('manifest.json'))['entries'][name]['sha256']
