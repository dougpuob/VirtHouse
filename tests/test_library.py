"""Write-path tests using a private catalog, upload directory and recipe tree."""
from pathlib import Path
import shutil

from fastapi.testclient import TestClient
import pytest

from virthouse.api.v1 import library
from virthouse.config.images import ImageCatalog, load_images, upsert_build
from virthouse.config.loader import load_config
from virthouse.config.packer_templates import packer_templates_dir
from admin_app import create_app

AUTH = {"X-VirtHouse-Key": "fixture-key"}


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    monkeypatch.delenv("VIRTHOUSE_OPEN_LIBRARY", raising=False)
    monkeypatch.delenv("VIRTHOUSE_OPEN_TEMPLATES", raising=False)
    cfg = load_config()
    cfg.paths.isos = str(tmp_path / "isos")
    key = tmp_path / "key"
    key.write_text("fixture-key")
    monkeypatch.setattr(library, "KEY_FILE", key)
    root = tmp_path / "templates"
    shutil.copytree(packer_templates_dir(), root)
    monkeypatch.setattr(library, "packer_templates_dir", lambda: root)
    cfg.paths.history = str(tmp_path / "history.db")
    with TestClient(create_app(cfg, images=ImageCatalog(), images_path=tmp_path / "images.yaml")) as client:
        yield client, tmp_path


def test_local_library_access(fixture, monkeypatch):
    client, _ = fixture
    local = TestClient(client.app, base_url="http://localhost", client=("127.0.0.1", 50000))
    path = "/api/v1/library"
    assert local.get(path + "/access").json()["iso_key_required"]
    monkeypatch.setenv("VIRTHOUSE_OPEN_LIBRARY", "1")
    assert not local.get(path + "/access").json()["iso_key_required"]
    assert local.get(path + "/recipes").status_code == 200
    assert client.get("http://localhost" + path + "/recipes").status_code == 403
    iso = path + "/isos/test.iso"
    data = bytes(32769) + b"CD001"
    assert local.put(iso, content=data, headers={"Origin": "https://other.example"}).status_code == 403
    assert local.put(iso, content=data, headers={"Origin": "http://localhost"}).status_code == 200
    assert local.put(iso + "/title", json={"title": "Test"}).status_code == 200


def test_tailscale_library_access(fixture, monkeypatch):
    client, tmp = fixture
    origin = "https://dev.example.ts.net"
    proxy = TestClient(client.app, base_url="https://127.0.0.1", headers={"Host": "dev.example.ts.net"})
    path = "/api/v1/library/isos/test.iso/title"
    iso = tmp / "isos" / "test.iso"
    iso.parent.mkdir()
    iso.write_bytes(b"fixture")
    login = "developer@example.org"
    headers = {"Tailscale-User-Login": login, "Origin": origin}
    body = {"title": "Test"}
    monkeypatch.setenv("VIRTHOUSE_TAILSCALE_LOGIN", login)
    assert proxy.put(path, headers=headers, json=body).status_code == 403
    monkeypatch.setenv("VIRTHOUSE_OPEN_LIBRARY", "1")
    assert proxy.put(path, json=body).status_code == 403
    assert proxy.put(path, headers={"Tailscale-User-Login": "other"}, json=body).status_code == 403
    assert proxy.put(path, headers={**headers, "Origin": "https://other.example"}, json=body).status_code == 403
    assert proxy.put(path, headers=headers, json=body).status_code == 200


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


def test_iso_delete(fixture, monkeypatch):
    from types import SimpleNamespace
    client, tmp = fixture
    url = '/api/v1/library/isos/example.iso'
    iso = tmp / 'isos/example.iso'
    assert client.put(url, headers=AUTH, content=bytes(32769) + b'CD001').is_success
    assert client.delete(url).status_code == 403
    runs = [SimpleNamespace(status='running', iso=iso.name)]
    monkeypatch.setattr(client.app.state.builds, 'list', lambda: runs)
    assert client.delete(url, headers=AUTH).status_code == 409
    runs.clear()
    iso.with_name('link.iso').symlink_to(iso)
    assert client.delete('/api/v1/library/isos/link.iso', headers=AUTH).status_code == 404
    assert client.delete(url, headers=AUTH).is_success
    assert not iso.exists() and not iso.with_suffix('.iso.sha256').exists()
    assert client.delete(url, headers=AUTH).status_code == 404


def test_library_titles(fixture):
    client, tmp = fixture
    iso = tmp / "isos" / "ubuntu-24.04-live-server-amd64.iso"
    iso.parent.mkdir()
    iso.write_bytes(b"fixture")
    url = f"/api/v1/library/isos/{iso.name}/title"
    assert client.put(url, json={"title": "Lab"}).status_code == 403
    assert client.put(url, headers=AUTH, json={"title": "Lab"}).status_code == 200
    item = client.get("/api/v1/isos").json()[0]
    assert item["name"] == iso.name and item["title"] == "Lab"
    assert iso.read_bytes() == b"fixture"
    doc = next(d for d in client.get("/api/v1/library/recipes", headers=AUTH).json() if d["id"] == item["recipe_id"])
    url = f"/api/v1/library/recipes/{doc['id']}/title"
    assert client.put(url, json={"title": "Server"}).status_code == 403
    assert client.put(url, headers=AUTH, json={"title": "Server"}).status_code == 200
    assert client.get("/api/v1/isos").json()[0]["recipe_title"] == "Server"
    options = client.get("/api/v1/isos/os-options").json()
    assert next(o for o in options if o["id"] == doc["id"])["title"] == "Server"
    assert (tmp / "templates" / doc["name"]).read_text() == doc["text"]
    catalog = upsert_build(load_images(tmp / "images.yaml"), "demo", "running")
    assert catalog.iso_names == {item["sha256"]: "Lab"}
    assert catalog.template_names == {doc["id"]: "Server"}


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


