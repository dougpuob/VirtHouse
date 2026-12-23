"""Image catalog API. Reads and updates config/images.yaml, not system.yaml."""

from __future__ import annotations

import shutil
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from virthouse.api.deps import ConfigDep
from virthouse.config.images import (
    DEFAULT_IMAGES_PATH,
    ImageCatalog,
    UsableImage,
    remove_build,
    remove_image,
    save_images,
    upsert_build,
    upsert_image,
)

router = APIRouter(prefix="/images", tags=["images"])

_ACTIVE = {"pending", "starting", "booting", "ready"}


class PromoteRequest(BaseModel):
    build: str = Field(min_length=1)
    name: str = Field(min_length=1)
    file: str = Field(min_length=1)


class ImageSettings(BaseModel):
    display_name: str = Field(min_length=1, max_length=128)
    default_cpus: int = Field(strict=True, ge=1)
    default_memory_mb: int = Field(strict=True, ge=1024)
    auto_destroy_minutes: int | None = Field(default=None, strict=True, ge=0)


class ImageError(Exception):
    """Promote or catalog update failed."""


def _enrich_catalog(catalog: ImageCatalog, bases: Path) -> ImageCatalog:
    enriched: list[UsableImage] = []
    for item in catalog.images:
        size: int | None = None
        modified_at: str | None = None
        target = (bases / item.file).resolve()
        if target.parent == bases and target.is_file():
            try:
                stat = target.stat()
                size = stat.st_size
                modified_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
            except OSError:
                pass
        enriched.append(item.model_copy(update={"bytes": size, "modified_at": modified_at}))
    return catalog.model_copy(update={"images": enriched})


@router.get("", response_model=ImageCatalog)
async def get_images(request: Request, config: ConfigDep) -> ImageCatalog:
    """Return build status and usable-image status with file metadata."""
    bases = Path(config.paths.bases).expanduser().resolve()
    return _enrich_catalog(request.app.state.images, bases)


def publish_copy(source: Path, target: Path, name: str, catalog: ImageCatalog) -> None:
    """Publish a complete disk without replacing an existing catalog entry or file."""
    if any(name in (i.name, i.display_name) or i.file == target.name for i in catalog.images) or os.path.lexists(target):
        raise ImageError("This image already exists. Choose a new name.")
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".promote-") as tmp:
        with source.open("rb") as src:
            shutil.copyfileobj(src, tmp, 1024 * 1024)
        tmp.flush()
        os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, target)
        except FileExistsError:
            raise ImageError("Another image already uses this file.") from None


def publish_build(source: Path, target: Path, name: str, catalog: ImageCatalog, build: str) -> ImageCatalog:
    """Keep the settings captured when the build started, even after a template edit."""
    publish_copy(source, target, name, catalog)
    record = next((b for b in catalog.builds if b.name == build), None)
    template_id = record.template_id if record else ""
    managed_ssh = record.managed_ssh if record else None
    catalog = upsert_image(catalog, name, target.name, "usable", template_id, managed_ssh)
    return upsert_build(catalog, build, "done", template_id, managed_ssh)


@router.post("/promote", response_model=ImageCatalog)
async def promote_image(body: PromoteRequest, request: Request, config: ConfigDep) -> ImageCatalog:
    """Copy a finished Packer qcow2 from work into bases and record it as usable."""
    build = _leaf_name(body.build, "build")
    image_name = body.name.strip()
    disk_name = Path(body.file.strip()).name
    if not image_name or not disk_name or disk_name in {".", ".."} or disk_name != body.file.strip():
        raise ImageError("image name and file must be plain file names.")
    if not disk_name.endswith(".qcow2"):
        raise ImageError("promoted file must end with .qcow2.")

    work_dir = Path(config.paths.work).expanduser().resolve() / build
    source = find_qcow2(work_dir)
    bases = Path(config.paths.bases).expanduser().resolve()
    bases.mkdir(parents=True, exist_ok=True)
    target = (bases / disk_name).resolve()
    if target.parent != bases:
        raise ImageError("promoted file must stay inside the bases directory.")

    manager = getattr(request.app.state, "vms", None)
    if manager is not None and target.exists():
        for record in manager.list():
            if record.status in _ACTIVE and record.base_image == disk_name:
                raise ImageError(f"base image {disk_name} is in use by a running VM.")

    catalog = publish_build(source, bases / disk_name, image_name, request.app.state.images, build)
    path = getattr(request.app.state, "images_path", None) or DEFAULT_IMAGES_PATH
    save_images(catalog, path)
    request.app.state.images = catalog
    return _enrich_catalog(catalog, bases)


