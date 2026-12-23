"""Run through the browser gate, real peer protocol and VM manager with fake hardware."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import time
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from test_peers import API, LOCAL, host, server, signin, wait
from virthouse.config.images import ImageCatalog, UsableImage
from virthouse.host import devices, vfio
from virthouse.vm import process, overlay

ADMIN = "/api/v1/devices"
SETTINGS = "/api/v1/config/device-lease"
CLI = "/api/v1/cli"
CARD = devices.Device("0000:04:00.0", "HTX301", "20f8:2029", "vfio-pci", "22", "",
                      ("-device", "vfio-pci,host=0000:04:00.0"))
SPEC = dict(base_image="test.qcow2", cpus=1, memory_mb=64)


def token(client, name, grant=True):
    data = client.post("/api/v1/auth/tokens", json={"name": name}).json()
    if grant:
        assert client.put(ADMIN + "/grant", json=dict(id=data["id"], enabled=True)).is_success
    return data["id"], {"Authorization": "Bearer " + data["token"]}


def prepare(app, client, path):
    app.state.devices.scan = lambda: {CARD.id: CARD}
    app.state.config.paths.bases = str(path)
    app.state.config.paths.overlays = str(path)
    app.state.config.paths.qmp = str(path)
    app.state.config.resources.reserve_cpus = 0
    app.state.config.resources.reserve_memory_mb = 0
    (path / SPEC["base_image"]).touch()
    app.state.images = ImageCatalog(images=[UsableImage(name="test", file=SPEC["base_image"], status="usable")])
    policy = dict(id=CARD.id, fingerprint=CARD.fingerprint, enabled=True)
    assert client.put(ADMIN + "/policy", json=policy).is_success


@pytest.fixture
def hardware(monkeypatch, tmp_path):
    proc = Mock(pid=1234, returncode=0)
    proc.poll.return_value = None
    spawn = Mock(return_value=proc)
    monkeypatch.setattr(process, "spawn", spawn)
    monkeypatch.setattr(overlay, "create_overlay", lambda *a: None)
    monkeypatch.setenv("VIRTHOUSE_CLI_SOCKET", str(tmp_path / "cli" / "test.sock"))
    return spawn


def reserve(client, headers, target="local"):
    return client.post(CLI + "/devices/lock", headers=headers, json=dict(device=CARD.id, host=target))


def view(client):
    return client.get(ADMIN).json()["hosts"][0]["devices"][0]


def test_ownership_expiry_and_revocation(tmp_path, hardware, monkeypatch):
    app = host(tmp_path)
    with TestClient(app, **LOCAL) as client:
        assert client.get(ADMIN).status_code == 401
        signin(client)
        prepare(app, client, tmp_path)
        _, denied = token(client, "denied", False)
        assert reserve(client, denied).status_code == 403
        owner, a = token(client, "runner")
        _, b = token(client, "other")
        lease = reserve(client, a).json()
        assert lease["ttl"] == 60
        assert reserve(client, b).status_code == 409
        row = view(client)
        assert row["state"] == "locked" and row["owner"] == "runner" and 0 < row["remaining"] <= 60
        handle = {"lease": lease["lease"]}
        assert client.post(CLI + "/devices/unlock", headers=b, json=handle).status_code == 409
        assert client.post(CLI + "/vms", headers=b, json={**SPEC, **handle}).status_code == 409
        assert client.post(CLI + "/devices/unlock", headers=a, json=handle).status_code == 204
        assert view(client)["state"] == "available"
        assert reserve(client, a).is_success
        assert client.delete("/api/v1/auth/tokens/" + owner).is_success
        assert view(client)["state"] == "available"
        monkeypatch.setattr(devices, "TTL", .05)
        expired = reserve(client, b).json()
        time.sleep(.12)
        assert not app.state.devices.leases
        assert client.post(CLI + "/vms", headers=b, json={**SPEC, "lease": expired["lease"]}).status_code == 409


def test_handoff_failure_change_and_exit(tmp_path, hardware):
    app = host(tmp_path)
    with TestClient(app, **LOCAL) as client:
        signin(client)
        prepare(app, client, tmp_path)
        _, headers = token(client, "runner")

        def start(lease):
            return client.post(CLI + "/vms", headers=headers, json={**SPEC, "lease": lease})

        lease = reserve(client, headers).json()["lease"]
        app.state.devices.scan = lambda: {CARD.id: replace(CARD, blocked="shared")}
        assert start(lease).status_code == 409
        assert view(client)["state"] == "blocked"
        prepare(app, client, tmp_path)
        hardware.side_effect = OSError("spawn failed")
        assert start(reserve(client, headers).json()["lease"]).status_code == 400
        assert view(client)["state"] == "available"
        hardware.side_effect = None
        lease = reserve(client, headers).json()["lease"]
        vm = start(lease).json()
        assert start(lease).status_code == 409
        assert list(CARD.args) == hardware.call_args.args[0][-2:]
        row = view(client)
        assert row["vm"] == vm["id"] and row["state"] == "occupied" and row["elapsed"] >= 0
        assert row["remaining"] is None
        assert reserve(client, headers).status_code == 409
        hardware.return_value.poll.return_value = 0
        for _ in range(40):
            if view(client)["state"] == "available":
                break
            time.sleep(.05)
        assert view(client)["state"] == "available"


def test_paired_runner_end_to_end(tmp_path, hardware, monkeypatch):
    a, b = host(tmp_path / "a"), host(tmp_path / "b")
    with server(b) as (target, url), server(a) as (entry, origin):
        prepare(b, target, tmp_path / "b")
        code = target.post(API + "/invite").json()["code"]
        assert entry.post(API + "/join", json={"address": url, "code": code}).is_success
        request = wait(target, "review")["session"]
        assert target.post(API + "/sessions/" + request["id"] + "/approve").is_success
        peer = wait(entry, None)["peers"][0]["id"]
        owner, auth = token(entry, "runner")
        assert entry.get(CLI + "/devices", headers=auth).json()["hosts"][1]["error"]
        grant = dict(id=request["remote"]["id"], enabled=True)
        assert target.put(ADMIN + "/grant", json=grant).is_success
        row = entry.get(CLI + "/devices", headers=auth).json()["hosts"][1]["devices"][0]
        assert row["id"] == CARD.id and row["state"] == "available"
        assert entry.put(SETTINGS, json={"seconds": 30}).is_success
        assert target.put(SETTINGS, json={"seconds": 180}).is_success
        assert reserve(entry, auth).status_code == 409  # Omitted host selects entry only.
        reservation = reserve(entry, auth, peer[:12]).json()
        assert reservation["ttl"] == 180
        lease = reservation["lease"]
        assert target.put(SETTINGS, json={"seconds": 10}).is_success
        assert view(target)["state"] == "locked"
        locked = entry.get(CLI + "/devices", headers=auth).json()["hosts"][1]["devices"][0]
        assert locked["ttl"] == 180 and 150 < locked["remaining"] <= 180
        assert entry.post(CLI + "/devices/images", headers=auth, json={"lease":lease}).json()["images"][0]["file"] == SPEC["base_image"]
        vm = entry.post(CLI + "/vms", json={**SPEC, "lease": lease}, headers=auth)
        assert vm.is_success, vm.text
        vm_id = vm.json()["id"]
        assert vm_id.startswith(peer + ".")
        assert view(target)["state"] == "occupied"
        worker = tmp_path / "echo-worker"
        worker.write_text("#!/bin/sh\ncat\n")
        worker.chmod(0o700)
        monkeypatch.setenv("VIRTHOUSE_CLI_BINARY", str(worker))
        data = bytes(range(256)) * 600
        result = entry.post(CLI + "/vms/" + vm_id + "/worker", content=data, headers=auth)
        assert result.content == bytes(5) + data
        assert entry.delete(CLI + "/vms/" + vm_id, headers=auth).is_success
        assert view(target)["state"] == "available"
        assert reserve(entry, auth, peer).json()["ttl"] == 10
        assert entry.delete("/api/v1/auth/tokens/" + owner).is_success
        assert view(target)["state"] == "available"


def test_sysfs_checks(tmp_path):
    root = tmp_path / "bus"
    pci = root / "pci/devices" / CARD.id
    pci.mkdir(parents=True)
    for f, value in (("vendor", "0x20f8"), ("device", "0x2029"), ("class", "0x120000")):
        (pci / f).write_text(value)
    assert "IOMMU" in devices.inventory(root, tmp_path)[CARD.id].blocked
    group = tmp_path / "22"
    (group / "devices").mkdir(parents=True)
    (group / "devices" / CARD.id).touch()
    (pci / "iommu_group").symlink_to(group)
    assert devices.inventory(root, tmp_path)[CARD.id].can_prepare_vfio
    (pci / "class").write_text("0x020000")
    assert not devices.inventory(root, tmp_path)[CARD.id].can_prepare_vfio
    (pci / "class").write_text("0x120000")
    (tmp_path / "vfio-pci").mkdir()
    (pci / "driver").symlink_to(tmp_path / "vfio-pci")
    (tmp_path / "vfio").mkdir()
    for node in ("22", "vfio"):
        (tmp_path / "vfio" / node).touch()
    assert devices.inventory(root, tmp_path)[CARD.id] == CARD
    (group / "devices/other").touch()
    assert "Shared" in devices.inventory(root, tmp_path)[CARD.id].blocked
    assert not devices.inventory(root, tmp_path)[CARD.id].can_prepare_vfio


def test_prepare_vfio_admin_only_and_separate_enable(tmp_path, hardware, monkeypatch):
    app = host(tmp_path)
    endpoint = ADMIN + "/vfio"
    body = dict(id=CARD.id, fingerprint=CARD.fingerprint, group=CARD.group)
    blocked = replace(CARD, driver="", blocked="Requires vfio-pci", can_prepare_vfio=True)
    invoke = Mock(side_effect=vfio.HostApproval())
    monkeypatch.setattr(vfio, "invoke", invoke)
    with TestClient(app, **LOCAL) as client:
        assert client.post(endpoint, json=body, headers={"Authorization": "Bearer vh_x"}).status_code == 401
        signin(client)
        pool = app.state.devices
        pool.scan = lambda: {CARD.id: blocked}
        assert view(client)["can_prepare_vfio"]
        for invalid in ({"fingerprint": "old"}, {"group": "1"}, {"id": "../device"}):
            assert client.post(endpoint, json={**body, **invalid}).status_code == 409
        pool.write("INSERT INTO device_busy VALUES (?,?)", CARD.id, "vm")
        assert not view(client)["can_prepare_vfio"]
        assert client.post(endpoint, json=body).status_code == 409
        pool.write("DELETE FROM device_busy WHERE device=?", CARD.id)
        invoke.assert_not_called()
        assert client.post(endpoint, json=body).json()["command"].endswith("vfio.py 0000:04:00.0 20f8:2029 22")
        invoke.side_effect = vfio.SetupError("Module unavailable")
        assert client.post(endpoint, json=body).status_code == 503
        invoke.side_effect = None
        assert client.post(endpoint, json=body).status_code == 409  # still blocked after invocation

        def bind(device):
            assert device == blocked and device.id in pool.preparing
            pool.scan = lambda: {CARD.id: CARD}

        invoke.side_effect = bind
        assert client.post(endpoint, json=body).json()["ready"]
        assert view(client)["state"] == "disabled"
        assert client.put(ADMIN + "/policy", json={**body, "enabled": True}).is_success
        _, auth = token(client, "runner")
        assert client.get(CLI + "/devices", headers=auth).json()["hosts"][0]["devices"][0]["state"] == "available"
        assert reserve(client, auth).is_success
        assert client.post(endpoint, json=body).status_code == 409


def test_exclusive_race_and_handoff_outlives_expiry(tmp_path, hardware, monkeypatch):
    app = host(tmp_path)
    with TestClient(app, **LOCAL) as client:
        signin(client)
        prepare(app, client, tmp_path)
        runners = [token(client, f"runner-{i}")[1] for i in range(2)]
        monkeypatch.setattr(devices, "TTL", .25)
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(lambda h: reserve(client, h), runners))
        assert sorted(r.status_code for r in results) == [200, 409]
        index = next(i for i, result in enumerate(results) if result.is_success)
        lease = results[index].json()["lease"]
        vm = client.post(CLI + "/vms", headers=runners[index], json={**SPEC, "lease": lease}).json()
        time.sleep(.35)
        assert view(client)["state"] == "occupied"
        assert reserve(client, runners[1-index]).status_code == 409
        assert client.delete(CLI + "/vms/" + vm["id"], headers=runners[index]).is_success
        assert reserve(client, runners[1-index]).is_success


def test_orphan_blocks_reuse_after_restart(tmp_path, hardware):
    app = host(tmp_path)
    with TestClient(app, **LOCAL) as client:
        signin(client)
        prepare(app, client, tmp_path)
        _, headers = token(client, "runner")
        app.state.devices.write("INSERT INTO device_busy VALUES (?,?)", CARD.id, "old-vm")
    restarted = host(tmp_path)
    with TestClient(restarted, **LOCAL) as client:
        signin(client)
        restarted.state.devices.scan = lambda: {CARD.id: CARD}
        assert view(client)["orphan"]
        assert reserve(client, headers).status_code == 409
        assert client.post(ADMIN + "/recover", json={"id": CARD.id, "vm": "old-vm"}).is_success
        assert reserve(client, headers).is_success


def test_usb_identity_and_protected_input(tmp_path):
    usb = tmp_path / "usb/devices/1-2"
    interface = usb / "1-2:1.0"
    interface.mkdir(parents=True)
    for filename, value in {"idVendor":"1234", "idProduct":"abcd", "bDeviceClass":"00",
                            "devnum":"7", "busnum":"1", "serial":"serial1"}.items():
        (usb / filename).write_text(value)
    node = tmp_path / "bus/usb/001/007"
    node.parent.mkdir(parents=True)
    node.touch()
    (interface / "bInterfaceClass").write_text("ff")
    card = devices.inventory(tmp_path, tmp_path)["usb:1-2"]
    assert not card.blocked and str(node) in card.args[-1]
    (usb / "serial").write_text("serial2")
    assert devices.inventory(tmp_path, tmp_path)["usb:1-2"].fingerprint != card.fingerprint
    (interface / "bInterfaceClass").write_text("03")
    assert devices.inventory(tmp_path, tmp_path)["usb:1-2"].blocked

def test_admin_lease_setting_persists_and_only_affects_new_locks(tmp_path, hardware):
    app = host(tmp_path)
    with TestClient(app, **LOCAL) as client:
        assert client.get(SETTINGS).status_code == 401
        assert client.put(SETTINGS, json={"seconds": 5}).status_code == 401
        signin(client)
        prepare(app, client, tmp_path)
        _, headers = token(client, "lease-runner")
        assert client.get(SETTINGS).json() == {"seconds": 60}
        for invalid in [0, -1, 86401, True, 1.5, "90", None]:
            assert client.put(SETTINGS, json={"seconds": invalid}).status_code == 422
        assert client.put(SETTINGS, json={"seconds": 86400}).is_success
        assert view(client)["ttl"] == 86400
        old = reserve(client, headers).json()
        assert old["ttl"] == 86400
        assert client.put(SETTINGS, json={"seconds": 1}).is_success
        assert view(client)["remaining"] > 86000
        assert client.post(CLI + "/devices/unlock", headers=headers, json={"lease": old["lease"]}).is_success
        assert reserve(client, headers).json()["ttl"] == 1
        assert client.put(SETTINGS, json={"seconds": 120}).is_success
        time.sleep(1.1)
        assert not app.state.devices.leases
        assert view(client)["state"] == "available"
        assert client.post("/api/v1/auth/logout").is_success
        assert client.put(SETTINGS, headers=headers, json={"seconds": 100}).status_code == 401
    restarted = host(tmp_path)
    with TestClient(restarted, **LOCAL) as client:
        signin(client)
        prepare(restarted, client, tmp_path)
        assert client.get(SETTINGS).json() == {"seconds": 120}
        assert reserve(client, headers).json()["ttl"] == 120
