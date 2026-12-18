"""Read the local Tailscale client's state without exposing its peer inventory."""
import ipaddress
import json
import platform
import re
import shutil
import socket
import subprocess


def _read(executable, *args):
    result = subprocess.run(
        [executable, *args, "--json"], capture_output=True, timeout=4, check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    data = json.loads(result.stdout)
    if not isinstance(data, dict):
        raise ValueError("Invalid Tailscale status")
    return data


def _serve_url(config, hostname, port):
    if not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+\.ts\.net", hostname):
        return None
    for key, site in (config.get("Web") or {}).items():
        host, _, number = key.rpartition(":")
        if host != hostname or not number.isdigit() or not 0 < int(number) <= 65535:
            continue
        if (config.get("AllowFunnel") or {}).get(key):
            continue
        if not (config.get("TCP") or {}).get(number, {}).get("HTTPS"):
            continue
        target = (site.get("Handlers") or {}).get("/", {}).get("Proxy", "")
        if target.rstrip("/") in {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}:
            return f"https://{host}" + ("" if number == "443" else f":{number}")
    return None


def status(port):
    info = {"platform": platform.system(), "port": port, "url": None}
    executable = shutil.which("tailscale")
    if not executable:
        return info | {"state": "missing"}
    try:
        data = _read(executable, "status")
    except (OSError, ValueError, subprocess.SubprocessError):
        return info | {"state": "unavailable"}
    state = data.get("BackendState")
    if state != "Running":
        return info | {"state": {"NeedsLogin": "login", "NeedsMachineAuth": "approval",
                                  "Stopped": "stopped"}.get(state, "offline")}
    node = data.get("Self") or {}
    if node.get("Online") is False:
        return info | {"state": "offline"}
    hostname = (node.get("DNSName") or "").rstrip(".").lower()
    try:
        url = _serve_url(_read(executable, "serve", "status"), hostname, port)
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        url = None
    if url:
        return info | {"state": "https", "url": url}
    for address in data.get("TailscaleIPs") or node.get("TailscaleIPs") or []:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if ip not in ipaddress.ip_network("100.64.0.0/10"):
            continue
        try:
            with socket.create_connection((str(ip), port), timeout=1):
                return info | {"state": "direct", "url": f"http://{ip}:{port}"}
        except OSError:
            break
    return info | {"state": "local_only"}
