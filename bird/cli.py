import argparse
import asyncio
import logging
import os
import subprocess
import sys
from pathlib import Path

from .config import Settings


async def login(settings):
    from aiohttp import ClientSession
    from blinkpy.blinkpy import Blink
    from blinkpy.auth import BlinkTwoFARequiredError
    async with ClientSession() as session:
        blink = Blink(session=session)
        try:
            await blink.start()
        except BlinkTwoFARequiredError:
            await blink.prompt_2fa()
        if not blink.cameras:
            raise RuntimeError("Blink login did not return any cameras. Check your account and try again.")
        path = settings.resolve(settings.config.blink_auth_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Reserve the token file with owner-only permissions before writing.
        fd = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        path.chmod(0o600)
        await blink.save(str(path))
        print("Connected cameras:", ", ".join(blink.cameras))
        if blink.cameras and not settings.config.live_camera:
            settings.save({"live_camera": next(iter(blink.cameras))})
        print("Blink connected. Restart the app if it is already running.")


def main():
    parser = argparse.ArgumentParser(description="BlinkPi Bird local journal")
    parser.add_argument("command", nargs="?", choices=["serve", "login", "_serve"], default="serve")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8088)
    parser.add_argument("--home", default=os.environ.get("BIRD_HOME", "."))
    parser.add_argument("--demo", action="store_true", help="Open the isolated sample journal without a camera")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.command == "login":
        asyncio.run(login(Settings(Path(args.home))))
    elif args.command == "serve":
        settings = Settings(Path(args.home))
        if args.demo:
            settings.save({"demo_mode": True})
        environment = os.environ | {"BIRD_SUPERVISED": "1"}
        while True:
            child = subprocess.Popen([sys.executable, "-m", "bird.cli", "_serve", "--home", str(settings.root),
                                      "--host", args.host, "--port", str(args.port)], env=environment)
            try:
                code = child.wait()
            except KeyboardInterrupt:
                child.terminate()
                child.wait()
                break
            request = settings.data / "updates" / "request.json"
            if code != 0 or not request.exists():
                break
            installer = request.parent / "installer.py"
            subprocess.run([sys.executable, str(installer), str(request)])
            request.replace(request.with_name("completed-request.json"))
            # Always restart; the installer records whether it installed or rolled back.
    else:
        import uvicorn
        from .app import create_app
        app = create_app(args.home)
        server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port))
        app.state.request_shutdown = lambda: setattr(server, "should_exit", True)
        server.run()


if __name__ == "__main__":
    main()
