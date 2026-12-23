"""Exercise Templates through the install API without launching Packer."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from virthouse.build.models import BuildView
from virthouse.build.runner import BuildRunner
from virthouse.config.images import ImageCatalog, load_images
from virthouse.config.loader import load_config
from virthouse.config.packer_templates import get_template
from admin_app import create_app


@pytest.fixture
def installer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = load_config()
    cfg.paths.isos = str(tmp_path)
    cfg.paths.work = str(tmp_path / "work")
    cfg.paths.bases = str(tmp_path / "bases")
    cfg.paths.history = str(tmp_path / "history.db")
    calls = []

    async def start(self, **kwargs):
        calls.append(kwargs)
        return BuildView(id="test", name=kwargs["name"], status="running", output_directory="")

    monkeypatch.setattr(BuildRunner, "start", start)
    for filename in ("ubuntu-24.04-desktop-amd64.iso", "Win11.iso", "virtio-win-a.iso", "virtio-win-b.iso"):
        (tmp_path / filename).write_bytes(b"test")
    with TestClient(create_app(cfg, images=ImageCatalog(), images_path=tmp_path / "images.yaml")) as client:
        yield client, calls


@pytest.mark.parametrize("manual", [False, True])
def test_windows_ssh_follows_install_to_published_image(installer, tmp_path, manual):
    client, calls = installer
    name = "windows-q35-4"
    response = client.post("/api/v1/builds", json=dict(iso="Win11.iso", template="windows-11", name=name))
    assert response.status_code == 201, response.text
    record = calls[0]["on_status"]
    record(name, "running")
    output = tmp_path / "work" / name
    output.mkdir(parents=True)
    if manual:
        record(name, "done")  # No disk yet. Publish later using the saved build.
    (output / "disk.qcow2").write_bytes(b"test")
    if manual:
        result = client.post("/api/v1/images/promote", json=dict(build=name, name="copy", file="other.qcow2"))
        assert result.status_code == 200, result.text
    else:
        record(name, "done")
    catalog = load_images(tmp_path / "images.yaml")
    assert catalog.builds[0].managed_ssh == catalog.images[0].managed_ssh == "windows"


def test_raw_hcl_cannot_opt_into_managed_ssh_with_a_template_name(installer, tmp_path):
    client, calls = installer
    response = client.post("/api/v1/builds", json=dict(name="raw", template="windows-11", hcl="raw"))
    assert response.status_code == 201
    calls[0]["on_status"]("raw", "running")
    assert load_images(tmp_path / "images.yaml").builds[0].managed_ssh is None


def test_one_install_only(installer):
    client, calls = installer
    original = get_template("ubuntu-24.04-desktop")
    options = client.get("/api/v1/isos/os-options").json()
    option = next(o for o in options if o["id"] == original.id)
    assert option["defaults"]["cpus"] == original.cpus
    assert {"username", "password", "boot_command", "user_data"}.isdisjoint(option["defaults"])
    request = dict(iso="ubuntu-24.04-desktop-amd64.iso", template=original.id,
                   template_revision=option["revision"], name="demo")
    overrides = dict(cpus=7, memory=8192, disk_size="80G", net_device="e1000",
                     firmware="bios", timeout="2h", shutdown_timeout="15m", boot_wait="30s")
    response = client.post("/api/v1/builds", json={**request, "overrides": overrides})
    assert response.status_code == 201, response.text
    assert calls[0]["template"] == original.id
    hcl = calls[0]["hcl"]
    for entry in ('cpus              = 7', 'memory            = 8192', 'disk_size         = "80G"',
                  'net_device        = "e1000"', 'ssh_timeout       = "2h"', 'shutdown_timeout  = "15m"',
                  'boot_wait         = "30s"'):
        assert entry in hcl
    assert "efi_boot" not in hcl
    assert get_template(original.id) == original
    assert client.post("/api/v1/builds", json=request).is_success
    assert f"cpus              = {original.cpus}" in calls[1]["hcl"]


def test_driver_selection_and_shared_media(installer, tmp_path):
    client, calls = installer
    iso = next(i for i in client.get("/api/v1/isos").json() if i["name"] == "Win11.iso")
    assert {"windows-11", "windows-11-dev"} <= set(iso["recipe_ids"])
    options = client.get("/api/v1/isos/os-options").json()
    option = next(o for o in options if o["id"] == "windows-11-dev")
    assert "virtio-win-b.iso" in option["driver_isos"]
    assert option["defaults"]["disk_interface"] == "sata"
    request = dict(iso=iso["name"], template=option["id"], driver_iso="virtio-win-b.iso")
    assert client.post("/api/v1/builds", json=request).status_code == 201
    assert ["-cdrom", str(tmp_path / "virtio-win-b.iso")] in calls[0]["extra_qemuargs"]
    for bad in ({"driver_iso": "../virtio-win-a.iso"}, {"driver_iso": "Win11.iso"},
                {"overrides": {"firmware": "bios"}}, {"overrides": {"disk_interface": "virtio"}}):
        assert client.post("/api/v1/builds", json={**request, **bad}).status_code == 400
    assert len(calls) == 1


def test_install_rejects_changed_template_and_invalid_fields(installer, tmp_path):
    client, calls = installer
    request = dict(iso="ubuntu-24.04-desktop-amd64.iso", template="ubuntu-24.04-desktop")
    for values in ({"cpus": 0}, {"memory": -42}, {"disk_size": "invalid"}, {"boot_wait": "later"},
                   {"password": "replace"}, {"user_data": "ignored"}, {"net_device": "unexpected"}):
        response = client.post("/api/v1/builds", json={**request, "overrides": values})
        assert response.status_code == 422
    response = client.post("/api/v1/builds", json={**request, "template_revision": "stale"})
    assert response.status_code == 400 and "changed" in response.json()["detail"]
    assert not list(tmp_path.glob("*.sha256"))
    assert not calls
