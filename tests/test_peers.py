"""Two independent hosts, real peer WebSockets and the ordinary browser login gate."""
import socket
import threading
import time
from contextlib import contextmanager

import pytest
import uvicorn
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from virthouse.api import peers
from virthouse.config.loader import load_config
from virthouse.history.store import HistoryStore
from virthouse.host.pairing import PATH, endpoint
from virthouse.main import create_app

API = "/api/v1/auth/peers"
LOCAL = dict(base_url="http://localhost", client=("127.0.0.1", 1234))


def host(path):
    return create_app(load_config(), history=HistoryStore(path / "history.db"))


def signin(client):
    data = {"username": "admin", "password": "admin"}
    if client.post("/api/v1/auth/login", json=data).json()["must_change"]:
        assert client.put("/api/v1/auth/password", json={"current_password": "admin", "new_password": "admin"}).is_success


def wait(client, phase):
    for _ in range(125):
        state = client.get(API).json()
        if (state["session"] or {}).get("phase") == phase:
            return state
        time.sleep(.02)
    pytest.fail(str(state))


@contextmanager
def server(app):
    import httpx
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = "http://127.0.0.1:%d" % sock.getsockname()[1]
        service = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=service.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if service.started:
                    break
                time.sleep(.01)
            assert service.started
            with httpx.Client(base_url=address, trust_env=False) as client:
                signin(client)
                yield client, address
        finally:
            service.should_exit = True
            thread.join(5)
            assert not thread.is_alive()


def test_web_admin_gate_and_one_time_display(tmp_path):
    app = host(tmp_path)
    with TestClient(app, **LOCAL) as client:
        assert client.get(API).status_code == 401
        assert client.post(API + "/invite", headers={"Authorization": "Bearer vh_x"}).status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(PATH, headers={"origin": "http://localhost", "x-virthouse-peer": "1"}):
                pytest.fail("browser on machine endpoint")
        signin(client)
        assert client.post(API + "/invite", headers={"Origin": "https://foreign.invalid"}).status_code == 403
        assert "some-secret" not in client.post(API + "/join", json={"code": "some-secret"}).text
        response = client.post(API + "/invite")
        assert response.headers["cache-control"] == "no-store"
        code = response.json()["code"]
        assert code.isdigit() and len(code) == 8
        assert "code" not in client.get(API).json()["session"]
        assert client.post(API + "/invite").status_code == 409
        url = API + "/sessions/" + response.json()["id"]
        assert client.post(url + "/approve").status_code == 409
        assert client.post(url + "/cancel").status_code == 204
        assert client.post(url + "/cancel").status_code == 409


def test_pair_verify_reload_and_revoke(tmp_path):
    with server(host(tmp_path / "b")) as (b, address):
        with TestClient(host(tmp_path / "a"), **LOCAL) as a:
            signin(a)
            invitation = b.post(API + "/invite").json()
            data = {"address": address, "code": invitation["code"]}
            assert a.post(API + "/join", json=data).status_code == 202
            request = wait(b, "review")["session"]
            assert request["id"] != invitation["id"]
            assert wait(a, "waiting")["peers"] == []
            assert b.post(API + "/sessions/" + request["id"] + "/approve").status_code == 204
            peer = wait(a, None)["peers"][0]
            other = wait(b, None)["peers"][0]
            assert other["id"] == request["remote"]["id"]
            assert peer["id"] == b.get(API).json()["host"]["id"]
            assert peer["address"] == address and not other["address"]
            assert a.post(API + "/join", json=data).is_success
            assert wait(a, None)["notice"]
            assert b.get(API).json()["session"] is None
        with TestClient(host(tmp_path / "a"), **LOCAL) as a:
            signin(a)
            assert a.get(API).json()["host"]["id"] == other["id"]
            url = API + "/" + peer["id"]
            assert a.post(url + "/check").is_success
            assert b.delete(API + "/" + other["id"]).status_code == 204
            assert a.post(url + "/check").status_code == 502
            assert a.delete(url).status_code == 204
            assert a.get(API).json()["peers"] == []


def test_reject_and_attempt_limit(tmp_path):
    with server(host(tmp_path / "b")) as (b, address), TestClient(host(tmp_path / "a"), **LOCAL) as a:
        signin(a)
        code = b.post(API + "/invite").json()["code"]
        wrong = f"{(int(code)+1) % 10**8:08d}"
        for _ in range(3):
            assert a.post(API + "/join", json={"address": address, "code": wrong}).is_success
            assert wait(a, None)["notice"]
        assert "Too many" in wait(b, None)["notice"]
        for cancel_on in (a, b):
            code = b.post(API + "/invite").json()["code"]
            assert a.post(API + "/join", json={"address": address, "code": code}).is_success
            wait(a, "waiting")
            wait(b, "review")
            session = cancel_on.get(API).json()["session"]
            assert cancel_on.post(API + "/sessions/" + session["id"] + "/cancel").is_success
            assert wait(a, None)["peers"] == wait(b, None)["peers"] == []


def test_expiry(tmp_path, monkeypatch):
    monkeypatch.setattr(peers, "LIFETIME", .1)
    with TestClient(host(tmp_path), **LOCAL) as client:
        signin(client)
        assert client.post(API + "/invite").is_success
        assert "expired" in wait(client, None)["notice"]


@pytest.mark.parametrize("address", ["ftp://example.org", "http://u:p@example.org", "example.org/path",
                                    "https://example.org?code=8", "http://", "host:0", "host:65536"])
def test_invalid_peer_address(address):
    with pytest.raises(ValueError):
        endpoint(address)

@pytest.mark.parametrize(("address", "expected"), [
    ("peer", "http://peer:8080"), ("192.0.2.10:9000", "http://192.0.2.10:9000"),
    ("https://peer.example.org/", "https://peer.example.org"), ("[::1]:8080", "http://[::1]:8080"),
])
def test_peer_origins(address, expected):
    assert endpoint(address) == expected


def test_cli_token_cannot_manage_pairing(tmp_path):
    app = host(tmp_path)
    with TestClient(app, **LOCAL) as client:
        signin(client)
        token = client.post("/api/v1/auth/tokens", json={"name": "runner"}).json()["token"]
        client.post("/api/v1/auth/logout")
        headers = {"Authorization": "Bearer " + token}
        assert client.post(API + "/invite", headers=headers).status_code == 401
        assert client.get(API, headers=headers).status_code == 401
        assert client.post("/api/v1/cli/peers/invite", headers=headers).status_code == 404
