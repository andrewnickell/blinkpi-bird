import os
import asyncio
import re
import shutil
import tempfile
import threading
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .classifier import Classifier
from .config import Settings
from .live import LiveView
from .pipeline import MAX_CLIP_BYTES, Pipeline, now
from .store import Store
from .demo import Demo, REFERENCE_SOURCE
from .audio import AudioQueue
from .reference import SOURCE_URL, LICENSE_URL
from .updates import UpdateManager
from .library import Library
from .regional import RegionalCheck
from . import tailscale
from .insights import insights
from .setup import system_health
from .backups import BackupManager
from .family import register_family
from .schedule import ScheduledBackups
from .journal import install_journal
from .guide import install_guide
from .push import PushService


class CameraProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str = Field(default="", max_length=60)
    mode: str = Field(default="inherit", pattern="^(inherit|video|audio|both|archive)$")
    crop: list[float] | None = Field(default=None, min_length=4, max_length=4)


class SettingsUpdate(BaseModel):
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    capture_enabled: bool = False
    usb_retention_days: int = Field(default=7, ge=1, le=90)
    poll_seconds: int = Field(default=30, ge=10, le=3600)
    confidence_threshold: float = Field(default=0.65, ge=0, le=1)
    crop: list[float] = Field(default=[0, 0, 1, 1], min_length=4, max_length=4)
    camera_profiles: dict[str, CameraProfile] = Field(default_factory=dict, max_length=100)
    storage_budget_gb: float = Field(default=10, ge=.1, le=10000)
    auto_cleanup: bool = False
    live_camera: str = Field(default="", max_length=100)
    auto_update_check: bool = True
    wildlife_enabled: bool = False
    audio_enabled: bool = False
    audio_confidence_threshold: float = Field(default=.8, ge=.1, le=.99)
    audio_max_seconds: int = Field(default=30, ge=3, le=120)
    audio_queue_limit: int = Field(default=100, ge=1, le=500)
    audio_max_cpu_percent: int = Field(default=60, ge=20, le=95)
    audio_min_free_mb: int = Field(default=256, ge=128, le=4096)
    audio_max_temperature: int = Field(default=75, ge=40, le=85)


class Correction(BaseModel):
    species: str | None = Field(default=None, max_length=160)
    no_bird: bool = False
    heard: bool = False


class CleanupApproval(BaseModel):
    fingerprint: str = Field(pattern="^[0-9a-f]{64}$")
    confirmed: bool = False


class DemoMode(BaseModel):
    enabled: bool
    reset: bool = False


class UpdateApproval(BaseModel):
    target: str
    token: str
    confirmed: bool = False


class FavoriteUpdate(BaseModel):
    favorite: bool


class LiveStart(BaseModel):
    camera: str = Field(default="", max_length=100)


class RestoreApproval(BaseModel):
    upload_id: str
    fingerprint: str
    confirmed: bool = False


