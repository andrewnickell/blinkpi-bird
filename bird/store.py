import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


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
            """)
            db.execute("UPDATE visits SET status='queued' WHERE status='processing'")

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

    def visits(self, limit=200):
        rows = self.rows("SELECT * FROM visits ORDER BY seen_at DESC LIMIT ?", (limit,))
        for row in rows:
            row["demo"] = row["source"].startswith("demo:")
            row["predictions"] = json.loads(row["predictions"])
            row["display_species"] = row["correction"] or row["species"] or ("No bird identified" if row["status"] == "no_bird" else "Unidentified visitor")
            row["clip_url"] = f"/media/{row['id']}/clip"
            row["thumb_url"] = f"/media/{row['id']}/thumb" if row["thumb"] else None
        return rows
