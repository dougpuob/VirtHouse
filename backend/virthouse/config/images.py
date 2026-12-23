"""Image catalog. Separate from system.yaml."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from virthouse.config.loader import DEFAULT_CONFIG_PATH

DEFAULT_IMAGES_PATH = DEFAULT_CONFIG_PATH.parent / "images.yaml"
ManagedSSH = Literal["windows", "ubuntu"]


class BuildRecord(BaseModel):
    """One Packer build and its status. Empty until a build is set up."""

    name: str
    status: str
    template_id: str = Field(default="", exclude_if=lambda value: not value)
    managed_ssh: ManagedSSH | None = Field(default=None, exclude_if=lambda value: value is None)


class UsableImage(BaseModel):
    """A disk a machine may start from. file is the name inside the bases directory."""

    name: str
    file: str
    status: str
    template_id: str = ""
    managed_ssh: ManagedSSH | None = None
    display_name: str = ""
    default_cpus: int | None = Field(default=2, ge=1)
    default_memory_mb: int | None = Field(default=4096, ge=1024)
    auto_destroy_minutes: int = Field(default=10, strict=True, ge=0)
    bytes: int | None = None
    modified_at: str | None = None


class ImageCatalog(BaseModel):
    iso_names: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)
    template_names: dict[str, str] = Field(default_factory=dict, exclude_if=lambda value: not value)
    builds: list[BuildRecord] = Field(default_factory=list)
    images: list[UsableImage] = Field(default_factory=list)


def load_images(path: str | Path | None = None) -> ImageCatalog:
    """Load the image catalog. This is not the VirtHouse process config."""
    catalog_path = Path(path).expanduser().resolve() if path is not None else DEFAULT_IMAGES_PATH.resolve()
    if not catalog_path.is_file():
        raise FileNotFoundError(f"Image catalog not found: {catalog_path}")
    with catalog_path.open(encoding="utf-8") as handle:
        raw = yaml.safe_load(handle) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"Image catalog root must be a mapping, got {type(raw).__name__}")
    return ImageCatalog.model_validate(raw)


def save_images(catalog: ImageCatalog, path: str | Path | None = None) -> Path:
    """Write the catalog back to images.yaml."""
    catalog_path = Path(path).expanduser().resolve() if path is not None else DEFAULT_IMAGES_PATH.resolve()
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        **catalog.model_dump(include={"iso_names", "template_names"}, exclude_defaults=True),
        "builds": [item.model_dump(exclude_defaults=True) for item in catalog.builds],
        "images": [
            item.model_dump(exclude={"bytes", "modified_at"}, exclude_defaults=True)
            for item in catalog.images
        ],
    }
    text = yaml.safe_dump(payload, default_flow_style=False, sort_keys=False)
    catalog_path.write_text(text, encoding="utf-8")
    return catalog_path


def upsert_build(catalog: ImageCatalog, name: str, status: str, template_id: str = "",
                 managed_ssh: ManagedSSH | None = None) -> ImageCatalog:
    """Insert or replace one build row by name."""
    leaf = str(name).strip()
    if not leaf:
        raise ValueError("build name is required")
    builds = [item for item in catalog.builds if item.name != leaf]
    builds.append(BuildRecord(name=leaf, status=status, template_id=template_id, managed_ssh=managed_ssh))
    return catalog.model_copy(update={"builds": builds})


def remove_build(catalog: ImageCatalog, name: str) -> ImageCatalog:
    """Remove one build row by name if present."""
    leaf = str(name).strip()
    builds = [item for item in catalog.builds if item.name != leaf]
    return catalog.model_copy(update={"builds": builds})


def upsert_image(catalog: ImageCatalog, name: str, file: str, status: str, template_id: str = "",
                 managed_ssh: ManagedSSH | None = None) -> ImageCatalog:
    """Insert or replace one usable-image row by name."""
    leaf = str(name).strip()
    disk = str(file).strip()
    if not leaf or not disk:
        raise ValueError("image name and file are required")
    images = [item for item in catalog.images if item.name != leaf]
    images.append(UsableImage(name=leaf, file=disk, status=status, template_id=template_id, managed_ssh=managed_ssh))
    return catalog.model_copy(update={"images": images})


def remove_image(catalog: ImageCatalog, name: str) -> ImageCatalog:
    """Remove one usable-image row by name if present."""
    leaf = str(name).strip()
    images = [item for item in catalog.images if item.name != leaf]
    return catalog.model_copy(update={"images": images})
