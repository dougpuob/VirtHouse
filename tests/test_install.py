"""Exercise Templates through the install API without launching Packer."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from virthouse.build.models import BuildView
from virthouse.build.runner import BuildRunner
from virthouse.config.images import ImageCatalog, load_images
from virthouse.config.loader import load_config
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
