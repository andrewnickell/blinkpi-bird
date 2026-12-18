import os
import asyncio
import re
import shutil
import tempfile
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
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


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    capture_enabled: bool = False
    usb_retention_days: int = Field(default=7, ge=1, le=90)
    poll_seconds: int = Field(default=30, ge=10, le=3600)
    confidence_threshold: float = Field(default=0.65, ge=0, le=1)
    crop: list[float] = Field(default=[0, 0, 1, 1], min_length=4, max_length=4)
    live_camera: str = Field(default="", max_length=100)
    auto_update_check: bool = True
    audio_enabled: bool = False
    audio_confidence_threshold: float = Field(default=.8, ge=.1, le=.99)
    audio_max_seconds: int = Field(default=30, ge=3, le=120)
    audio_queue_limit: int = Field(default=100, ge=1, le=500)
    audio_max_cpu_percent: int = Field(default=60, ge=20, le=95)
    audio_min_free_mb: int = Field(default=256, ge=128, le=4096)
    audio_max_temperature: int = Field(default=75, ge=40, le=85)


class Correction(BaseModel):
    species: str | None = Field(default=None, max_length=160)


class DemoMode(BaseModel):
    enabled: bool
    reset: bool = False


class UpdateApproval(BaseModel):
    target: str
    token: str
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

    def active_store():
        return demo.store if settings.config.demo_mode else store

    @asynccontextmanager
    async def lifespan(app):
        if settings.config.demo_mode:
            await asyncio.to_thread(demo.seed)
        if start_worker:
            pipeline.start()
            updates.start()
        yield
        await live.stop()
        pipeline.close()
        updates.close()

    app = FastAPI(title="BlinkPi Bird", lifespan=lifespan)
    app.state.settings, app.state.store, app.state.pipeline, app.state.live = settings, store, pipeline, live
    app.state.demo, app.state.updates = demo, updates

    @app.middleware("http")
    async def local_mutations(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if request.headers.get("x-bird-client") != "journal" or (origin and origin != str(request.base_url).rstrip("/")):
                return Response("Same-origin app requests required", status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; style-src 'self'; script-src 'self'; frame-ancestors 'none'"
        return response

    @app.get("/api/status")
    def status():
        cfg = settings.config
        counts = active_store().rows("SELECT status,COUNT(*) AS count FROM visits GROUP BY status")
        model_ok = settings.resolve(cfg.model_path).exists() and settings.resolve(cfg.labels_path).exists()
        return {"name": cfg.name, "counts": {r["status"]: r["count"] for r in counts},
                "naming_threshold": cfg.confidence_threshold,
                "model_installed": model_ok, "runtime_available": Classifier.runtime_available(),
                "ffmpeg_available": bool(shutil.which("ffmpeg") and shutil.which("ffprobe")),
                "capture": pipeline.capture.status(), "import_error": pipeline.import_error,
                "audio": (pipeline.demo_audio if cfg.demo_mode else pipeline.audio).status(),
                "demo_mode": cfg.demo_mode, "live": demo.live_status() if cfg.demo_mode else live.status(),
                "inbox": str(settings.data / "inbox")}

    @app.get("/api/settings")
    def get_settings():
        values = asdict(settings.config)
        return {key: values[key] for key in SettingsUpdate.model_fields}

    @app.put("/api/settings")
    def save_settings(body: SettingsUpdate):
        was_audio_enabled = settings.config.audio_enabled
        try:
            settings.save(body.model_dump())
        except (ValueError, TypeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        pipeline.wake.set()
        if body.audio_enabled and not was_audio_enabled:
            pipeline.audio.backfill()
        return {"saved": True}

    @app.post("/api/audio/queue")
    def queue_existing_audio():
        if settings.config.demo_mode:
            raise HTTPException(422, "Exit demo mode to analyze audio from real clips")
        if not settings.config.audio_enabled:
            raise HTTPException(422, "Enable clip audio identification in Settings first")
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
            raise HTTPException(409, "Start with blinkpi-bird serve to enable supervised updates")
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
    def visits():
        rows = active_store().visits(visual_threshold=settings.config.confidence_threshold,
                                     audio_threshold=settings.config.audio_confidence_threshold)
        for row in rows:
            if row["audio_reference"]:
                row["reference"] = {"source_url": SOURCE_URL, "license_url": LICENSE_URL}
        return {"visits": rows}

    @app.get("/api/species")
    def species():
        return {"species": active_store().rows("""SELECT COALESCE(correction,species,json_extract(predictions,'$[0].species')) AS name,
            COUNT(*) AS visits,MIN(seen_at) AS first_seen,MAX(seen_at) AS last_seen
            FROM visits WHERE correction IS NOT NULL OR (confidence>=?
                AND COALESCE(species,json_extract(predictions,'$[0].species')) IS NOT NULL
                AND lower(COALESCE(species,json_extract(predictions,'$[0].species'))) NOT IN ('background','unknown','__background__'))
            GROUP BY COALESCE(correction,species,json_extract(predictions,'$[0].species')) ORDER BY visits DESC""", (settings.config.confidence_threshold,))}

    @app.get("/api/summary")
    def summary(offset_minutes: int = Query(default=0, ge=-840, le=840)):
        local_zone = timezone(timedelta(minutes=-offset_minutes))
        start = datetime.now(local_zone).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
        return active_store().summary(start, settings.config.confidence_threshold, settings.config.audio_confidence_threshold)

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
        if not re.fullmatch(r"[0-9a-f]{64}", identity) or not active_store().rows("SELECT id FROM visits WHERE id=?", (identity,)):
            raise HTTPException(404, "Visit not found")

    @app.patch("/api/visits/{identity}")
    def correct(identity: str, body: Correction):
        require_visit(identity)
        species_name = body.species.strip() if body.species else None
        if active_store().rows("SELECT source FROM visits WHERE id=?", (identity,))[0]["source"] == REFERENCE_SOURCE:
            if species_name:
                active_store().execute('INSERT INTO clip_labels VALUES (?,?) ON CONFLICT(visit_id) DO UPDATE SET species=excluded.species', (identity, species_name))
            else:
                active_store().execute('DELETE FROM clip_labels WHERE visit_id=?', (identity,))
            return {'saved': True}
        active_store().execute("UPDATE visits SET correction=?,reviewed=? WHERE id=?", (species_name or None, int(bool(species_name)), identity))
        return {"saved": True}

    @app.post("/api/visits/{identity}/retry")
    def retry(identity: str):
        require_visit(identity)
        if settings.config.demo_mode:
            raise HTTPException(422, "Demo identifications are examples. Exit demo mode to classify real footage.")
        changed = store.execute("UPDATE visits SET status='queued',error=NULL WHERE id=? AND status NOT IN ('processing','queued')", (identity,))
        return {"queued": bool(changed)}

    @app.post("/api/visits/{identity}/audio/retry")
    def retry_audio(identity: str):
        require_visit(identity)
        if settings.config.demo_mode:
            row = demo.store.rows("SELECT source FROM visits WHERE id=?", (identity,))[0]
            if row["source"] != REFERENCE_SOURCE:
                raise HTTPException(422, "Use the real birdsong reference to try demo audio detection")
            return {"queued": demo.store.enqueue_audio(identity, settings.config.audio_queue_limit, retry=True)}
        if not settings.config.audio_enabled:
            raise HTTPException(422, "Enable audio outside demo mode to analyze captured clips")
        return {"queued": store.enqueue_audio(identity, settings.config.audio_queue_limit, retry=True)}

    @app.post("/api/reclassify")
    def reclassify():
        if settings.config.demo_mode:
            raise HTTPException(422, "Demo identifications are examples; they are not model results")
        count = store.execute("UPDATE visits SET status='queued',error=NULL WHERE status NOT IN ('processing','queued')")
        return {"queued": count}

    @app.get("/media/{identity}/{kind}")
    def media(identity: str, kind: str):
        require_visit(identity)
        if kind not in {"clip", "thumb"}:
            raise HTTPException(404)
        media_root = demo.directory if settings.config.demo_mode else settings.data
        path = media_root / ("clips" if kind == "clip" else "thumbs") / (identity + (".mp4" if kind == "clip" else ".jpg"))
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="video/mp4" if kind == "clip" else "image/jpeg")

    @app.post("/api/live/start")
    async def start_live():
        if settings.config.demo_mode:
            if not demo.live_status()["clip_url"]:
                raise HTTPException(422, "Install FFmpeg to play the sample feeder video")
            demo.live = True
            return demo.live_status()
        if not shutil.which("ffmpeg"):
            raise HTTPException(422, "Install FFmpeg to use live view")
        try:
            live.start()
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
    def index():
        return FileResponse(static / "index.html")

    app.mount("/static", StaticFiles(directory=static), name="static")
    return app
