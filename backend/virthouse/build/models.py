"""API records for one Packer run."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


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


Duration = Annotated[str, Field(pattern=r"^([0-9]+(\.[0-9]+)?(ms|s|m|h))+$", max_length=32)]


class InstallOverrides(BaseModel):
    """One install only. Scripts, secrets and host paths stay in the saved template."""

    model_config = ConfigDict(extra="forbid", strict=True)
    cpus: int | None = Field(None, gt=0)
    memory: int | None = Field(None, gt=0)
    disk_size: str | None = Field(None, pattern=r"^[1-9][0-9]*[MG]$", max_length=16)
    firmware: Literal["bios", "uefi"] | None = None
    machine_type: Literal["q35", "pc"] | None = None
    disk_interface: Literal["virtio", "scsi", "sata"] | None = None
    net_device: Literal["virtio-net", "e1000", "e1000e"] | None = None
    boot_wait: Duration | None = None
    timeout: Duration | None = None
    shutdown_timeout: Duration | None = None


class BuildRequest(BaseModel):
    """Start an unattended pack from an ISO, or hand Packer a raw template."""

    iso: str = ""
    name: str = ""
    hcl: str = ""
    template: str = Field(
        default="",
        description="Operating system to install (Packer template id). Empty detects it from the ISO name.",
    )
    overrides: InstallOverrides = Field(default_factory=InstallOverrides)
    driver_iso: str = ""
    template_revision: str = ""
    overwrite: bool = Field(
        default=False,
        description="Legacy flag. Existing work directories cannot be overwritten.",
    )
