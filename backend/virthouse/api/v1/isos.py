"""Install discs in the ISO directory."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter

from virthouse.api.deps import ConfigDep
from virthouse.build.plan import IsoItem, OsOption, list_isos, list_os_options

router = APIRouter(prefix="/isos", tags=["isos"])


@router.get("", response_model=list[IsoItem])
async def get_isos(config: ConfigDep) -> list[IsoItem]:
    """Return ISO files on this host and the unattended recipe each one uses."""
    return list_isos(Path(config.paths.isos))


@router.get("/os-options", response_model=list[OsOption])
async def get_os_options(config: ConfigDep) -> list[OsOption]:
    """Return the operating systems that can be installed, and whether Windows drivers are present."""
    return list_os_options(Path(config.paths.isos))
