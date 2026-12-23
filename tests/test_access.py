"""Exercise the actual login gate and CLI authorization with isolated app state."""
from contextlib import closing
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from virthouse.config.images import ImageCatalog, UsableImage
from virthouse.config.loader import load_config
from virthouse.main import create_app

AUTH = "/api/v1/auth"
CLI = "/api/v1/cli"
LOCAL = dict(base_url="http://localhost", client=("127.0.0.1", 1234))


class Machines:
    def __init__(self):
        self.vms = {}

    async def start(self, spec):
        vm = SimpleNamespace(id="cli-vm", pid=42, name=spec.name, status="ready")
        self.vms[vm.id] = vm
        return vm

    def list(self):
        return list(self.vms.values())

    def get(self, key):
        return self.vms[key]

    async def delete(self, key):
        del self.vms[key]


@pytest.fixture
def host(tmp_path, monkeypatch):
    monkeypatch.setenv("VIRTHOUSE_CLI_SOCKET", str(tmp_path / "private" / "cli.sock"))
    images = ImageCatalog(images=[UsableImage(name="test", file="test.qcow2", status="usable")])
    return create_app(load_config(), images=images, manager=Machines())


def login(client, password="admin"):
    return client.post(AUTH + "/login", json={"username": "admin", "password": password})


def change(client, current="admin", new="changed-password"):
    return client.put(AUTH + "/password", json={"current_password": current, "new_password": new})


