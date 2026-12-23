from pathlib import Path
import stat
from unittest.mock import Mock

import pytest

from virthouse.host import vfio


PCI = "0000:06:00.0"
ARGS = (PCI, "20f8:2029", "18", "1001")


@pytest.fixture
def sysfs(tmp_path, monkeypatch):
    path = tmp_path / "devices" / PCI
    path.mkdir(parents=True)
    for key, value in dict(vendor="0x20f8", device="0x2029", driver_override="(null)").items():
        (path / key).write_text(value)
    (path / "class").write_text("0x120000")
    group = tmp_path / "groups/18"
    (group / "devices").mkdir(parents=True)
    (group / "devices" / PCI).touch()
    (path / "iommu_group").symlink_to(group)
    (tmp_path / "drivers/vfio-pci").mkdir(parents=True)
    (tmp_path / "18").touch()
    run = Mock(return_value=Mock(returncode=0))
    monkeypatch.setattr(vfio.subprocess, "run", run)
    exists = Path.exists
    monkeypatch.setattr(Path, "exists", lambda p: str(p) == "/usr/bin/setfacl" or exists(p))
    return path, run


def test_bind_one_accelerator_and_grant_group_only(tmp_path, sysfs, monkeypatch):
    path, run = sysfs
    write = Path.write_text

    def simulate_bind(node, data):
        if node.name == "bind":
            assert data == PCI + "\n"
            assert (path / "driver_override").read_text() == "vfio-pci\n"
            (path / "driver").symlink_to(node.parent)
        return write(node, data)

    monkeypatch.setattr(Path, "write_text", simulate_bind)
    monkeypatch.setattr(stat, "S_ISCHR", lambda mode: True)
    vfio.prepare(*ARGS, pci=tmp_path, dev=tmp_path)
    assert (path / "driver_override").read_text() == "\n"
    vfio.prepare(*ARGS, pci=tmp_path, dev=tmp_path)
    acl = ["/usr/bin/setfacl", "-m", "u:1001:rw", str(tmp_path / "18")]
    assert [c.args[0] for c in run.call_args_list] == [["/usr/sbin/modprobe", "vfio-pci"], acl, acl]


def test_refuse_changed_or_host_owned_devices(tmp_path, sysfs):
    path, run = sysfs
    for field, value in enumerate(("../other", "ffff:0000", "19", "-1")):
        args = list(ARGS)
        args[field] = value
        with pytest.raises(vfio.SetupError):
            vfio.prepare(*args, pci=tmp_path, dev=tmp_path)
    other = path / "iommu_group/devices/other"
    other.touch()
    with pytest.raises(vfio.SetupError):
        vfio.prepare(*ARGS, pci=tmp_path, dev=tmp_path)
    other.unlink()
    (path / "driver").symlink_to(tmp_path)
    with pytest.raises(vfio.SetupError):
        vfio.prepare(*ARGS, pci=tmp_path, dev=tmp_path)
    run.assert_not_called()


def test_failed_bind_restores_override(tmp_path, sysfs):
    path, run = sysfs
    (tmp_path / "drivers/vfio-pci/bind").mkdir()
    with pytest.raises(OSError):
        vfio.prepare(*ARGS, pci=tmp_path, dev=tmp_path)
    assert (path / "driver_override").read_text() == "\n"
    run.assert_called_once()
