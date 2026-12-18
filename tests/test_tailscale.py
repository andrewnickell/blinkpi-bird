import subprocess
from contextlib import nullcontext

import pytest

from bird import tailscale


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(tailscale.shutil, "which", lambda name: name)
    data = {"BackendState": "Running", "Self": {"Online": True, "DNSName": "pi.home.ts.net."},
            "Peer": {"secret": {}}, "AuthURL": "secret", "TailscaleIPs": ["100.70.2.1"]}
    config = {}
    monkeypatch.setattr(tailscale, "_read", lambda exe, *args: data if args == ("status",) else config)
    return data, config


@pytest.mark.parametrize("backend,state", [("NeedsLogin", "login"), ("NeedsMachineAuth", "approval"),
                                           ("Stopped", "stopped"), ("Starting", "offline")])
def test_disconnected(client, backend, state):
    client[0]["BackendState"] = backend
    result = tailscale.status(8088)
    assert result["state"] == state and result["url"] is None
    assert "secret" not in str(result)


def test_client_errors(monkeypatch):
    monkeypatch.setattr(tailscale.shutil, "which", lambda name: None)
    assert tailscale.status(8088)["state"] == "missing"
    monkeypatch.setattr(tailscale.shutil, "which", lambda name: name)

    def timeout(*args):
        raise subprocess.TimeoutExpired("tailscale", 4)

    monkeypatch.setattr(tailscale, "_read", timeout)
    assert tailscale.status(8088)["state"] == "unavailable"


def test_direct_listener(client, monkeypatch):
    def connect(address, timeout):
        assert address == ("100.70.2.1", 9000)
        return nullcontext()

    monkeypatch.setattr(tailscale.socket, "create_connection", connect)
    assert tailscale.status(9000)["url"] == "http://100.70.2.1:9000"
    client[0]["Self"]["Online"] = False
    assert tailscale.status(9000)["state"] == "offline"


def test_private_serve_only(client, monkeypatch):
    def refused(*args, **kwargs):
        raise ConnectionRefusedError()

    monkeypatch.setattr(tailscale.socket, "create_connection", refused)
    _, config = client
    key = "pi.home.ts.net:443"
    config.update(TCP={"443": {"HTTPS": True}},
                  Web={key: {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8088"}}}})
    assert tailscale.status(8088)["url"] == "https://pi.home.ts.net"
    assert tailscale.status(9000)["state"] == "local_only"
    config["AllowFunnel"] = {key: True}
    assert tailscale.status(8088)["url"] is None
