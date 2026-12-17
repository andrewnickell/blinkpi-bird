"""Standalone update installer, copied outside Git before the app shuts down."""
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def run(plan, result_path):
    root, home = Path(plan["root"]), Path(plan["home"])
    previous, target, branch = plan["before"], plan["target"], plan["branch"]
    backup = result_path.parent / "backups" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    environment = os.environ | {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    moved = False
    result = {"state": "failed", "target": target, "before": previous, "backup": str(backup)}
    def command(*args):
        return subprocess.run(args, cwd=root, env=environment, check=True, capture_output=True, timeout=900)
    def git(*args):
        return command("git", *args).stdout.decode().strip()
    try:
        if git("status", "--porcelain") or git("rev-parse", "HEAD") != previous:
            raise RuntimeError("Local checkout changed; update cancelled without altering code")
        if git("symbolic-ref", "--short", "HEAD") != branch or git("rev-parse", f"refs/remotes/origin/{branch}") != target:
            raise RuntimeError("The branch or fetched update changed; check again")
        git("merge-base", "--is-ancestor", previous, target)
        backup.mkdir(parents=True)
        database = home / "data" / "birds.sqlite3"
        if database.exists():
            with sqlite3.connect(database) as source, sqlite3.connect(backup / "birds.sqlite3") as destination:
                source.backup(destination)
        config = home / "config.local.json"
        if config.exists():
            (backup / "config.local.json").write_bytes(config.read_bytes())
        git("merge", "--ff-only", target)
        moved = True
        extras = plan.get("extras", [])
        if not set(extras) <= {"live", "inference"}:
            raise ValueError("Unknown install extras")
        install = "." + ("[" + ",".join(extras) + "]" if extras else "")
        command(sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-e", install)
        command(sys.executable, "-m", "pip", "check")
        command(sys.executable, "-c", "import tempfile; from bird.app import create_app; t=tempfile.TemporaryDirectory(); create_app(t.name,start_worker=False); t.cleanup()")
        result["state"] = "installed"
    except Exception:
        result["error"] = "Update did not finish. Review the saved backup and Git checkout before trying again."
        if moved:
            try:
                # --keep refuses to overwrite new local edits during rollback.
                git("reset", "--keep", previous)
                install = "." + ("[" + ",".join(plan.get("extras", [])) + "]" if plan.get("extras") else "")
                command(sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-e", install)
                command(sys.executable, "-m", "pip", "check")
                command(sys.executable, "-c", "from bird.app import create_app")
                result["state"] = "rolled_back"
            except Exception:
                result["error"] = "Update and automatic rollback did not finish. Inspect the checkout and backup on this computer."
    result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result["state"] == "installed"


if __name__ == "__main__":
    path = Path(sys.argv[1])
    result_path = path.parent / "result.json"
    plan = json.loads(path.read_text(encoding="utf-8"))
    sys.exit(0 if run(plan, result_path) else 1)
