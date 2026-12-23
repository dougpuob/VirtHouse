"""VM spec, allocation, and API error paths. These tests do not start QEMU."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from virthouse.config.loader import load_config
from virthouse.config.models import SystemConfig
from admin_app import create_app
from virthouse.vm.errors import VmError
from virthouse.vm.models import RuntimeRecord, VmSpec
from virthouse.vm.network import assign_subnet, next_ordinal
from virthouse.vm.overlay import qemu_img_argv
from virthouse.vm.process import qemu_argv
from virthouse.vm.resources import ensure_capacity

REPO_ROOT = Path(__file__).resolve().parents[1]


def _config() -> SystemConfig:
    cfg = load_config(REPO_ROOT / "config" / "system.yaml")
    cfg.resources.reserve_memory_mb = 0
    cfg.resources.reserve_cpus = 0
    cfg.resources.max_vm_memory_mb = 0
    cfg.resources.max_vm_cpus = 0
    return cfg


def test_rvm_uses_private_uefi_vars_for_ubuntu_desktop() -> None:
    from virthouse.vm.manager import _boot_options

    spec = VmSpec(name="desktop", base_image="ubuntu2404-q35.qcow2", cpus=4, memory_mb=4096)
    args, sata = _boot_options(spec)
    assert not sata
    assert "readonly=on" in args[1] and "OVMF_CODE" in args[1]
    assert "snapshot=on" in args[3] and "OVMF_VARS" in args[3]
    spec.extra_qemu_args = ["-bios", "custom.fd"]
    assert _boot_options(spec) == ([], False)
    spec.extra_qemu_args = []
    spec.base_image = "legacy.qcow2"
    assert _boot_options(spec) == ([], False)


def test_custom_windows_image_uses_catalog_template(tmp_path: Path) -> None:
    from virthouse.config.images import ImageCatalog, load_images, save_images, upsert_image
    from virthouse.vm.manager import _boot_options

    spec = VmSpec(name="custom", base_image="custom.qcow2", cpus=6, memory_mb=8192)
    catalog = upsert_image(ImageCatalog(), spec.name, spec.base_image, "usable", "windows-11")
    path = save_images(catalog, tmp_path / "images.yaml")
    image = load_images(path).images[0]
    assert image.template_id == "windows-11"
    args, sata = _boot_options(spec, image.template_id)
    assert sata
    assert "OVMF_CODE" in args[1] and "OVMF_VARS" in args[3]


def test_assign_subnet_steps_the_third_octet() -> None:
    assert assign_subnet("192.168.100.0/24", 0) == (
        "192.168.100.0/24",
        "192.168.100.1",
        "192.168.100.2",
    )
    assert assign_subnet("192.168.100.0/24", 1) == (
        "192.168.101.0/24",
        "192.168.101.1",
        "192.168.101.2",
    )


def test_next_ordinal_skips_a_used_subnet() -> None:
    assert next_ordinal("192.168.100.0/24", {"192.168.100.0/24"}) == 1


def test_memory_insufficient_message() -> None:
    spec = VmSpec(name="a", base_image="base.qcow2", cpus=1, memory_mb=8192)
    with pytest.raises(VmError, match="memory insufficient \\(need 8192MB, available 4096MB\\)"):
        ensure_capacity(
            spec,
            _config(),
            host_memory_mb=4096,
            host_cpus=8,
            used_memory_mb=0,
            used_cpus=0,
        )


def test_qemu_commands_use_overlay_and_assigned_address(tmp_path: Path) -> None:
    record = RuntimeRecord(
        id="abc",
        name="demo",
        status="starting",
        base_image="base.qcow2",
        cpus=2,
        memory_mb=1024,
        overlay=str(tmp_path / "abc.qcow2"),
        qmp_socket=str(tmp_path / "abc.sock"),
        vnc_port=5900,
        ssh_port=22000,
        subnet="192.168.100.0/24",
        gateway="192.168.100.1",
        guest_ip="192.168.100.2",
    )
    argv = qemu_argv("qemu-system-x86_64", record, ["-serial", "none"], kvm=False)
    assert argv[:3] == ["qemu-system-x86_64", "-name", "abc"]
    assert "-accel" in argv and argv[argv.index("-accel") + 1] == "tcg"
    assert f"file={record.overlay},if=virtio,format=qcow2" in argv
    windows = qemu_argv("qemu-system-x86_64", record, [], kvm=True, sata=True)
    assert f"file={record.overlay},if=none,id=satahd,format=qcow2" in windows
    assert "ide-hd,drive=satahd,bus=ide.3" in windows
    assert "net=192.168.100.0/24,host=192.168.100.1,dhcpstart=192.168.100.2" in "".join(argv)
    for command in (argv, windows):
        assert command[command.index('-netdev') + 1].endswith(',hostfwd=tcp:127.0.0.1:22000-192.168.100.2:22')
    assert argv[-2:] == ["-serial", "none"]
    assert "virtio-serial" not in argv
    record.qga_socket = str(tmp_path / "abc.qga.sock")
    with_agent = qemu_argv("qemu-system-x86_64", record, ["-serial", "none"], kvm=False)
    assert f"socket,id=qga0,path={record.qga_socket},server=on,wait=off" in with_agent
    assert "virtserialport,chardev=qga0,name=org.qemu.guest_agent.0" in with_agent
    assert with_agent[-2:] == ["-serial", "none"]
    assert qemu_img_argv(tmp_path / "base.qcow2", tmp_path / "abc.qcow2") == [
        "qemu-img",
        "create",
        "-f",
        "qcow2",
        "-b",
        str(tmp_path / "base.qcow2"),
        "-F",
        "qcow2",
        str(tmp_path / "abc.qcow2"),
    ]


def test_api_rejects_unknown_vm_and_bad_spec() -> None:
    app = create_app(_config())
    with TestClient(app) as client:
        missing = client.get("/api/v1/vms/nope")
        assert missing.status_code == 404
        assert missing.json()["detail"] == "vm not found: nope"

        passthrough = client.post(
            "/api/v1/vms",
            json={
                "name": "demo",
                "base_image": "base.qcow2",
                "cpus": 1,
                "memory_mb": 512,
                "passthrough": ["0000:01:00.0"],
            },
        )
        assert passthrough.status_code == 400
        assert passthrough.json()["detail"] == "passthrough is not implemented"

        listed = client.get("/api/v1/vms")
        assert listed.status_code == 200
        assert listed.json() == []


def test_api_reports_insufficient_memory() -> None:
    cfg = _config()
    cfg.resources.reserve_memory_mb = 10**9
    app = create_app(cfg)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/vms",
            json={"name": "demo", "base_image": "base.qcow2", "cpus": 1, "memory_mb": 512},
        )
        assert response.status_code == 400
        assert response.json()["detail"].startswith("memory insufficient")


def test_rvm_avoids_packer_and_external_listeners(monkeypatch) -> None:
    import socket
    from virthouse.vm import manager

    assert min(manager._RVM_PORTS) >= 6000
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        monkeypatch.setattr(manager, "_RVM_PORTS", [listener.getsockname()[1]])
        with pytest.raises(VmError, match="No VNC port"):
            manager.VmManager(_config())._next_vnc_port()


def test_vnc_failure_message(tmp_path) -> None:
    from virthouse.vm import manager

    record = manager.VmManager(_config())._new_record(
        VmSpec(name="test", base_image="test.qcow2", cpus=1, memory_mb=1024)
    )
    record.qmp_socket = str(tmp_path / "test.sock")
    (tmp_path / "test.log").write_text("qemu: -vnc 127.0.0.1:200: Address already in use")
    assert f"VNC port {record.vnc_port} is already in use" in manager._boot_error(record, 1)


async def test_vm_start_timestamp_tracks_each_qemu_launch(tmp_path, monkeypatch) -> None:
    from datetime import datetime, timezone
    from unittest.mock import AsyncMock, Mock

    from virthouse.vm import manager

    cfg = _config()
    cfg.paths.bases = cfg.paths.overlays = cfg.paths.qmp = str(tmp_path)
    (tmp_path / "base.qcow2").touch()
    vms = manager.VmManager(cfg)
    monkeypatch.setattr(vms, "_ensure_capacity", lambda spec: None)
    monkeypatch.setattr(vms, "_watch", AsyncMock())
    monkeypatch.setattr(manager.overlay_mod, "create_overlay", Mock())
    monkeypatch.setattr(manager.process_mod, "spawn", Mock(return_value=Mock(pid=123)))
    first = datetime(2026, 1, 15, 14, tzinfo=timezone.utc)
    second = first.replace(hour=15)
    monkeypatch.setattr(manager, "datetime", Mock(now=Mock(side_effect=[first, second])))

    vm = await vms.start(VmSpec(name="demo", base_image="base.qcow2", cpus=1, memory_mb=512))
    assert vms.list()[0].started_at == first
    assert vm.model_dump(mode="json")["started_at"] == "2026-01-15T14:00:00Z"
    await vms.reset(vm.id)
    assert vms.get(vm.id).started_at == second
    await vms.delete(vm.id)
    assert vm.started_at is None


async def test_managed_ssh_comes_only_from_the_booted_catalog_image(tmp_path, monkeypatch) -> None:
    from unittest.mock import AsyncMock, Mock
    from virthouse.config.images import ImageCatalog, upsert_image
    from virthouse.vm import manager

    cfg = _config()
    cfg.paths.bases = cfg.paths.overlays = cfg.paths.qmp = str(tmp_path)
    catalog = upsert_image(ImageCatalog(), "demo", "base.qcow2", "usable", "windows-11", "windows")
    vms = manager.VmManager(cfg, catalog=lambda: catalog)
    monkeypatch.setattr(vms, "_ensure_capacity", lambda spec: None)
    monkeypatch.setattr(vms, "_watch", AsyncMock())
    monkeypatch.setattr(manager.overlay_mod, "create_overlay", Mock())
    monkeypatch.setattr(manager.process_mod, "spawn", Mock(return_value=Mock(pid=123)))
    for file, expected in [("base.qcow2", "windows"), ("unlisted.qcow2", None)]:
        (tmp_path / file).touch()
        vm = await vms.start(VmSpec(name="demo", base_image=file, cpus=2, memory_mb=4096, managed_ssh="ubuntu"))
        assert vm.managed_ssh == expected
        await vms.delete(vm.id)


async def test_auto_destroy_after_reset_removes_only_temporary_disk(tmp_path, monkeypatch) -> None:
    import asyncio
    from unittest.mock import AsyncMock, Mock

    from virthouse.vm import manager

    cfg = _config()
    cfg.paths.bases = cfg.paths.overlays = cfg.paths.qmp = str(tmp_path)
    base = tmp_path / "base.qcow2"
    base.write_bytes(b"original")
    history = Mock()
    vms = manager.VmManager(cfg, history)
    monkeypatch.setattr(vms, "_ensure_capacity", lambda spec: None)
    monkeypatch.setattr(vms, "_basic_ready", AsyncMock(return_value=True))
    monkeypatch.setattr(manager.overlay_mod, "create_overlay", lambda base, overlay: overlay.touch())
    proc = Mock(pid=123)
    proc.poll.return_value = None
    monkeypatch.setattr(manager.process_mod, "spawn", Mock(return_value=proc))

    loop = asyncio.get_running_loop()
    clock = loop.time
    elapsed = 0
    monkeypatch.setattr(loop, "time", lambda: clock() + elapsed)
    spec = VmSpec(name="demo", base_image=base.name, cpus=2, memory_mb=4096, auto_destroy_minutes=10)
    vm = await vms.start(spec)
    assert vm.auto_destroy_minutes == 10
    first = vms._expirations[vm.id]
    elapsed = 300
    await vms.reset(vm.id)
    await vms._tasks[vm.id]
    assert vm.status == "ready"
    assert first.cancelled()
    expiry = vms._expirations[vm.id]
    elapsed = 899
    await asyncio.sleep(0.01)
    assert Path(vm.overlay).exists()
    assert not expiry.done()
    elapsed = 901
    await asyncio.wait_for(expiry, timeout=1)
    assert not vms.list() and not vms._expirations
    assert proc.send_signal.call_count == 2
    assert not Path(vm.overlay).exists()
    assert base.read_bytes() == b"original"
    assert "Auto-destroyed" in history.record.call_args.kwargs["message"]

    vm = await vms.start(spec)
    pending = vms._expirations[vm.id]
    await vms.delete(vm.id)
    assert pending.cancelled()
    vm = await vms.start(spec.model_copy(update={"auto_destroy_minutes": 0}))
    assert vm.id not in vms._expirations
    await vms.shutdown()
