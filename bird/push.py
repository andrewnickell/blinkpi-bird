"""Owner-controlled Web Push subscriptions local to this Pi, outside journal backups."""
import base64
import json
import logging
import os
import re
import threading
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, field_validator, model_validator

from .library import _common, _name_key

# Never allow the client to turn the journal into a general-purpose HTTP relay.
PROVIDER = re.compile(
    r"https://(?:fcm\.googleapis\.com|updates\.push\.services\.mozilla\.com|"
    r"web\.push\.apple\.com|(?:[a-z0-9-]+\.)*notify\.windows\.com)/[a-zA-Z0-9_/.?%&=:+~-]+"
)


class Device(BaseModel):
    endpoint: str = Field(max_length=2048)

    @field_validator("endpoint")
    @classmethod
    def approved(cls, value):
        if not PROVIDER.fullmatch(value):
            raise ValueError("Unsupported push provider")
        return value


class Subscription(Device):
    auth: str = Field(pattern=r"^[a-zA-Z0-9_-]{22}$")
    p256dh: str = Field(pattern=r"^[a-zA-Z0-9_-]{87}$")
    email: str = Field(max_length=254, pattern=r"^[a-zA-Z0-9._+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
    discoveries: bool = True
    unusual: bool = False
    watching: bool = False
    quiet: bool = False
    start: str = Field(default="21:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(default="07:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    zone: str = Field(default="UTC", max_length=80)

    @model_validator(mode="after")
    def validate_device(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), base64.urlsafe_b64decode(self.p256dh + "="))
        if not any((self.discoveries, self.unusual, self.watching)):
            raise ValueError("Select an alert type")
        if self.quiet and self.start == self.end:
            raise ValueError("Quiet hours need different start and end times")
        try:
            ZoneInfo(self.zone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError("Unknown timezone") from exc
        return self


def is_quiet(prefs, now):
    if not prefs["quiet"]:
        return False
    clock = now.astimezone(ZoneInfo(prefs["zone"])).strftime("%H:%M")
    start, end = prefs["start"], prefs["end"]
    return start <= clock < end if start < end else clock >= start or clock < end


def deliver(device, message, key):
    import requests
    from pywebpush import webpush, WebPushException

    class ProviderOnly(requests.Session):
        def post(self, url, **kwargs):
            if not PROVIDER.fullmatch(url):
                raise ValueError("Unsupported push provider")
            return super().post(url, allow_redirects=False, **kwargs)

    try:
        with ProviderOnly() as session:
            session.trust_env = False
            webpush(subscription_info=device["subscription"], data=json.dumps(message, ensure_ascii=False),
                    vapid_private_key=str(key), vapid_claims={"sub": "mailto:" + device["prefs"]["email"]},
                    requests_session=session, timeout=6, ttl=300)
        return "ok"
    except WebPushException as exc:
        if exc.response is not None and exc.response.status_code in (404, 410):
            return "expired"
    except (OSError, ValueError, requests.RequestException):
        pass
    return "failed"


class PushService:
    def __init__(self, settings, store, library, regional):
        self.settings, self.store, self.library, self.regional = settings, store, library, regional
        self.directory = settings.data / "webpush"
        self.key = self.directory / "vapid.pem"
        self.path = self.directory / "devices.json"
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.worker = None
        self.revision = None
        self.ranges = {}
        self.app = None

    def _save(self, path, content):
        self.directory.mkdir(mode=0o700, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
            out.write(content)
        os.replace(tmp, path)

    def _public(self):
        from py_vapid import Vapid
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        with self.lock:
            if not self.key.is_file():
                key = Vapid()
                key.generate_keys()
                self._save(self.key, key.private_pem())
            key = Vapid.from_file(str(self.key))
            raw = key.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
            return base64.urlsafe_b64encode(raw).decode().rstrip("=")

    def _devices(self):
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, devices):
        self._save(self.path, json.dumps(devices).encode())

    def register(self, app):
        self.app = app

        def require_owner(request):
            if getattr(request.state, "role", None) != "owner":
                raise HTTPException(403, "Set up an owner account and sign in to use background alerts.")

        @app.get("/api/push/key")
        def push_key(request: Request):
            if getattr(request.state, "role", None) != "owner":
                return {"owner_required": True}
            return {"public_key": self._public()}

        @app.post("/api/push/status")
        def push_status(request: Request, body: Device):
            require_owner(request)
            with self.lock:
                saved = self._devices().get(body.endpoint, {})
            return {"prefs": saved.get("prefs"), "failed": saved.get("failed", False)}

        @app.post("/api/push/subscribe")
        def subscribe(request: Request, body: Subscription):
            require_owner(request)
            with self.lock:
                devices = self._devices()
                if body.endpoint not in devices and len(devices) >= 12:
                    raise HTTPException(409, "Up to 12 devices can receive push alerts.")
                devices[body.endpoint] = {
                    "subscription": {"endpoint": body.endpoint, "keys": {"auth": body.auth, "p256dh": body.p256dh}},
                    "prefs": body.model_dump(exclude={"endpoint", "auth", "p256dh"}),
                    "since": datetime.now(timezone.utc).timestamp(), "sent": {},
                }
                self._write(devices)
                self.revision = None
            return {"ok": True}

        @app.post("/api/push/unsubscribe")
        def unsubscribe(request: Request, body: Device):
            require_owner(request)
            with self.lock:
                devices = self._devices()
                devices.pop(body.endpoint, None)
                self._write(devices)
            return {"ok": True}

        @app.post("/api/push/test")
        def test(request: Request, body: Device):
            require_owner(request)
            with self.lock:
                device = self._devices().get(body.endpoint)
            if not device:
                raise HTTPException(404, "Enable alerts on this device first.")
            outcome = deliver(device, {"title": "blinkybird", "body": "Your backyard alerts are ready."}, self.key)
            if outcome != "ok":
                raise HTTPException(502, "Test delivery failed. Check your internet connection or reconnect this device.")
            return {"ok": True}

    def start(self):
        self.worker = threading.Thread(target=self._run, name="webpush", daemon=True)
        self.worker.start()

    def close(self):
        self.stop.set()
        if self.worker:
            self.worker.join(timeout=1)

    def _run(self):
        while not self.stop.wait(30):
            try:
                if self.path.exists() and self.app.state.family.enabled:
                    self.scan(datetime.now(timezone.utc))
            except Exception:
                # Subscription endpoints and credentials can appear in exception text.
                logging.getLogger(__name__).warning("Could not process background bird alerts")

    def scan(self, now):
        """Work only on changed, real journals and at most one alert per device per pass."""
        if self.settings.config.demo_mode:
            return
        with self.lock:
            devices = self._devices()
            if not devices:
                return
            revision = self.store.revision()
            if self.revision == revision:
                return
        library = self.library()
        if library.store is not self.store:
            return
        observations = self._events(library, devices, now.timestamp())
        for endpoint, device in devices.items():
            if self.stop.is_set() or self.settings.config.demo_mode:
                return
            self._notify(endpoint, device, observations, now)
        with self.lock:
            self.revision = revision

    def _events(self, library, devices, now):
        from .guide import watchlist
        watched = watchlist(self.store) if any(d["prefs"]["watching"] for d in devices.values()) else set()
        regional = any(d["prefs"]["unusual"] for d in devices.values())
        since = max(now - 86400, min(d["since"] for d in devices.values()))
        events, known, ranges = [], set(), {}
        location = self.settings.config.latitude, self.settings.config.longitude
        for row in library._camera_rows(""):
            if not row["timestamp"] or not row["observations"]:
                continue
            stamp = row["timestamp"].timestamp()
            unusual = set()
            fresh = since < stamp <= now and not row["demo"]
            if regional and fresh and location[0] is not None:
                # Avoid loading the same archived clips after each new audio window.
                cache_key = (row["id"], location, tuple((o["name"], o["source"], o["confidence"])
                                                         for o in row["observations"]))
                if cache_key in self.ranges:
                    unusual = self.ranges[cache_key]
                else:
                    hydrated = library._hydrate([row])
                    result = self.regional.check(hydrated[0]) if hydrated else None
                    unusual = {_name_key(n) for n in (result or {}).get("unusual", [])}
                ranges[cache_key] = unusual
            for item in row["observations"]:
                key = _name_key(item["name"])
                if fresh:
                    events.append((stamp, key, row["id"], item, key not in known, key in watched, key in unusual))
                known.add(key)
        self.ranges = ranges
        return events

    def _notify(self, endpoint, device, events, now):
        prefs = device["prefs"]
        sent = {k: v for k, v in device["sent"].items() if v > now.timestamp() - 86400}
        candidates = []
        for stamp, key, visit, item, new, watching, unusual in events:
            if stamp <= device["since"] or stamp < sent.get(key, 0) + 3600:
                continue
            reason = ("New species" if new and prefs["discoveries"] else
                      "Unusual this season" if unusual and prefs["unusual"] else
                      "On your watchlist" if watching and prefs["watching"] else None)
            if reason:
                sent[key] = stamp
                candidates.append((reason, visit, item))
        if not candidates:
            return
        outcome = "quiet"
        if not is_quiet(prefs, now):
            reason, visit, item = candidates[-1]
            body = item["label"] + " · " + _common(item["name"])[:100]
            if len(candidates) > 1:
                body += f" and {len(candidates) - 1} more"
            outcome = deliver(device, {"title": reason, "body": body, "visit": visit}, self.key)
        with self.lock:
            current = self._devices()
            if current.get(endpoint) != device:
                return
            if outcome == "expired":
                del current[endpoint]
            else:
                current[endpoint].update(sent=sent, failed=outcome == "failed")
            self._write(current)
