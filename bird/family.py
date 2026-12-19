"""Optional single-owner authentication. Only a local command can create the owner."""
import argparse
import asyncio
from collections import deque
from contextlib import contextmanager
import getpass
import hashlib
import os
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, SecretStr

STATIC = Path(__file__).parent / "static"
TTL = 7 * 24 * 3600
READS = {
    "/", "/api/status", "/api/visits", "/api/library", "/api/discoveries", "/api/recap",
    "/api/insights", "/api/species", "/api/summary", "/api/bird-profile", "/api/live/frame",
    "/api/guide", "/api/briefing", "/api/annual.pdf", "/api/frame-photos", "/api/capture/health",
}
RECORDING = re.compile(r"(?:/api/visits/[a-f0-9]{64}|/media/[a-f0-9]{64}/(?:clip|thumb))")
PUBLIC_ASSET = re.compile(r"/static/[A-Za-z0-9_-]+\.(?:css|js|svg|png|jpg|webmanifest|json)")
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{0,31}")


class Credentials(BaseModel):
    username: str
    password: SecretStr


def _derive(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)


def _digest(token):
    return hashlib.sha256(token.encode()).digest()


def _cookie(request):
    return "__Host-blinkybird" if request.url.scheme == "https" else "blinkybird-local"


def _private_transport(request):
    return (request.url.scheme == "https" or
            (request.client and request.client.host in {"127.0.0.1", "::1"} and
             request.url.hostname in {"localhost", "127.0.0.1", "::1"}))


def _deny(status, detail):
    return JSONResponse({"detail": detail}, status_code=status, headers={"Cache-Control": "no-store"})


