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
    iso: str = ""
    template: str = ""
    started_at: str = ""
    finished_at: str = ""
    label: str = ""
    frame: int = 0
    vnc_port: int | None = None
    error: str | None = None
    log: list[str] = Field(default_factory=list)
    shots: list[ShotView] = Field(default_factory=list)


class BuildRequest(BaseModel):
    """Start an unattended pack from an ISO, or hand Packer a raw template."""

    iso: str = ""
    name: str = ""
    hcl: str = ""
    template: str = Field(
        default="",
        description="Operating system to install (Packer template id). Empty detects it from the ISO name.",
    )
    overwrite: bool = Field(
        default=False,
        description="Remove any existing work output directory for this image name before starting.",
    )