@router.delete("/builds/{name}", response_model=ImageCatalog)
async def delete_build_record(name: str, request: Request, config: ConfigDep) -> ImageCatalog:
    """Remove a non-running build record from images.yaml and clean its work folder if failed."""
    leaf = _leaf_name(name, "build")
    catalog = request.app.state.images
    record = next((item for item in catalog.builds if item.name == leaf), None)
    if record is None:
        raise ImageError(f"build record {leaf} not found.")
    if record.status == "running":
        raise ImageError("cannot remove a running build record.")
    if record.status != "done":
        work_root = Path(config.paths.work).expanduser().resolve()
        work_dir = (work_root / leaf).resolve()
        if work_dir.parent == work_root and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
    updated = remove_build(catalog, leaf)
    path = getattr(request.app.state, "images_path", None) or DEFAULT_IMAGES_PATH
    save_images(updated, path)
    request.app.state.images = updated
    bases = Path(config.paths.bases).expanduser().resolve()
    return _enrich_catalog(updated, bases)


@router.put("/{name}/settings", response_model=ImageCatalog)
async def update_image_settings(name: str, body: ImageSettings, request: Request, config: ConfigDep) -> ImageCatalog:
    catalog = request.app.state.images
    entry = next((item for item in catalog.images if item.name == name), None)
    if entry is None:
        raise ImageError(f"image {name} not found.")
    label = body.display_name.strip()
    if not label:
        raise ImageError("Enter an image name.")
    if any(label in (i.name, i.display_name) for i in catalog.images if i is not entry):
        raise ImageError("Another image already uses this name.")
    if config.resources.max_vm_cpus and body.default_cpus > config.resources.max_vm_cpus:
        raise ImageError(f"CPU limit: {config.resources.max_vm_cpus}.")
    if config.resources.max_vm_memory_mb and body.default_memory_mb > config.resources.max_vm_memory_mb:
        raise ImageError(f"Memory limit: {config.resources.max_vm_memory_mb} MB.")
    updated = catalog.model_copy(deep=True)
    item = updated.images[catalog.images.index(entry)]
    item.display_name = label if label != name else ""
    item.default_cpus = body.default_cpus
    item.default_memory_mb = body.default_memory_mb
    if body.auto_destroy_minutes is not None:
        item.auto_destroy_minutes = body.auto_destroy_minutes
    save_images(updated, getattr(request.app.state, "images_path", None) or DEFAULT_IMAGES_PATH)
    request.app.state.images = updated
    return _enrich_catalog(updated, Path(config.paths.bases).expanduser().resolve())


@router.delete("/{name}", response_model=ImageCatalog)
async def delete_image(name: str, request: Request, config: ConfigDep) -> ImageCatalog:
    """Delete a usable base image if no active VM is using it."""
    leaf = _leaf_name(name, "image")
    catalog = request.app.state.images
    entry = next((item for item in catalog.images if item.name == leaf), None)
    if entry is None:
        raise ImageError(f"image {leaf} not found.")

    manager = getattr(request.app.state, "vms", None)
    if manager is not None:
        for record in manager.list():
            if record.status in _ACTIVE and record.base_image == entry.file:
                raise ImageError(f"base image {entry.file} is in use by running VM {record.name}.")

    bases = Path(config.paths.bases).expanduser().resolve()
    target = (bases / entry.file).resolve()
    if target.parent == bases and target.is_file():
        target.unlink()

    updated = remove_image(catalog, leaf)
    path = getattr(request.app.state, "images_path", None) or DEFAULT_IMAGES_PATH
    save_images(updated, path)
    request.app.state.images = updated
    return _enrich_catalog(updated, bases)


def _leaf_name(value: str, label: str) -> str:
    leaf = value.strip().replace("\\", "").replace("/", "")
    if not leaf or leaf in {".", ".."}:
        raise ImageError(f"{label} name is required.")
    return leaf


def find_qcow2(work_dir: Path) -> Path:
    if not work_dir.is_dir():
        raise ImageError(f"build output directory not found: {work_dir}")
    disks = sorted(path for path in work_dir.glob("*.qcow2") if path.is_file())
    if not disks:
        raise ImageError(f"no qcow2 found under {work_dir}")
    if len(disks) > 1:
        raise ImageError(f"expected one qcow2 under {work_dir}, found {len(disks)}")
    return disks[0]
