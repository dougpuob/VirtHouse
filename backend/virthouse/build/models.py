"""API records for one Packer run."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ShotView(BaseModel):
    """One screenshot kept while Packer was driving the display."""

    id: str
    at: str
    label: str


class BuildView(BaseModel):
    """A pack this process started, including the screenshots taken so far."""

    id: str
    name: str
    status: str
    output_directory: str
    label: str = ""
    frame: int = 0
    vnc_port: int | None = None
    error: str | None = None
    log: list[str] = Field(default_factory=list)
    shots: list[ShotView] = Field(default_factory=list)


class BuildRequest(BaseModel):
    """The template to hand to Packer."""

    name: str
    hcl: str
