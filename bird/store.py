import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from .identification import identify, is_wildlife


class Store:
    def __init__(self, path: Path):
        self.path = path
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS visits (
                    id TEXT PRIMARY KEY, source TEXT NOT NULL, camera TEXT NOT NULL,
                    seen_at TEXT NOT NULL, imported_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued', species TEXT,
                    confidence REAL, predictions TEXT NOT NULL DEFAULT '[]',
                    correction TEXT, reviewed INTEGER NOT NULL DEFAULT 0,
                    error TEXT, duration REAL, thumb INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS visits_seen ON visits(seen_at DESC);
                CREATE TABLE IF NOT EXISTS imports (source TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS clip_labels (visit_id TEXT PRIMARY KEY REFERENCES visits(id), species TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS field_guide (
                    species TEXT PRIMARY KEY, note TEXT NOT NULL, favorite INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audio_jobs (
                    visit_id TEXT PRIMARY KEY REFERENCES visits(id),
                    status TEXT NOT NULL DEFAULT 'queued', next_window INTEGER NOT NULL DEFAULT 0,
                    duration REAL, analyzed_seconds REAL NOT NULL DEFAULT 0,
                    detections TEXT NOT NULL DEFAULT '[]', error TEXT,
                    model TEXT NOT NULL DEFAULT 'BirdNET 2.4 FP16',
                    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
                );
                CREATE INDEX IF NOT EXISTS audio_status ON audio_jobs(status);
                CREATE TABLE IF NOT EXISTS journal_meta (id INTEGER PRIMARY KEY CHECK(id=1),revision INTEGER NOT NULL DEFAULT 0);
                INSERT OR IGNORE INTO journal_meta(id,revision) VALUES (1,0);
            """)
            for table, column, declaration in (
                ('visits', 'favorite', 'INTEGER NOT NULL DEFAULT 0'),
                ('visits', 'dismissed', 'INTEGER NOT NULL DEFAULT 0'),
                ('visits', 'media_pruned', 'INTEGER NOT NULL DEFAULT 0'),
                ('visits', 'evidence', "TEXT NOT NULL DEFAULT '{}'"),
                ('audio_jobs', 'evidence', "TEXT NOT NULL DEFAULT '{}'"),
            ):
                columns = {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
                if column not in columns:
                    db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {declaration}')
            for table in ('visits', 'audio_jobs', 'clip_labels'):
                for operation in ('INSERT', 'UPDATE', 'DELETE'):
                    db.execute(f'''CREATE TRIGGER IF NOT EXISTS revision_{table}_{operation.lower()}
                        AFTER {operation} ON {table} BEGIN UPDATE journal_meta SET revision=revision+1 WHERE id=1; END''')
            db.execute("UPDATE visits SET status='queued' WHERE status='processing'")
            db.execute("UPDATE audio_jobs SET status='queued' WHERE status='processing'")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def rows(self, sql, args=()):
        with self.connect() as db:
            return [dict(row) for row in db.execute(sql, args)]

    def execute(self, sql, args=()):
        with self.connect() as db:
            return db.execute(sql, args).rowcount

    def known(self, source):
        return bool(self.rows("SELECT source FROM imports WHERE source=?", (source,)))

    def mark_import(self, source):
        self.execute("INSERT OR IGNORE INTO imports VALUES (?)", (source,))

    def add(self, visit):
        with self.connect() as db:
            db.execute("""INSERT OR IGNORE INTO visits
                (id,source,camera,seen_at,imported_at) VALUES (?,?,?,?,?)""", visit)

    def visits(self, limit=200, visual_threshold=.65, audio_threshold=.8):
        rows = self.rows("SELECT * FROM visits ORDER BY seen_at DESC LIMIT ?", (limit,))
        return self.serialize(rows, visual_threshold, audio_threshold)

    def revision(self):
        return self.rows('SELECT revision FROM journal_meta WHERE id=1')[0]['revision']

    def serialize(self, rows, visual_threshold=.65, audio_threshold=.8):
        if not rows:
            return []
        rows = [dict(row) for row in rows]
        for row in rows:
            row["demo"] = row["source"].startswith("demo:")
            row["audio_reference"] = row["source"] == "demo:birdnet-reference"
            row["predictions"] = json.loads(row["predictions"])
            row['evidence'] = json.loads(row.get('evidence') or '{}')
            row['favorite'] = bool(row.get('favorite', 0))
            row["display_species"] = row["correction"] or row["species"] or ("No bird identified" if row["status"] == "no_bird" else "Unidentified visitor")
            if row["audio_reference"]:
                row["display_species"] = "Birdsong listening test"
            row["clip_url"] = None if row["media_pruned"] else f"/media/{row['id']}/clip"
            row["thumb_url"] = f"/media/{row['id']}/thumb" if row["thumb"] else None
        placeholders = ','.join('?' for _ in rows)
        identities = tuple(row['id'] for row in rows)
        audio = {row["visit_id"]: row for row in self.rows(f"SELECT * FROM audio_jobs WHERE visit_id IN ({placeholders})", identities)}
        overrides = {row['visit_id']: row['species'] for row in self.rows(f'SELECT * FROM clip_labels WHERE visit_id IN ({placeholders})', identities)}
        for row in rows:
            job = audio.get(row["id"])
            if job:
                job["detections"] = json.loads(job["detections"])
                job['evidence'] = json.loads(job.get('evidence') or '{}')
            row["audio"] = job
            row['name_override'] = overrides.get(row['id'])
            row['identification'] = identify(row, visual_threshold, audio_threshold)
            row['display_species'] = row['identification']['name']
            row['wildlife'] = is_wildlife(row['display_species'])
        return rows

    def summary(self, start, visual_threshold, audio_threshold):
        return self.rows("""SELECT COUNT(*) AS total,
            SUM(CASE WHEN v.seen_at>=? THEN 1 ELSE 0 END) AS today,
            SUM(CASE WHEN n.species IS NOT NULL OR v.correction IS NOT NULL OR v.status='no_bird'
                OR (COALESCE(v.species,json_extract(v.predictions,'$[0].species')) IS NOT NULL AND v.confidence>=?
                    AND lower(COALESCE(v.species,json_extract(v.predictions,'$[0].species'))) NOT IN ('background','unknown','__background__'))
                OR EXISTS (SELECT 1 FROM json_each(COALESCE(a.detections,'[]')) d
                    WHERE json_extract(d.value,'$.confidence')>=?)
                THEN 0 ELSE 1 END) AS review
            FROM visits v LEFT JOIN audio_jobs a ON a.visit_id=v.id
            LEFT JOIN clip_labels n ON n.visit_id=v.id""", (start, visual_threshold, audio_threshold))[0]

    def enqueue_audio(self, identity, limit=100, retry=False):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT status FROM audio_jobs WHERE visit_id=?", (identity,)).fetchone()
            if current and (not retry or current[0] in {"queued", "processing"}):
                return False
            pending = db.execute("SELECT COUNT(*) FROM audio_jobs WHERE status IN ('queued','processing')").fetchone()[0]
            if pending >= limit:
                if not current:
                    db.execute("INSERT INTO audio_jobs(visit_id,status) VALUES (?,'queue_full')", (identity,))
                return False
            db.execute("""INSERT INTO audio_jobs(visit_id) VALUES (?) ON CONFLICT(visit_id) DO UPDATE SET
                status='queued',next_window=0,duration=NULL,analyzed_seconds=0,detections='[]',evidence='{}',error=NULL,
                updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now')""", (identity,))
            return True
