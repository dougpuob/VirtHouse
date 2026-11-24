"""Image catalog API. Reads and updates config/images.yaml, not system.yaml."""

from __future__ import annotations

import shutil
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from virthouse.api.deps import ConfigDep
from virthouse.config.images import (
    DEFAULT_IMAGES_PATH,
    ImageCatalog,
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


class ImageError(Exception):
    """Promote or catalog update failed."""


@router.get("", response_model=ImageCatalog)
async def get_images(request: Request) -> ImageCatalog:
    """Return build status and usable-image status."""
    return request.app.state.images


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
    source = _find_qcow2(work_dir)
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

    shutil.copy2(source, target)
    catalog = upsert_image(request.app.state.images, image_name, disk_name, "usable")
    catalog = upsert_build(catalog, build, "done")
    path = getattr(request.app.state, "images_path", None) or DEFAULT_IMAGES_PATH
    save_images(catalog, path)
    request.app.state.images = catalog
    return catalog


def _leaf_name(value: str, label: str) -> str:
    leaf = value.strip().replace("\\", "").replace("/", "")
    if not leaf or leaf in {".", ".."}:
        raise ImageError(f"{label} name is required.")
    return leaf


def _find_qcow2(work_dir: Path) -> Path:
    if not work_dir.is_dir():
        raise ImageError(f"build output directory not found: {work_dir}")
    disks = sorted(path for path in work_dir.glob("*.qcow2") if path.is_file())
    if not disks:
        raise ImageError(f"no qcow2 found under {work_dir}")
    if len(disks) > 1:
        raise ImageError(f"expected one qcow2 under {work_dir}, found {len(disks)}")
    return disks[0]
