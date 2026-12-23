import asyncio
import sys
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, WebSocketDisconnect
from fastapi.testclient import TestClient

from virthouse.api.v1.vms import router


@pytest.fixture
def console():
    app = FastAPI()
    app.include_router(router)
    vm = SimpleNamespace(id="guest", status="ready", ssh_port=22000, pid=123, base_image="demo.qcow2")
    app.state.vms = {vm.id: vm}
    with TestClient(app, base_url="http://localhost", client=("127.0.0.1", 43210)) as client:
        yield client, vm


def test_guest_ssh_policy(console):
    client, vm = console
    for origin, user, status in [
        ("https://other.example", "guest", "ready"),
        ("http://localhost", "-bad", "ready"),
        ("http://localhost", "guest", "stopped"),
    ]:
        vm.status = status
        with pytest.raises(WebSocketDisconnect) as error:
            with client.websocket_connect(f"ws://localhost/vms/guest/ssh?user={user}", headers={"origin": origin}):
                pytest.fail("unexpected connection")
        assert error.value.code == 1008


@pytest.mark.parametrize('image, user, managed', [
    ('demo.qcow2', 'virthouse', True),
    ('ubuntu.qcow2', 'virthouse', True),
    ('ubuntu.qcow2', 'root', False),
    ('windows-server-2025-q35.qcow2', 'virthouse', True),
    ('windows-server-2025-q35.qcow2', 'guest', False),
    ('windows-server-2025.qcow2', 'virthouse', False),
    ('windows-q35-4.qcow2', 'virthouse', True),
    ('windows-q35-4.qcow2', 'guest', False),
    ('windows-q35-5.qcow2', 'virthouse', False),
])
def test_guest_ssh_terminal(console, monkeypatch, tmp_path, image, user, managed):
    client, vm = console
    vm.base_image = image
    vm.managed_ssh = 'windows' if image == 'windows-q35-4.qcow2' else None
    from virthouse.vm import console_keys
    monkeypatch.setenv('VIRTHOUSE_UBUNTU_SSH_IMAGES', 'ubuntu.qcow2')
    monkeypatch.setenv('VIRTHOUSE_WINDOWS_SSH_IMAGE', 'demo.qcow2')
    monkeypatch.setenv('VIRTHOUSE_WINDOWS_SSH_IMAGES', 'other.qcow2, windows-server-2025-q35.qcow2')
    monkeypatch.setattr(console_keys, '_keys', SimpleNamespace(name=str(tmp_path)))
    client.app.state.vms['guest'].qga_socket = 'test.sock'
    (tmp_path / 'guest-123.hosts').touch()
    spawn = asyncio.create_subprocess_exec
    children = []

    async def fake_ssh(*args, **kwargs):
        assert args[:3] == ("setsid", "--ctty", "ssh")
        assert args[-5:] == ("-p", "22000", "-l", user, "127.0.0.1")
        assert ('BatchMode=yes' in args) == managed
        assert ('StrictHostKeyChecking=yes' in args) == managed
        assert ('PubkeyAuthentication=no' in args) != managed
        child = await spawn(*args[:2], sys.executable, "-c",
                            "import termios; print(input(), termios.tcgetwinsize(0))", **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_ssh)
    with client.websocket_connect(f"ws://localhost/vms/guest/ssh?user={user}", headers={"origin": "http://localhost"}) as ws:
        ws.send_text("120x40")
        ws.send_bytes(b"hello\r")
        assert ws.receive_bytes() == b"hello (40, 120)\r\n"
        assert ws.receive()["type"] == "websocket.close"
    assert children[0].returncode == 0
