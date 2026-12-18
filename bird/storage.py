"""Budget archived MP4s while preserving the rest of the journal."""
import hashlib
import re
import shutil
import stat


class ClipStorage:
    def __init__(self, settings, store, capture):
        self.settings = settings
        self.store = store
        self.capture = capture
        self.directory = settings.data / "clips"

    def plan(self, db):
        if self.directory.resolve() != self.directory.absolute():
            raise ValueError("Clip directory must not contain symlinks")
        budget = int(self.settings.config.storage_budget_gb * 10**9)
        total = protected = 0
        candidates = []
        rows = db.execute("""
            SELECT v.id, v.source, v.camera, v.seen_at, v.favorite, v.status,
                   a.status AS audio_status
            FROM visits v LEFT JOIN audio_jobs a ON a.visit_id = v.id
            ORDER BY v.seen_at, v.id
        """)
        pending = {"queued", "processing"}
        buffer_paths = self.capture.buffer_paths
        for row in rows:
            if not re.fullmatch(r"[0-9a-f]{64}", row["id"]):
                continue
            path = self.directory / (row["id"] + ".mp4")
            try:
                file = path.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(file.st_mode):
                continue
            size = file.st_size
            total += size
            source = row["source"]
            on_buffer = source.startswith("blinkpi:") and (
                buffer_paths is None or source.removeprefix("blinkpi:") in buffer_paths
            )
            if on_buffer or row["favorite"] or row["status"] in pending or row["audio_status"] in pending:
                protected += size
                continue
            candidates.append((path, dict(id=row["id"], camera=row["camera"], seen_at=row["seen_at"],
                                          bytes=size), file.st_mtime_ns))

        chosen = []
        reclaim = 0
        token = hashlib.sha256(str(budget).encode())
        for candidate in candidates:
            if total - reclaim <= budget:
                break
            path, clip, modified = candidate
            chosen.append(candidate)
            reclaim += clip["bytes"]
            token.update(f"{path.name}:{clip['bytes']}:{modified}\n".encode())
        summary = dict(bytes=total, budget_bytes=budget, protected_bytes=protected,
                       reclaim_bytes=reclaim, free_bytes=shutil.disk_usage(self.directory).free,
                       count=len(chosen), examples=[clip for _, clip, _ in chosen[:8]],
                       over_after_bytes=max(0, total - reclaim - budget),
                       fingerprint=token.hexdigest())
        return summary, chosen

    def preview(self):
        with self.store.connect() as db:
            return self.plan(db)[0]

    def cleanup(self, fingerprint=None):
        if self.settings.config.demo_mode:
            raise ValueError("Storage cleanup is available in the real journal")
        removed = skipped = 0
        with self.store.connect() as db:
            # Hold the write lock so a favorite cannot change between the check and removal.
            db.execute("BEGIN IMMEDIATE")
            summary, chosen = self.plan(db)
            if fingerprint is not None and fingerprint != summary["fingerprint"]:
                raise ValueError("The cleanup list changed. Preview it again.")
            for path, clip, modified in chosen:
                try:
                    current = path.lstat()
                    if not stat.S_ISREG(current.st_mode) or (current.st_size, current.st_mtime_ns) != (clip["bytes"], modified):
                        skipped += 1
                        continue
                    path.unlink()
                except OSError:
                    skipped += 1
                    continue
                db.execute("UPDATE visits SET media_pruned=1 WHERE id=?", (clip["id"],))
                removed += 1
        return {"removed": removed, "skipped": skipped}
