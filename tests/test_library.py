"""Write-path tests using a private catalog, upload directory and recipe tree."""
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
import pytest

from virthouse.api.v1 import library
from virthouse.config.loader import load_config
from virthouse.config.packer_templates import packer_templates_dir
from virthouse.main import create_app

AUTH = {"X-VirtHouse-Key": "fixture-key"}


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    monkeypatch.delenv("VIRTHOUSE_OPEN_TEMPLATES", raising=False)
    cfg = load_config()
    cfg.paths.isos = str(tmp_path / "isos")
    key = tmp_path / "key"
    key.write_text("fixture-key")
    monkeypatch.setattr(library, "KEY_FILE", key)
    root = tmp_path / "templates"
    shutil.copytree(packer_templates_dir(), root)
    monkeypatch.setattr(library, "packer_templates_dir", lambda: root)
    with TestClient(create_app(cfg)) as client:
        yield client, tmp_path


def test_upload(fixture):
    client, tmp = fixture
    path = "/api/v1/library/isos/example.iso"
    data = bytes(32769) + b"CD001" + bytes(1024)
    assert client.put(path, content=data).status_code == 403
    assert client.put(path, headers=AUTH, content=b"invalid").status_code == 422
    assert not list((tmp / "isos").iterdir())
    response = client.put(path, headers=AUTH, content=data)
    assert response.status_code == 200
    assert client.put(path, headers=AUTH, content=data).status_code == 409
    assert (tmp / "isos/example.iso").read_bytes() == data
    assert client.get("/api/v1/isos").json()[0]["sha256"] == response.json()["sha256"]


def test_recipes(fixture):
    client, tmp = fixture
    path = "/api/v1/library/recipes"
    assert client.get(path).status_code == 403
    entries = client.get(path, headers=AUTH).json()
    doc = next(r for r in entries if r["name"] == "ubuntu-24.04-server.yaml")
    dest = tmp / "templates" / doc["name"]
    original = dest.read_text()
    assert client.put(path, headers=AUTH, json=dict(doc,name="../bad.yaml")).status_code == 422
    assert client.put(path, headers=AUTH, json=dict(doc,text="bad: [")).status_code == 422
    change = dict(doc, text=original+"\n# changed\n")
    assert client.post(path+"/validate", headers=AUTH, json=change).status_code == 200
    assert dest.read_text() == original
    assert client.put(path, headers=AUTH, json=change).status_code == 200
    assert dest.read_text() == change["text"]
    assert client.put(path, headers=AUTH, json=doc).status_code == 409


def test_open_templates_does_not_open_iso_upload(fixture, monkeypatch):
    client, _ = fixture
    monkeypatch.setenv("VIRTHOUSE_OPEN_TEMPLATES", "1")
    path = "/api/v1/library/recipes"
    doc = client.get(path).json()[0]
    doc["text"] += "\n# edited without a key\n"
    assert client.post(path + "/validate", json=doc).status_code == 200
    assert client.post(path + "/preview", json=doc).status_code == 200
    assert client.put(path, json=doc).status_code == 200
    assert client.put("/api/v1/library/isos/demo.iso", content=b"").status_code == 403


def test_preview_draft(fixture):
    client, tmp = fixture
    path = "/api/v1/library/recipes"
    docs = client.get(path, headers=AUTH).json()
    ubuntu = next(r for r in docs if r["name"] == "ubuntu-24.04-server.yaml")
    draft = dict(ubuntu, text=ubuntu["text"].replace("hostname: ubuntu2404", "hostname: draft-host"))
    assert client.post(path + "/preview", json=draft).status_code == 403
    assert client.post(path + "/preview", headers=AUTH, json=dict(draft, text="bad: [")).status_code == 422
    result = client.post(path + "/preview", headers=AUTH, json=draft).json()
    assert "draft-host" in result["files"]["http/user-data"]
    assert "draft-host" in result["files"]["template.pkr.hcl"]
    assert (tmp / "templates" / ubuntu["name"]).read_text() == ubuntu["text"]
    windows = next(r for r in docs if r["name"] == "windows-11.yaml")
    result = client.post(path + "/preview", headers=AUTH, json=windows).json()
    assert "ide-hd,drive=satahd" in result["files"]["template.pkr.hcl"]
    assert "Autounattend.xml" in result["files"]
    if shutil.which("packer"):
        assert result["valid"], result["message"]


def test_promotion_never_replaces_disk(fixture):
    client, tmp = fixture
    # Exercise the shared promotion helper with a disposable output.
    from virthouse.api.v1.images import ImageError, publish_copy
    from virthouse.config.images import ImageCatalog

    source, target = tmp / "source", tmp / "target"
    source.write_bytes(b"first")
    publish_copy(source, target, "example", ImageCatalog())
    source.write_bytes(b"second")
    with pytest.raises(ImageError):
        publish_copy(source, target, "example", ImageCatalog())
    assert target.read_bytes() == b"first"
