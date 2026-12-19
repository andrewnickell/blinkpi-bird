"""Optional, on-demand Blink live view using blinkpy and FFmpeg.

One cloud session per app, shared by local viewers; no background cloud polling.
Frames are memory-only and sessions stop after 90 seconds.
"""
import asyncio
import contextlib
import json
import logging
import time

log = logging.getLogger(__name__)


class LiveView:
    def __init__(self, settings):
        self.settings = settings
        self.task = None
        self.frame = None
        self.error = None
        self.state = "idle"
        self.last_start = 0
        self.camera = ""
        self.cameras = []
        self.telemetry = {}
        self.camera_lock = asyncio.Lock()

    def status(self):
        return {"state": self.state, "error": self.error, "camera": self.camera,
                "default_camera": self.settings.config.live_camera, "cameras": self.cameras,
                "configured": self.settings.resolve(self.settings.config.blink_auth_path).exists(),
                "telemetry": self.telemetry, "has_frame": self.frame is not None}

    def start(self, camera=""):
        if self.camera_lock.locked():
            raise ValueError("Wait for the camera list to finish loading")
        if self.task and not self.task.done():
            if camera and camera != self.camera:
                raise ValueError("Stop the current live session before choosing another camera")
            return
        if time.monotonic() - self.last_start < 60:
            raise ValueError("Please wait a minute between live-view sessions")
        if not self.settings.resolve(self.settings.config.blink_auth_path).exists():
            raise ValueError("Run blinkybird login on the Pi to connect your Blink account")
        self.last_start = time.monotonic()
        self.camera = camera or self.settings.config.live_camera
        self.frame, self.error, self.state = None, None, "connecting"
        self.task = asyncio.create_task(self.run(self.camera))

    async def stop(self):
        if self.task and not self.task.done():
            self.task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.task
        self.frame = None
        self.state = "idle"

    @contextlib.asynccontextmanager
    async def connect(self):
        from aiohttp import ClientSession
        from blinkpy.blinkpy import Blink
        from blinkpy.auth import Auth
        async with ClientSession() as session:
            blink = Blink(session=session)
            auth_path = self.settings.resolve(self.settings.config.blink_auth_path)
            blink.auth = Auth(json.loads(auth_path.read_text(encoding="utf-8")), no_prompt=True)
            await blink.start()
            self.cameras = sorted(blink.cameras, key=str.casefold)
            self.telemetry = {}
            for name, device in blink.cameras.items():
                try:
                    battery = getattr(device, "battery", None)
                    online = getattr(device, "online", None) if getattr(device, "status", None) is not None else None
                    self.telemetry[name] = {
                        "battery": str(battery)[:24] if battery is not None else None,
                        "online": online if isinstance(online, bool) else None,
                        "checked": int(time.time()),
                    }
                except (AttributeError, KeyError, ValueError, TypeError):
                    log.debug("Camera telemetry unavailable")
            yield blink

    async def discover(self):
        if not self.status()["configured"]:
            raise ValueError("Run blinkybird login on the Pi to connect your Blink account")
        if self.state in {"connecting", "streaming"} or self.camera_lock.locked():
            raise ValueError("Camera discovery is busy or a live session is open")
        async with self.camera_lock:
            try:
                async with asyncio.timeout(20), self.connect():
                    return self.cameras
            except Exception as exc:
                log.exception("Blink camera discovery failed")
                raise ValueError("Could not load cameras. Check your Blink sign-in and internet connection.") from exc

    async def run(self, camera_name):
        process = None
        feed_task = None
        try:
            async with asyncio.timeout(90), self.connect() as blink:
                if not camera_name and blink.cameras:
                    camera_name = next(iter(blink.cameras))
                if camera_name not in blink.cameras:
                    self.error = "Camera unavailable. Refresh the camera list and select a camera."
                    return
                self.camera = camera_name
                camera = blink.cameras[camera_name]
                if not hasattr(camera, "liveview"):
                    raise RuntimeError("Install blinkpy 0.26 or newer for live-view support")
                process = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-v", "error", "-threads", "2", "-f", "mpegts", "-i", "pipe:0",
                    "-an", "-vf", "fps=4,scale=960:-2", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL)
                async with camera.liveview() as stream:
                    async def feed():
                        try:
                            async for chunk in stream.iter_mpegts():
                                process.stdin.write(chunk)
                                await process.stdin.drain()
                        finally:
                            process.stdin.close()
                    feed_task = asyncio.create_task(feed())
                    buffer = b""
                    while chunk := await process.stdout.read(65536):
                        buffer += chunk
                        while (end := buffer.find(b"\xff\xd9")) >= 0:
                            jpeg, buffer = buffer[:end + 2], buffer[end + 2:]
                            start = jpeg.find(b"\xff\xd8")
                            if start >= 0:
                                self.frame, self.state = jpeg[start:], "streaming"
                        if len(buffer) > 8 * 1024 * 1024:
                            raise RuntimeError("Live decoder produced an invalid frame")
                    await feed_task
                    if self.frame is None:
                        raise RuntimeError("Blink session ended without a video frame")
        except TimeoutError:
            self.error = "Session ended after 90 seconds. Start a new session to keep watching."
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Live view failed")
            self.error = "Unable to open live view. Check Blink login, camera name, FFmpeg, and the service log."
        finally:
            if feed_task:
                feed_task.cancel()
                await asyncio.gather(feed_task, return_exceptions=True)
            if process and process.returncode is None:
                process.kill()
                await process.wait()
            self.state = "ended" if self.error is None else "error"
            self.frame = None