def issue(client, name):
    r = client.post(AUTH + "/tokens", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def header(t):
    return {"Authorization": "Bearer " + t["token"]}


def test_admin_gate_and_session_rotation(host):
    with TestClient(host, **LOCAL) as client:
        assert client.get("/api/v1/health").is_success
        assert client.get("/api/v1/config").status_code == 401
        assert client.post("/api/v1/vms", json={}).status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/api/v1/resources/vnc"):
                pytest.fail("anonymous websocket")
        assert login(client, "bad").status_code == 401
        assert login(client).json()["must_change"]
        assert client.get(AUTH + "/tokens").status_code == 403
        assert client.get("/api/v1/config").status_code == 403
        assert change(client, new="").status_code == 400
        assert change(client).is_success
        assert client.get("/api/v1/config").is_success
        assert client.get(AUTH + "/tokens", headers={"Origin": "https://different.invalid"}).status_code == 403
        with closing(TestClient(host, **LOCAL)) as other:
            assert login(other).status_code == 401
            assert login(other, "changed-password").is_success
            assert change(client, "changed-password", "new-password").is_success
            assert other.get("/api/v1/config").status_code == 401
        assert client.post(AUTH + "/logout").is_success
        assert client.get(AUTH + "/tokens").status_code == 401


@pytest.mark.parametrize("password", ["a", " ", "admin", "密" * 257])
def test_any_nonempty_admin_password(host, password):
    with TestClient(host, **LOCAL) as client:
        assert login(client).json()["must_change"]
        assert change(client, new=password).json()["must_change"] is False
        assert client.post(AUTH + "/logout").is_success
        assert login(client, "").status_code == 401
        assert login(client, password).is_success
        assert change(client, password, "").status_code == 400
        assert change(client, password, "1").is_success
        assert login(client, "1").is_success


def test_no_first_setup_on_untrusted_host(host):
    with TestClient(host, base_url="https://other.example.org") as client:
        assert login(client).status_code == 403
        assert client.post(AUTH + "/tokens", json={"name": "test"}).status_code == 401


def test_token_with_empty_id_cannot_own_cli_requests(host):
    with TestClient(host, **LOCAL) as client:
        store = host.state.access
        token = store.issue("empty-id")
        with store.db:
            store.db.execute("UPDATE tokens SET id='' WHERE id=?", (token["id"],))
        response = client.get(CLI + "/vms", headers=header(token))
        assert response.status_code == 500
        assert "empty token ID" in response.json()["detail"]
        assert token["token"] not in response.text


def test_admin_can_grant_one_token_read_only_host_inventory(host):
    endpoint = CLI + "/vms?inventory=true"
    with TestClient(host, **LOCAL) as client:
        a = host.state.access.issue("viewer")
        b = host.state.access.issue("other")
        grant = AUTH + "/tokens/" + a["id"] + "/vm-list"
        host.state.vms.vms["web-vm"] = SimpleNamespace(
            id="web-vm", name="windows-q35-4", status="ready", pid=123, ssh_port=22001,
        )
        assert client.get(endpoint).status_code == 401
        assert client.put(grant, headers=header(a), json={"enabled": True}).status_code == 401
        limited = {"all_on_host": False, "vms": []}
        assert client.get(endpoint, headers=header(a)).json() == limited
        assert login(client).is_success
        assert change(client).is_success
        assert client.put(grant, json={"enabled": True}).status_code == 204
        assert client.get(endpoint, headers=header(a)).json() == {
            "all_on_host": True,
            "vms": [{"id": "web-vm", "name": "windows-q35-4", "status": "ready"}],
        }
        assert client.get(endpoint, headers=header(b)).json() == limited
        assert client.get(CLI + "/vms", headers=header(a)).json() == []
        assert client.post(CLI + "/vms/web-vm/worker", headers=header(a)).status_code == 404
        assert client.delete(CLI + "/vms/web-vm", headers=header(a)).status_code == 404
        assert client.put(grant, json={"enabled": False}).status_code == 204
        assert client.get(endpoint, headers=header(a)).json() == limited
        assert client.put(grant, json={"enabled": True}).status_code == 204
        assert client.delete(AUTH + "/tokens/" + a["id"]).status_code == 204
        assert client.get(endpoint, headers=header(a)).status_code == 401
        assert not host.state.access.db.execute("SELECT 1 FROM vm_list_grants").fetchone()


def test_token_scopes_persist_and_revoke_independently(host):
    with TestClient(host, **LOCAL) as client:
        login(client)
        assert change(client).is_success
        a = issue(client, "alpha")
        b = issue(client, "beta")
        assert client.post(AUTH + "/tokens", json={"name": " alpha "}).status_code == 409
        assert a["token"] != b["token"]
        assert a["token"] not in client.get(AUTH + "/tokens").text
        assert a["token"] not in client.get("/api/v1/history").text
        assert a["token"].encode() not in host.state.history.path.with_name("access.db").read_bytes()
        assert client.get(CLI + "/vms").status_code == 401
        assert client.get(CLI + "/vms", headers=header(a)).json() == []
        assert any(t["last_used_at"] for t in client.get(AUTH + "/tokens").json())
    with TestClient(host, **LOCAL) as client:
        assert client.get(AUTH + "/tokens", headers=header(a)).status_code == 401
        assert client.get("/api/v1/config", headers=header(a)).status_code == 401
        assert client.get(CLI + "/vms", headers=header(a)).is_success
        spec = {"base_image": "test.qcow2", "cpus": 1, "memory_mb": 1024}
        assert client.post(CLI + "/vms", headers=header(a), json={**spec, "extra_qemu_args": []}).status_code == 422
        assert client.post(CLI + "/vms", headers=header(a), json=spec).status_code == 201
        assert len(client.get(CLI + "/vms", headers=header(a)).json()) == 1
        assert client.get(CLI + "/vms", headers=header(b)).json() == []
        assert client.post(CLI + "/vms/cli-vm/worker", headers=header(b)).status_code == 404
        assert client.delete(CLI + "/vms/cli-vm", headers=header(b)).status_code == 404
        assert login(client, "changed-password").is_success
        assert client.delete(AUTH + "/tokens/" + a["id"]).status_code == 204
        assert not host.state.vms.list()
        assert client.get(CLI + "/vms", headers=header(a)).status_code == 401
        assert client.get(CLI + "/vms", headers=header(b)).is_success
