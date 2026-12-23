"""Install discs in the ISO directory."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request

from virthouse.api.deps import ConfigDep
from virthouse.build.plan import IsoItem, OsOption, list_isos, list_os_options

router = APIRouter(prefix="/isos", tags=["isos"])


@router.get("", response_model=list[IsoItem])
async def get_isos(config: ConfigDep, request: Request) -> list[IsoItem]:
    """Return ISO files on this host and the unattended recipe each one uses."""
    catalog = request.app.state.images
    items = list_isos(Path(config.paths.isos))
    for item in items:
        item.title = catalog.iso_names.get(item.sha256.lower(), item.title)
        if item.recipe_id:
            item.recipe_title = catalog.template_names.get(item.recipe_id, item.recipe_title)
    return items


@router.get("/os-options", response_model=list[OsOption])
async def get_os_options(config: ConfigDep, request: Request) -> list[OsOption]:
    """Return the operating systems that can be installed, and whether Windows drivers are present."""
    options = list_os_options(Path(config.paths.isos))
    for option in options:
        option.title = request.app.state.images.template_names.get(option.id, option.title)
    return options
