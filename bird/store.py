import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from .identification import identify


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
                CREATE TABLE IF NOT EXISTS audio_jobs (
                    visit_id TEXT PRIMARY KEY REFERENCES visits(id),
                    status TEXT NOT NULL DEFAULT 'queued', next_window INTEGER NOT NULL DEFAULT 0,
                    duration REAL, analyzed_seconds REAL NOT NULL DEFAULT 0,
                    detections TEXT NOT NULL DEFAULT '[]', error TEXT,
                    model TEXT NOT NULL DEFAULT 'BirdNET 2.4 FP16',
                    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
                );
                CREATE INDEX IF NOT EXISTS audio_status ON audio_jobs(status);
            """)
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
        for row in rows:
            row["demo"] = row["source"].startswith("demo:")
            row["audio_reference"] = row["source"] == "demo:birdnet-reference"
            row["predictions"] = json.loads(row["predictions"])
            row["display_species"] = row["correction"] or row["species"] or ("No bird identified" if row["status"] == "no_bird" else "Unidentified visitor")
            if row["audio_reference"]:
                row["display_species"] = "Birdsong listening test"
            row["clip_url"] = f"/media/{row['id']}/clip"
            row["thumb_url"] = f"/media/{row['id']}/thumb" if row["thumb"] else None
        audio = {row["visit_id"]: row for row in self.rows("SELECT * FROM audio_jobs WHERE visit_id IN (SELECT id FROM visits ORDER BY seen_at DESC LIMIT ?)", (limit,))}
        overrides = {row['visit_id']: row['species'] for row in self.rows('SELECT * FROM clip_labels')}
        for row in rows:
            job = audio.get(row["id"])
            if job:
                job["detections"] = json.loads(job["detections"])
            row["audio"] = job
            row['name_override'] = overrides.get(row['id'])
            row['identification'] = identify(row, visual_threshold, audio_threshold)
            row['display_species'] = row['identification']['name']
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
                status='queued',next_window=0,duration=NULL,analyzed_seconds=0,detections='[]',error=NULL,
                updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now')""", (identity,))
            return True