def create_app(root=None, start_worker=True):
    settings = Settings(Path(root or os.environ.get("BIRD_HOME", ".")))
    store = Store(settings.data / "birds.sqlite3")
    pipeline = Pipeline(settings, store)
    live = LiveView(settings)
    pipeline.audio.live_busy = lambda: live.state in {"connecting", "streaming"}
    demo = Demo(settings)
    pipeline.demo_audio = AudioQueue(pipeline, store=demo.store, directory=demo.directory, is_demo=True)
    pipeline.demo_audio.model = pipeline.audio.model  # One model instance, one processing worker.
    pipeline.demo_audio.live_busy = lambda: demo.live
    updates = UpdateManager(settings)
    regional = RegionalCheck(settings)
    libraries = {}
    library_lock = threading.RLock()
    restore_lock = threading.Lock()

    def library():
        scope = 'demo' if settings.config.demo_mode else 'real'
        thresholds = (settings.config.confidence_threshold, settings.config.audio_confidence_threshold)
        with library_lock:
            if scope not in libraries or libraries[scope][0] != thresholds:
                libraries[scope] = (thresholds, Library(demo.store if scope == 'demo' else store, *thresholds))
            return libraries[scope][1]

    def backups():
        return BackupManager(settings, active_store(), media_root=demo.directory if settings.config.demo_mode else settings.data)

    def decorate(rows):
        for row in rows:
            row["image_analysis"] = not row["demo"] and settings.config.analyze_camera(row["camera"], "video")
            row["sound_analysis"] = row["audio_reference"] or (
                not row["demo"] and settings.config.analyze_camera(row["camera"], "audio"))
            if row['audio_reference']:
                row['reference'] = {'source_url': SOURCE_URL, 'license_url': LICENSE_URL}
        return rows

    def active_store():
        return demo.store if settings.config.demo_mode else store

    schedule = ScheduledBackups(settings, store, pipeline)
    push = PushService(settings, store, library, regional)

    @asynccontextmanager
    async def lifespan(app):
        if settings.config.demo_mode:
            await asyncio.to_thread(demo.seed)
        if start_worker:
            pipeline.start()
            updates.start()
            schedule.worker.start()
            push.start()
        yield
        schedule.stop.set()
        push.close()
        await live.stop()
        pipeline.close()
        updates.close()

    app = FastAPI(title="blinkybird", lifespan=lifespan)
    register_family(app, settings.data)
    schedule.register(app)
    push.register(app)
    install_guide(app, active_store, library)
    install_journal(app, library, settings, demo)
    app.state.settings, app.state.store, app.state.pipeline, app.state.live = settings, store, pipeline, live
    app.state.demo, app.state.updates = demo, updates

    @app.middleware("http")
    async def local_mutations(request: Request, call_next):
        denied = await app.state.family.guard(request)
        if denied is not None:
            return denied
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if request.headers.get("x-bird-client") != "journal" or (origin and origin != str(request.base_url).rstrip("/")):
                return Response("Same-origin app requests required", status_code=403)
            if pipeline.maintenance.is_set() and request.url.path != '/api/backups/restore':
                return Response('Journal maintenance is in progress. Please retry shortly.', status_code=409)
        response = await call_next(request)
        if not request.scope["path"].startswith("/static/"):
            response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; style-src 'self'; script-src 'self'; frame-ancestors 'none'"
        return response

    @app.get("/api/status")
    def status(request: Request):
        cfg = settings.config
        counts = active_store().rows("SELECT status,COUNT(*) AS count FROM visits GROUP BY status")
        model_ok = settings.resolve(cfg.model_path).exists() and settings.resolve(cfg.labels_path).exists()
        return {"name": cfg.name, "counts": {r["status"]: r["count"] for r in counts},
                "naming_threshold": cfg.confidence_threshold,
                "regional_installed": (settings.resolve("models/birdnet-range.tflite").is_file()
                                       and settings.resolve(cfg.audio_labels_path).is_file()),
                "wildlife_installed": all(settings.resolve("models/" + f).is_file()
                                          for f in ("wildlife.tflite", "wildlife-labels.txt")),
                "model_installed": model_ok, "runtime_available": Classifier.runtime_available(),
                "ffmpeg_available": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
                "capture": pipeline.capture.status(), "import_error": pipeline.import_error,
                "audio": (pipeline.demo_audio if cfg.demo_mode else pipeline.audio).status(),
                "demo_mode": cfg.demo_mode, "live": demo.live_status() if cfg.demo_mode else live.status(),
                "inbox": "" if request.state.role == "viewer" else str(settings.data / "inbox")}

    @app.get("/api/tailscale")
    def remote_access(request: Request):
        # Use the actual listener, independent of Host headers or proxy ports.
        server = request.scope.get("server")
        return tailscale.status(server[1] if server and server[1] else 8088)

    @app.get("/api/settings")
    def get_settings():
        values = asdict(settings.config)
        return {key: values[key] for key in SettingsUpdate.model_fields}

    @app.get("/api/capture/health")
    def capture_health():
        rows = active_store().rows("""
            SELECT camera, MAX(seen_at) AS last_clip, MAX(imported_at) AS last_import,
                   COUNT(*) AS clips,
                   SUM(CASE WHEN v.status='error' OR a.status='error' THEN 1 ELSE 0 END) AS errors,
                   SUM(CASE WHEN v.status IN ('queued','processing') THEN 1 ELSE 0 END) AS video_pending,
                   SUM(CASE WHEN a.status IN ('queued','processing') THEN 1 ELSE 0 END) AS audio_pending
            FROM visits v LEFT JOIN audio_jobs a ON a.visit_id=v.id
            GROUP BY camera ORDER BY camera COLLATE NOCASE
        """)
        if not settings.config.demo_mode:
            profiles = settings.config.camera_profiles
            known = {row["camera"] for row in rows}
            for camera in sorted(profiles.keys() - known, key=str.casefold):
                rows.append(dict(camera=camera, last_clip=None, last_import=None, clips=0,
                                 video_pending=0, audio_pending=0))
            for row in rows:
                row["role"] = profiles.get(row["camera"], {}).get("role", "")
        thumbnails = active_store().rows("""
            SELECT camera,id FROM (
                SELECT camera,id,ROW_NUMBER() OVER (PARTITION BY camera ORDER BY seen_at DESC,id) AS position
                FROM visits WHERE thumb=1 AND source != ?
            ) WHERE position=1
        """, (REFERENCE_SOURCE,))
        previews = {row["camera"]: f"/media/{row['id']}/thumb" for row in thumbnails}
        for row in rows:
            row["thumbnail"] = previews.get(row["camera"])
        return {"cameras": rows, "capture": pipeline.capture.status(), "demo": settings.config.demo_mode}

    @app.get("/api/storage")
    def storage_preview():
        if settings.config.demo_mode:
            raise HTTPException(422, "Exit demo mode to manage real clip storage")
        try:
            return pipeline.storage.preview()
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/storage/cleanup")
    def cleanup_storage(body: CleanupApproval):
        if not body.confirmed:
            raise HTTPException(422, "Review and confirm the cleanup first")
        try:
            with pipeline.activity_lock:
                return pipeline.storage.cleanup(body.fingerprint)
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.put("/api/settings")
    def save_settings(body: SettingsUpdate):
        was_audio_enabled = settings.config.audio_enabled
        values = body.model_dump()
        for field in ("camera_profiles", "storage_budget_gb", "auto_cleanup", "latitude", "longitude", "wildlife_enabled"):
            if field not in body.model_fields_set:
                values.pop(field)
        try:
            settings.save(values)
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        pipeline.wake.set()
        if body.audio_enabled and not was_audio_enabled and not settings.config.demo_mode:
            with pipeline.activity_lock:
                pipeline.audio.backfill()
        return {"saved": True}

    @app.post("/api/audio/queue")
    def queue_existing_audio():
        if settings.config.demo_mode:
            raise HTTPException(422, "Exit demo mode to analyze audio from real clips")
        if not settings.config.audio_enabled:
            raise HTTPException(422, "Enable clip audio identification in Settings first")
        with pipeline.activity_lock:
            return {"queued": pipeline.audio.backfill(retry=True)}

    @app.post("/api/demo")
    async def demo_mode(body: DemoMode):
        if body.reset and pipeline.demo_audio.running:
            raise HTTPException(409, "Wait for the current audio window before resetting the demo")
        if body.enabled:
            await asyncio.to_thread(demo.seed, body.reset)
            await live.stop()
        demo.live = False
        settings.save({"demo_mode": body.enabled})
        pipeline.wake.set()
        return {"demo_mode": body.enabled}

    @app.post("/api/demo/audio/sample")
    async def demo_audio_sample():
        if not settings.config.demo_mode:
            raise HTTPException(422, "Enter demo mode to add the reference clip")
        try:
            return await asyncio.to_thread(demo.prepare_audio_sample)
        except Exception as exc:
            raise HTTPException(422, "Could not prepare the sample. Check FFmpeg and the internet connection, then retry.") from exc

    @app.get("/api/updates")
    def update_status():
        return updates.status()

    @app.post("/api/updates/check")
    def check_updates():
        updates.request_check()
        return updates.status()

    @app.get("/api/updates/review")
    def review_update():
        try:
            return updates.approval()
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/api/updates/install")
    async def install_update(body: UpdateApproval, background: BackgroundTasks):
        if not hasattr(app.state, "request_shutdown"):
            raise HTTPException(409, "Start with blinkybird serve to enable supervised updates")
        if pipeline.capture.running or pipeline.audio.running or pipeline.demo_audio.running or live.state in {"connecting", "streaming"} or store.rows("SELECT id FROM visits WHERE status='processing' LIMIT 1"):
            raise HTTPException(409, "Wait for video/audio processing to finish and stop live view before updating")
        try:
            result = updates.prepare_install(body.target, body.token, body.confirmed)
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(409, str(exc)) from exc
        background.add_task(app.state.request_shutdown)
        return result

    @app.post("/api/capture/sync")
    def request_capture_sync():
        capture = pipeline.capture
        if settings.config.demo_mode:
            raise HTTPException(422, "Exit demo mode before checking your real camera")
        if not capture.settings.config.capture_enabled:
            raise HTTPException(422, "Enable BlinkPi capture in Settings first")
        if not capture.platform_supported() or not capture.marker.exists():
            raise HTTPException(422, "Install USB capture on your Pi with scripts/install-pi.sh --capture")
        pipeline.wake.set()
        return {"requested": True}

    @app.get("/api/visits")
    def visits(camera: str = ""):
        return {'visits': decorate(library().query(limit=200, camera=camera)['visits'])}

    @app.get('/api/library')
    def search_library(grouped: bool = False, search: str = Query(default='', max_length=160), modality: str = Query(default='all', pattern='^(all|video|audio|both|wildlife)$'),
                       species: str = Query(default='', max_length=160), camera: str = Query(default='', max_length=100),
                       date_from: str = '', date_to: str = '', offset_minutes: int = Query(default=0, ge=-840, le=840),
                       review: bool = False, favorite: bool = False, sort: str = Query(default='newest', pattern='^(newest|oldest|confidence)$'),
                       limit: int = Query(default=60, ge=1, le=200), offset: int = Query(default=0, ge=0, le=10_000_000)):
        try:
            result = library().query(search=search, modality=modality, species=species, camera=camera,
                date_from=date_from, date_to=date_to, offset_minutes=offset_minutes, review=review, favorite=favorite,
                sort=sort, limit=limit, offset=offset, grouped=grouped)
            decorate(result['visits'])
            return result
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get('/api/discoveries')
    def discoveries(camera: str = ""):
        return {'discoveries': library().discoveries(camera)}

    @app.get('/api/recap')
    def daily_recap(zone_name: str = Query(default="", max_length=100), camera: str = "", day: str = '', offset_minutes: int = Query(default=0, ge=-840, le=840)):
        try:
            result = library().recap(day, offset_minutes, camera, zone_name)
            decorate(result['highlights'])
            return result
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get('/api/insights')
    def journal_insights(zone_name: str = Query(default="", max_length=100), camera: str = "", day: str = '', offset_minutes: int = Query(default=0, ge=-840, le=840)):
        try:
            result = insights(library(), day, offset_minutes, camera, settings.config.latitude, zone_name)
            decorate(result['highlights'])
            return result
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get('/api/system/health')
    def health():
        return system_health(pipeline, active_store(), live)

    @app.get("/api/species")
    def species(camera: str = "", source: str = Query(default="visual", pattern="^(visual|audio|all)$")):
        return {'species': library().species(source, camera)}

    @app.get("/api/summary")
    def summary(camera: str = "", offset_minutes: int = Query(default=0, ge=-840, le=840)):
        result = library().summary(offset_minutes=offset_minutes, camera=camera)
        return {key: result[key] for key in ('total', 'today', 'review')}

    @app.get('/api/visits/{identity}')
    def visit_detail(identity: str):
        require_visit(identity)
        rows = active_store().serialize(active_store().rows('SELECT * FROM visits WHERE id=?', (identity,)),
            settings.config.confidence_threshold, settings.config.audio_confidence_threshold)
        visit = decorate(rows)[0]
        visit["regional"] = regional.check(visit)
        return visit

    @app.get("/api/bird-profile")
    def bird_profile(species: str = Query(min_length=1, max_length=240), camera: str = ""):
        profile = library().profile(species, camera)
        decorate(profile["highlights"])
        return profile

    @app.post("/api/import")
    def import_clip(file: UploadFile):
        if settings.config.demo_mode:
            raise HTTPException(422, "Exit demo mode to import a real feeder clip")
        if not file.filename or not file.filename.lower().endswith(".mp4"):
            raise HTTPException(422, "Choose an MP4 video")
        with tempfile.NamedTemporaryFile(dir=settings.data, suffix=".mp4", delete=False) as temp:
            path = Path(temp.name)
        try:
            total = 0
            with path.open("wb") as stream:
                while chunk := file.file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_CLIP_BYTES:
                        raise HTTPException(413, "Clip exceeds the 200 MB limit")
                    stream.write(chunk)
            if total == 0:
                raise HTTPException(422, "The video is empty")
            identity = pipeline.ingest(path, f"upload:{file.filename}", seen_at=now())
            return {"id": identity, "status": "queued"}
        finally:
            path.unlink(missing_ok=True)
            file.file.close()

    def require_visit(identity):
        rows = active_store().rows("SELECT * FROM visits WHERE id=?", (identity,)) if re.fullmatch(r"[0-9a-f]{64}", identity) else []
        if not rows:
            raise HTTPException(404, "Visit not found")
        return rows[0]

    @app.patch("/api/visits/{identity}")
    def correct(identity: str, body: Correction):
        visit = require_visit(identity)
        species_name = body.species.strip() if body.species else None
        if species_name and body.no_bird:
            raise HTTPException(422, "Choose a bird name or mark the visit as no bird")
        with active_store().connect() as db:
            if species_name and (body.heard or visit["source"] == REFERENCE_SOURCE):
                db.execute('INSERT INTO clip_labels VALUES (?,?) ON CONFLICT(visit_id) DO UPDATE SET species=excluded.species', (identity, species_name))
                species_name = None
            else:
                db.execute('DELETE FROM clip_labels WHERE visit_id=?', (identity,))
            db.execute("UPDATE visits SET correction=?,reviewed=?,dismissed=? WHERE id=?",
                       (species_name or None, int(bool(species_name) or body.no_bird), int(body.no_bird), identity))
        return {"saved": True}

    @app.patch('/api/visits/{identity}/favorite')
    def save_favorite(identity: str, body: FavoriteUpdate):
        require_visit(identity)
        active_store().execute('UPDATE visits SET favorite=? WHERE id=?', (int(body.favorite), identity))
        return {'favorite': body.favorite}

    @app.get('/api/backups')
    def list_backups():
        return {'backups': backups().list()}

    @app.post('/api/backups')
    def create_backup(include_media: bool = True):
        try:
            with pipeline.activity_lock:
                result = backups().create(include_media=include_media)
            result.pop('path', None)
            return result
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get('/api/backups/{identity}/download')
    def download_backup(identity: str):
        try:
            path = backups().resolve(identity)
            return FileResponse(path, media_type='application/zip', filename=path.name)
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(404, 'Backup not found') from exc

    @app.post('/api/backups/preview')
    def preview_restore(file: UploadFile):
        folder = settings.data / 'backups' / 'uploads'
        folder.mkdir(parents=True, exist_ok=True)
        identity = uuid.uuid4().hex
        path = folder / f'{identity}.zip'
        try:
            if not file.filename or not file.filename.lower().endswith('.zip'):
                raise ValueError('Choose a journal ZIP backup')
            maximum = 8 * 1024 ** 3
            if file.size and (file.size > maximum or file.size > shutil.disk_usage(folder).free):
                raise ValueError('The archive exceeds the upload limit or available disk space')
            total = 0
            with path.open('wb') as output:
                while chunk := file.file.read(1024 * 1024):
                    total += len(chunk)
                    if total > maximum:
                        raise ValueError('The backup exceeds the 8 GB upload limit')
                    output.write(chunk)
            result = backups().inspect(path)
            return {'upload_id': identity, 'preview': result, 'fingerprint': result['fingerprint']}
        except (ValueError, OSError) as exc:
            path.unlink(missing_ok=True)
            raise HTTPException(422, str(exc)) from exc
        finally:
            file.file.close()

    @app.post('/api/backups/restore')
    def restore_backup(body: RestoreApproval):
        if not body.confirmed or not re.fullmatch('[0-9a-f]{32}', body.upload_id):
            raise HTTPException(422, 'Preview and explicitly approve a valid backup first')
        path = settings.data / 'backups' / 'uploads' / f'{body.upload_id}.zip'
        if not restore_lock.acquire(blocking=False):
            raise HTTPException(409, 'Journal maintenance is already in progress')
        pipeline.maintenance.set()
        try:
            with pipeline.activity_lock:
                result = backups().restore(path, confirmed=True, expected_fingerprint=body.fingerprint)
                path.unlink(missing_ok=True)
                return result
        except (ValueError, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
        finally:
            pipeline.maintenance.clear()
            restore_lock.release()

    @app.delete('/api/backups/uploads/{identity}')
    def discard_backup_upload(identity: str):
        if not re.fullmatch('[0-9a-f]{32}', identity):
            raise HTTPException(404, 'Upload not found')
        (settings.data / 'backups' / 'uploads' / f'{identity}.zip').unlink(missing_ok=True)
        return {'discarded': True}

    @app.post("/api/visits/{identity}/retry")
    def retry(identity: str):
        visit = require_visit(identity)
        if settings.config.demo_mode:
            raise HTTPException(422, "Demo identifications are examples. Exit demo mode to classify real footage.")
        if visit["media_pruned"] or not settings.config.analyze_camera(visit["camera"], "video"):
            raise HTTPException(422, "This clip has no retained video or image analysis is disabled for its camera")
        changed = store.execute("UPDATE visits SET status='queued',error=NULL WHERE id=? AND media_pruned=0 AND status NOT IN ('processing','queued')", (identity,))
        return {"queued": bool(changed)}

    @app.post("/api/visits/{identity}/audio/retry")
    def retry_audio(identity: str):
        visit = require_visit(identity)
        if settings.config.demo_mode:
            row = demo.store.rows("SELECT source FROM visits WHERE id=?", (identity,))[0]
            if row["source"] != REFERENCE_SOURCE:
                raise HTTPException(422, "Use the real birdsong reference to try demo audio detection")
            return {"queued": demo.store.enqueue_audio(identity, settings.config.audio_queue_limit, retry=True)}
        if not settings.config.analyze_camera(visit["camera"], "audio"):
            raise HTTPException(422, "Enable audio analysis for this camera first")
        with pipeline.activity_lock:
            if require_visit(identity)["media_pruned"]:
                raise HTTPException(422, "The clip video was removed to save space")
            return {"queued": store.enqueue_audio(identity, settings.config.audio_queue_limit, retry=True)}

    @app.post("/api/reclassify")
    def reclassify():
        if settings.config.demo_mode:
            raise HTTPException(422, "Demo identifications are examples; they are not model results")
        disabled = [camera for camera in settings.config.camera_profiles
                    if not settings.config.analyze_camera(camera, "video")]
        excluded = f"AND camera NOT IN ({','.join('?' for _ in disabled)})" if disabled else ""
        count = store.execute("UPDATE visits SET status='queued',error=NULL WHERE media_pruned=0 "
                              f"AND status NOT IN ('processing','queued') {excluded}", disabled)
        return {"queued": count}

    @app.get("/media/{identity}/{kind}")
    def media(identity: str, kind: str):
        visit = require_visit(identity)
        if kind not in {"clip", "thumb"}:
            raise HTTPException(404)
        if kind == "clip" and visit["media_pruned"]:
            raise HTTPException(404, "The clip video was removed to save space")
        media_root = demo.directory if settings.config.demo_mode else settings.data
        path = media_root / ("clips" if kind == "clip" else "thumbs") / (identity + (".mp4" if kind == "clip" else ".jpg"))
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="video/mp4" if kind == "clip" else "image/jpeg")

    @app.post("/api/live/cameras")
    async def discover_cameras():
        if settings.config.demo_mode:
            return {"cameras": demo.live_status()["cameras"]}
        try:
            return {"cameras": await live.discover()}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/live/start")
    async def start_live(body: LiveStart | None = None):
        if settings.config.demo_mode:
            camera = body.camera if body and body.camera else demo.live_status()["cameras"][0]
            if camera not in demo.live_status()["cameras"]:
                raise HTTPException(422, "Choose a demo camera")
            if not demo.live_status(camera)["clip_url"]:
                raise HTTPException(422, "Install FFmpeg to play the sample feeder video")
            demo.camera = camera
            demo.live = True
            return demo.live_status()
        if not shutil.which("ffmpeg"):
            raise HTTPException(422, "Install FFmpeg to use live view")
        try:
            live.start(body.camera if body else "")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return live.status()

    @app.post("/api/live/stop")
    async def stop_live():
        if settings.config.demo_mode:
            demo.live = False
            return demo.live_status()
        await live.stop()
        return live.status()

    @app.get("/api/live/frame")
    async def live_frame():
        if live.frame is None:
            raise HTTPException(404, "Waiting for a live frame")
        return Response(live.frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    static = Path(__file__).parent / "static"

    @app.get("/")
    def index(request: Request):
        page = (static / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(page.replace("<body>", f'<body data-role="{request.state.role}">', 1))

    @app.get("/sw.js")
    def service_worker():
        return FileResponse(static / "sw.js", media_type="application/javascript", headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=static), name="static")
    return app
