"""Config API (DESIGN_v4.md section 11 — Config)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field

from virthouse.config.models import SystemConfig
from virthouse.host.devices import MAX_TTL

router = APIRouter(prefix="/config", tags=["config"])


@router.get("", response_model=SystemConfig)
async def get_config(request: Request) -> SystemConfig:
    """Return the currently loaded system configuration."""
    return request.app.state.config


class LeaseSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seconds: int = Field(strict=True, ge=1, le=MAX_TTL)


@router.get("/device-lease")
async def get_device_lease(request: Request) -> LeaseSettings:
    return LeaseSettings(seconds=request.app.state.devices.lease_seconds)


@router.put("/device-lease")
async def set_device_lease(body: LeaseSettings, request: Request) -> LeaseSettings:
    request.app.state.devices.set_lease_seconds(body.seconds)
    return body