def test_recipe_file_lifecycle(fixture):
    client, tmp = fixture
    path = "/api/v1/library/recipes"
    root = tmp / "templates"
    original = (root / "ubuntu-24.04-server.yaml").read_text()
    body = {"name": "copy.yaml", "text": original.replace("id: ubuntu-24.04-server", "id: copy")}
    assert client.post(path, json=body).status_code == 403
    assert client.post(path, headers=AUTH, json=dict(body, name="../copy.yaml")).status_code == 422
    assert client.post(path, headers=AUTH, json=dict(body, text=original)).status_code == 409
    assert client.post(path, headers=AUTH, json=dict(body, text="broken: [")).status_code == 422
    assert not (root / "copy.yaml").exists()

    response = client.post(path, headers=AUTH, json=body)
    assert response.status_code == 201
    doc = response.json()
    assert doc["id"] == "copy"
    assert doc["text"] == body["text"]
    assert client.post(path, headers=AUTH, json=body).status_code == 409
    assert client.put(path, headers=AUTH, json=dict(doc, text=original)).status_code == 422
    rename = path + "/rename"
    move = dict(doc, new_name="renamed.yml", title="My copy")
    assert client.put(rename, json=move).status_code == 403
    assert client.put(rename, headers=AUTH, json=dict(move, new_name="../escape.yml")).status_code == 422
    assert client.put(rename, headers=AUTH, json=dict(move, new_name="windows-11.yaml")).status_code == 409
    assert client.put(rename, headers=AUTH, json=dict(move, revision="stale")).status_code == 409
    result = client.put(rename, headers=AUTH, json=move).json()
    assert result["name"] == "renamed.yml" and result["title"] == "My copy"
    assert result["id"] == "copy" and result["revision"] == doc["revision"]
    assert (root / "renamed.yml").read_text() == body["text"]
    assert not (root / "copy.yaml").exists()

    params = {"name": result["name"], "revision": result["revision"]}
    assert client.delete(path, params=params).status_code == 403
    assert client.delete(path, headers=AUTH, params=dict(params, name="../escape.yml")).status_code == 422
    assert client.delete(path, headers=AUTH, params=dict(params, revision="old")).status_code == 409
    assert client.delete(path, headers=AUTH, params=params).is_success
    assert not (root / "renamed.yml").exists()
    assert "copy" not in client.app.state.images.template_names
    assert (root / "ubuntu-24.04-server.yaml").read_text() == original


def test_recipe_references_and_conflicts(fixture, monkeypatch):
    from types import SimpleNamespace

    client, tmp = fixture
    path = "/api/v1/library/recipes"
    root = tmp / "templates"
    parent = root / "parent.yaml"
    parent.write_text("id: parent\ntitle: Parent\n")
    child = root / "child.yaml"
    child.write_text("id: child\ntitle: Child\ninclude: parent.yaml\n")
    doc = library.document(parent)
    params = {"name": doc["name"], "revision": doc["revision"]}
    move = dict(params, new_name="other.yaml", title="Parent")
    assert client.put(path + "/rename", headers=AUTH, json=move).status_code == 409
    assert "child.yaml" in client.delete(path, headers=AUTH, params=params).json()["detail"]
    cycle = dict(doc, text=doc["text"] + "include: child.yaml\n")
    assert client.post(path + "/validate", headers=AUTH, json=cycle).status_code == 422
    assert client.put(path, headers=AUTH, json=cycle).status_code == 422
    assert parent.read_text() == doc["text"]

    child.unlink()
    runs = [SimpleNamespace(status="running", template="parent")]
    monkeypatch.setattr(client.app.state.builds, "list", lambda: runs)
    assert client.delete(path, headers=AUTH, params=params).status_code == 409
    link = root / "link.yaml"
    link.symlink_to(parent)
    assert client.delete(path, headers=AUTH, params=dict(params, name=link.name)).status_code == 404
    assert client.put(path + "/rename", headers=AUTH, json=dict(move, new_name=link.name)).status_code == 409
    assert parent.read_text() == doc["text"]


def test_empty_recipe_library_and_repair(fixture):
    client, tmp = fixture
    path = "/api/v1/library/recipes"
    root = tmp / "templates"
    shutil.rmtree(root)
    assert client.get(path, headers=AUTH).json() == []
    body = {"name": "first.yaml", "text": "id: first\ntitle: First\n"}
    assert client.post(path, headers=AUTH, json=body).status_code == 201
    (root / "first.yaml").write_text("broken: [")
    doc = client.get(path, headers=AUTH).json()[0]
    assert "id" not in doc
    repaired = client.put(path, headers=AUTH, json=dict(doc, text=body["text"])).json()
    assert repaired["title"] == "First"
