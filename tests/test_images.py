"""Image catalog is a separate file from system.yaml."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from virthouse.config.images import (
    DEFAULT_IMAGES_PATH,
    ImageCatalog,
    load_images,
    save_images,
    upsert_build,
)
from virthouse.config.loader import load_config
from virthouse.main import create_app
from virthouse.vm.errors import VmNotFound
from virthouse.vm.models import RuntimeRecord

REPO_ROOT = Path(__file__).resolve().parents[1]


class _Manager:
    def __init__(self, records: list[RuntimeRecord] | None = None) -> None:
        self._records = list(records or [])

    def list(self) -> list[RuntimeRecord]:
        return list(self._records)

    def get(self, vm_id: str) -> RuntimeRecord:
        raise VmNotFound(f"vm not found: {vm_id}")


def _sample_catalog(tmp_path: Path) -> Path:
    # Production images.yaml changes with each build and is never a test fixture.
    fixture = tmp_path / "images.yaml"
    save_images(ImageCatalog(images=[dict(name="ubuntu2404-q35", file="ubuntu2404-q35.qcow2", status="usable")]), fixture)
    return fixture


def test_images_catalog_is_not_system_yaml(tmp_path: Path) -> None:
    assert DEFAULT_IMAGES_PATH == REPO_ROOT / "config" / "images.yaml"
    catalog = load_images(_sample_catalog(tmp_path))
    assert catalog.builds == []
    assert catalog.images[0].name == "ubuntu2404-q35"
    assert catalog.images[0].file == "ubuntu2404-q35.qcow2"
    assert catalog.images[0].status == "usable"
    served = json.loads((REPO_ROOT / "frontend" / "images.json").read_text(encoding="utf-8"))
    assert ImageCatalog.model_validate(served) == catalog


def test_images_endpoint_leaves_system_config_alone(tmp_path: Path) -> None:
    cfg = load_config(REPO_ROOT / "config" / "system.yaml")
    app = create_app(config=cfg, images_path=_sample_catalog(tmp_path))
    with TestClient(app) as client:
        images = client.get("/api/v1/images")
        config = client.get("/api/v1/config")
    assert images.status_code == 200
    body = images.json()
    assert body["builds"] == []
    assert body["images"][0]["status"] == "usable"
    assert "builds" not in config.json()
    assert "images" not in config.json()


def test_save_images_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "images.yaml"
    catalog = ImageCatalog(builds=[], images=[])
    catalog = upsert_build(catalog, "demo", "done")
    save_images(catalog, path)
    loaded = load_images(path)
    assert loaded.builds[0].name == "demo"
    assert loaded.builds[0].status == "done"


def test_promote_copies_qcow2_and_updates_catalog(tmp_path: Path) -> None:
    work = tmp_path / "work" / "ubuntu2404-q35"
    work.mkdir(parents=True)
    (work / "ubuntu2404-q35.qcow2").write_bytes(b"qcow-data")
    bases = tmp_path / "bases"
    images_path = tmp_path / "images.yaml"
    save_images(ImageCatalog(builds=[{"name": "ubuntu2404-q35", "status": "done"}], images=[]), images_path)

    cfg = load_config(REPO_ROOT / "config" / "system.yaml")
    cfg.paths.work = str(tmp_path / "work")
    cfg.paths.bases = str(bases)
    cfg.paths.history = str(tmp_path / "history.db")
    app = create_app(config=cfg, images=load_images(images_path), images_path=images_path, manager=_Manager())
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/images/promote",
            json={"build": "ubuntu2404-q35", "name": "ubuntu2404-q35", "file": "ubuntu2404-q35.qcow2"},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["images"][0]["name"] == "ubuntu2404-q35"
    assert body["images"][0]["file"] == "ubuntu2404-q35.qcow2"
    assert body["images"][0]["status"] == "usable"
    assert (bases / "ubuntu2404-q35.qcow2").read_bytes() == b"qcow-data"
    saved = load_images(images_path)
    assert saved.images[0].status == "usable"


def test_promote_rejects_missing_source(tmp_path: Path) -> None:
    images_path = tmp_path / "images.yaml"
    save_images(ImageCatalog(builds=[], images=[]), images_path)
    cfg = load_config(REPO_ROOT / "config" / "system.yaml")
    cfg.paths.work = str(tmp_path / "work")
    cfg.paths.bases = str(tmp_path / "bases")
    cfg.paths.history = str(tmp_path / "history.db")
    app = create_app(config=cfg, images=load_images(images_path), images_path=images_path, manager=_Manager())
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/images/promote",
            json={"build": "missing", "name": "missing", "file": "missing.qcow2"},
        )
    assert response.status_code == 400
    assert "not found" in response.json()["detail"].lower() or "no qcow2" in response.json()["detail"].lower()


def test_build_package_is_not_gitignored() -> None:
    ignored = Path(REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "/build/" in ignored
    assert "\nbuild/\n" not in f"\n{ignored}"
    runner = REPO_ROOT / "backend" / "virthouse" / "build" / "runner.py"
    assert runner.is_file()