class Family:
    def __init__(self, data):
        self.path = data / "family.sqlite3"
        self._enabled = self.path.exists()
        self.attempts = deque()
        self.lock = threading.Lock()

    @property
    def enabled(self):
        # A missing account database must not silently unlock a running instance.
        if not self._enabled:
            self._enabled = self.path.exists()
        return self._enabled

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            with conn:
                yield conn
        finally:
            conn.close()

    def set_password(self, name, password, *, create=False):
        if not USERNAME.fullmatch(name):
            raise ValueError("Use 1–32 letters, numbers, periods, underscores or hyphens. Start with a letter or number.")
        if not 15 <= len(password) <= 256:
            raise ValueError("Use a passphrase with 15 to 256 characters.")
        salt = secrets.token_bytes(16)
        verifier = _derive(password, salt)
        if name == "owner":
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.touch(mode=0o600, exist_ok=True)
        with self.db() as db:
            if name == "owner":
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY, salt BLOB, verifier BLOB);
                    CREATE TABLE IF NOT EXISTS sessions(
                        digest BLOB PRIMARY KEY, name TEXT REFERENCES users(name) ON DELETE CASCADE,
                        expires INTEGER NOT NULL);
                """)
            if name == "owner":
                db.execute("INSERT OR REPLACE INTO users VALUES (?,?,?)", (name, salt, verifier))
            elif create:
                created = db.execute("INSERT OR IGNORE INTO users VALUES (?,?,?)", (name, salt, verifier))
                if not created.rowcount:
                    raise ValueError("That username is already in use. Choose another name or reset the passphrase.")
            else:
                changed = db.execute("UPDATE users SET salt=?,verifier=? WHERE name=?", (salt, verifier, name))
                if not changed.rowcount:
                    raise ValueError("Viewer no longer exists.")
                db.execute("DELETE FROM sessions WHERE name=?", (name,))

    def authenticate(self, name, password):
        # Bound concurrent verification work and memory on the Pi.
        with self.lock:
            now = time.monotonic()
            while self.attempts and self.attempts[0] < now - 60:
                self.attempts.popleft()
            if len(self.attempts) >= 10:
                raise HTTPException(429, "Too many attempts. Try again in a minute.")
            self.attempts.append(now)
            invalid = HTTPException(401, "Check your username and password.")
            if not USERNAME.fullmatch(name) or len(password) > 256:
                raise invalid
            with self.db() as db:
                user = db.execute("SELECT salt,verifier FROM users WHERE name=?", (name,)).fetchone()
                salt, expected = user or (bytes(16), bytes(32))
                if not secrets.compare_digest(_derive(password, salt), expected) or user is None:
                    raise invalid
                token = secrets.token_urlsafe(32)
                db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
                # A simultaneous password reset or removal invalidates this login.
                created = db.execute("""INSERT INTO sessions SELECT ?,name,? FROM users
                                      WHERE name=? AND verifier=?""",
                                     (_digest(token), int(time.time()) + TTL, name, expected))
                if not created.rowcount:
                    raise invalid
                return token

    def current_user(self, token):
        with self.db() as db:
            result = db.execute("SELECT name FROM sessions WHERE digest=? AND expires>?",
                                (_digest(token), time.time())).fetchone()
            return result[0] if result else None

    async def guard(self, request):
        path = request.scope["path"]
        request.state.role = "open"
        if not self.enabled:
            if path.startswith("/api/family/"):
                return _deny(403, "Enable family access locally on the journal host first.")
            return None
        if path in {"/sw.js", "/static/login.html"} or PUBLIC_ASSET.fullmatch(path):
            return None
        if path.startswith("/static/"):
            return _deny(404, "Open the journal at its home address.")
        if not _private_transport(request):
            return _deny(403, "Use the journal's private HTTPS address or open it on localhost.")
        if path == "/api/family/login" and request.method == "POST":
            return None
        token = request.cookies.get(_cookie(request))
        try:
            user = await asyncio.to_thread(self.current_user, token) if token else None
        except sqlite3.Error:
            return _deny(503, "Account storage is unavailable.")
        if not user:
            if path == "/" and request.method == "GET":
                return FileResponse(STATIC / "login.html", headers={
                    "Cache-Control": "no-store", "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
                })
            return _deny(401, "Sign in to view this journal.")
        request.state.role = "owner" if user == "owner" else "viewer"
        request.state.username = user
        if user != "owner":
            if path == "/api/family/logout" and request.method == "POST":
                return None
            if request.method not in {"GET", "HEAD"} or not (path in READS or RECORDING.fullmatch(path)):
                return _deny(403, "Only the journal owner can do that.")
        return None


def register_family(app, data):
    family = app.state.family = Family(data)

    @app.post("/api/family/login")
    def login(request: Request, credentials: Credentials, response: Response):
        token = family.authenticate(credentials.username.strip().lower(), credentials.password.get_secret_value())
        response.set_cookie(_cookie(request), token, max_age=TTL, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https")
        return {"ok": True}

    @app.post("/api/family/logout")
    def logout(request: Request, response: Response):
        name = _cookie(request)
        with family.db() as db:
            db.execute("DELETE FROM sessions WHERE digest=?", (_digest(request.cookies[name]),))
        response.delete_cookie(name, httponly=True, samesite="strict", secure=request.url.scheme == "https")
        return {"ok": True}

    @app.get("/api/family/viewers")
    def viewers():
        with family.db() as db:
            return [row[0] for row in db.execute("SELECT name FROM users WHERE name!='owner' ORDER BY name")]

    @app.post("/api/family/viewers")
    @app.put("/api/family/viewers")
    def save_viewer(credentials: Credentials, request: Request):
        name = credentials.username.strip().lower()
        if name == "owner":
            raise HTTPException(422, "The owner account is managed on the journal host.")
        try:
            family.set_password(name, credentials.password.get_secret_value(), create=request.method == "POST")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        return viewers()

    @app.delete("/api/family/viewers/{name}")
    def remove_viewer(name: str):
        with family.db() as db:
            db.execute("DELETE FROM users WHERE name=? AND name!='owner'", (name,))
        return viewers()


def main():
    parser = argparse.ArgumentParser(description="Create or reset the local blinkybird owner account.")
    parser.add_argument("--home", default=os.environ.get("BIRD_HOME", "."))
    args = parser.parse_args()
    family = Family(Path(args.home).resolve() / "data")
    print("Family access requires HTTPS or localhost. Use a private HTTPS address before enabling it.")
    password = getpass.getpass("New owner passphrase (15–256 characters): ")
    if password != getpass.getpass("Re-enter passphrase: "):
        parser.error("Passphrases did not match.")
    try:
        family.set_password("owner", password)
    except ValueError as exc:
        parser.error(str(exc))
    print("Sign in as owner. Add viewers under Settings > System > Family access.")


if __name__ == "__main__":
    main()
